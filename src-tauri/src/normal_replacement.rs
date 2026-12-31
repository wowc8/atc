//! Selected normal server, using the canonical adapter, shutdown and home lease.
use super::*;
use std::{
    os::unix::process::CommandExt,
    process::{Command, Stdio},
    sync::{Arc, Mutex},
};

pub(super) struct Replacement {
    pub startup_deadline: Instant,
    pub adapter: Box<NativeAdapter>,
    pub child: Arc<Mutex<crate::owned_child::OwnedChild>>,
    pub group: Result<crate::process_group::OwnedProcessGroup, &'static str>,
}
impl NativeAdapter {
    /// Production updater continuation, not backend-only completion. This runs
    /// inside Lifecycle's reversible window with the canonical lease retained.
    /// No disk receipt or executable probe can substitute for desktop custody.
    pub(crate) fn continue_installed_shell(
        &mut self,
        generation: Generation,
    ) -> Result<(), &'static str> {
        self.validate_installed_shell_transaction(generation)?;
        if self.shell_channel.is_none() {
            return Err("installed_shell_continuation_unavailable");
        }
        // Child wait ownership cannot move to a sibling shell. The new shell
        // must spawn its own backend only after this warm candidate is reaped.
        let shell = self.installed_shell.take();
        let channel = self.shell_channel.take();
        let stopped = self.stop_candidate(generation);
        self.installed_shell = shell;
        self.shell_channel = channel;
        stopped?;
        let session = self.shell_channel.as_mut().unwrap();
        session
            .channel
            .set_read_timeout(Some(Duration::from_secs(45)))
            .map_err(|_| "shell_stage_channel_invalid")?;
        session.started = true;
        crate::update_shell_stage::send(&mut session.channel, &"start")?;
        let receipt: crate::shell_continuation::Ready =
            crate::update_shell_stage::receive(&mut session.channel)?;
        receipt.validate(&session.continuation)?;
        crate::update_shell_stage::persist(
            &session
                .continuation
                .home
                .join(format!(".atc/installed-shell-{}-ready.json", generation.0)),
            &receipt,
        )?;
        session.ready = true;
        Ok(())
    }

    pub(super) fn validate_installed_shell_transaction(
        &mut self,
        generation: Generation,
    ) -> Result<(), &'static str> {
        if self.purpose != Some(Purpose::SignedUpdate)
            || self.rolled_back
            || self.current.0.checked_add(1) != Some(generation.0)
            || self.ready != Some(generation)
            || self.replacement.is_none()
        {
            return Err("installed_shell_transaction_mismatch");
        }
        self.acquire_home_lease()?;
        crate::maintenance_journal::validate_update(
            self.journal
                .as_ref()
                .ok_or("maintenance_journal_unavailable")?,
            self.current,
            generation,
        )?;
        Ok(())
    }

    pub fn bind_runtime_ledger(&mut self, ledger: RuntimeLedger) {
        self.runtime_ledger = Some(ledger);
    }
    pub fn bind_normal_command(
        &mut self,
        program: std::path::PathBuf,
        args: Vec<String>,
    ) -> Result<(), &'static str> {
        if !program.is_absolute() || self.normal_command.is_some() {
            return Err("normal_command_invalid");
        }
        self.normal_command = Some((program, args));
        Ok(())
    }
    pub fn observed_child(&self) -> Option<Arc<Mutex<crate::owned_child::OwnedChild>>> {
        self.managed_child.clone()
    }
    pub(super) fn start_normal(&mut self, generation: Generation) -> Result<(), &'static str> {
        self.acquire_home_lease()?;
        if generation.0
            != self
                .current
                .0
                .checked_add(if self.rolled_back { 2 } else { 1 })
                .ok_or("generation_exhausted")?
        {
            return Err("candidate_generation_mismatch");
        }
        if self.replacement.is_some() {
            return Err("replacement_already_owned");
        }
        let home = self
            .journal
            .as_ref()
            .and_then(|p| p.parent())
            .and_then(|p| p.parent())
            .ok_or("maintenance_home_invalid")?;
        let (program, args) = self
            .normal_command
            .as_ref()
            .ok_or("normal_command_missing")?;
        let lease = self.owned.as_ref().unwrap().retained_fd()?;
        let mut next = NativeAdapter::provision(generation)?;
        next.port = self.port;
        next.explicit_public_port = self.explicit_public_port;
        next.journal = self.journal.clone();
        next.owned = Some(crate::owned_transport::OwnedTransport::create()?);
        next.owned
            .as_mut()
            .unwrap()
            .inherit_root(self.owned.as_ref().unwrap())?;
        next.owned.as_mut().unwrap().inherit_retained(lease)?;
        let fd = next.owned.as_ref().unwrap().retained_fd()?;
        let mut command = Command::new(program);
        // Only an explicit desktop selection overrides YAML. Unbound fixtures
        // intentionally retain server.port=0; readiness defaults are not selection.
        command.env_remove("ATC_SERVER_PORT");
        if let Some(port) = self.explicit_public_port {
            command.env("ATC_SERVER_PORT", port.to_string());
        }
        // Never inherit caller-supplied source authority into ordinary replacements.
        for key in [
            "ATC_RESTORED_SOURCE_HOME",
            "ATC_RESTORED_SOURCE_LEASE",
            "ATC_RESTORED_SOURCE_CHECKPOINT",
            "ATC_RESTORED_SOURCE_MANIFEST",
        ] {
            command.env_remove(key);
        }
        let source_fd = self.restored_source.as_ref().map(|binding| binding.1);
        if let Some((source, source_fd, checkpoint, manifest)) = &self.restored_source {
            command
                .env("ATC_RESTORED_SOURCE_HOME", source)
                .env("ATC_RESTORED_SOURCE_LEASE", source_fd.to_string())
                .env("ATC_RESTORED_SOURCE_CHECKPOINT", checkpoint)
                .env("ATC_RESTORED_SOURCE_MANIFEST", manifest);
        }
        command
            .args(args)
            .current_dir(home)
            .process_group(0)
            .env("ATC_HOME", home)
            .env("ATC_MAINTENANCE_SOCKET", next.owned_path().unwrap())
            .env("ATC_MAINTENANCE_OWNER", generation.0.to_string())
            .env("ATC_REPLACEMENT_LEASE", fd.to_string())
            .env("ATC_REPLACEMENT_GENERATION", generation.0.to_string())
            .env("ATC_MAINTENANCE_TOKEN", "")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::from(
                std::fs::File::create(
                    home.join(format!(".atc/replacement-startup-{}.log", generation.0)),
                )
                .map_err(|_| "replacement_log_failed")?,
            ));
        unsafe {
            command.pre_exec(move || {
                if let Some(source_fd) = source_fd {
                    if libc::fcntl(source_fd, libc::F_SETFD, 0) < 0 {
                        return Err(std::io::Error::last_os_error());
                    }
                }
                if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let child = command.spawn().map_err(|_| "replacement_spawn_failed")?;
        let group = crate::process_group::OwnedProcessGroup::capture(child.id());
        let child = Arc::new(Mutex::new(crate::owned_child::OwnedChild::new(child)));
        next.bind_managed_child(child.clone())?;
        // Retain child before any readiness operation that can fail.
        self.replacement = Some(Replacement {
            startup_deadline: Instant::now() + Duration::from_secs(30),
            adapter: Box::new(next),
            child,
            group,
        });
        Ok(())
    }
    pub(super) fn normal_readiness(
        &mut self,
        generation: Generation,
    ) -> Result<Readiness, &'static str> {
        let replacement = self.replacement.as_mut().ok_or("replacement_missing")?;
        replacement.adapter.check(generation)?;
        if replacement.adapter.identity.is_none() {
            let child = replacement.child.clone();
            replacement
                .adapter
                .owned
                .as_mut()
                .ok_or("maintenance_owned_transport_unavailable")?
                .await_startup_peer(replacement.startup_deadline, || {
                    if child
                        .lock()
                        .map_err(|_| "managed_child_poisoned")?
                        .exited_without_reaping()?
                    {
                        Err("replacement_exited")
                    } else {
                        Ok(())
                    }
                })?;
            let identity: Identity =
                serde_json::from_slice(&replacement.adapter.owned_request("identity")?)
                    .map_err(|_| "maintenance_identity_invalid")?;
            if identity.instance_id
                != self
                    .identity
                    .as_ref()
                    .ok_or("maintenance_identity_missing")?
                    .0
            {
                return Err("replacement_instance_mismatch");
            }
            replacement.adapter.identity = Some((identity.instance_id, identity.generation));
        }
        let body: serde_json::Value =
            serde_json::from_slice(&replacement.adapter.owned_request("replacement_ready")?)
                .map_err(|_| "replacement_readiness_invalid")?;
        if body["ready"] != true
            || body["mode"] != "normal"
            || body["native_generation"] != generation.0
            || body["admission_fenced"] != true
            || body["agents_paused"] != true
        {
            return Err("replacement_not_ready");
        }
        if replacement
            .child
            .lock()
            .map_err(|_| "managed_child_poisoned")?
            .exited_without_reaping()?
        {
            return Err("replacement_exited");
        }
        self.ready = Some(generation);
        Ok(Readiness {
            generation,
            admission_fenced: true,
            agents_paused: true,
            recovery_review: false,
        })
    }
    pub(super) fn finish_normal(&mut self, generation: Generation) -> Result<(), &'static str> {
        self.finish_normal_with_hook(generation, |_| Ok(()))
    }
    pub(super) fn finish_normal_with_hook(
        &mut self,
        generation: Generation,
        boundary: impl Fn(&str) -> Result<(), &'static str>,
    ) -> Result<(), &'static str> {
        self.finish_normal_bound(generation, None, boundary)
    }
    pub(super) fn finish_normal_bound(
        &mut self,
        generation: Generation,
        restore: Option<serde_json::Value>,
        boundary: impl Fn(&str) -> Result<(), &'static str>,
    ) -> Result<(), &'static str> {
        if self.ready != Some(generation) {
            return Err("finish_candidate_not_ready");
        }
        self.normal_readiness(generation)?;
        if restore.is_some() {
            crate::maintenance_journal::validate_restore_rollback(
                self.journal.as_ref().unwrap(),
                self.current,
                generation,
            )?;
        } else {
            crate::maintenance_journal::validate_update(
                self.journal.as_ref().unwrap(),
                self.current,
                generation,
            )?;
        }
        let ledger = self
            .runtime_ledger
            .as_ref()
            .ok_or("runtime_ledger_missing")?
            .clone();
        let mut ledger = ledger.lock().map_err(|_| "runtime_ledger_poisoned")?;
        ledger.verify_group_exit_prerequisite(self.current, Duration::from_secs(2))?;
        let replacement = self.replacement.as_mut().ok_or("replacement_missing")?;
        // Never consume the candidate on a fallible transfer. Every error retains
        // its exact child, channel and lease, and the existing startup blocker.
        let group = replacement
            .group
            .as_ref()
            .map_err(|_| "replacement_group_uncertain")?
            .clone();
        ledger
            .replace_stopped(self.current, generation, replacement.child.clone(), group)
            .map_err(|_| "ownership_mismatch")?;
        let old = self.current;
        let mut replacement = self.replacement.take().unwrap();
        self.managed_child = Some(replacement.child);
        self.owned = replacement.adapter.owned.take();
        self.identity = replacement.adapter.identity.take();
        self.current = generation;
        self.ready = None;
        // The intent remains a crash blocker THROUGH activation. A durable commit
        // receipt follows ledger transfer; only then may the private peer unfence.
        let journal = self.journal.as_ref().unwrap().clone();
        boundary("after_transfer")?;
        if let Some(receipt) = restore.as_ref() {
            super::restored_transaction::write_receipt(
                &journal
                    .parent()
                    .unwrap()
                    .join("restored-source-rollback-commit.json"),
                &serde_json::to_vec(receipt).map_err(|_| "restore_commit_invalid")?,
            )?;
        }
        transaction_files::phase(
            journal.parent().unwrap(),
            &format!(
                "{}_{}",
                if restore.is_some() {
                    "restore_source_handoff_committed"
                } else {
                    "normal_handoff_committed"
                },
                generation.0
            ),
        )?;
        boundary("after_commit")?;
        let response: serde_json::Value =
            serde_json::from_slice(&self.owned_request("replacement_activate")?)
                .map_err(|_| "replacement_activation_invalid")?;
        if response["activated"] != true {
            return Err("replacement_activation_refused");
        }
        // Lost activation acknowledgement or failed cleanup is recovery-required,
        // never automatic rollback. The ledger already owns the replacement.
        // Preserve completed recovery material under an exclusive generation
        // history slot before clearing intent. No checkpoint is deleted/reused.
        payload_checkpoint::retain_completed(journal.parent().unwrap(), old, generation)?;
        boundary("after_activation")?;
        if let Some(receipt) = restore.as_ref() {
            // Rebind final cleanup to immutable in-process checkpoint and the
            // exact runtime just transferred, not only mutually coherent disk JSON.
            let parent = journal.parent().unwrap();
            let history = parent.join(format!("native-history-{}-{}", old.0, generation.0));
            super::checkpoint_integrity::verify(
                &history,
                self.checkpoint_record
                    .as_deref()
                    .ok_or("restore_source_not_checkpointed")?,
            )?;
            let disk: serde_json::Value = serde_json::from_slice(
                &std::fs::read(parent.join("restored-source-rollback-commit.json"))
                    .map_err(|_| "restore_commit_invalid")?,
            )
            .map_err(|_| "restore_commit_invalid")?;
            if disk != *receipt || receipt["identity"] != serde_json::json!(self.identity) {
                return Err("restore_commit_invalid");
            }
            crate::maintenance_journal::finish_restore_rollback(&journal, old, generation)?;
        } else {
            crate::maintenance_journal::finish_update(&journal, old, generation)?;
        }
        self.fenced = false;
        Ok(())
    }
}
