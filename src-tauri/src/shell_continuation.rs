//! Live anonymous-channel authority, never a disk-replay or process-adoption path.
use crate::update_shell_stage::{self as wire, Continuation};
use std::{
    ffi::OsString,
    fs::File,
    os::fd::{AsRawFd, FromRawFd, OwnedFd},
    os::unix::net::UnixStream,
    time::Duration,
};

pub const ARGUMENT: &str = "--atc-update-shell-continue";

#[derive(Debug, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Ready {
    pub continuation: Continuation,
    pub identity: (String, String),
    pub ui_ready: bool,
    pub agents_paused: bool,
    pub admission_fenced: bool,
}
impl Ready {
    pub(crate) fn validate(&self, expected: &Continuation) -> Result<(), &'static str> {
        if self.continuation != *expected
            || self.identity.0 != expected.instance
            || self.identity.1.is_empty()
            || self.identity.1 == expected.backend_generation
            || !self.ui_ready
            || !self.agents_paused
            || !self.admission_fenced
        {
            return Err("shell_continuation_readiness_mismatch");
        }
        Ok(())
    }
}

/// Installed before readiness, while the spawning parent is still alive. The
/// kernel registration pins that process lifetime; no polling/signaling a PID.
pub(crate) struct ParentExit(OwnedFd);
impl ParentExit {
    pub(crate) fn capture() -> Result<Self, &'static str> {
        Self::capture_process(unsafe { libc::getppid() }, true)
    }

    fn capture_process(parent: libc::pid_t, require_parent: bool) -> Result<Self, &'static str> {
        #[cfg(target_os = "macos")]
        {
            if parent <= 1 {
                return Err("shell_parent_missing");
            }
            let raw = unsafe { libc::kqueue() };
            if raw < 0 {
                return Err("shell_parent_watch_failed");
            }
            let fd = unsafe { OwnedFd::from_raw_fd(raw) };
            if unsafe { libc::fcntl(raw, libc::F_SETFD, libc::FD_CLOEXEC) } < 0 {
                return Err("shell_parent_watch_failed");
            }
            let event = libc::kevent {
                ident: parent as _,
                filter: libc::EVFILT_PROC,
                flags: libc::EV_ADD | libc::EV_ENABLE | libc::EV_ONESHOT,
                fflags: libc::NOTE_EXIT,
                data: 0,
                udata: std::ptr::null_mut(),
            };
            if unsafe { libc::kevent(raw, &event, 1, std::ptr::null_mut(), 0, std::ptr::null()) }
                != 0
                || (require_parent && unsafe { libc::getppid() } != parent)
            {
                return Err("shell_parent_watch_failed");
            }
            Ok(Self(fd))
        }
        #[cfg(target_os = "linux")]
        {
            if parent <= 1 {
                return Err("shell_parent_missing");
            }
            let raw = unsafe { libc::syscall(libc::SYS_pidfd_open, parent, 0) } as i32;
            if raw < 0 {
                return Err("shell_parent_watch_failed");
            }
            let fd = unsafe { OwnedFd::from_raw_fd(raw) };
            if require_parent && unsafe { libc::getppid() } != parent {
                return Err("shell_parent_watch_failed");
            }
            Ok(Self(fd))
        }
        #[cfg(not(any(target_os = "macos", target_os = "linux")))]
        Err("shell_parent_watch_unsupported")
    }
    pub(crate) fn wait(&self, budget: Duration) -> Result<(), &'static str> {
        let deadline = std::time::Instant::now() + budget;
        loop {
            let mut poll = libc::pollfd {
                fd: self.0.as_raw_fd(),
                events: libc::POLLIN,
                revents: 0,
            };
            let remaining = deadline.saturating_duration_since(std::time::Instant::now());
            if remaining.is_zero() {
                return Err("shell_parent_exit_timeout");
            }
            let result = unsafe {
                libc::poll(
                    &mut poll,
                    1,
                    remaining.as_millis().min(i32::MAX as u128) as i32,
                )
            };
            if result > 0 && poll.revents & libc::POLLIN != 0 {
                return Ok(());
            }
            if result < 0
                && std::io::Error::last_os_error().kind() == std::io::ErrorKind::Interrupted
            {
                continue;
            }
            return Err("shell_parent_exit_timeout");
        }
    }
}

pub struct Session {
    pub(crate) continuation: Continuation,
    pub(crate) channel: UnixStream,
    pub(crate) lease: File,
    pub(crate) parent: ParentExit,
}

/// No environment/home selection or disk record can produce a Session. Reserved
/// malformed dispatch never falls through to ordinary application startup.
pub fn accept(
    arguments: &[OsString],
    version: impl FnOnce() -> String,
) -> Option<Result<Session, &'static str>> {
    if !arguments.iter().any(|arg| arg == ARGUMENT) {
        return None;
    }
    Some((|| {
        if arguments.len() != 3 || arguments[0] != ARGUMENT {
            return Err("shell_continuation_arguments_invalid");
        }
        let parse = |index: usize| {
            arguments[index]
                .to_str()
                .and_then(|s| s.parse::<i32>().ok())
                .filter(|fd| *fd > 2)
                .ok_or("shell_continuation_arguments_invalid")
        };
        let (channel, lease) = (parse(1)?, parse(2)?);
        if channel == lease {
            return Err("shell_continuation_arguments_invalid");
        }
        // Consume inherited descriptors, restoring CLOEXEC before any backend spawn.
        for fd in [channel, lease] {
            if unsafe { libc::fcntl(fd, libc::F_SETFD, libc::FD_CLOEXEC) } < 0 {
                return Err("shell_continuation_descriptor_invalid");
            }
        }
        let mut channel = unsafe { UnixStream::from_raw_fd(channel) };
        let lease = unsafe { File::from_raw_fd(lease) };
        channel
            .peer_addr()
            .map_err(|_| "shell_stage_channel_invalid")?;
        wire::configure(&channel)?;
        let parent = ParentExit::capture()?;
        let continuation: Continuation = wire::receive(&mut channel)?;
        let executable = std::env::current_exe()
            .and_then(|p| p.canonicalize())
            .map_err(|_| "shell_stage_image_mismatch")?;
        continuation.validate(&version(), &executable)?;
        wire::validate_lease(&continuation, &lease)?;
        wire::send(&mut channel, &continuation.staged())?;
        let command: String = wire::receive(&mut channel)?;
        if command != "start" {
            return Err("shell_continuation_start_required");
        }
        channel
            .set_read_timeout(Some(Duration::from_secs(45)))
            .map_err(|_| "shell_stage_channel_invalid")?;
        Ok(Session {
            continuation,
            channel,
            lease,
            parent,
        })
    })())
}

#[cfg(test)]
#[path = "shell_continuation_tests.rs"]
mod functional_tests;

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reserved_dispatch_is_not_ordinary_startup() {
        assert!(accept(&[], || panic!()).is_none());
        for args in [
            vec![ARGUMENT],
            vec![ARGUMENT, "3", "3"],
            vec![ARGUMENT, "0", "4"],
        ] {
            assert!(matches!(
                accept(
                    &args.into_iter().map(OsString::from).collect::<Vec<_>>(),
                    || panic!()
                ),
                Some(Err("shell_continuation_arguments_invalid"))
            ));
        }
    }
}
