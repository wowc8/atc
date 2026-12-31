//! Live-source prefix of restored-home activation. Never selects or resumes a home.
use super::NativeAdapter;
use crate::maintenance::{Backend, Generation, Purpose, Work};

/// Keep all source lifecycle operations on the existing backend authority.
/// Failure deliberately leaves the reserved intent and exact custody untouched.
fn checkpoint_source(
    backend: &mut impl Backend,
    current: Generation,
    bind_transaction: impl FnOnce() -> Result<(), &'static str>,
    mut prove_exit: impl FnMut() -> Result<(), &'static str>,
) -> Result<(), &'static str> {
    backend.begin(current, Purpose::RestoreActivation)?;
    // A successful reservation alone is not permission to stop the source.
    // Sync exact cross-home linkage before even fencing admission.
    bind_transaction()?;
    backend.fence(current)?;
    match backend.drain(current)? {
        Work::Idle => {}
        Work::Active => return Err("restore_source_active"),
        Work::Unknown => return Err("restore_source_unknown"),
    }
    backend.stop_owned(current)?;
    backend.acquire_home_lease()?;
    // Lease transfer alone is not proof that bootloader descendants exited.
    prove_exit()?;
    backend.checkpoint(Purpose::RestoreActivation)
}

fn require_generation_capacity(current: Generation) -> Result<(), &'static str> {
    current.0.checked_add(2).ok_or("generation_exhausted")?;
    Ok(())
}

pub(super) fn write_receipt(path: &std::path::Path, bytes: &[u8]) -> Result<(), &'static str> {
    use std::io::Write;
    use std::os::unix::fs::OpenOptionsExt;
    let mut file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(path)
        .map_err(|_| "restore_checkpoint_receipt_uncertain")?;
    file.write_all(bytes)
        .and_then(|_| file.sync_all())
        .and_then(|_| std::fs::File::open(path.parent().unwrap())?.sync_all())
        .map_err(|_| "restore_checkpoint_receipt_uncertain")
}

/// Read-only eligibility on the existing native source bindings. A selected or
/// generated home needs a separately designed chained-restore protocol.
fn policy_source_eligible(
    journal: &std::path::Path,
    config: &std::path::Path,
) -> Result<(), &'static str> {
    let home = journal
        .parent()
        .and_then(|p| p.parent())
        .ok_or("restore_local_policy_source_invalid")?;
    if home
        .canonicalize()
        .map_err(|_| "restore_local_policy_source_invalid")?
        != home
        || config.parent() != Some(home)
    {
        return Err("restore_local_policy_source_invalid");
    }
    for name in [
        ".atc/selected-home.json",
        ".atc/destination-selection.json",
        ".atc-review.json",
        ".atc-activation-pending.json",
        "generation-receipt.json",
    ] {
        match std::fs::symlink_metadata(home.join(name)) {
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            _ => return Err("restore_local_policy_binding_unavailable"),
        }
    }
    Ok(())
}

