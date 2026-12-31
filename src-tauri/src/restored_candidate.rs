//! Destination continuation retains custody in the existing source transaction owner.
use super::NativeAdapter;
use crate::maintenance::{Backend, Generation, Purpose};
use std::{
    os::{
        fd::AsRawFd,
        unix::fs::{MetadataExt, OpenOptionsExt},
    },
    path::Path,
};

#[path = "restored_ready.rs"]
pub(super) mod restored_ready;

fn acquire(home: &Path) -> Result<std::fs::File, &'static str> {
    if home.canonicalize().map_err(|_| "restore_home_invalid")? != home {
        return Err("restore_home_invalid");
    }
    let lock = home.parent().ok_or("restore_home_invalid")?.join(format!(
        ".atc-backend-{}.lock",
        home.file_name()
            .and_then(|s| s.to_str())
            .ok_or("restore_home_invalid")?
    ));
    let file = std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .custom_flags(libc::O_NOFOLLOW)
        .open(&lock)
        .map_err(|_| "restore_lease_missing")?;
    let info = file.metadata().map_err(|_| "restore_lease_invalid")?;
    let path = std::fs::symlink_metadata(lock).map_err(|_| "restore_lease_invalid")?;
    if !info.is_file()
        || info.nlink() != 1
        || info.uid() != unsafe { libc::geteuid() }
        || info.dev() != path.dev()
        || info.ino() != path.ino()
    {
        return Err("restore_lease_invalid");
    }
    if unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
        return Err("restore_lease_busy");
    }
    Ok(file)
}

