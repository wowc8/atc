//! Private loopback adapter. No webview command or installation authority.
use crate::maintenance::{Backend, Generation, Purpose, Readiness, Work};
use serde::Deserialize;
use std::{
    io::{Read, Write},
    net::{Ipv4Addr, SocketAddr, SocketAddrV4, TcpStream},
    time::{Duration, Instant},
};

/// Not Debug/Serialize/Clone: never return the capability through IPC or logs.
pub struct NativeAdapter {
    token: String,
    current: Generation,
    port: u16,
    identity: Option<(String, String)>,
    fenced: bool,
}

#[derive(Deserialize)]
struct Identity {
    instance_id: String,
    generation: String,
}
#[derive(Deserialize)]
struct Status {
    protocol_version: u32,
    instance_id: String,
    generation: String,
    admission_fenced: bool,
    inflight: u64,
    work: String,
    agents_paused: bool,
    activation_allowed: bool,
}

impl NativeAdapter {
    /// Per-spawn ephemeral authorization, unrelated to updater signing keys.
    /// Nothing is persisted, printed, or inherited from operator configuration.
    pub fn provision(current: Generation) -> Result<Self, &'static str> {
        #[cfg(unix)]
        {
            let mut bytes = [0u8; 32];
            std::fs::File::open("/dev/urandom")
                .and_then(|mut file| file.read_exact(&mut bytes))
                .map_err(|_| "maintenance_entropy_unavailable")?;
            let token = bytes.iter().map(|b| format!("{b:02x}")).collect();
            Ok(Self {
                token,
                current,
                port: 8420,
                identity: None,
                fenced: false,
            })
        }
        #[cfg(not(unix))]
        Err("maintenance_capability_platform_unsupported")
    }

    pub(crate) fn capability(&self) -> &str {
        &self.token
    }

    fn check(&self, generation: Generation) -> Result<(), &'static str> {
        if generation != self.current {
            return Err("maintenance_generation_mismatch");
        }
        Ok(())
    }

    // Fixed IPv4 loopback; no proxies, DNS, redirects, caller URLs or cookies.
    // A single absolute deadline covers connect/write/read, including slow peers.
    fn request(
        &self,
        method: &str,
        path: &str,
        authenticated: bool,
    ) -> Result<Vec<u8>, &'static str> {
        let deadline = Instant::now() + Duration::from_secs(2);
        let address = SocketAddr::V4(SocketAddrV4::new(Ipv4Addr::LOCALHOST, self.port));
        let mut socket = TcpStream::connect_timeout(&address, Duration::from_secs(2))
            .map_err(|_| "maintenance_transport_unavailable")?;
        socket
            .set_write_timeout(Some(deadline.saturating_duration_since(Instant::now())))
            .map_err(|_| "maintenance_transport_unavailable")?;
        let authorization = if authenticated {
            format!("Authorization: Bearer {}\r\n", self.token)
        } else {
            String::new()
        };
        let request = format!("{method} {path} HTTP/1.0\r\nHost: 127.0.0.1:{}\r\n{authorization}Content-Length: 0\r\nConnection: close\r\n\r\n", self.port);
        socket
            .write_all(request.as_bytes())
            .map_err(|_| "maintenance_transport_unavailable")?;
        let mut response = Vec::new();
        loop {
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                return Err("maintenance_transport_timeout");
            }
            socket
                .set_read_timeout(Some(remaining))
                .map_err(|_| "maintenance_transport_unavailable")?;
            let mut chunk = [0u8; 2048];
            let size = socket
                .read(&mut chunk)
                .map_err(|_| "maintenance_transport_unavailable")?;
            if size == 0 {
                break;
            }
            response.extend_from_slice(&chunk[..size]);
            if response.len() > 16384 {
                return Err("maintenance_response_too_large");
            }
        }
        let split = response
            .windows(4)
            .position(|x| x == b"\r\n\r\n")
            .ok_or("maintenance_response_invalid")?;
        let headers =
            std::str::from_utf8(&response[..split]).map_err(|_| "maintenance_response_invalid")?;
        // Readiness discovery intentionally returns 503 without a matching query.
        let status = headers
            .lines()
            .next()
            .and_then(|line| line.split_whitespace().nth(1));
        if status != Some("200") && !(path == "/api/readiness" && status == Some("503")) {
            return Err("maintenance_request_refused");
        }
        if headers.to_ascii_lowercase().contains("transfer-encoding:") {
            return Err("maintenance_response_invalid");
        }
        Ok(response[split + 4..].to_vec())
    }

    fn path(&self, endpoint: &str) -> Result<String, &'static str> {
        let (instance, generation) = self
            .identity
            .as_ref()
            .ok_or("maintenance_identity_missing")?;
        Ok(format!(
            "/api/maintenance/{endpoint}?instance_id={instance}&generation={generation}"
        ))
    }

    fn status(&self, body: &[u8]) -> Result<Work, &'static str> {
        let status: Status =
            serde_json::from_slice(body).map_err(|_| "maintenance_response_invalid")?;
        let (instance, generation) = self
            .identity
            .as_ref()
            .ok_or("maintenance_identity_missing")?;
        if status.protocol_version != 1
            || &status.instance_id != instance
            || &status.generation != generation
            || !status.admission_fenced
            || status.agents_paused
            || status.activation_allowed
        {
            return Err("maintenance_contract_mismatch");
        }
        match status.work.as_str() {
            "idle" if status.inflight == 0 => Ok(Work::Idle),
            "active" => Ok(Work::Active),
            "unknown" => Ok(Work::Unknown),
            _ => Err("maintenance_contract_mismatch"),
        }
    }
}

