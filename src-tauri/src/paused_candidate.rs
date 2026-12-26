//! Private inherited-descriptor review worker; never installs or resumes providers.
use crate::maintenance::{Generation, Readiness};
use std::{
    io::{Read, Write},
    os::fd::AsRawFd,
    os::unix::{fs::OpenOptionsExt, net::UnixStream, process::CommandExt},
    path::Path,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

pub struct Candidate {
    child: Child,
    channel: UnixStream,
    expected: serde_json::Value,
    generation: Generation,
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

impl Candidate {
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
        let expected = serde_json::json!({"protocol_version":1,"native_generation":generation.0,"review":review});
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
            .current_dir(home)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        // CLOEXEC changes are child-only; parent retains its canonical descriptor.
        unsafe {
            command.pre_exec(move || {
                if libc::fcntl(lease, libc::F_SETFD, 0) < 0
                    || libc::fcntl(ipc, libc::F_SETFD, 0) < 0
                {
                    return Err(std::io::Error::last_os_error());
                }
                if libc::setpgid(0, 0) < 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let child = command.spawn().map_err(|_| "candidate_spawn_failed")?;
        Ok(Self {
            child,
            channel,
            expected,
            generation,
        })
    }
    pub fn readiness(&mut self, expected: Generation) -> Result<Readiness, &'static str> {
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
        let deadline = Instant::now() + Duration::from_secs(2);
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
        let actual: serde_json::Value =
            serde_json::from_slice(&bytes).map_err(|_| "candidate_readiness_invalid")?;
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
        Ok(Readiness {
            generation: expected,
            admission_fenced: true,
            agents_paused: true,
            recovery_review: true,
        })
    }
    pub fn stop(&mut self, generation: Generation) -> Result<(), &'static str> {
        if generation != self.generation {
            return Err("candidate_generation_mismatch");
        }
        self.channel
            .write_all(b"stop\n")
            .map_err(|_| "candidate_stop_failed")?;
        let mut ack = [0; 8];
        self.channel
            .read_exact(&mut ack)
            .map_err(|_| "candidate_stop_failed")?;
        if &ack != b"stopped\n" {
            return Err("candidate_stop_failed");
        }
        let deadline = Instant::now() + Duration::from_secs(2);
        while Instant::now() < deadline {
            if let Some(status) = self.child.try_wait().map_err(|_| "candidate_wait_failed")? {
                // Dedicated restricted child creates no descendants. Group absence
                // is still required before the adapter reports stop complete.
                if status.success()
                    && unsafe { libc::kill(-(self.child.id() as i32), 0) } == -1
                    && std::io::Error::last_os_error().raw_os_error() == Some(libc::ESRCH)
                {
                    return Ok(());
                }
                return Err("candidate_group_not_absent");
            }
            std::thread::sleep(Duration::from_millis(5));
        }
        Err("candidate_stop_timeout")
    }
}
