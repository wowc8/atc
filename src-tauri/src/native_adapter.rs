//! Private owned-channel identity and fence/status; mutation stages remain refused.
//! No capability delivery, maintenance HTTP, webview command or install authority.
#[path = "destination_activation.rs"]
mod destination_activation;
#[cfg(test)]
#[path = "destination_activation_tests.rs"]
mod destination_activation_tests;
#[path = "restored_candidate.rs"]
mod restored_candidate;
#[path = "restored_generation.rs"]
mod restored_generation;
#[path = "restored_transaction.rs"]
mod restored_transaction;

use crate::maintenance::{Backend, Generation, Purpose, Readiness, Work};
use serde::Deserialize;
#[path = "backend_endpoint.rs"]
pub mod backend_endpoint;
use std::{
    io::{Read, Write},
    net::{Ipv4Addr, SocketAddr, SocketAddrV4, TcpStream},
    time::{Duration, Instant},
};

/// No Debug/Serialize/Clone or IPC exposure. Only provision_owned enables transport.
pub type RuntimeLedger = std::sync::Arc<
    std::sync::Mutex<
        crate::maintenance::OwnedBackend<
            std::sync::Arc<std::sync::Mutex<crate::owned_child::OwnedChild>>,
        >,
    >,
>;
#[path = "installed_shell_stage.rs"]
mod installed_shell_stage;
#[path = "normal_replacement.rs"]
mod normal_replacement;
#[cfg(test)]
#[path = "normal_replacement_tests.rs"]
mod normal_replacement_tests;
#[cfg(test)]
#[path = "repeat_update_tests.rs"]
mod repeat_update_tests;
#[path = "shell_runtime.rs"]
mod shell_runtime;
pub struct NativeAdapter {
    runtime_ledger: Option<RuntimeLedger>,
    normal_command: Option<(std::path::PathBuf, Vec<String>)>,
    replacement: Option<normal_replacement::Replacement>,
    installed_shell: Option<(Generation, crate::owned_child::OwnedChild)>,
    shell_channel: Option<installed_shell_stage::ShellChannel>,
    // Retain unresolved generation groups across IPC errors; never report later
    // lifecycle success while cleanup remains unverified.
    generation_worker: Option<crate::owned_child::OwnedChild>,
    restored_destination: Option<Box<NativeAdapter>>,
    // Only the exact retained source owner grants private construction authority.
    restored_source: Option<(std::path::PathBuf, i32, String, String)>,
    purpose: Option<Purpose>,
    managed_child: Option<std::sync::Arc<std::sync::Mutex<crate::owned_child::OwnedChild>>>,
    current: Generation,
    owned: Option<crate::owned_transport::OwnedTransport>,
    port: u16,
    explicit_public_port: Option<u16>,
    identity: Option<(String, String)>,
    fenced: bool,
    ordinary_quit_pending: bool,
    ordinary_quit_completed: bool,
    destination_may_be_admitted: bool,
    database: Option<std::path::PathBuf>,
    checkpoint_record: Option<Vec<u8>>,
    stopped_candidate: bool,
    rolled_back: bool,
    ready: Option<Generation>,
    journal: Option<std::path::PathBuf>,
    checkpoint_sources: Option<(std::path::PathBuf, std::path::PathBuf)>,
    #[cfg(unix)]
    candidate_command: Option<(std::path::PathBuf, Vec<String>)>,
    #[cfg(unix)]
    candidate: Option<paused_candidate::Candidate>,
}

