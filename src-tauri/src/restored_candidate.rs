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
        let source = parent.parent().ok_or("maintenance_home_invalid")?;
        let staged = super::restored_generation::staged_home(source, operation, transaction)?;
        let receipt = &checkpoint["destination"];
        super::restored_generation::validate_receipt(receipt, &staged, transaction)?;
        let home =
            std::path::PathBuf::from(receipt["home"].as_str().ok_or("restore_home_invalid")?);
        let lease = acquire(&home)?;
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
        destination.journal = Some(home.join(".atc/maintenance-intent.json"));
        destination.owned = Some(crate::owned_transport::OwnedTransport::create()?);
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