impl Backend for NativeAdapter {
    fn fence(&mut self, current: Generation) -> Result<(), &'static str> {
        self.check(current)?;
        if self.identity.is_none() {
            let identity: Identity =
                serde_json::from_slice(&self.request("GET", "/api/readiness", false)?)
                    .map_err(|_| "maintenance_identity_invalid")?;
            // UUID strings are backend identities, NOT the native integer generation.
            let valid =
                |s: &str| s.len() == 36 && s.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-');
            if !valid(&identity.instance_id) || !valid(&identity.generation) {
                return Err("maintenance_identity_invalid");
            }
            self.identity = Some((identity.instance_id, identity.generation));
        }
        let body = self.request("POST", &self.path("fence")?, true)?;
        self.status(&body)?; // authenticated response proves capability + identity binding
        self.fenced = true;
        Ok(())
    }
    fn drain(&mut self, current: Generation) -> Result<Work, &'static str> {
        self.check(current)?;
        if !self.fenced {
            return Err("maintenance_fence_required");
        }
        self.status(&self.request("GET", &self.path("status")?, true)?)
    }
    fn stop_owned(&mut self, current: Generation) -> Result<(), &'static str> {
        self.check(current)?;
        // Shell CommandChild::kill consumes the handle, signals the group and
        // waits for the direct child, not all descendants/DB users, without a
        // bounded process-tree exit proof. Never claim leader exit == DB exit.
        Err("owned_tree_exit_wait_unavailable")
    }
    fn acquire_home_lease(&mut self) -> Result<(), &'static str> {
        Err("native_home_lease_unavailable")
    }
    fn checkpoint(&mut self, _: Purpose) -> Result<(), &'static str> {
        Err("durable_checkpoint_unavailable")
    }
    fn start_paused(&mut self, _: Generation) -> Result<(), &'static str> {
        Err("paused_startup_unavailable")
    }
    fn readiness(&mut self, _: Generation) -> Result<Readiness, &'static str> {
        Err("paused_readiness_unavailable")
    }
    fn stop_candidate(&mut self, _: Generation) -> Result<(), &'static str> {
        Err("owned_tree_exit_wait_unavailable")
    }
    fn rollback(&mut self) -> Result<(), &'static str> {
        Err("durable_rollback_unavailable")
    }
    fn finish(&mut self, _: Generation, _: Purpose) -> Result<(), &'static str> {
        Err("durable_handoff_unavailable")
    }
}

#[cfg(test)]
#[path = "native_adapter_tests.rs"]
mod tests;