impl NativeAdapter {
    pub(super) fn preflight_restored_policy(&self) -> Result<(), &'static str> {
        let journal = self.journal.as_ref().ok_or("maintenance_home_invalid")?;
        let (_, config) = self
            .checkpoint_sources
            .as_ref()
            .ok_or("maintenance_checkpoint_sources_missing")?;
        policy_source_eligible(journal, config)
    }

    /// Trusted native continuation, intentionally not a Settings/webview command.
    /// A successful result is a stopped, checkpointed source, NOT activation.
    pub fn checkpoint_restored_activation(
        &mut self,
        operation: &str,
        transaction: &str,
    ) -> Result<serde_json::Value, &'static str> {
        self.ensure_generation_cleanup()?;
        // Validate configured authority before materialization or source mutation.
        let ledger = self
            .runtime_ledger
            .clone()
            .ok_or("runtime_ledger_missing")?;
        if self.checkpoint_sources.is_none() || self.managed_child.is_none() {
            return Err("restore_source_custody_missing");
        }
        self.preflight_restored_policy()?;
        let current = self.current;
        // Both candidate and rollback must fit before creating destination evidence.
        require_generation_capacity(current)?;
        {
            let ledger = ledger.lock().map_err(|_| "runtime_ledger_poisoned")?;
            let child = self.managed_child.as_ref().unwrap();
            ledger.verify_child_identity(current, |owned| std::sync::Arc::ptr_eq(owned, child))?;
            let child = child.lock().map_err(|_| "managed_child_poisoned")?;
            ledger.verify_child_group_leader(child.id())?;
        }
        let journal = self
            .journal
            .clone()
            .ok_or("maintenance_journal_unavailable")?;
        let parent = journal.parent().ok_or("maintenance_home_invalid")?;
        let binding = parent.join("restored-source-transaction.json");
        // Any partial or historical binding needs explicit recovery, never replacement.
        match std::fs::symlink_metadata(&binding) {
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            _ => return Err("restore_transaction_recovery_required"),
        }
        let receipt = self.materialize_restored_generation(operation, transaction)?;
        let source_home = parent.parent().ok_or("maintenance_home_invalid")?;
        let binding_bytes = serde_json::to_vec(&serde_json::json!({
            "version": 1, "state": "source_stop_pending",
            "operation_id": operation, "transaction_id": transaction,
            "source_home": source_home, "source_journal": journal,
            "source_generation": current.0,
            "candidate_generation": current.0 + 1, "rollback_generation": current.0 + 2,
            "destination": receipt, "runtime_enabled": false, "auto_resume": false
        }))
        .map_err(|_| "restore_transaction_binding_invalid")?;
        {
            let ledger = ledger.lock().map_err(|_| "runtime_ledger_poisoned")?;
            let child = self.managed_child.as_ref().unwrap();
            ledger.verify_child_identity(current, |owned| std::sync::Arc::ptr_eq(owned, child))?;
            let child = child.lock().map_err(|_| "managed_child_poisoned")?;
            ledger.verify_child_group_leader(child.id())?;
        }
        checkpoint_source(
            self,
            current,
            || write_receipt(&binding, &binding_bytes),
            || {
                ledger
                    .lock()
                    .map_err(|_| "runtime_ledger_poisoned")?
                    .verify_group_exit_prerequisite(current, std::time::Duration::from_secs(2))
            },
        )?;
        // Bind the materialized destination to durable source checkpoint evidence.
        // Any failed write retains the journal; never clear markers or infer rollback.
        let parent = journal.parent().ok_or("maintenance_home_invalid")?;
        write_receipt(
            &parent.join("restored-source-checkpoint.json"),
            &serde_json::to_vec(&serde_json::json!({
                "version": 1, "operation_id": operation, "transaction_id": transaction,
                "source_generation": current.0, "destination": receipt,
                "state": "source_checkpointed", "runtime_enabled": false,
                "agents_paused": true, "auto_resume": false,
                "remaining_stages": ["destination_lease_and_normal_candidate", "exact_generation_readiness",
                    "selected_home_and_desktop_transfer", "activation_commit", "rollback_and_recovery"]
            })).map_err(|_| "restore_checkpoint_receipt_invalid")?,
        )?;
        Ok(
            serde_json::json!({"state": "source_checkpointed", "transaction_id": transaction,
            "runtime_enabled": false, "auto_resume": false}),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::maintenance::Readiness;
    struct Probe {
        calls: Vec<&'static str>,
        work: Work,
        fail: Option<&'static str>,
    }
    impl Probe {
        fn step(&mut self, name: &'static str) -> Result<(), &'static str> {
            self.calls.push(name);
            if self.fail == Some(name) {
                Err(name)
            } else {
                Ok(())
            }
        }
    }
    impl Backend for Probe {
        fn begin(&mut self, _: Generation, purpose: Purpose) -> Result<(), &'static str> {
            assert_eq!(purpose, Purpose::RestoreActivation);
            self.step("begin")
        }
        fn fence(&mut self, _: Generation) -> Result<(), &'static str> {
            self.step("fence")
        }
        fn drain(&mut self, _: Generation) -> Result<Work, &'static str> {
            self.step("drain")?;
            Ok(self.work)
        }
        fn stop_owned(&mut self, _: Generation) -> Result<(), &'static str> {
            self.step("stop")
        }
        fn acquire_home_lease(&mut self) -> Result<(), &'static str> {
            self.step("lease")
        }
        fn checkpoint(&mut self, _: Purpose) -> Result<(), &'static str> {
            self.step("checkpoint")
        }
        fn start_paused(&mut self, _: Generation) -> Result<(), &'static str> {
            panic!("no candidate yet")
        }
        fn readiness(&mut self, _: Generation) -> Result<Readiness, &'static str> {
            panic!("no readiness yet")
        }
        fn stop_candidate(&mut self, _: Generation) -> Result<(), &'static str> {
            panic!("no candidate yet")
        }
        fn rollback(&mut self) -> Result<(), &'static str> {
            panic!("no automatic rollback")
        }
        fn finish(&mut self, _: Generation, _: Purpose) -> Result<(), &'static str> {
            panic!("no activation")
        }
    }
    #[test]
    fn policy_preflight_refuses_before_materialization_or_source_mutation() {
        let root = std::env::temp_dir().join(format!(
            "atc-policy-preflight-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir(&root).unwrap();
        std::fs::create_dir(root.join(".atc")).unwrap();
        let root = root.canonicalize().unwrap();
        let journal = root.join(".atc/maintenance-intent.json");
        let config = root.join("config.yaml");
        assert_eq!(policy_source_eligible(&journal, &config), Ok(()));
        assert_eq!(
            policy_source_eligible(&journal, &root.join("other/config.yaml")),
            Err("restore_local_policy_source_invalid")
        );
        for name in [
            ".atc/selected-home.json",
            ".atc/destination-selection.json",
            ".atc-review.json",
            ".atc-activation-pending.json",
            "generation-receipt.json",
        ] {
            let marker = root.join(name);
            std::fs::write(&marker, b"existing").unwrap();
            let mut adapter = NativeAdapter::provision(Generation(7)).unwrap();
            adapter.journal = Some(journal.clone());
            adapter
                .bind_checkpoint_sources(root.join("payload"), config.clone())
                .unwrap();
            // Valid IDs reach eligibility, which must refuse before owned-channel
            // identity probing, worker launch or any transaction mutation.
            assert_eq!(
                adapter.materialize_restored_generation(
                    "11111111-1111-4111-8111-111111111111",
                    "22222222-2222-4222-8222-222222222222",
                ),
                Err("restore_local_policy_binding_unavailable")
            );
            assert!(!adapter.fenced);
            assert!(adapter.purpose.is_none());
            assert!(adapter.generation_worker.is_none());
            assert!(!journal.exists());
            assert_eq!(std::fs::read(&marker).unwrap(), b"existing");
            std::fs::remove_file(marker).unwrap();
        }
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn receipt_is_private_exclusive_and_never_clobbered() {
        use std::os::unix::fs::PermissionsExt;
        let root = std::env::temp_dir().join(format!(
            "atc-source-receipt-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir(&root).unwrap();
        let path = root.join("receipt.json");
        write_receipt(&path, b"first").unwrap();
        assert_eq!(
            std::fs::metadata(&path).unwrap().permissions().mode() & 0o777,
            0o600
        );
        assert!(write_receipt(&path, b"replacement").is_err());
        assert_eq!(std::fs::read(&path).unwrap(), b"first");
        std::fs::remove_file(path).unwrap();
        std::fs::remove_dir(root).unwrap();
    }

    #[test]
    fn capacity_requires_candidate_and_rollback_before_materialization() {
        assert_eq!(
            require_generation_capacity(Generation(u64::MAX)),
            Err("generation_exhausted")
        );
        assert_eq!(
            require_generation_capacity(Generation(u64::MAX - 1)),
            Err("generation_exhausted")
        );
        assert_eq!(
            require_generation_capacity(Generation(u64::MAX - 2)),
            Ok(())
        );
    }

    #[test]
    fn binding_failure_never_fences_or_stops_source() {
        let mut p = Probe {
            calls: vec![],
            work: Work::Idle,
            fail: None,
        };
        assert_eq!(
            checkpoint_source(
                &mut p,
                Generation(7),
                || Err("binding_uncertain"),
                || panic!("source must remain live")
            ),
            Err("binding_uncertain")
        );
        assert_eq!(p.calls, ["begin"]);
    }

    #[test]
    fn exact_ledger_coherence_refuses_wrong_generation_handle_and_missing_group() {
        use crate::maintenance::OwnedBackend;
        use std::sync::Arc;
        let mut ledger = OwnedBackend::default();
        let generation = ledger.reserve().unwrap();
        let child = Arc::new(());
        let other = Arc::new(());
        assert_eq!(
            ledger.verify_child_identity(generation, |_| true),
            Err("owned_child_mismatch")
        );
        assert!(ledger.attach(generation, child.clone()).is_ok());
        assert_eq!(
            ledger.verify_child_identity(Generation(9), |_| true),
            Err("ownership_mismatch")
        );
        assert_eq!(
            ledger.verify_child_identity(generation, |c| Arc::ptr_eq(c, &other)),
            Err("owned_child_mismatch")
        );
        assert_eq!(
            ledger.verify_child_identity(generation, |c| Arc::ptr_eq(c, &child)),
            Err("owned_process_group_missing")
        );
    }

    #[test]
    fn missing_desktop_custody_refuses_before_materialization() {
        let mut adapter = NativeAdapter::provision(Generation(7)).unwrap();
        assert_eq!(
            adapter.checkpoint_restored_activation("invalid", "invalid"),
            Err("runtime_ledger_missing")
        );
        assert!(!adapter.fenced);
        assert!(adapter.purpose.is_none());
    }

    #[test]
    fn restored_source_order_and_every_failure_remain_bounded() {
        for fail in [
            None,
            Some("begin"),
            Some("fence"),
            Some("drain"),
            Some("stop"),
            Some("lease"),
            Some("checkpoint"),
        ] {
            let mut p = Probe {
                calls: vec![],
                work: Work::Idle,
                fail,
            };
            let mut exits = 0;
            let result = checkpoint_source(
                &mut p,
                Generation(7),
                || Ok(()),
                || {
                    exits += 1;
                    Ok(())
                },
            );
            let order = ["begin", "fence", "drain", "stop", "lease", "checkpoint"];
            let count = fail
                .map(|f| order.iter().position(|s| *s == f).unwrap() + 1)
                .unwrap_or(order.len());
            assert_eq!(p.calls, order[..count]);
            assert_eq!(result.is_ok(), fail.is_none());
            assert_eq!(exits, usize::from(count == order.len()));
        }
    }
    #[test]
    fn retained_active_unknown_and_uncertain_group_never_checkpoint() {
        for work in [Work::Active, Work::Unknown] {
            let mut p = Probe {
                calls: vec![],
                work,
                fail: None,
            };
            assert!(
                checkpoint_source(&mut p, Generation(7), || Ok(()), || panic!("not stopped"))
                    .is_err()
            );
            assert_eq!(p.calls, ["begin", "fence", "drain"]);
        }
        let mut p = Probe {
            calls: vec![],
            work: Work::Idle,
            fail: None,
        };
        assert_eq!(
            checkpoint_source(&mut p, Generation(7), || Ok(()), || Err("group_uncertain")),
            Err("group_uncertain")
        );
        assert_eq!(p.calls, ["begin", "fence", "drain", "stop", "lease"]);
    }
}
