//! Live installed-shell custody; disk receipts are evidence, not replay authority.
use super::*;
use crate::update_shell_stage::{self as stage, Continuation, Staged};
use std::{
    os::{
        fd::{AsRawFd, BorrowedFd},
        unix::{fs::MetadataExt, net::UnixStream, process::CommandExt},
    },
    path::Path,
    process::{Command, Stdio},
};

pub(super) struct ShellChannel {
    pub continuation: Continuation,
    pub channel: UnixStream,
    pub started: bool,
    pub ready: bool,
    pub committed: bool,
}

impl NativeAdapter {
    pub(crate) fn stage_installed_shell(
        &mut self,
        generation: Generation,
        executable: &Path,
        version: &str,
    ) -> Result<(), &'static str> {
        self.validate_installed_shell_transaction(generation)?;
        self.normal_readiness(generation)?;
        if self.installed_shell.is_some() || self.shell_channel.is_some() {
            return Err("installed_shell_already_owned");
        }
        if !executable.is_absolute()
            || executable
                .canonicalize()
                .map_err(|_| "shell_stage_image_mismatch")?
                != executable
        {
            return Err("shell_stage_image_mismatch");
        }
        let parent = self
            .journal
            .as_ref()
            .unwrap()
            .parent()
            .unwrap()
            .to_path_buf();
        let home = parent.parent().ok_or("maintenance_home_invalid")?;
        let lease_fd = self.owned.as_ref().unwrap().retained_fd()?;
        let lease_copy = unsafe { BorrowedFd::borrow_raw(lease_fd) }
            .try_clone_to_owned()
            .map_err(|_| "shell_stage_lease_invalid")?;
        let lease_info = std::fs::File::from(lease_copy)
            .metadata()
            .map_err(|_| "shell_stage_lease_invalid")?;
        let replacement = self.replacement.as_ref().ok_or("replacement_missing")?;
        let (instance, backend_generation) = replacement
            .adapter
            .identity
            .as_ref()
            .ok_or("maintenance_identity_missing")?;
        let continuation = Continuation {
            protocol: 1,
            old_generation: self.current.0,
            generation: generation.0,
            instance: instance.clone(),
            backend_generation: backend_generation.clone(),
            version: version.to_string(),
            executable: executable.to_path_buf(),
            home: home.to_path_buf(),
            lease_device: lease_info.dev(),
            lease_inode: lease_info.ino(),
            agents_paused: true,
            admission_fenced: true,
            public_port: self.port,
        };
        continuation.validate(version, executable)?;
        stage::persist(
            &parent.join(format!(
                "installed-shell-{}-continuation.json",
                generation.0
            )),
            &continuation,
        )?;
        let (mut channel, child_channel) =
            UnixStream::pair().map_err(|_| "shell_stage_channel_invalid")?;
        stage::configure(&channel)?;
        let channel_fd = child_channel.as_raw_fd();
        let mut command = Command::new(executable);
        command
            .arg(crate::shell_continuation::ARGUMENT)
            .arg(channel_fd.to_string())
            .arg(lease_fd.to_string())
            .env_clear()
            .current_dir(executable.parent().ok_or("shell_stage_image_mismatch")?)
            .process_group(0)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        unsafe {
            command.pre_exec(move || {
                for fd in [channel_fd, lease_fd] {
                    if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                        return Err(std::io::Error::last_os_error());
                    }
                }
                Ok(())
            });
        }
        let child = command.spawn().map_err(|_| "shell_stage_spawn_failed")?;
        self.installed_shell = Some((generation, crate::owned_child::OwnedChild::new(child)));
        drop(child_channel);
        let result = (|| {
            stage::send(&mut channel, &continuation)?;
            let receipt: Staged = stage::receive(&mut channel)?;
            continuation.validate_receipt(&receipt)?;
            stage::persist(
                &parent.join(format!("installed-shell-{}-staged.json", generation.0)),
                &receipt,
            )
        })();
        if result.is_ok() {
            self.shell_channel = Some(ShellChannel {
                continuation,
                channel,
                started: false,
                ready: false,
                committed: false,
            });
        } else {
            drop(channel);
            self.stop_installed_shell(generation)?;
        }
        result
    }

    pub(super) fn stop_installed_shell(
        &mut self,
        generation: Generation,
    ) -> Result<(), &'static str> {
        if let Some(session) = self.shell_channel.as_mut() {
            if session.continuation.generation != generation.0 || session.committed {
                return Err("installed_shell_cleanup_uncertain");
            }
            if session.started {
                stage::send(&mut session.channel, &"abort")?;
                let ack: String = stage::receive(&mut session.channel)?;
                if ack != "aborted" {
                    return Err("shell_stage_abort_unacknowledged");
                }
                self.installed_shell
                    .as_mut()
                    .ok_or("installed_shell_custody_missing")?
                    .1
                    .wait_natural(Duration::from_secs(5))?;
            }
        }
        if let Some((owned_generation, child)) = self.installed_shell.as_mut() {
            if *owned_generation != generation {
                return Err("installed_shell_transaction_mismatch");
            }
            child.terminate(Duration::from_secs(2))?;
            self.installed_shell = None;
        }
        self.shell_channel = None;
        Ok(())
    }

    pub(super) fn commit_installed_shell(
        &mut self,
        generation: Generation,
    ) -> Result<(), &'static str> {
        let session = self
            .shell_channel
            .as_mut()
            .ok_or("installed_shell_custody_missing")?;
        if session.continuation.generation != generation.0 || !session.ready || session.committed {
            return Err("installed_shell_transaction_mismatch");
        }
        self.runtime_ledger
            .as_ref()
            .ok_or("runtime_ledger_missing")?
            .lock()
            .map_err(|_| "runtime_ledger_poisoned")?
            .verify_group_exit_prerequisite(self.current, Duration::from_secs(2))?;
        stage::persist(
            &session
                .continuation
                .home
                .join(format!(".atc/installed-shell-{}-commit.json", generation.0)),
            &session.continuation,
        )?;
        session.committed = true;
        stage::send(&mut session.channel, &"commit")?;
        let ack: String = stage::receive(&mut session.channel)?;
        if ack != "committed_waiting_parent_exit" {
            return Err("installed_shell_commit_uncertain");
        }
        Ok(())
    }
}