impl NativeAdapter {
    /// Final cleanup validates preserved bytes, not merely a history pathname.
    /// Trusted retained-lease directory; this is not crash-replay authority.
    pub(crate) fn validate_restore_history(
        journal: &Path,
        old: Generation,
        next: Generation,
        receipt: &serde_json::Value,
        phase: &serde_json::Value,
    ) -> Result<(), &'static str> {
        use std::fs;
        use std::io::Read;
        use std::os::unix::fs::OpenOptionsExt;
        let invalid = "restore_commit_invalid";
        let read = |path: &Path| -> Result<Vec<u8>, &'static str> {
            let mut file = fs::OpenOptions::new()
                .read(true)
                .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
                .open(path)
                .map_err(|_| invalid)?;
            if !file.metadata().map_err(|_| invalid)?.is_file() {
                return Err(invalid);
            }
            let mut bytes = Vec::new();
            file.read_to_end(&mut bytes).map_err(|_| invalid)?;
            Ok(bytes)
        };
        let json = |path: &Path| -> Result<serde_json::Value, &'static str> {
            serde_json::from_slice(&read(path)?).map_err(|_| invalid)
        };
        let parent = journal.parent().ok_or(invalid)?;
        let history = parent.join(format!("native-history-{}-{}", old.0, next.0));
        for dir in [&history, &history.join("native-checkpoint")] {
            if !fs::symlink_metadata(dir).map_err(|_| invalid)?.is_dir() {
                return Err(invalid);
            }
        }
        let intent = read(journal)?;
        if read(&history.join("maintenance-intent.json"))? != intent
            || json(&history.join("transaction-state.json"))? != *phase
            || json(&parent.join("restored-source-rollback-commit.json"))? != *receipt
            || phase["version"] != 1
            || phase["activation_allowed"] != false
            || phase["automatic_replay_allowed"] != false
        {
            return Err(invalid);
        }
        let checkpoint = json(&parent.join("restored-source-checkpoint.json"))?;
        let manifest_bytes = read(&history.join("native-checkpoint/complete.json"))?;
        let manifest: serde_json::Value =
            serde_json::from_slice(&manifest_bytes).map_err(|_| invalid)?;
        let nonempty = |v: &serde_json::Value| v.as_str().is_some_and(|s| !s.is_empty());
        if receipt["version"] != 1
            || !nonempty(&receipt["operation_id"])
            || !nonempty(&receipt["transaction_id"])
            || receipt["agents_paused"] != true
            || receipt["auto_resume"] != false
            || !receipt["identity"]
                .as_array()
                .is_some_and(|a| a.len() == 2 && a.iter().all(nonempty))
            || checkpoint["version"] != 1
            || checkpoint["state"] != "source_checkpointed"
            || checkpoint["source_generation"] != old.0
            || checkpoint["operation_id"] != receipt["operation_id"]
            || checkpoint["transaction_id"] != receipt["transaction_id"]
            || !receipt["destination"].is_object()
            || !nonempty(&receipt["destination"]["home"])
            || checkpoint["destination"] != receipt["destination"]
            || checkpoint["runtime_enabled"] != false
            || checkpoint["agents_paused"] != true
            || checkpoint["auto_resume"] != false
            || manifest["protocol_version"] != 1
            || manifest["generation"] != old.0
            || manifest["purpose"] != "restore_activation"
            || manifest["mode"] != "review"
            || manifest["activation_allowed"] != false
            || manifest["home"].as_str() != parent.parent().and_then(|p| p.to_str())
            || manifest["transaction"]["intent"] != serde_json::json!(intent)
            || manifest["transaction"]["owner"][0] != receipt["identity"][0]
            || !nonempty(&manifest["transaction"]["owner"][1])
            || manifest["transaction"]["owner"][1] == receipt["identity"][1]
        {
            return Err(invalid);
        }
        let entries = manifest["entries"].as_array().ok_or(invalid)?;
        if entries.len() != 3
            || entries
                .iter()
                .zip(["payload", "config.yaml", "database"])
                .any(|(entry, name)| entry["name"] != name)
        {
            return Err(invalid);
        }
        super::checkpoint_integrity::verify(&history, &manifest_bytes)?;
        Ok(())
    }

    /// Explicit in-process abort of an uncommitted restored candidate. The source
    /// was never overwritten: preserve its checkpoint, stop the destination and
    /// retain BOTH leases and all startup blockers for explicit recovery. This is
    /// not permission to restart the source or replay a transaction after a crash.
    pub fn abort_restored_candidate(
        &mut self,
        operation: &str,
        transaction: &str,
    ) -> Result<serde_json::Value, &'static str> {
        if self.rolled_back || self.replacement.is_some() {
            return Err("restore_source_restart_already_attempted");
        }
        if self.purpose != Some(Purpose::RestoreActivation) {
            return Err("restore_source_not_checkpointed");
        }
        self.acquire_home_lease()?;
        let journal = self.journal.as_ref().ok_or("maintenance_home_invalid")?;
        let parent = journal
            .parent()
            .ok_or("maintenance_home_invalid")?
            .to_path_buf();
        super::checkpoint_integrity::verify(
            &parent,
            self.checkpoint_record
                .as_deref()
                .ok_or("restore_source_not_checkpointed")?,
        )?;
        let checkpoint: serde_json::Value = serde_json::from_slice(
            &std::fs::read(parent.join("restored-source-checkpoint.json"))
                .map_err(|_| "restore_checkpoint_missing")?,
        )
        .map_err(|_| "restore_checkpoint_invalid")?;
        if checkpoint["operation_id"] != operation
            || checkpoint["transaction_id"] != transaction
            || checkpoint["source_generation"] != self.current.0
            || checkpoint["state"] != "source_checkpointed"
        {
            return Err("restore_checkpoint_mismatch");
        }
        self.runtime_ledger
            .as_ref()
            .ok_or("runtime_ledger_missing")?
            .lock()
            .map_err(|_| "runtime_ledger_poisoned")?
            .verify_group_exit_prerequisite(self.current, std::time::Duration::from_secs(2))?;
        // A missing destination is ambiguous (including after a process crash),
        // not evidence that its generation has stopped.
        let destination = self
            .restored_destination
            .as_ref()
            .ok_or("restore_candidate_custody_missing")?;
        let home = destination
            .journal
            .as_ref()
            .and_then(|p| p.parent())
            .and_then(|p| p.parent())
            .ok_or("restore_home_invalid")?;
        if checkpoint["destination"]["home"].as_str() != home.to_str() {
            return Err("restore_checkpoint_mismatch");
        }
        super::transaction_files::phase(&parent, "restore_candidate_stop_pending")?;
        self.stop_candidate(Generation(
            self.current
                .0
                .checked_add(1)
                .ok_or("generation_exhausted")?,
        ))?;
        super::transaction_files::phase(&parent, "restore_aborted_source_preserved")?;
        Ok(
            serde_json::json!({"state":"restore_aborted_source_preserved", "transaction_id":transaction,
            "source_restarted":false, "selected":false, "auto_resume":false, "recovery_required":true}),
        )
    }

    /// Explicit rollback continuation, not activation or crash-time replay. Keep
    /// the destination lease/receipts and restart the untouched source paused at
    /// its reserved fresh generation through the existing normal supervisor.
    pub fn restart_restored_source_paused(
        &mut self,
        operation: &str,
        transaction: &str,
    ) -> Result<serde_json::Value, &'static str> {
        if self.replacement.is_some() || self.rolled_back {
            return Err("restore_source_restart_already_attempted");
        }
        if self.normal_command.is_none() {
            return Err("normal_command_missing");
        }
        let generation = Generation(
            self.current
                .0
                .checked_add(2)
                .ok_or("generation_exhausted")?,
        );
        self.abort_restored_candidate(operation, transaction)?;
        // Abort proved source and destination group exit and checkpoint integrity.
        // Never call same-home rollback: no source bytes were overwritten.
        let parent = self
            .journal
            .as_ref()
            .unwrap()
            .parent()
            .unwrap()
            .to_path_buf();
        let intent: serde_json::Value = serde_json::from_slice(
            &std::fs::read(self.journal.as_ref().unwrap()).map_err(|_| "restore_intent_invalid")?,
        )
        .map_err(|_| "restore_intent_invalid")?;
        if intent["purpose"] != "restore_activation"
            || intent["current_generation"] != self.current.0
            || intent["candidate_generation"] != self.current.0 + 1
            || intent["rollback_generation"] != generation.0
        {
            return Err("restore_intent_mismatch");
        }
        super::transaction_files::phase(
            &parent,
            &format!("restore_source_restart_pending_{}", generation.0),
        )?;
        // Consume the one reserved attempt before spawn: partial startup is
        // recovery-required, never silently replayed with a reused generation.
        self.rolled_back = true;
        self.start_normal(generation)?;
        self.normal_readiness(generation)?;
        let source_identity = self
            .identity
            .as_ref()
            .ok_or("maintenance_identity_missing")?;
        let fresh_identity = self
            .replacement
            .as_ref()
            .unwrap()
            .adapter
            .identity
            .as_ref()
            .ok_or("restore_identity_missing")?;
        if fresh_identity.0 != source_identity.0 || fresh_identity.1 == source_identity.1 {
            return Err("restore_source_generation_not_fresh");
        }
        super::transaction_files::phase(
            &parent,
            &format!("restore_source_ready_paused_{}", generation.0),
        )?;
        Ok(
            serde_json::json!({"state":"restore_source_ready_paused", "transaction_id":transaction,
            "native_generation":generation.0, "source_restarted":true, "admission_fenced":true,
            "agents_paused":true, "auto_resume":false, "selected":false, "recovery_required":true}),
        )
    }

    /// Explicit source rollback commit. No destination activation and no agent resume.
    pub fn commit_restored_source_rollback(
        &mut self,
        operation: &str,
        transaction: &str,
        generation: Generation,
    ) -> Result<serde_json::Value, &'static str> {
        self.commit_restored_source_with_hook(operation, transaction, generation, |_| Ok(()))
    }

    pub(super) fn commit_restored_source_with_hook(
        &mut self,
        operation: &str,
        transaction: &str,
        generation: Generation,
        boundary: impl Fn(&str) -> Result<(), &'static str>,
    ) -> Result<serde_json::Value, &'static str> {
        if self.purpose != Some(Purpose::RestoreActivation)
            || !self.rolled_back
            || self.current.0.checked_add(2) != Some(generation.0)
            || self.ready != Some(generation)
        {
            return Err("restore_source_commit_not_ready");
        }
        self.acquire_home_lease()?;
        let journal = self.journal.as_ref().ok_or("maintenance_home_invalid")?;
        let parent = journal.parent().ok_or("maintenance_home_invalid")?;
        super::checkpoint_integrity::verify(
            parent,
            self.checkpoint_record
                .as_deref()
                .ok_or("restore_source_not_checkpointed")?,
        )?;
        let checkpoint: serde_json::Value = serde_json::from_slice(
            &std::fs::read(parent.join("restored-source-checkpoint.json"))
                .map_err(|_| "restore_checkpoint_missing")?,
        )
        .map_err(|_| "restore_checkpoint_invalid")?;
        if checkpoint["operation_id"] != operation
            || checkpoint["transaction_id"] != transaction
            || checkpoint["source_generation"] != self.current.0
            || checkpoint["state"] != "source_checkpointed"
        {
            return Err("restore_checkpoint_mismatch");
        }
        let destination = self
            .restored_destination
            .as_ref()
            .ok_or("restore_candidate_custody_missing")?;
        if !self.stopped_candidate || destination.replacement.is_some() {
            return Err("restore_candidate_not_stopped");
        }
        destination
            .owned
            .as_ref()
            .ok_or("restore_candidate_custody_missing")?
            .validate_retained_lease()?;
        let home = destination
            .journal
            .as_ref()
            .and_then(|p| p.parent())
            .and_then(|p| p.parent())
            .ok_or("restore_home_invalid")?;
        if checkpoint["destination"]["home"].as_str() != home.to_str() {
            return Err("restore_checkpoint_mismatch");
        }
        let phase: serde_json::Value = serde_json::from_slice(
            &std::fs::read(parent.join("transaction-state.json"))
                .map_err(|_| "transaction_state_uncertain")?,
        )
        .map_err(|_| "transaction_state_uncertain")?;
        if phase["phase"] != format!("restore_source_ready_paused_{}", generation.0) {
            return Err("restore_source_commit_not_ready");
        }
        let identity = self
            .replacement
            .as_ref()
            .ok_or("replacement_missing")?
            .adapter
            .identity
            .as_ref()
            .ok_or("restore_identity_missing")?;
        let receipt = serde_json::json!({
            "version":1, "operation_id":operation, "transaction_id":transaction,
            "source_generation":self.current.0, "native_generation":generation.0,
            "identity":[identity.0, identity.1], "destination":checkpoint["destination"],
            "state":"source_rollback_committed", "agents_paused":true, "auto_resume":false
        });
        self.finish_normal_bound(generation, Some(receipt), boundary)?;
        Ok(
            serde_json::json!({"state":"source_rollback_committed", "native_generation":generation.0,
            "admission_fenced":false, "agents_paused":true, "auto_resume":false}),
        )
    }

    /// Trusted composed transaction caller. Not a production-enabled Settings gate.
    pub fn activate_prepared_restore(
        &mut self,
        operation: &str,
        transaction: &str,
    ) -> Result<serde_json::Value, &'static str> {
        self.stage_restored_candidate(operation, transaction)?;
        self.activate_restored_destination(operation, transaction)
    }

    /// Internal composed continuation. Never registered as Settings activation.
    pub fn stage_restored_candidate(
        &mut self,
        operation: &str,
        transaction: &str,
    ) -> Result<serde_json::Value, &'static str> {
        self.checkpoint_restored_activation(operation, transaction)?;
        self.prepare_restored_candidate(operation, transaction)
    }

    /// Not a registered command. Source remains stopped; candidate remains fenced.
    /// Failure never drops candidate custody, clears blockers or selects a home.
    pub fn prepare_restored_candidate(
        &mut self,
        operation: &str,
        transaction: &str,
    ) -> Result<serde_json::Value, &'static str> {
        if self.restored_destination.is_some() {
            return Err("restore_candidate_already_owned");
        }
        if self.purpose != Some(Purpose::RestoreActivation) || self.checkpoint_record.is_none() {
            return Err("restore_source_not_checkpointed");
        }
        self.acquire_home_lease()?;
        let journal = self.journal.as_ref().ok_or("maintenance_home_invalid")?;
        let parent = journal.parent().ok_or("maintenance_home_invalid")?;
        super::checkpoint_integrity::verify(parent, self.checkpoint_record.as_deref().unwrap())?;
        let checkpoint: serde_json::Value = serde_json::from_slice(
            &std::fs::read(parent.join("restored-source-checkpoint.json"))
                .map_err(|_| "restore_checkpoint_missing")?,
        )
        .map_err(|_| "restore_checkpoint_invalid")?;
        if checkpoint["operation_id"] != operation
            || checkpoint["transaction_id"] != transaction
            || checkpoint["source_generation"] != self.current.0
            || checkpoint["state"] != "source_checkpointed"
        {
            return Err("restore_checkpoint_mismatch");
        }
        // A previous or partial ready binding cannot establish current custody.
        // Refuse before acquiring/spawning another destination on this owner.
        match std::fs::symlink_metadata(parent.join("restored-destination-ready.json")) {
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            _ => return Err("restore_transaction_recovery_required"),
        }
        let source = parent.parent().ok_or("maintenance_home_invalid")?;
        let staged = super::restored_generation::staged_home(source, operation, transaction)?;
        let receipt = &checkpoint["destination"];
        super::restored_generation::validate_receipt(receipt, &staged, transaction)?;
        let home =
            std::path::PathBuf::from(receipt["home"].as_str().ok_or("restore_home_invalid")?);
        let lease = acquire(&home)?;
        // Pin before validating destination bytes; carry this exact capability
        // through replacement and handoff, never adopt a later pathname identity.
        let mut transport = crate::owned_transport::OwnedTransport::create()?;
        transport.pin_root(&home)?;
        let disk: serde_json::Value = serde_json::from_slice(
            &std::fs::read(home.join("generation-receipt.json"))
                .map_err(|_| "restore_receipt_missing")?,
        )
        .map_err(|_| "restore_receipt_invalid")?;
        if disk != *receipt {
            return Err("restore_receipt_changed");
        }
        // Python private factory revalidates DB digest, blockers and inherited lease
        // before normal settings/migrations. No ordinary startup guard is removed.
        std::fs::create_dir_all(home.join(".atc")).map_err(|_| "restore_metadata_failed")?;
        let mut destination = NativeAdapter::provision(self.current)?;
        destination.port = self.port;
        destination.explicit_public_port = self.explicit_public_port;
        destination.journal = Some(home.join(".atc/maintenance-intent.json"));
        destination.owned = Some(transport);
        destination
            .owned
            .as_mut()
            .unwrap()
            .inherit_retained(lease.as_raw_fd())?;
        destination.identity = Some((
            receipt["identity"]["instance_id"]
                .as_str()
                .ok_or("restore_identity_invalid")?
                .into(),
            receipt["identity"]["generation"]
                .as_str()
                .ok_or("restore_identity_invalid")?
                .into(),
        ));
        let (program, args) = self
            .normal_command
            .as_ref()
            .ok_or("normal_command_missing")?;
        let mut args = args.clone();
        args.extend([
            "--maintenance-restored-candidate".into(),
            transaction.into(),
        ]);
        destination.normal_command = Some((program.clone(), args));
        destination.restored_source = Some((
            source.to_path_buf(),
            self.owned
                .as_ref()
                .ok_or("restore_source_lease_missing")?
                .retained_fd()?,
            super::checkpoint_integrity::digest(
                &std::fs::read(parent.join("restored-source-checkpoint.json"))
                    .map_err(|_| "restore_checkpoint_missing")?,
            ),
            super::checkpoint_integrity::digest(self.checkpoint_record.as_deref().unwrap()),
        ));
        self.restored_destination = Some(Box::new(destination));
        let generation = Generation(
            self.current
                .0
                .checked_add(1)
                .ok_or("generation_exhausted")?,
        );
        let destination = self.restored_destination.as_mut().unwrap();
        destination.start_normal(generation)?;
        destination.normal_readiness(generation)?;
        let expected = destination.identity.as_ref().unwrap();
        let actual = destination
            .replacement
            .as_ref()
            .unwrap()
            .adapter
            .identity
            .as_ref()
            .ok_or("restore_identity_missing")?;
        if actual != expected {
            return Err("restore_generation_mismatch");
        }
        // Bind the exact paused private peer to the source transaction before
        // reporting readiness. This receipt is NOT selection, activation, or
        // permission to reconstruct child/lease custody after a crash.
        let ready = restored_ready::record(
            &checkpoint,
            operation,
            transaction,
            self.current,
            generation,
            &home,
            actual,
        )?;
        restored_ready::persist(parent, &ready, generation)?;
        Ok(
            serde_json::json!({"state":"normal_candidate_ready", "native_generation":generation.0, "transaction_id":transaction, "admission_fenced":true, "agents_paused":true, "auto_resume":false, "selected":false}),
        )
    }
}

