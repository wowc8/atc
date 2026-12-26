//! Private inherited-descriptor review worker; never installs or resumes providers.
use crate::maintenance::{Generation, Readiness};
#[path = "review_inventory.rs"]
pub mod inventory;
use std::{
    io::{Read, Write},
    os::fd::AsRawFd,
    os::unix::{fs::OpenOptionsExt, net::UnixStream, process::CommandExt},
    path::Path,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

#[cfg(test)]
#[path = "paused_candidate_tests.rs"]
mod tests;

pub struct Candidate {
    child: Child,
    channel: UnixStream,
    expected: serde_json::Value,
    generation: Generation,
    http_capability: Option<String>,
    // Independent duplicate survives the enclosing session even on failed startup.
    retained_lease: Option<std::fs::File>,
    teardown_verified: bool,
}

fn marker(home: &Path, review: &serde_json::Value) -> Result<(), &'static str> {
    let mut file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(home.join(".atc-review.json"))
        .map_err(|_| "candidate_marker_exists")?;
    file.write_all(&serde_json::to_vec(review).unwrap())
        .and_then(|_| file.sync_all())
        .map_err(|_| "candidate_marker_durability_failed")?;
    std::fs::File::open(home)
        .and_then(|f| f.sync_all())
        .map_err(|_| "candidate_marker_durability_failed")
}

// Poll accepts queued bytes even after peer exit on Darwin, unlike resetting
// SO_RCVTIMEO. Nonblocking I/O ensures each operation respects this budget.
fn wait_channel(channel: &UnixStream, events: i16, deadline: Instant) -> Result<(), &'static str> {
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Err("candidate_stop_timeout");
        }
        let mut fd = libc::pollfd {
            fd: channel.as_raw_fd(),
            events,
            revents: 0,
        };
        let millis = remaining.as_millis().max(1).min(i32::MAX as u128) as i32;
        let result = unsafe { libc::poll(&mut fd, 1, millis) };
        if result > 0 {
            return Ok(());
        }
        if result < 0 && std::io::Error::last_os_error().kind() != std::io::ErrorKind::Interrupted {
            return Err("candidate_stop_failed");
        }
    }
}

