use super::*;
use crate::maintenance::OwnedBackend;
use std::{
    fs,
    os::{
        fd::AsRawFd,
        unix::process::{CommandExt, ExitStatusExt},
    },
    process::Command,
    sync::{Arc, Mutex},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

fn adapter(home: &Path) -> NativeAdapter {
    fs::create_dir_all(home.join(".atc")).unwrap();
    let lock = fs::File::create(home.with_extension("lock")).unwrap();
    assert_eq!(
        unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) },
        0
    );
    let mut adapter = NativeAdapter::provision_owned(Generation(1)).unwrap();
    adapter.owned.as_mut().unwrap().pin_root(home).unwrap();
    adapter
        .owned
        .as_mut()
        .unwrap()
        .inherit_retained(lock.as_raw_fd())
        .unwrap();
    adapter.journal = Some(home.join(".atc/maintenance-intent.json"));
    adapter
}

#[test]
fn restored_cleanup_real_child_and_abort_fault_boundaries() {
    for case in ["success", "uncertain_group", "progress_io"] {
        let root = std::env::temp_dir().join(format!(
            "atc-restore-cleanup-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&root).unwrap();
        let root = root.canonicalize().unwrap();
        let home = root.join("source");
        let mut source = adapter(&home);
        source.purpose = Some(Purpose::RestoreActivation);
        source.identity = Some(("source-instance".into(), "source-runtime".into()));
        fs::write(home.join("payload"), b"original-payload").unwrap();
        fs::write(home.join("config.yaml"), b"original-config").unwrap();
        fs::write(home.join("atc.db"), b"original-db").unwrap();
        crate::maintenance_journal::reserve(
            source.journal.as_ref().unwrap(),
            Generation(1),
            Purpose::RestoreActivation,
        )
        .unwrap();
        source.database = Some(home.join("atc.db"));
        source
            .bind_checkpoint_sources(home.join("payload"), home.join("config.yaml"))
            .unwrap();
        source.checkpoint(Purpose::RestoreActivation).unwrap();
        // The pipe is a lifetime rendezvous: the leader cannot exit until its
        // actual group has been captured. EOF also releases it if capture fails.
        let mut old = Command::new("/bin/sh")
            .args(["-c", "read release; exit 0"])
            .stdin(std::process::Stdio::piped())
            .process_group(0)
            .spawn()
            .unwrap();
        let captured = crate::process_group::OwnedProcessGroup::capture(old.id());
        drop(old.stdin.take());
        if captured.is_err() {
            let _ = old.wait();
        }
        let old_group = captured.unwrap();
        let old = Arc::new(Mutex::new(crate::owned_child::OwnedChild::new(old)));
        old.lock()
            .unwrap()
            .wait_natural(Duration::from_secs(2))
            .unwrap();
        let ledger = Arc::new(Mutex::new(OwnedBackend::default()));
        assert_eq!(ledger.lock().unwrap().reserve().unwrap(), Generation(1));
        assert!(ledger
            .lock()
            .unwrap()
            .attach_process_group(Generation(1), old, old_group)
            .is_ok());
        source.bind_runtime_ledger(ledger);
        let destination_home = root.join("destination");
        let mut destination = adapter(&destination_home);
        destination
            .bind_normal_command("/bin/sh".into(), vec!["-c".into(), "exec sleep 30".into()])
            .unwrap();
        destination.start_normal(Generation(2)).unwrap();
        let child = destination.replacement.as_ref().unwrap().child.clone();
        // Keep a second real group member, but own its wait outside that group.
        // Killing a shell and its grandchild together delegates orphan reaping to
        // init/launchd, whose latency is not part of the cleanup contract.
        let mut member = Command::new("/bin/sleep")
            .arg("30")
            .process_group(child.lock().unwrap().id() as i32)
            .spawn()
            .unwrap();
        let member_reaper = std::thread::spawn(move || member.wait().unwrap());
        let group = destination
            .replacement
            .as_ref()
            .unwrap()
            .group
            .as_ref()
            .unwrap()
            .clone();
        source.restored_destination = Some(Box::new(destination));
        let checkpoint = home.join(".atc/restored-source-checkpoint.json");
        fs::write(&checkpoint, serde_json::json!({"operation_id":"operation", "transaction_id":"transaction", "source_generation":1, "state":"source_checkpointed", "destination":{"home":destination_home}}).to_string()).unwrap();
        assert_eq!(
            source.stop_candidate(Generation(99)),
            Err("candidate_generation_mismatch")
        );
        assert!(!child.lock().unwrap().exited_without_reaping().unwrap());
        assert_eq!(
            source.abort_restored_candidate("wrong", "transaction"),
            Err("restore_checkpoint_mismatch")
        );
        assert!(!child.lock().unwrap().exited_without_reaping().unwrap());
        let mut saved_group = None;
        if case == "uncertain_group" {
            let replacement = source
                .restored_destination
                .as_mut()
                .unwrap()
                .replacement
                .as_mut()
                .unwrap();
            saved_group = Some(std::mem::replace(&mut replacement.group, Err("injected")));
        }
        if case == "progress_io" {
            fs::write(
                home.join(".atc/transaction-state.pending"),
                b"crash-evidence",
            )
            .unwrap();
        }
        let result = source.abort_restored_candidate("operation", "transaction");
        if case == "success" {
            assert_eq!(result.unwrap()["state"], "restore_aborted_source_preserved");
        } else {
            assert!(result.is_err());
            assert!(!source.stopped_candidate);
            assert!(source
                .restored_destination
                .as_ref()
                .unwrap()
                .replacement
                .is_some());
            if let Some(group) = saved_group {
                source
                    .restored_destination
                    .as_mut()
                    .unwrap()
                    .replacement
                    .as_mut()
                    .unwrap()
                    .group = group;
            }
            if case == "progress_io" {
                assert!(!child.lock().unwrap().exited_without_reaping().unwrap());
                fs::remove_file(home.join(".atc/transaction-state.pending")).unwrap();
            }
            source
                .abort_restored_candidate("operation", "transaction")
                .unwrap();
        }
        assert_eq!(member_reaper.join().unwrap().signal(), Some(libc::SIGKILL));
        group.wait_absent(Duration::from_secs(2)).unwrap();
        assert!(source
            .restored_destination
            .as_ref()
            .unwrap()
            .replacement
            .is_none());
        assert!(source
            .restored_destination
            .as_ref()
            .unwrap()
            .owned
            .as_ref()
            .unwrap()
            .validate_retained_lease()
            .is_ok());
        assert_eq!(source.rollback(), Err("rollback_candidate_not_stopped"));
        assert_eq!(fs::read(home.join("atc.db")).unwrap(), b"original-db");
        assert_eq!(fs::read(home.join("payload")).unwrap(), b"original-payload");
        assert!(source.journal.as_ref().unwrap().is_file());
        assert!(checkpoint.is_file());
        source
            .abort_restored_candidate("operation", "transaction")
            .unwrap();
        source
            .bind_normal_command("/nonexistent-atc-restart-0258".into(), vec![])
            .unwrap();
        assert_eq!(
            source.restart_restored_source_paused("wrong", "transaction"),
            Err("restore_checkpoint_mismatch")
        );
        assert!(!source.rolled_back);
        fs::write(home.join(".atc/transaction-state.pending"), b"uncertain").unwrap();
        assert_eq!(
            source.restart_restored_source_paused("operation", "transaction"),
            Err("transaction_state_uncertain")
        );
        assert!(!source.rolled_back);
        fs::remove_file(home.join(".atc/transaction-state.pending")).unwrap();
        assert_eq!(
            source.restart_restored_source_paused("operation", "transaction"),
            Err("replacement_spawn_failed")
        );
        assert!(source.rolled_back);
        assert_eq!(
            source.restart_restored_source_paused("operation", "transaction"),
            Err("restore_source_restart_already_attempted")
        );
        assert_eq!(
            source.stop_candidate(Generation(2)),
            Err("candidate_generation_mismatch")
        );
        assert_eq!(
            source.stop_candidate(Generation(3)),
            Err("restore_source_restart_custody_missing")
        );
        assert_eq!(fs::read(home.join("atc.db")).unwrap(), b"original-db");
        assert!(source
            .owned
            .as_ref()
            .unwrap()
            .validate_retained_lease()
            .is_ok());
        assert!(source
            .restored_destination
            .as_ref()
            .unwrap()
            .owned
            .as_ref()
            .unwrap()
            .validate_retained_lease()
            .is_ok());
        let state: serde_json::Value =
            serde_json::from_slice(&fs::read(home.join(".atc/transaction-state.json")).unwrap())
                .unwrap();
        assert_eq!(state["phase"], "restore_source_restart_pending_3");
        drop(source);
        fs::remove_dir_all(root).unwrap();
    }
}
