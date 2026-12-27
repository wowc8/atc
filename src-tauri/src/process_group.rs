//! Observation only: whole POSIX process-group absence, NOT whole-tree/DB exit.
//! No signal other than kill(-pgid, 0); no authority to stop, unlock or activate.
use std::time::{Duration, Instant};

#[derive(Clone)]
pub struct OwnedProcessGroup {
    pgid: i32,
}

#[cfg(unix)]
unsafe extern "C" {
    fn getpgid(pid: i32) -> i32;
    fn getpgrp() -> i32;
    fn kill(pid: i32, signal: i32) -> i32;
}

impl OwnedProcessGroup {
    /// Call immediately on the native spawn result, never on an HTTP/client PID.
    /// Requires the child to lead its own group, distinct from this desktop.
    pub fn capture(spawned_pid: u32) -> Result<Self, &'static str> {
        #[cfg(unix)]
        {
            let pid = i32::try_from(spawned_pid).map_err(|_| "owned_process_group_invalid")?;
            if pid <= 1 || pid == std::process::id() as i32 {
                return Err("owned_process_group_invalid");
            }
            // SAFETY: scalar POSIX queries; no pointer arguments or mutation.
            if unsafe { getpgid(pid) } != pid || unsafe { getpgrp() } == pid {
                return Err("owned_process_group_unverified");
            }
            Ok(Self { pgid: pid })
        }
        #[cfg(not(unix))]
        {
            let _ = spawned_pid;
            Err("owned_process_group_unsupported")
        }
    }

    /// Compare only against the retained native child handle, never external input.
    pub(crate) fn matches_leader(&self, pid: u32) -> bool {
        i32::try_from(pid).ok() == Some(self.pgid)
    }

    /// Absolute, capped polling budget. ESRCH alone proves group absence at the
    /// observation instant. EPERM and every other error fail closed. Zombies can
    /// conservatively block; escaped descendants and other DB users are excluded.
    pub fn wait_absent(&self, budget: Duration) -> Result<(), &'static str> {
        let deadline = Instant::now() + budget.min(Duration::from_secs(5));
        loop {
            #[cfg(unix)]
            {
                // SAFETY: pgid is a validated positive group leader ID; signal 0
                // only checks existence/permission and never terminates processes.
                if unsafe { kill(-self.pgid, 0) } == -1 {
                    let error = std::io::Error::last_os_error();
                    // ESRCH is 3 on supported POSIX macOS/Linux targets.
                    if error.raw_os_error() == Some(3) {
                        return Ok(());
                    }
                    return Err("owned_process_group_observation_failed");
                }
            }
            #[cfg(not(unix))]
            return Err("owned_process_group_unsupported");
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                return Err("owned_process_group_exit_timeout");
            }
            std::thread::sleep(remaining.min(Duration::from_millis(10)));
        }
    }
}

#[cfg(test)]
mod identity_tests {
    use super::*;
    #[test]
    fn retained_group_matches_only_exact_native_leader() {
        let group = OwnedProcessGroup { pgid: 321 };
        assert!(group.matches_leader(321));
        assert!(!group.matches_leader(322));
        assert!(!group.matches_leader(u32::MAX));
    }
}

#[cfg(all(test, unix))]
#[path = "process_group_tests.rs"]
mod tests;