impl Candidate {
    pub fn validate_alive(&mut self, generation: Generation) -> Result<(), &'static str> {
        if generation != self.generation {
            return Err("candidate_generation_mismatch");
        }
        if self
            .child
            .try_wait()
            .map_err(|_| "candidate_wait_failed")?
            .is_some()
        {
            return Err("candidate_exited");
        }
        Ok(())
    }
    pub fn start(
        program: &Path,
        args: &[String],
        home: &Path,
        lease: i32,
        generation: Generation,
        instance: &str,
    ) -> Result<Self, &'static str> {
        let review = serde_json::json!({"version":1,"mode":"review","instance_id":instance,
            "generation":format!("00000000-0000-4000-8000-{:012x}",generation.0)});
        if generation.0 > 0xffffffffffff {
            return Err("candidate_generation_invalid");
        }
        marker(home, &review)?;
        Self::start_existing(program, args, home, lease, generation, review)
    }

    /// Open a verified staged home without replacing its persistent identity.
    pub fn start_existing(
        program: &Path,
        args: &[String],
        home: &Path,
        lease: i32,
        generation: Generation,
        review: serde_json::Value,
    ) -> Result<Self, &'static str> {
        let listener = std::net::TcpListener::bind((std::net::Ipv4Addr::LOCALHOST, 0))
            .map_err(|_| "candidate_listener_failed")?;
        let port = listener
            .local_addr()
            .map_err(|_| "candidate_listener_failed")?
            .port();
        let http = listener.as_raw_fd();
        let mut expected = serde_json::json!({"protocol_version":1,"native_generation":generation.0,"review":review,"http_port":port});
        if home.join("activation-receipt.json").is_file() {
            expected["staged_review"] = true.into();
        }
        let (channel, child_channel) =
            UnixStream::pair().map_err(|_| "candidate_channel_failed")?;
        channel
            .set_read_timeout(Some(Duration::from_secs(2)))
            .map_err(|_| "candidate_channel_failed")?;
        channel
            .set_write_timeout(Some(Duration::from_secs(2)))
            .map_err(|_| "candidate_channel_failed")?;
        let ipc = child_channel.as_raw_fd();
        let mut command = Command::new(program);
        command
            .args(args)
            .arg(home)
            .arg(lease.to_string())
            .arg(ipc.to_string())
            .arg(expected.to_string())
            .arg(http.to_string())
            .current_dir(home)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        // CLOEXEC changes are child-only; parent retains its canonical descriptor.
        unsafe {
            command.pre_exec(move || {
                if libc::fcntl(lease, libc::F_SETFD, 0) < 0
                    || libc::fcntl(ipc, libc::F_SETFD, 0) < 0
                    || libc::fcntl(http, libc::F_SETFD, 0) < 0
                {
                    return Err(std::io::Error::last_os_error());
                }
                if libc::setpgid(0, 0) < 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        use std::os::fd::FromRawFd;
        let duplicate = unsafe { libc::fcntl(lease, libc::F_DUPFD_CLOEXEC, 0) };
        if duplicate < 0 {
            return Err("candidate_lease_failed");
        }
        let retained_lease = unsafe { std::fs::File::from_raw_fd(duplicate) };
        let child = command.spawn().map_err(|_| "candidate_spawn_failed")?;
        Ok(Self {
            child,
            channel,
            expected,
            generation,
            http_capability: None,
            retained_lease: Some(retained_lease),
            teardown_verified: false,
        })
    }
    pub fn readiness(&mut self, expected: Generation) -> Result<Readiness, &'static str> {
        // One-file frozen workers must extract/load Python before the identity handshake.
        // Keep one absolute startup budget; transaction/stop deadlines remain short.
        self.readiness_with_budget(expected, Duration::from_secs(30))
    }
    fn readiness_with_budget(
        &mut self,
        expected: Generation,
        budget: Duration,
    ) -> Result<Readiness, &'static str> {
        if expected != self.generation {
            return Err("candidate_generation_mismatch");
        }
        if self
            .child
            .try_wait()
            .map_err(|_| "candidate_wait_failed")?
            .is_some()
        {
            return Err("candidate_exited");
        }
        let deadline = Instant::now() + budget.min(Duration::from_secs(30));
        let mut bytes = Vec::new();
        loop {
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                return Err("candidate_readiness_timeout");
            }
            self.channel
                .set_read_timeout(Some(remaining))
                .map_err(|_| "candidate_channel_failed")?;
            let mut byte = [0];
            self.channel
                .read_exact(&mut byte)
                .map_err(|_| "candidate_readiness_failed")?;
            if byte[0] == b'\n' {
                break;
            }
            bytes.push(byte[0]);
            if bytes.len() > 4096 {
                return Err("candidate_readiness_invalid");
            }
        }
        let mut actual: serde_json::Value =
            serde_json::from_slice(&bytes).map_err(|_| "candidate_readiness_invalid")?;
        let capability = actual
            .as_object_mut()
            .and_then(|v| v.remove("http_capability"))
            .and_then(|v| v.as_str().map(str::to_owned))
            .filter(|v| v.len() == 64 && v.bytes().all(|b| b.is_ascii_hexdigit()))
            .ok_or("candidate_capability_invalid")?;
        let mut wanted = self.expected.clone();
        for key in [
            "ready",
            "admission_fenced",
            "agents_paused",
            "recovery_review",
        ] {
            wanted[key] = true.into();
        }
        if actual != wanted {
            return Err("candidate_identity_mismatch");
        }
        // A descendant can retain the socket after the owned worker exits.
        // Identity is not liveness: reap/check the exact child after receipt.
        if self
            .child
            .try_wait()
            .map_err(|_| "candidate_wait_failed")?
            .is_some()
        {
            return Err("candidate_exited");
        }
        self.http_capability = Some(capability);
        Ok(Readiness {
            generation: expected,
            admission_fenced: true,
            agents_paused: true,
            recovery_review: true,
        })
    }
    /// Native-only read: no caller URL or credential export, no proxy/discovery.
    pub fn review_inventory(
        &mut self,
        generation: Generation,
    ) -> Result<inventory::ReviewInventory, &'static str> {
        self.validate_alive(generation)?;
        let capability = self
            .http_capability
            .as_ref()
            .ok_or("candidate_capability_revoked")?;
        let port = self.expected["http_port"]
            .as_u64()
            .ok_or("candidate_listener_invalid")? as u16;
        let mut stream = std::net::TcpStream::connect_timeout(
            &std::net::SocketAddr::from(([127, 0, 0, 1], port)),
            Duration::from_secs(1),
        )
        .map_err(|_| "candidate_http_failed")?;
        stream
            .set_read_timeout(Some(Duration::from_secs(1)))
            .map_err(|_| "candidate_http_failed")?;
        stream
            .set_write_timeout(Some(Duration::from_secs(1)))
            .map_err(|_| "candidate_http_failed")?;
        let instance = self.expected["review"]["instance_id"]
            .as_str()
            .ok_or("candidate_identity_mismatch")?;
        let review_generation = self.expected["review"]["generation"]
            .as_str()
            .ok_or("candidate_identity_mismatch")?;
        let request = format!("GET /api/review HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: tauri://localhost\r\nAuthorization: Bearer {capability}\r\nX-ATC-Instance: {instance}\r\nX-ATC-Generation: {review_generation}\r\nConnection: close\r\n\r\n");
        stream
            .write_all(request.as_bytes())
            .map_err(|_| "candidate_http_failed")?;
        let response = inventory::read_http(&mut stream)?;
        self.validate_alive(generation)?;
        Ok(response)
    }
    pub fn stop(&mut self, generation: Generation) -> Result<(), &'static str> {
        if generation != self.generation {
            return Err("candidate_generation_mismatch");
        }
        // One transaction budget covers send, acknowledgement and reaping.
        self.http_capability = None;
        let deadline = Instant::now() + Duration::from_secs(2);
        self.channel
            .set_nonblocking(true)
            .map_err(|_| "candidate_stop_failed")?;
        let mut sent = 0;
        while sent < b"stop\n".len() {
            wait_channel(&self.channel, libc::POLLOUT, deadline)?;
            match self.channel.write(&b"stop\n"[sent..]) {
                Ok(0) => return Err("candidate_stop_failed"),
                Ok(count) => sent += count,
                Err(error)
                    if matches!(
                        error.kind(),
                        std::io::ErrorKind::WouldBlock | std::io::ErrorKind::Interrupted
                    ) =>
                {
                    continue
                }
                Err(_) => return Err("candidate_stop_failed"),
            }
        }
        let mut ack = [0; 8];
        let mut received = 0;
        while received < ack.len() {
            wait_channel(&self.channel, libc::POLLIN, deadline)?;
            match self.channel.read(&mut ack[received..]) {
                Ok(0) => return Err("candidate_stop_failed"),
                Ok(count) => received += count,
                Err(error)
                    if matches!(
                        error.kind(),
                        std::io::ErrorKind::WouldBlock | std::io::ErrorKind::Interrupted
                    ) =>
                {
                    continue
                }
                Err(_) => return Err("candidate_stop_failed"),
            }
        }
        if &ack != b"stopped\n" {
            return Err("candidate_stop_failed");
        }
        while Instant::now() < deadline {
            if let Some(status) = self.child.try_wait().map_err(|_| "candidate_wait_failed")? {
                // Dedicated restricted child creates no descendants. Group absence
                // is still required before the adapter reports stop complete.
                if status.success()
                    && unsafe { libc::kill(-(self.child.id() as i32), 0) } == -1
                    && std::io::Error::last_os_error().raw_os_error() == Some(libc::ESRCH)
                {
                    self.teardown_verified = true;
                    return Ok(());
                }
                return Err("candidate_group_not_absent");
            }
            std::thread::sleep(Duration::from_millis(5));
        }
        Err("candidate_stop_timeout")
    }
}

