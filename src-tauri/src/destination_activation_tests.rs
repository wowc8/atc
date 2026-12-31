//! Real Python/private-channel fixture; not installed/bundled product acceptance.
use super::*;
use crate::maintenance::OwnedBackend;
use std::{
    fs,
    os::unix::process::CommandExt,
    process::{Command, Stdio},
    sync::{Arc, Mutex},
};

#[path = "fixture_source_root.rs"]
mod fixture_source_root;

#[test]
fn retained_destination_activation_transfers_routes_completes_and_quits() {
    for case in [
        "success",
        "settings_success",
        "settings_rollback",
        "before_transfer",
        "after_transfer",
        "after_commit",
        "activation_ack_lost",
        "after_activation",
        "before_cleanup",
        "after_cleanup",
        "destination_swap",
        "source_swap",
    ] {
        let root =
            fixture_source_root::source_root(std::path::Path::new(env!("CARGO_MANIFEST_DIR")));
        let python = std::env::var("ATC_TEST_PYTHON").unwrap_or_else(|_| "python3".into());
        let home =
            std::env::temp_dir().join(format!("atc-destination-{}-{case}", std::process::id()));
        fs::create_dir_all(home.join(".atc")).unwrap();
        let home = home.canonicalize().unwrap();
        let setup = Command::new(&python)
            .arg(root.join("tests/fixtures/destination_activation_input.py"))
            .arg(&home)
            .env("PYTHONPATH", root.join("src"))
            .output()
            .unwrap();
        assert!(
            setup.status.success(),
            "{}",
            String::from_utf8_lossy(&setup.stderr)
        );
        let input: serde_json::Value = serde_json::from_slice(&setup.stdout).unwrap();
        let operation = input["operation"].as_str().unwrap();
        let transaction = input["transaction"].as_str().unwrap();
        let ledger = Arc::new(Mutex::new(OwnedBackend::default()));
        let old = ledger.lock().unwrap().reserve().unwrap();
        let next = Generation(old.0 + 1);
        let mut adapter = NativeAdapter::provision_owned_journaled(
            old,
            home.join(".atc/maintenance-intent.json"),
        )
        .unwrap();
        // Never compete with an ordinary desktop runtime on the default port.
        let port_probe = std::net::TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = port_probe.local_addr().unwrap().port();
        drop(port_probe);
        adapter.bind_public_port(port).unwrap();
        let stderr = home.join("initial.stderr");
        let child = Command::new(&python)
            .process_group(0)
            .arg(root.join("tests/fixtures/managed_transfer_child.py"))
            .env("PYTHONPATH", root.join("src"))
            .env("ATC_HOME", &home)
            .env("ATC_MAINTENANCE_SOCKET", adapter.owned_path().unwrap())
            .env("ATC_MAINTENANCE_OWNER", old.0.to_string())
            .env("FIXTURE_MODE", "transaction")
            .stdout(Stdio::null())
            .stderr(Stdio::from(fs::File::create(&stderr).unwrap()))
            .spawn()
            .unwrap();
        let group = crate::process_group::OwnedProcessGroup::capture(child.id()).unwrap();
        let child = Arc::new(Mutex::new(crate::owned_child::OwnedChild::new(child)));
        assert!(ledger
            .lock()
            .unwrap()
            .attach_process_group(old, child.clone(), group)
            .is_ok());
        adapter.bind_managed_child(child).unwrap();
        adapter.bind_runtime_ledger(ledger.clone());
        let payload = home.join("payload");
        fs::write(&payload, b"original payload").unwrap();
        adapter
            .bind_checkpoint_sources(payload.clone(), home.join("config.yaml"))
            .unwrap();
        let executable = Command::new(&python)
            .args(["-c", "import sys; print(sys.executable)"])
            .output()
            .unwrap();
        let script = format!(
            "import sys, runpy; sys.path.insert(0,{:?}); runpy.run_module('atc.server_main', run_name='__main__')",
            root.join("src")
        );
        adapter
            .bind_normal_command(
                std::path::PathBuf::from(String::from_utf8(executable.stdout).unwrap().trim()),
                vec!["-c".into(), script],
            )
            .unwrap();
        // Rendezvous before the intent so initial HomeLease startup cannot race.
        adapter.fence(old).unwrap();
        if case == "settings_success" {
            assert_eq!(
                crate::restore_confirmed::execute(&mut adapter, false, operation, transaction),
                Err("explicit_confirmation_required")
            );
            assert!(!home.join(".atc/restored-source-transaction.json").exists());
            let activated =
                crate::restore_confirmed::execute(&mut adapter, true, operation, transaction)
                    .unwrap();
            assert_eq!(activated["state"], "destination_activated");
            assert_eq!(activated["agents_paused"], true);
            assert_eq!(activated["auto_resume"], false);
            assert!(ledger.lock().unwrap().owns(next));
            let selected = NativeAdapter::resolve_runtime_home(&home).unwrap();
            assert_eq!(activated["home"].as_str(), selected.to_str());
            assert!(
                crate::restore_confirmed::execute(&mut adapter, true, operation, transaction)
                    .is_err()
            );
            adapter.graceful_quit().unwrap();
            drop(adapter);
            drop(ledger);
            fs::remove_dir_all(home).unwrap();
            continue;
        }
        adapter
            .stage_restored_candidate(operation, transaction)
            .unwrap_or_else(|error| {
                panic!(
                    "{case}: {error}; initial={} replacement={:?}",
                    fs::read_to_string(&stderr).unwrap_or_default(),
                    fs::read_dir(home.join(".atc-restore-homes"))
                        .unwrap()
                        .filter_map(Result::ok)
                        .filter_map(|entry| fs::read_to_string(
                            entry.path().join(".atc/replacement-startup-2.log")
                        )
                        .ok())
                        .collect::<Vec<_>>()
                )
            });
        if case == "settings_rollback" {
            assert_eq!(
                crate::restore_confirmed::recover_source(
                    &mut adapter,
                    false,
                    operation,
                    transaction
                ),
                Err("explicit_confirmation_required")
            );
            assert!(crate::restore_confirmed::recover_source(
                &mut adapter,
                true,
                "wrong",
                transaction
            )
            .is_err());
            assert!(crate::restore_confirmed::recover_source(
                &mut adapter,
                true,
                operation,
                "wrong"
            )
            .is_err());
            let recovered = crate::restore_confirmed::recover_source(
                &mut adapter,
                true,
                operation,
                transaction,
            )
            .unwrap();
            assert_eq!(recovered["state"], "source_rollback_committed");
            assert_eq!(recovered["auto_resume"], false);
            assert!(ledger.lock().unwrap().owns(Generation(old.0 + 2)));
            assert_eq!(NativeAdapter::resolve_runtime_home(&home).unwrap(), home);
            assert!(crate::restore_confirmed::recover_source(
                &mut adapter,
                true,
                operation,
                transaction
            )
            .is_err());
            adapter.graceful_quit().unwrap();
            drop(adapter);
            drop(ledger);
            fs::remove_dir_all(home).unwrap();
            continue;
        }
        let dest = adapter
            .restored_destination
            .as_ref()
            .unwrap()
            .journal
            .as_ref()
            .unwrap()
            .parent()
            .unwrap()
            .parent()
            .unwrap()
            .to_path_buf();
        let candidate = adapter
            .restored_destination
            .as_ref()
            .unwrap()
            .replacement
            .as_ref()
            .unwrap()
            .child
            .clone();
        assert!(adapter
            .activate_restored_destination("wrong", transaction)
            .is_err());
        assert!(adapter
            .activate_restored_destination(operation, "wrong")
            .is_err());
        assert!(ledger.lock().unwrap().owns(old));
        assert!(!home.join(".atc/selected-home.json").exists());
        let swap_root = if case == "source_swap" { &home } else { &dest };
        let displaced = swap_root.with_extension("displaced");
        let swapping = matches!(case, "source_swap" | "destination_swap");
        let result = adapter.activate_destination_with_hook(operation, transaction, |stage| {
            if swapping && stage == "after_activation" {
                fs::rename(swap_root, &displaced).unwrap();
                assert!(Command::new("cp")
                    .arg("-R")
                    .arg(&displaced)
                    .arg(swap_root)
                    .status()
                    .unwrap()
                    .success());
            }
            if stage == case {
                Err("injected_destination_boundary")
            } else {
                Ok(())
            }
        });
        if swapping {
            assert_eq!(
                result.as_ref().unwrap_err(),
                &"maintenance_root_identity_changed",
                "{case}"
            );
            assert!(home.join(".atc/maintenance-intent.json").exists());
            assert!(!home.join(".atc/selected-home-complete.json").exists());
            assert!(dest.join(".atc-staging-incomplete.json").exists());
            assert!(!dest.join(".atc/destination-complete.json").exists());
            assert!(adapter.restored_destination.is_some());
            assert!(adapter.runtime_observation_expected());
            // Restore only after proving cleanup refusal, for exact-child fixture teardown.
            fs::remove_dir_all(swap_root).unwrap();
            fs::rename(&displaced, swap_root).unwrap();
        }
        let transferred = case != "before_transfer";
        assert_eq!(
            ledger.lock().unwrap().owns(next),
            transferred,
            "{case}: {result:?}"
        );
        if transferred {
            assert!(Arc::ptr_eq(
                adapter.observed_child().as_ref().unwrap(),
                &candidate
            ));
            assert_eq!(adapter.current_generation(), next);
            assert_eq!(
                adapter.journal.as_ref().unwrap(),
                &dest.join(".atc/maintenance-intent.json")
            );
        }
        if case == "success" {
            assert!(result.is_ok(), "{result:?}");
            assert_eq!(NativeAdapter::resolve_runtime_home(&home).unwrap(), dest);
            assert!(!home.join(".atc/maintenance-intent.json").exists());
            assert!(!dest.join(".atc-staging-incomplete.json").exists());
            assert!(home
                .join(".atc/native-history-1-2/native-checkpoint/complete.json")
                .is_file());
            assert_eq!(fs::read(&payload).unwrap(), b"original payload");
            assert!(adapter
                .activate_restored_destination(operation, transaction)
                .is_err());
            adapter.graceful_quit().unwrap();
            drop(adapter.owned.take()); // simulate desktop process exit releasing custody
                                        // Ordinary factory after completed selection uses fresh custody, not
                                        // saved process identity, and cannot reopen the selected source.
            let restart = Command::new(&python)
                .arg(root.join("tests/fixtures/destination_restart_paused.py"))
                .current_dir(&dest)
                .env("ATC_HOME", &dest)
                .env("PYTHONPATH", root.join("src"))
                .env("HOME", &home)
                .output()
                .unwrap();
            assert!(
                restart.status.success(),
                "{}",
                String::from_utf8_lossy(&restart.stderr)
            );
        } else {
            assert!(result.is_err(), "{case}");
            assert!(
                NativeAdapter::resolve_runtime_home(&home).is_err(),
                "{case}"
            );
            if transferred {
                if matches!(
                    case,
                    "activation_ack_lost" | "after_activation" | "before_cleanup" | "after_cleanup"
                ) {
                    assert!(adapter.runtime_observation_expected(), "{case}");
                    let status: serde_json::Value =
                        serde_json::from_slice(&adapter.owned_request("admission_state").unwrap())
                            .unwrap();
                    assert_eq!(status["admission_fenced"], false, "{case}: {status}");
                }
                assert!(adapter
                    .owned
                    .as_ref()
                    .unwrap()
                    .validate_retained_lease()
                    .is_ok());
                assert!(adapter
                    .restored_destination
                    .as_ref()
                    .unwrap()
                    .owned
                    .as_ref()
                    .unwrap()
                    .validate_retained_lease()
                    .is_ok());
            }
            // Exact test-owned child only; never look up/adopt a marker PID.
            candidate
                .lock()
                .unwrap()
                .terminate(Duration::from_secs(2))
                .unwrap();
            if transferred && adapter.runtime_observation_expected() {
                assert!(Arc::ptr_eq(
                    adapter.observed_child().as_ref().unwrap(),
                    &candidate
                ));
                assert!(candidate.lock().unwrap().exited_without_reaping().unwrap());
            }
        }
        // Explicit fixture custody cleanup: do not exercise production's deliberate
        // unresolved-owner retention destructor as a substitute for cleanup.
        if case != "success" {
            drop(adapter.restored_destination.take());
        }
        drop(adapter);
        if case == "success" {
            let probe = Command::new(&python).args(["-c", "import fcntl,sys; f=open(sys.argv[1],'a+'); fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)"])
                .arg(home.parent().unwrap().join(format!(".atc-backend-{}.lock", home.file_name().unwrap().to_str().unwrap()))).status().unwrap();
            assert!(
                probe.success(),
                "retired source lease leaked after production drop"
            );
        }
        drop(ledger);
        drop(candidate);
        fs::remove_dir_all(home).unwrap();
    }
}