#[cfg(test)]
#[path = "restored_cleanup_tests.rs"]
mod cleanup_tests;

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn restore_rollback_clear_requires_fresh_generation_commit_and_retained_history() {
        let root = std::env::temp_dir().join(format!("atc-rollback-gate-{}", std::process::id()));
        std::fs::create_dir_all(&root).unwrap();
        let journal = root.join("maintenance-intent.json");
        crate::maintenance_journal::reserve(&journal, Generation(7), Purpose::RestoreActivation)
            .unwrap();
        assert!(crate::maintenance_journal::validate_restore_rollback(
            &journal,
            Generation(7),
            Generation(8)
        )
        .is_err());
        assert!(crate::maintenance_journal::finish_restore_rollback(
            &journal,
            Generation(7),
            Generation(9)
        )
        .is_err());
        assert!(journal.is_file());
        std::fs::write(root.join("restored-source-rollback-commit.json"), serde_json::json!({"source_generation":7,"native_generation":9,"state":"source_rollback_committed"}).to_string()).unwrap();
        super::super::transaction_files::phase(&root, "restore_source_handoff_committed_9")
            .unwrap();
        assert!(crate::maintenance_journal::finish_restore_rollback(
            &journal,
            Generation(7),
            Generation(9)
        )
        .is_err());
        assert!(journal.is_file());
        std::fs::create_dir_all(root.join("native-history-7-9/native-checkpoint")).unwrap();
        assert!(crate::maintenance_journal::finish_restore_rollback(
            &journal,
            Generation(7),
            Generation(9)
        )
        .is_err());
        assert!(journal.exists());
        assert!(crate::maintenance_journal::ensure_clear(&journal).is_err());
        assert!(root.join("restored-source-rollback-commit.json").is_file());
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn restore_cleanup_valid_history_and_each_damaged_boundary() {
        use std::fs;
        for case in [
            "valid",
            "operation",
            "transaction",
            "destination",
            "identity",
            "paused",
            "manifest",
            "payload",
            "archive_intent",
            "archive_phase",
            "history_link",
            "checkpoint_link",
        ] {
            let root = std::env::temp_dir().join(format!(
                "atc-restore-boundary-{}-{}",
                std::process::id(),
                case
            ));
            fs::create_dir(&root).unwrap();
            let journal = root.join("maintenance-intent.json");
            crate::maintenance_journal::reserve(
                &journal,
                Generation(7),
                Purpose::RestoreActivation,
            )
            .unwrap();
            for name in ["payload", "config", "database"] {
                fs::write(root.join(name), name).unwrap();
            }
            let identity = serde_json::json!({"owner":["instance","old-runtime"],"intent":fs::read(&journal).unwrap()});
            super::super::payload_checkpoint::save_complete(
                &root,
                Generation(7),
                Purpose::RestoreActivation,
                &root.join("payload"),
                &root.join("config"),
                &root.join("database"),
                &identity,
            )
            .unwrap();
            let mut receipt = serde_json::json!({"version":1,"operation_id":"operation","transaction_id":"transaction",
                "source_generation":7,"native_generation":9,"state":"source_rollback_committed",
                "identity":["instance","fresh-runtime"],"destination":{"home":"/test-destination"},"agents_paused":true,"auto_resume":false});
            let checkpoint = serde_json::json!({"version":1,"operation_id":"operation","transaction_id":"transaction",
                "source_generation":7,"state":"source_checkpointed","destination":receipt["destination"],
                "runtime_enabled":false,"agents_paused":true,"auto_resume":false});
            fs::write(
                root.join("restored-source-checkpoint.json"),
                checkpoint.to_string(),
            )
            .unwrap();
            super::super::transaction_files::phase(&root, "restore_source_handoff_committed_9")
                .unwrap();
            super::super::payload_checkpoint::retain_completed(&root, Generation(7), Generation(9))
                .unwrap();
            let history = root.join("native-history-7-9");
            match case {
                "operation" => receipt["operation_id"] = serde_json::json!("wrong"),
                "transaction" => receipt["transaction_id"] = serde_json::json!("wrong"),
                "destination" => receipt["destination"]["home"] = serde_json::json!("/wrong"),
                "identity" => receipt["identity"][1] = serde_json::json!("old-runtime"),
                "paused" => receipt["agents_paused"] = serde_json::json!(false),
                "manifest" => {
                    fs::write(history.join("native-checkpoint/complete.json"), b"{}").unwrap();
                }
                "payload" => {
                    fs::write(history.join("native-checkpoint/payload"), b"changed").unwrap();
                }
                "archive_intent" => {
                    fs::remove_file(history.join("maintenance-intent.json")).unwrap();
                }
                "archive_phase" => {
                    fs::remove_file(history.join("transaction-state.json")).unwrap();
                }
                "history_link" => {
                    fs::rename(&history, root.join("saved")).unwrap();
                    std::os::unix::fs::symlink(root.join("saved"), &history).unwrap();
                }
                "checkpoint_link" => {
                    fs::rename(history.join("native-checkpoint"), root.join("saved")).unwrap();
                    std::os::unix::fs::symlink(
                        root.join("saved"),
                        history.join("native-checkpoint"),
                    )
                    .unwrap();
                }
                _ => {}
            }
            fs::write(
                root.join("restored-source-rollback-commit.json"),
                receipt.to_string(),
            )
            .unwrap();
            let result = crate::maintenance_journal::finish_restore_rollback(
                &journal,
                Generation(7),
                Generation(9),
            );
            assert_eq!(result.is_ok(), case == "valid", "{case}: {result:?}");
            assert_eq!(
                crate::maintenance_journal::ensure_clear(&journal).is_ok(),
                case == "valid",
                "{case}"
            );
            assert!(history.join("native-checkpoint").exists());
            fs::remove_dir_all(&root).unwrap();
        }
    }

    #[test]
    fn prior_ready_evidence_refuses_existing_prepare_seam_before_destination_spawn() {
        use std::os::fd::AsRawFd;
        let root = std::env::temp_dir().join(format!(
            "atc-ready-prepare-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir_all(root.join(".atc")).unwrap();
        let parent = root.join(".atc");
        let journal = parent.join("maintenance-intent.json");
        crate::maintenance_journal::reserve(&journal, Generation(7), Purpose::RestoreActivation)
            .unwrap();
        for name in ["payload", "config", "atc.db"] {
            std::fs::write(root.join(name), name).unwrap();
        }
        let lease = std::fs::File::create(root.join("lease")).unwrap();
        assert_eq!(
            unsafe { libc::flock(lease.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) },
            0
        );
        let mut adapter = NativeAdapter::provision_owned(Generation(7)).unwrap();
        adapter
            .owned
            .as_mut()
            .unwrap()
            .inherit_retained(lease.as_raw_fd())
            .unwrap();
        adapter.journal = Some(journal);
        adapter.purpose = Some(Purpose::RestoreActivation);
        adapter.database = Some(root.join("atc.db"));
        adapter
            .bind_checkpoint_sources(root.join("payload"), root.join("config"))
            .unwrap();
        adapter.checkpoint(Purpose::RestoreActivation).unwrap();
        std::fs::write(
            parent.join("restored-source-checkpoint.json"),
            serde_json::json!({
                "operation_id":"op", "transaction_id":"tx", "source_generation":7,
                "state":"source_checkpointed"
            })
            .to_string(),
        )
        .unwrap();
        let ready = parent.join("restored-destination-ready.json");
        for directory in [false, true] {
            if directory {
                std::fs::create_dir(&ready).unwrap();
            } else {
                std::fs::write(&ready, b"partial-crash-receipt").unwrap();
            }
            assert_eq!(
                adapter.prepare_restored_candidate("op", "tx"),
                Err("restore_transaction_recovery_required")
            );
            assert!(adapter.restored_destination.is_none());
            assert!(adapter
                .owned
                .as_ref()
                .unwrap()
                .validate_retained_lease()
                .is_ok());
            assert_eq!(std::fs::read(root.join("atc.db")).unwrap(), b"atc.db");
            if directory {
                std::fs::remove_dir(&ready).unwrap();
            } else {
                assert_eq!(std::fs::read(&ready).unwrap(), b"partial-crash-receipt");
                std::fs::remove_file(&ready).unwrap();
            }
        }
        drop(adapter);
        drop(lease);
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn source_checkpoint_required_before_destination_mutation() {
        let mut adapter = NativeAdapter::provision(Generation(1)).unwrap();
        assert_eq!(
            adapter.prepare_restored_candidate("bad", "bad"),
            Err("restore_source_not_checkpointed")
        );
        assert!(adapter.restored_destination.is_none());
    }
    #[test]
    fn destination_never_creates_missing_lease() {
        assert!(acquire(Path::new("/nonexistent-atc-restored-candidate-0142")).is_err());
    }
}