impl Candidate {
    /// Reap the exact child and require group absence before relinquishing ownership.
    pub fn terminate_verified(&mut self) -> Result<(), &'static str> {
        if self.teardown_verified {
            return Ok(());
        }
        self.http_capability = None;
        let pid = self.child.id() as i32;
        // Only an unreaped, exclusively owned Child anchors this numeric PID.
        // Once try_wait has reaped it (including cached status), never signal:
        // a later group with the same number is not ours. A zombie still anchors
        // the PID between this check and kill; no other code reaps this Child.
        if self
            .child
            .try_wait()
            .map_err(|_| "candidate_wait_failed")?
            .is_none()
        {
            let group = unsafe { libc::getpgid(pid) };
            let vanished =
                group == -1 && std::io::Error::last_os_error().raw_os_error() == Some(libc::ESRCH);
            if pid <= 0 || (!vanished && group != pid) || pid == unsafe { libc::getpgrp() } {
                return Err("candidate_group_uncertain_lease_retained");
            }
            if !vanished
                && unsafe { libc::kill(-pid, libc::SIGKILL) } != 0
                && std::io::Error::last_os_error().raw_os_error() != Some(libc::ESRCH)
            {
                return Err("candidate_group_uncertain_lease_retained");
            }
        }
        let deadline = Instant::now() + Duration::from_secs(2);
        while Instant::now() < deadline {
            let reaped = self
                .child
                .try_wait()
                .map_err(|_| "candidate_wait_failed")?
                .is_some();
            let absent = unsafe { libc::kill(-pid, 0) } == -1
                && std::io::Error::last_os_error().raw_os_error() == Some(libc::ESRCH);
            if reaped && absent {
                self.teardown_verified = true;
                return Ok(());
            }
            std::thread::sleep(Duration::from_millis(5));
        }
        Err("candidate_group_uncertain_lease_retained")
    }
}
impl Drop for Candidate {
    fn drop(&mut self) {
        if self.terminate_verified().is_err() {
            // Fail closed for the remaining application lifetime. Do not unlock
            // merely because a signal was sent or an exact-child wait failed.
            if let Some(lease) = self.retained_lease.take() {
                std::mem::forget(lease);
            }
        }
    }
}

pub fn retire_marker(home: &Path, generation: u64, instance: &str) -> Result<(), &'static str> {
    let path = home.join(".atc-review.json");
    if !path.exists() {
        return Ok(());
    }
    let expected = serde_json::json!({"version":1,"mode":"review","instance_id":instance,"generation":format!("00000000-0000-4000-8000-{:012x}",generation)});
    let actual: serde_json::Value =
        serde_json::from_slice(&std::fs::read(&path).map_err(|_| "review_marker_uncertain")?)
            .map_err(|_| "review_marker_uncertain")?;
    if actual != expected {
        return Err("review_marker_foreign");
    }
    std::fs::remove_file(path)
        .and_then(|_| std::fs::File::open(home)?.sync_all())
        .map_err(|_| "review_marker_uncertain")
}