#[derive(Deserialize)]
struct Identity {
    instance_id: String,
    generation: String,
}
impl Identity {
    fn validate(&self) -> Result<(), &'static str> {
        // UUID strings are backend identities, not native integer generations.
        let valid = |s: &str| {
            s.len() == 36
                && s.bytes().enumerate().all(|(i, b)| {
                    if matches!(i, 8 | 13 | 18 | 23) {
                        b == b'-'
                    } else {
                        b.is_ascii_hexdigit()
                    }
                })
        };
        if !valid(&self.instance_id) || !valid(&self.generation) {
            return Err("maintenance_identity_invalid");
        }
        Ok(())
    }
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
    pub fn bind_public_port(&mut self, port: u16) -> Result<(), &'static str> {
        if port == 0
            || self.explicit_public_port.is_some()
            || self.managed_child.is_some()
            || self.identity.is_some()
        {
            return Err("public_port_binding_invalid");
        }
        self.port = port;
        self.explicit_public_port = Some(port);
        Ok(())
    }
    pub fn bind_managed_child(
        &mut self,
        child: std::sync::Arc<std::sync::Mutex<crate::owned_child::OwnedChild>>,
    ) -> Result<(), &'static str> {
        if self.managed_child.is_some() || self.fenced {
            return Err("managed_child_already_bound");
        }
        self.managed_child = Some(child);
        Ok(())
    }
    /// Retain native generation only. No secret is provisioned until an owned
    /// child channel exists; a loopback port cannot establish child ownership.
    pub fn provision(current: Generation) -> Result<Self, &'static str> {
        Ok(Self {
            runtime_ledger: None,
            normal_command: None,
            replacement: None,
            installed_shell: None,
            shell_channel: None,
            generation_worker: None,
            restored_destination: None,
            restored_source: None,
            purpose: None,
            managed_child: None,
            current,
            owned: None,
            port: 8420,
            explicit_public_port: None,
            identity: None,
            fenced: false,
            ordinary_quit_pending: false,
            ordinary_quit_completed: false,
            destination_may_be_admitted: false,
            database: None,
            checkpoint_record: None,
            stopped_candidate: false,
            rolled_back: false,
            ready: None,
            journal: None,
            checkpoint_sources: None,
            #[cfg(unix)]
            candidate_command: None,
            #[cfg(unix)]
            candidate: None,
        })
    }

    pub fn provision_owned(current: Generation) -> Result<Self, &'static str> {
        let mut adapter = Self::provision(current)?;
        adapter.owned = Some(crate::owned_transport::OwnedTransport::create()?);
        Ok(adapter)
    }

    pub fn provision_journaled(
        current: Generation,
        path: std::path::PathBuf,
    ) -> Result<Self, &'static str> {
        crate::maintenance_journal::ensure_clear(&path)?;
        let mut adapter = Self::provision(current)?;
        adapter.journal = Some(path);
        Ok(adapter)
    }

    pub fn provision_owned_journaled(
        current: Generation,
        path: std::path::PathBuf,
    ) -> Result<Self, &'static str> {
        let mut adapter = Self::provision_journaled(current, path)?;
        adapter.owned = Some(crate::owned_transport::OwnedTransport::create()?);
        let home = adapter
            .journal
            .as_ref()
            .unwrap()
            .parent()
            .and_then(|p| p.parent())
            .ok_or("maintenance_home_invalid")?;
        adapter.owned.as_mut().unwrap().pin_root(home)?;
        Ok(adapter)
    }

    /// Trusted native paths only; not an IPC or caller-provided install surface.
    /// Regular sidecar files or macOS signed appbundle graphs; no path-reading IPC.
    pub fn bind_checkpoint_sources(
        &mut self,
        payload: std::path::PathBuf,
        config: std::path::PathBuf,
    ) -> Result<(), &'static str> {
        if self.checkpoint_sources.is_some() || !payload.is_absolute() || !config.is_absolute() {
            return Err("maintenance_checkpoint_sources_invalid");
        }
        self.checkpoint_sources = Some((payload, config));
        Ok(())
    }

    /// Trusted controller-only command for the restricted review worker protocol.
    /// Not a webview/IPC install surface; packaged invocation remains unbound.
    #[cfg(unix)]
    pub fn bind_candidate_command(
        &mut self,
        program: std::path::PathBuf,
        args: Vec<String>,
    ) -> Result<(), &'static str> {
        if !program.is_absolute() || self.candidate_command.is_some() {
            return Err("candidate_command_invalid");
        }
        self.candidate_command = Some((program, args));
        Ok(())
    }

    /// The updater's native-pinned target must be exactly the rollback payload.
    /// Resolve before intent/fence/shutdown; never checkpoint only a sidecar while
    /// the installer replaces its enclosing shell and resources.
    pub(crate) fn validate_signed_install_root(
        &self,
        root: &std::path::Path,
    ) -> Result<(), &'static str> {
        let (payload, _) = self
            .checkpoint_sources
            .as_ref()
            .ok_or("maintenance_checkpoint_sources_missing")?;
        if root.extension().is_none_or(|extension| extension != "app")
            || root
                .canonicalize()
                .map_err(|_| "signed_install_root_invalid")?
                != *payload
            || payload
                .canonicalize()
                .map_err(|_| "signed_install_root_invalid")?
                != *payload
        {
            return Err("signed_install_checkpoint_mismatch");
        }
        Ok(())
    }

    /// Read-only private-channel probe. Never accepts public HTTP as ownership.
    pub fn preflight(&mut self) -> Result<serde_json::Value, &'static str> {
        let body = self.owned_request("identity")?;
        let identity: Identity =
            serde_json::from_slice(&body).map_err(|_| "maintenance_identity_invalid")?;
        identity.validate()?;
        let result = serde_json::json!({"instance_id":identity.instance_id,
            "generation":identity.generation,"mutation_enabled":false,
            "remaining_gate":"complete_bundle_and_checkpoint"});
        // Cold ordinary Quit needs the same owned-peer binding as maintenance,
        // without fencing admission or starting a maintenance transaction.
        self.identity = Some((identity.instance_id, identity.generation));
        Ok(result)
    }

    #[cfg(unix)]
    pub(crate) fn open_review(
        &mut self,
        home: &std::path::Path,
    ) -> Result<crate::review_activation::ReviewSession, &'static str> {
        self.preflight()?;
        let source = self
            .journal
            .as_ref()
            .and_then(|p| p.parent())
            .and_then(|p| p.parent())
            .ok_or("maintenance_home_invalid")?;
        let (program, args) = self
            .candidate_command
            .as_ref()
            .ok_or("candidate_command_missing")?;
        crate::review_activation::ReviewSession::open(
            program,
            args,
            source,
            home,
            Generation(
                self.current
                    .0
                    .checked_add(1)
                    .ok_or("candidate_generation_invalid")?,
            ),
        )
    }

    /// Ordinary resource closure never supplies maintenance transfer authority.
    pub fn graceful_quit(&mut self) -> Result<(), &'static str> {
        self.quit_leaving_work(false)
    }

    pub fn quit_leaving_work(&mut self, confirmed: bool) -> Result<(), &'static str> {
        self.ensure_generation_cleanup()?;
        crate::maintenance_journal::ensure_clear(
            self.journal
                .as_ref()
                .ok_or("maintenance_journal_unavailable")?,
        )?;
        if !self.ordinary_quit_pending {
            if self.identity.is_none() {
                self.preflight()?;
            }
            let body = self.owned_request(if confirmed {
                "ordinary_quit_leave_work_running"
            } else {
                "ordinary_quit"
            })?;
            let reply: serde_json::Value =
                serde_json::from_slice(&body).map_err(|_| "ordinary_quit_response_invalid")?;
            let (instance, generation) = self
                .identity
                .as_ref()
                .ok_or("maintenance_identity_missing")?;
            if reply["protocol_version"] != 1
                || reply["instance_id"] != *instance
                || reply["generation"] != *generation
            {
                return Err("ordinary_quit_response_invalid");
            }
            match reply["ordinary_quit"].as_str() {
                Some("shutdown_requested") => {}
                Some("choice_required") => return Err("quit_active_work_choice_required"),
                Some("busy") => return Err("quit_app_work_busy_retry"),
                Some("maintenance_recovery_required") => {
                    return Err("maintenance_recovery_required")
                }
                _ => return Err("ordinary_quit_refused"),
            }
            self.fenced = true;
            self.ordinary_quit_pending = true;
        }
        if !self.ordinary_quit_completed {
            self.owned
                .as_mut()
                .ok_or("maintenance_owned_transport_unavailable")?
                .await_ordinary_quit()?;
            self.ordinary_quit_completed = true;
        }
        let status = self
            .managed_child
            .as_ref()
            .ok_or("managed_child_missing")?
            .lock()
            .map_err(|_| "managed_child_poisoned")?
            .wait_natural(Duration::from_secs(2))?;
        if !status.success() {
            return Err("managed_child_unclean_exit");
        }
        Ok(())
    }

    /// Internal maintenance cleanup retains its original strict path and intent.
    /// It never substitutes a forced signal for success. Retained-runtime
    /// inventory remains conservatively refused by the backend.
    fn maintenance_quit(&mut self) -> Result<(), &'static str> {
        self.ensure_generation_cleanup()?;
        let journal = self
            .journal
            .clone()
            .ok_or("maintenance_journal_unavailable")?;
        // Refuse existing recovery intent before touching the channel. Identity
        // comes from the private channel started only after HomeLease admission;
        // do not create a startup blocker while the owned child is still importing.
        // This read-only handshake precedes intent, but fencing/drain/shutdown do not.
        crate::maintenance_journal::ensure_clear(&journal)?;
        if self.identity.is_none() {
            self.preflight()?;
        }
        crate::maintenance_journal::reserve_quit(&journal, self.current)?;
        self.fence(self.current)?;
        if self.drain(self.current)? != Work::Idle {
            return Err("quit_work_not_idle");
        }
        self.stop_owned(self.current)?;
        self.acquire_home_lease()?;
        crate::maintenance_journal::finish_quit(&journal, self.current)
    }

    pub fn runtime_observation_expected(&self) -> bool {
        // Fenced shutdown has a separate exact-child waiter; only maintenance has an intent.
        !self.fenced || self.destination_may_be_admitted
    }

    pub fn report_runtime_death(&self) -> Result<(), &'static str> {
        crate::maintenance_journal::reserve_runtime_failure(
            self.journal
                .as_ref()
                .ok_or("maintenance_journal_unavailable")?,
            self.current,
        )
    }

    pub fn current_generation(&self) -> Generation {
        self.current
    }

    pub fn owned_path(&self) -> Option<String> {
        self.owned.as_ref().map(|channel| channel.path())
    }

    fn owned_request(&mut self, operation: &str) -> Result<Vec<u8>, &'static str> {
        self.ensure_generation_cleanup()?;
        let request = serde_json::json!({"protocol_version": 1, "owner": self.current.0,
            "operation": operation, "identity": self.identity});
        self.owned
            .as_mut()
            .ok_or("maintenance_owned_transport_unavailable")?
            .exchange(&serde_json::to_vec(&request).map_err(|_| "maintenance_request_invalid")?)
    }

    fn check(&self, generation: Generation) -> Result<(), &'static str> {
        self.ensure_generation_cleanup()?;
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
        // Fail BEFORE connecting. Bearer authorization cannot authenticate the
        // server; discovery or a plausible 200 response proves no child ownership.
        // Only public discovery remains; no maintenance request may leave here.
        if authenticated || method != "GET" || path != "/api/readiness" {
            return Err("maintenance_owned_transport_unavailable");
        }
        let deadline = Instant::now() + Duration::from_secs(2);
        let address = SocketAddr::V4(SocketAddrV4::new(Ipv4Addr::LOCALHOST, self.port));
        let mut socket = TcpStream::connect_timeout(&address, Duration::from_secs(2))
            .map_err(|_| "maintenance_transport_unavailable")?;
        socket
            .set_write_timeout(Some(deadline.saturating_duration_since(Instant::now())))
            .map_err(|_| "maintenance_transport_unavailable")?;
        let request = format!("{method} {path} HTTP/1.0\r\nHost: 127.0.0.1:{}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n", self.port);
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
    fn begin(&mut self, current: Generation, purpose: Purpose) -> Result<(), &'static str> {
        self.check(current)?;
        if self.replacement.is_some() || self.candidate.is_some() {
            return Err("maintenance_candidate_still_owned");
        }
        crate::maintenance_journal::reserve(
            self.journal
                .as_ref()
                .ok_or("maintenance_journal_unavailable")?,
            current,
            purpose,
        )?;
        // Only a newly reserved transaction may reset ephemeral state. Failed
        // begin must never erase ownership or prior recovery evidence.
        self.purpose = Some(purpose);
        self.rolled_back = false;
        self.stopped_candidate = false;
        self.ready = None;
        self.checkpoint_record = None;
        self.database = None;
        Ok(())
    }
    fn fence(&mut self, current: Generation) -> Result<(), &'static str> {
        self.check(current)?;
        if self.identity.is_none() {
            let identity: Identity = serde_json::from_slice(&if self.owned.is_some() {
                self.owned_request("identity")?
            } else {
                self.request("GET", "/api/readiness", false)?
            })
            .map_err(|_| "maintenance_identity_invalid")?;
            identity.validate()?;
            self.identity = Some((identity.instance_id, identity.generation));
        }
        let body = if self.owned.is_some() {
            self.owned_request("fence")?
        } else {
            self.request("POST", &self.path("fence")?, true)?
        };
        self.status(&body)?; // Accept only conservative generation-bound status.
        self.fenced = true;
        self.destination_may_be_admitted = false;
        Ok(())
    }
    fn drain(&mut self, current: Generation) -> Result<Work, &'static str> {
        self.check(current)?;
        if !self.fenced {
            return Err("maintenance_fence_required");
        }
        let body = if self.owned.is_some() {
            self.owned_request("status")?
        } else {
            self.request("GET", &self.path("status")?, true)?
        };
        self.status(&body)
    }
    fn stop_owned(&mut self, current: Generation) -> Result<(), &'static str> {
        self.check(current)?;
        if !self.fenced {
            return Err("maintenance_fence_required");
        }
        if self.drain(current)? != Work::Idle {
            return Err("owned_tree_exit_wait_unavailable");
        }
        // Preserve a DB-only online checkpoint while the authoritative backend
        // and its canonical lease are still alive. This is recovery evidence,
        // NOT permission to terminate an unproven writer tree or mutate payload.
        let body = self.owned_request("checkpoint_database")?;
        if self.status(&body)? != Work::Idle {
            return Err("maintenance_checkpoint_not_idle");
        }
        let checkpoint: serde_json::Value =
            serde_json::from_slice(&body).map_err(|_| "maintenance_checkpoint_invalid")?;
        self.database = checkpoint["database_source"]
            .as_str()
            .map(std::path::PathBuf::from);
        let expected_home = self
            .journal
            .as_ref()
            .and_then(|p| p.parent())
            .and_then(|p| p.parent())
            .ok_or("maintenance_journal_unavailable")?
            .canonicalize()
            .map_err(|_| "maintenance_home_invalid")?;
        let body = self.owned_request("shutdown")?;
        if self.status(&body)? != Work::Idle {
            return Err("maintenance_shutdown_not_idle");
        }
        let reply: serde_json::Value =
            serde_json::from_slice(&body).map_err(|_| "maintenance_response_invalid")?;
        if reply["shutdown_requested"] != true {
            return Err("maintenance_shutdown_refused");
        }
        let home = std::path::Path::new(
            reply["canonical_home"]
                .as_str()
                .ok_or("maintenance_home_missing")?,
        );
        if expected_home != home {
            return Err("maintenance_home_mismatch");
        }
        let device = reply["lock_device"]
            .as_u64()
            .ok_or("maintenance_lock_invalid")?;
        let inode = reply["lock_inode"]
            .as_u64()
            .ok_or("maintenance_lock_invalid")?;
        self.owned
            .as_mut()
            .ok_or("maintenance_owned_transport_unavailable")?
            .receive_lease(home, device, inode)?;
        self.acquire_home_lease()?;
        // The private graceful acknowledgement and transferred lease precede
        // exact-child exit. Never turn forced fixture cleanup into shutdown success.
        let status = self
            .managed_child
            .as_ref()
            .ok_or("managed_child_missing")?
            .lock()
            .map_err(|_| "managed_child_poisoned")?
            .wait_natural(Duration::from_secs(2))?;
        if !status.success() {
            return Err("managed_child_unclean_exit");
        }
        self.acquire_home_lease()
    }
    fn acquire_home_lease(&mut self) -> Result<(), &'static str> {
        self.ensure_generation_cleanup()?;
        self.owned
            .as_ref()
            .ok_or("native_home_lease_unavailable")?
            .validate_retained_lease()
    }
    fn checkpoint(&mut self, purpose: Purpose) -> Result<(), &'static str> {
        self.acquire_home_lease()?;
        let parent = self
            .journal
            .as_ref()
            .and_then(|p| p.parent())
            .ok_or("maintenance_journal_unavailable")?;
        let (payload, config) = self
            .checkpoint_sources
            .as_ref()
            .ok_or("maintenance_checkpoint_sources_missing")?;

        let database = self
            .database
            .as_ref()
            .ok_or("maintenance_database_missing")?;
        if database.parent() != parent.parent() {
            return Err("maintenance_database_outside_home");
        }
        for suffix in ["-wal", "-shm"] {
            if std::path::PathBuf::from(format!("{}{suffix}", database.display())).exists() {
                return Err("maintenance_database_not_closed");
            }
        }
        let identity = serde_json::json!({"owner": self.identity,
            "intent": std::fs::read(self.journal.as_ref().unwrap()).map_err(|_| "maintenance_journal_unavailable")?});
        self.checkpoint_record = Some(payload_checkpoint::save_complete(
            parent,
            self.current,
            purpose,
            payload,
            config,
            database,
            &identity,
        )?);
        checkpoint_integrity::verify(parent, self.checkpoint_record.as_deref().unwrap())?;
        transaction_files::phase(parent, "checkpointed_before_mutation")
    }
    fn start_paused(&mut self, generation: Generation) -> Result<(), &'static str> {
        self.acquire_home_lease()?;
        if self.purpose == Some(Purpose::SignedUpdate) && self.normal_command.is_some() {
            return self.start_normal(generation);
        }
        #[cfg(unix)]
        {
            if generation.0
                != self
                    .current
                    .0
                    .checked_add(if self.rolled_back { 2 } else { 1 })
                    .ok_or("candidate_generation_invalid")?
                || self.candidate.is_some()
            {
                return Err("candidate_generation_mismatch");
            }
            let (program, args) = self
                .candidate_command
                .as_ref()
                .ok_or("candidate_command_missing")?;
            let home = self
                .journal
                .as_ref()
                .and_then(|p| p.parent())
                .and_then(|p| p.parent())
                .ok_or("maintenance_home_invalid")?;
            let instance = &self
                .identity
                .as_ref()
                .ok_or("maintenance_identity_missing")?
                .0;
            let fd = self
                .owned
                .as_ref()
                .ok_or("native_home_lease_unavailable")?
                .retained_fd()?;
            transaction_files::phase(
                self.journal.as_ref().unwrap().parent().unwrap(),
                "candidate_starting",
            )?;
            self.candidate = Some(paused_candidate::Candidate::start(
                program, args, home, fd, generation, instance,
            )?);
            return Ok(());
        }
        #[cfg(not(unix))]
        Err("paused_startup_unavailable")
    }
    fn readiness(&mut self, generation: Generation) -> Result<Readiness, &'static str> {
        self.acquire_home_lease()?;
        if self.replacement.is_some() {
            return self.normal_readiness(generation);
        }
        #[cfg(unix)]
        {
            let ready = self
                .candidate
                .as_mut()
                .ok_or("candidate_missing")?
                .readiness(generation)?;
            // Exercise the exact owned HTTP boundary from native without exporting credentials.
            self.candidate
                .as_mut()
                .ok_or("candidate_missing")?
                .review_inventory(generation)?;
            self.ready = Some(generation);
            transaction_files::phase(
                self.journal.as_ref().unwrap().parent().unwrap(),
                "candidate_ready",
            )?;
            return Ok(ready);
        }
        #[cfg(not(unix))]
        Err("paused_readiness_unavailable")
    }
    fn stop_candidate(&mut self, generation: Generation) -> Result<(), &'static str> {
        self.acquire_home_lease()?;
        self.stop_installed_shell(generation)?;
        let source_restart = self.restored_destination.is_some() && self.rolled_back;
        if source_restart && self.current.0.checked_add(2) != Some(generation.0) {
            return Err("candidate_generation_mismatch");
        }
        if source_restart && self.replacement.is_none() {
            return Err("restore_source_restart_custody_missing");
        }
        if let Some(destination) = self
            .restored_destination
            .as_mut()
            .filter(|_| !source_restart)
        {
            // The destination owns a separate lease and the normal replacement.
            // Keep both authorities until exact child AND whole-group exit prove
            // cleanup. A stale generation must never signal the candidate.
            if self.current.0.checked_add(1) != Some(generation.0) {
                return Err("candidate_generation_mismatch");
            }
            destination.stop_candidate(generation)?;
            self.ready = None;
            self.stopped_candidate = true;
            return Ok(());
        }
        if let Some(replacement) = self.replacement.as_mut() {
            replacement.adapter.check(generation)?;
            if self.ready == Some(generation)
                && !replacement
                    .child
                    .lock()
                    .map_err(|_| "managed_child_poisoned")?
                    .exited_without_reaping()?
            {
                // A ready normal server has opened the DB. Forced termination
                // can leave WAL/SHM and cannot authorize checkpoint restoration.
                // Reuse its canonical private fence/idle/shutdown/lease return
                // before waiting for exact child and whole-group exit. Failure
                // retains custody and blocks rollback; never fall back to kill.
                if self.restored_source.is_some() {
                    // A staged cross-home destination has no maintenance intent:
                    // the restore transaction belongs to the source home. Use
                    // canonical Quit to reserve its own shutdown intent rather
                    // than asking shutdown to accept an unjournaled transition.
                    replacement.adapter.maintenance_quit()?;
                } else {
                    replacement.adapter.fence(generation)?;
                    replacement.adapter.stop_owned(generation)?;
                }
            } else {
                replacement
                    .child
                    .lock()
                    .map_err(|_| "managed_child_poisoned")?
                    .terminate(Duration::from_secs(2))?;
            }
            replacement
                .group
                .as_ref()
                .map_err(|_| "replacement_group_uncertain")?
                .wait_absent(Duration::from_secs(2))?;
            self.replacement = None;
            self.ready = None;
            self.stopped_candidate = true;
            return Ok(());
        }
        #[cfg(unix)]
        {
            if self.candidate.is_none() {
                if self.ready.is_some() {
                    return Err("candidate_missing");
                }
                self.stopped_candidate = true;
                return Ok(());
            }
            self.candidate
                .as_mut()
                .ok_or("candidate_missing")?
                .stop(generation)?;
            self.candidate = None;
            self.ready = None;
            self.stopped_candidate = true;
            transaction_files::phase(
                self.journal.as_ref().unwrap().parent().unwrap(),
                "candidate_stopped",
            )?;
            return Ok(());
        }
        #[cfg(not(unix))]
        Err("owned_tree_exit_wait_unavailable")
    }
    fn rollback(&mut self) -> Result<(), &'static str> {
        self.acquire_home_lease()?;
        if !self.stopped_candidate
            || self.installed_shell.is_some()
            || self.candidate.is_some()
            || self.replacement.is_some()
            || self.restored_destination.is_some()
        {
            // Cross-home abort preserves the untouched source; never run the
            // same-home destructive rollback against a restored transaction.
            return Err("rollback_candidate_not_stopped");
        }
        let parent = self
            .journal
            .as_ref()
            .ok_or("maintenance_journal_unavailable")?
            .parent()
            .unwrap();
        let verified = checkpoint_integrity::verify(
            parent,
            self.checkpoint_record
                .as_deref()
                .ok_or("rollback_checkpoint_missing")?,
        )?;
        let (payload, config) = self
            .checkpoint_sources
            .as_ref()
            .ok_or("maintenance_checkpoint_sources_missing")?;
        let database = self
            .database
            .as_ref()
            .ok_or("maintenance_database_missing")?;
        for suffix in ["-wal", "-shm"] {
            if std::path::PathBuf::from(format!("{}{suffix}", database.display())).exists() {
                return Err("rollback_database_not_closed");
            }
        }
        transaction_files::phase(parent, "rollback_restoring")?;
        let manifest: serde_json::Value =
            serde_json::from_slice(self.checkpoint_record.as_deref().unwrap())
                .map_err(|_| "rollback_checkpoint_invalid")?;
        if manifest["entries"][0]["kind"] == "macos_appbundle" {
            let staged = bundle_checkpoint::stage(
                &parent.join("native-checkpoint/payload"),
                payload,
                &manifest["entries"][0]["graph"],
            )
            .map_err(|_| "rollback_checkpoint_invalid")?;
            checkpoint_integrity::restore_set(&verified[1..], &[config, database])?;
            bundle_checkpoint::commit(&staged, payload)
                .map_err(|_| "transaction_restore_uncertain")?;
        } else {
            checkpoint_integrity::restore_set(&verified, &[payload, config, database])?;
        }
        if self.normal_command.is_none() || self.purpose != Some(Purpose::SignedUpdate) {
            paused_candidate::retire_marker(
                parent.parent().unwrap(),
                self.current.0 + 1,
                &self.identity.as_ref().unwrap().0,
            )?;
        }
        self.rolled_back = true;
        transaction_files::phase(parent, "rollback_restored")
    }
    fn finish(&mut self, generation: Generation, purpose: Purpose) -> Result<(), &'static str> {
        if self.shell_channel.is_some() {
            return self.commit_installed_shell(generation);
        }
        if purpose == Purpose::SignedUpdate && self.normal_command.is_some() {
            return self.finish_normal(generation);
        }
        // A restricted review worker is not a replacement normal backend/shell.
        // On update success refuse completion so Lifecycle performs owned rollback.
        // Recovery may retain the restored generation in restricted review.
        if purpose == Purpose::SignedUpdate && !self.rolled_back {
            return Err("normal_update_restart_not_bound");
        }
        self.acquire_home_lease()?;
        if self.ready != Some(generation) {
            return Err("finish_candidate_not_ready");
        }
        self.candidate
            .as_mut()
            .ok_or("candidate_missing")?
            .validate_alive(generation)?;
        let home = self
            .journal
            .as_ref()
            .unwrap()
            .parent()
            .unwrap()
            .parent()
            .unwrap();
        let marker: serde_json::Value = serde_json::from_slice(
            &std::fs::read(home.join(".atc-review.json")).map_err(|_| "finish_review_uncertain")?,
        )
        .map_err(|_| "finish_review_uncertain")?;
        let expected = serde_json::json!({"version":1,"mode":"review","instance_id":self.identity.as_ref().unwrap().0,"generation":format!("00000000-0000-4000-8000-{:012x}",generation.0)});
        if marker != expected {
            return Err("finish_review_uncertain");
        }
        // Retain intent, review marker, child and canonical lease. No normal resume.
        transaction_files::phase(
            self.journal.as_ref().unwrap().parent().unwrap(),
            "finished_restricted_review_owned",
        )
    }
}

#[cfg(unix)]
#[path = "paused_candidate.rs"]
pub(crate) mod paused_candidate;

#[path = "bundle_checkpoint.rs"]
mod bundle_checkpoint;

#[path = "payload_checkpoint.rs"]
mod payload_checkpoint;

#[path = "checkpoint_integrity.rs"]
mod checkpoint_integrity;

#[path = "transaction_files.rs"]
mod transaction_files;

#[cfg(all(test, unix))]
#[path = "normal_quit_tests.rs"]
mod normal_quit_tests;

#[cfg(all(test, unix))]
#[path = "transaction_finish_tests.rs"]
mod transaction_finish_tests;

#[cfg(test)]
#[path = "owned_transport_tests.rs"]
mod owned_tests;

#[cfg(test)]
#[path = "native_adapter_tests.rs"]
mod tests;

#[cfg(test)]
#[path = "native_adapter_security_tests.rs"]
mod security_tests;
