//! Live-source prefix of restored-home activation. Never selects or resumes a home.
use super::NativeAdapter;
use crate::maintenance::{Backend, Generation, Purpose, Work};

/// Keep all source lifecycle operations on the existing backend authority.
/// Failure deliberately leaves the reserved intent and exact custody untouched.
fn checkpoint_source(
    backend: &mut impl Backend,
    current: Generation,
    mut prove_exit: impl FnMut() -> Result<(), &'static str>,
) -> Result<(), &'static str> {
    backend.begin(current, Purpose::RestoreActivation)?;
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

fn write_receipt(path: &std::path::Path, bytes: &[u8]) -> Result<(), &'static str> {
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

impl NativeAdapter {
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
        let current = self.current;
        current.0.checked_add(1).ok_or("generation_exhausted")?;
        let receipt = self.materialize_restored_generation(operation, transaction)?;
        let journal = self
            .journal
            .clone()
            .ok_or("maintenance_journal_unavailable")?;
        checkpoint_source(self, current, || {
            ledger
                .lock()
                .map_err(|_| "runtime_ledger_poisoned")?
                .verify_group_exit_prerequisite(current, std::time::Duration::from_secs(2))
        })?;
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
            let result = checkpoint_source(&mut p, Generation(7), || {
                exits += 1;
                Ok(())
            });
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
            assert!(checkpoint_source(&mut p, Generation(7), || panic!("not stopped")).is_err());
            assert_eq!(p.calls, ["begin", "fence", "drain"]);
        }
        let mut p = Probe {
            calls: vec![],
            work: Work::Idle,
            fail: None,
        };
        assert_eq!(
            checkpoint_source(&mut p, Generation(7), || Err("group_uncertain")),
            Err("group_uncertain")
        );
        assert_eq!(p.calls, ["begin", "fence", "drain", "stop", "lease"]);
    }
}
