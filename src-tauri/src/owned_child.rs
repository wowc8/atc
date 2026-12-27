//! One exact-child owner shared by the desktop ledger and maintenance adapter.
//! No background waiter may reap this child. Numeric group termination is legal
//! only while this exclusive Child still anchors its PID.
use std::{
    process::Child,
    time::{Duration, Instant},
};
pub struct OwnedChild {
    child: Child,
    reaped: bool,
    stopped: bool,
}
impl OwnedChild {
    pub fn new(child: Child) -> Self {
        Self {
            child,
            reaped: false,
            stopped: false,
        }
    }
    pub fn id(&self) -> u32 {
        self.child.id()
    }
    /// Non-reaping observer: preserve the exact Child's numeric signal anchor.
    #[cfg(unix)]
    pub fn exited_without_reaping(&self) -> Result<bool, &'static str> {
        if self.reaped {
            return Ok(true);
        }
        let mut info: libc::siginfo_t = unsafe { std::mem::zeroed() };
        let result = unsafe {
            libc::waitid(
                libc::P_PID,
                self.child.id(),
                &mut info,
                libc::WEXITED | libc::WNOHANG | libc::WNOWAIT,
            )
        };
        if result != 0 {
            return Err("owned_child_observation_failed");
        }
        #[cfg(target_os = "macos")]
        let pid = info.si_pid;
        #[cfg(not(target_os = "macos"))]
        let pid = unsafe { info.si_pid() };
        Ok(pid != 0)
    }
    /// Wait without sending signals. Reaping permanently revokes signal authority,
    /// including when descendants keep the group alive. A timeout retains ownership.
    pub fn wait_natural(
        &mut self,
        budget: Duration,
    ) -> Result<std::process::ExitStatus, &'static str> {
        let deadline = Instant::now() + budget;
        loop {
            if let Some(status) = self
                .child
                .try_wait()
                .map_err(|_| "owned_child_wait_failed")?
            {
                self.reaped = true;
                let absent = unsafe { libc::kill(-(self.child.id() as i32), 0) } == -1
                    && std::io::Error::last_os_error().raw_os_error() == Some(libc::ESRCH);
                if !absent {
                    return Err("owned_child_group_survived_natural_exit");
                }
                self.stopped = true;
                return Ok(status);
            }
            if Instant::now() >= deadline {
                return Err("owned_child_natural_exit_timeout");
            }
            std::thread::sleep(Duration::from_millis(5));
        }
    }
    pub fn terminate(&mut self, budget: Duration) -> Result<(), &'static str> {
        if self.stopped {
            return Ok(());
        }
        let pid = self.child.id() as i32;
        #[cfg(unix)]
        if !self.reaped {
            // Do NOT try_wait first: that would relinquish the PID anchor.
            // This module is the sole waiter, including when the child is a zombie.
            let group = unsafe { libc::getpgid(pid) };
            // Darwin may no longer expose a zombie leader's group. Missing
            // identity is never permission to signal; only observe/reap below.
            let vanished =
                group == -1 && std::io::Error::last_os_error().raw_os_error() == Some(libc::ESRCH);
            if pid <= 1 || (!vanished && group != pid) || pid == unsafe { libc::getpgrp() } {
                return Err("owned_child_group_uncertain");
            }
            if !vanished
                && unsafe { libc::kill(-pid, libc::SIGKILL) } != 0
                && std::io::Error::last_os_error().raw_os_error() != Some(libc::ESRCH)
            {
                return Err("owned_child_signal_failed");
            }
        }
        #[cfg(not(unix))]
        return Err("owned_child_unsupported");
        let deadline = Instant::now() + budget.min(Duration::from_secs(5));
        loop {
            if !self.reaped {
                self.reaped = self
                    .child
                    .try_wait()
                    .map_err(|_| "owned_child_wait_failed")?
                    .is_some();
            }
            // Observation only after reap; NEVER send a terminating signal again.
            let absent = unsafe { libc::kill(-pid, 0) } == -1
                && std::io::Error::last_os_error().raw_os_error() == Some(libc::ESRCH);
            if self.reaped && absent {
                self.stopped = true;
                return Ok(());
            }
            if Instant::now() >= deadline {
                return Err("owned_child_exit_timeout");
            }
            std::thread::sleep(Duration::from_millis(5));
        }
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::{os::unix::process::CommandExt, process::Command};
    #[test]
    fn observer_does_not_reap_or_revoke_exact_child_authority() {
        let child = Command::new("/bin/sh")
            .args(["-c", "sleep 0.05; exit 7"])
            .process_group(0)
            .spawn()
            .unwrap();
        let mut owned = OwnedChild::new(child);
        assert!(!owned.exited_without_reaping().unwrap());
        let deadline = Instant::now() + Duration::from_secs(2);
        while !owned.exited_without_reaping().unwrap() {
            assert!(Instant::now() < deadline);
            std::thread::sleep(Duration::from_millis(5));
        }
        assert!(!owned.reaped);
        assert!(owned.exited_without_reaping().unwrap());
        assert_eq!(
            owned.wait_natural(Duration::from_secs(2)).unwrap().code(),
            Some(7)
        );
    }

    #[test]
    fn exact_child_group_kill_is_bounded_and_idempotent() {
        let child = Command::new("/bin/sh")
            .args(["-c", "exec sleep 30"])
            .process_group(0)
            .spawn()
            .unwrap();
        // An external waiter owns the second member; no orphan/init timing.
        let mut member = Command::new("/bin/sleep")
            .arg("30")
            .process_group(child.id() as i32)
            .spawn()
            .unwrap();
        let reaper = std::thread::spawn(move || member.wait().unwrap());
        let mut owned = OwnedChild::new(child);
        owned.terminate(Duration::from_secs(2)).unwrap();
        use std::os::unix::process::ExitStatusExt;
        assert_eq!(reaper.join().unwrap().signal(), Some(libc::SIGKILL));
        owned.terminate(Duration::ZERO).unwrap();
    }
    #[test]
    fn unreaped_member_blocks_cleanup_until_external_waiter_reaps() {
        let leader = Command::new("/bin/sleep")
            .arg("30")
            .process_group(0)
            .spawn()
            .unwrap();
        let mut member = Command::new("/bin/sh")
            .args(["-c", "exit 0"])
            .process_group(leader.id() as i32)
            .spawn()
            .unwrap();
        // Observe exit WITHOUT reaping: deterministically model the orphaned
        // zombie left by SIGKILL of a shell and its grandchild together.
        let member_owner = OwnedChild::new(member);
        let deadline = Instant::now() + Duration::from_secs(2);
        while !member_owner.exited_without_reaping().unwrap() {
            assert!(Instant::now() < deadline);
            std::thread::sleep(Duration::from_millis(5));
        }
        member = member_owner.child;
        let mut owned = OwnedChild::new(leader);
        let result = owned.terminate(Duration::from_millis(100));
        // Always reap the fixture before assertions, including regression failure.
        assert!(member.wait().unwrap().success());
        assert_eq!(result, Err("owned_child_exit_timeout"));
        assert!(!owned.stopped);
        owned.terminate(Duration::from_secs(2)).unwrap();
        assert!(owned.stopped);
    }

    #[test]
    fn natural_shutdown_keeps_success_status_and_revokes_signals() {
        let child = Command::new("/bin/sh")
            .args(["-c", "exit 0"])
            .process_group(0)
            .spawn()
            .unwrap();
        let mut owned = OwnedChild::new(child);
        assert!(owned
            .wait_natural(Duration::from_secs(2))
            .unwrap()
            .success());
        assert!(owned.reaped);
        assert!(owned.stopped);
        owned.terminate(Duration::ZERO).unwrap();
    }
    #[test]
    fn natural_timeout_retains_owner_for_explicit_recovery() {
        let child = Command::new("/bin/sh")
            .args(["-c", "exec sleep 30"])
            .process_group(0)
            .spawn()
            .unwrap();
        let mut owned = OwnedChild::new(child);
        assert_eq!(
            owned.wait_natural(Duration::ZERO),
            Err("owned_child_natural_exit_timeout")
        );
        assert!(!owned.reaped);
        owned.terminate(Duration::from_secs(2)).unwrap();
    }
    #[test]
    fn unclean_exit_is_not_hidden_by_forced_cleanup() {
        let child = Command::new("/bin/sh")
            .args(["-c", "exit 7"])
            .process_group(0)
            .spawn()
            .unwrap();
        let mut owned = OwnedChild::new(child);
        assert_eq!(
            owned.wait_natural(Duration::from_secs(2)).unwrap().code(),
            Some(7)
        );
    }
    #[test]
    fn already_exited_unreaped_child_still_anchors_shutdown() {
        let child = Command::new("/bin/sh")
            .args(["-c", "exit 0"])
            .process_group(0)
            .spawn()
            .unwrap();
        let mut owned = OwnedChild::new(child);
        std::thread::sleep(Duration::from_millis(30));
        owned.terminate(Duration::from_secs(2)).unwrap();
    }
}
