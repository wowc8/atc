use super::*;

#[test]
fn public_port_spawn_binding_is_explicit_not_readiness_default() {
    for selected in [None, Some(18427)] {
        let home =
            std::env::temp_dir().join(format!("atc407-port-{}-{selected:?}", std::process::id()));
        fs::create_dir_all(home.join(".atc")).unwrap();
        let home = home.canonicalize().unwrap();
        let mut adapter =
            NativeAdapter::provision_owned_journaled(Generation(1), home.join(".atc/intent.json"))
                .unwrap();
        if let Some(port) = selected {
            adapter.bind_public_port(port).unwrap();
        }
        use std::os::fd::AsRawFd;
        let lease = fs::File::create(home.join("fixture.lock")).unwrap();
        assert_eq!(
            unsafe { libc::flock(lease.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) },
            0
        );
        adapter
            .owned
            .as_mut()
            .unwrap()
            .inherit_retained(lease.as_raw_fd())
            .unwrap();
        adapter
            .bind_normal_command(
                "/bin/sh".into(),
                vec![
                    "-c".into(),
                    "printf '%s' \"${ATC_SERVER_PORT-unset}\" > port-observed".into(),
                ],
            )
            .unwrap();
        adapter.start_normal(Generation(2)).unwrap();
        let next = adapter.replacement.as_mut().unwrap();
        next.child
            .lock()
            .unwrap()
            .wait_natural(Duration::from_secs(2))
            .unwrap();
        assert_eq!(next.adapter.explicit_public_port, selected);
        assert_eq!(next.adapter.port, selected.unwrap_or(8420));
        assert_eq!(
            fs::read_to_string(home.join("port-observed")).unwrap(),
            selected
                .map(|p| p.to_string())
                .unwrap_or_else(|| "unset".into())
        );
        drop(adapter);
        fs::remove_dir_all(home).unwrap();
    }
}
use crate::maintenance::{Lifecycle, OwnedBackend};
use std::{
    fs,
    os::unix::process::CommandExt,
    process::{Command, Stdio},
    sync::{Arc, Mutex},
};
// File-backed stderr cannot fill a pipe while the child is serving. On failure,
// retain the home and include diagnostics in Cargo/hosted logs before unwinding.
struct FixtureStderr(std::path::PathBuf);
impl Drop for FixtureStderr {
    fn drop(&mut self) {
        if std::thread::panicking() {
            eprintln!(
                "initial managed child stderr (retained at {}):\n{}",
                self.0.display(),
                fs::read_to_string(&self.0).unwrap_or_else(|error| error.to_string())
            );
        }
    }
}

// Never emit stderr text: even fixture startup failures may include configuration.
// Read at most 4097 bytes and expose only fixed, allowlisted classifications.
fn candidate_stderr_summary(home: &std::path::Path) -> String {
    use std::io::Read;
    let read = || -> std::io::Result<Vec<u8>> {
        let file = fs::File::open(home.join(".atc/replacement-startup-2.log"))?;
        let mut bytes = Vec::new();
        file.take(4097).read_to_end(&mut bytes)?;
        Ok(bytes)
    };
    match read() {
        Ok(bytes) => {
            let text = String::from_utf8_lossy(&bytes[..bytes.len().min(4096)]);
            format!(
                "sample_bytes={} truncated={} traceback={} timeout={} transport={} refused={}",
                bytes.len().min(4096),
                bytes.len() > 4096,
                text.contains("Traceback (most recent call last)"),
                text.contains("TimeoutError"),
                text.contains("maintenance_transport_unavailable"),
                text.contains("MaintenanceRefused"),
            )
        }
        Err(error) => format!(
            "read_error={:?} os_code={:?}",
            error.kind(),
            error.raw_os_error()
        ),
    }
}

#[test]
fn selected_normal_runtime_transfers_ledger_and_quits() {
    for case in [
        "restore_rollback",
        "restore_after_transfer",
        "restore_after_commit",
        "restore_after_activation",
        "restore_commit_io",
        "success",
        "delayed_success",
        "shell_runtime",
        "shell_runtime_abort",
        "shell_continuation",
        "rollback",
        "group",
        "ledger",
        "commit",
        "activation",
        "after_transfer",
        "after_commit",
        "after_activation",
    ] {
        let fault = case == "rollback";
        let home = std::env::temp_dir().join(format!(
            "atc-normal-replacement-{}-{fault}",
            std::process::id()
        ));
        fs::create_dir_all(home.join(".atc")).unwrap();
        let home = home.canonicalize().unwrap();
        let manifest = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let root = if manifest.ends_with("src-tauri") {
            manifest.join("..")
        } else {
            manifest.join("../..")
        }
        .canonicalize()
        .unwrap();
        let setup=Command::new("python3").args(["-c","import asyncio,sys; from atc.state.db import run_migrations; asyncio.run(run_migrations(sys.argv[1]))"]).arg(home.join("atc.db")).env("PYTHONPATH",root.join("src")).output().unwrap();
        assert!(
            setup.status.success(),
            "{}",
            String::from_utf8_lossy(&setup.stderr)
        );
        let config = home.join("config.yaml");
        fs::write(&config, b"server:\n  host: 127.0.0.1\n  port: 0\n").unwrap();
        let payload = home.join("payload");
        fs::write(&payload, b"old").unwrap();
        let ledger = Arc::new(Mutex::new(OwnedBackend::default()));
        let generation = ledger.lock().unwrap().reserve().unwrap();
        let mut adapter = NativeAdapter::provision_owned_journaled(
            generation,
            home.join(".atc/maintenance-intent.json"),
        )
        .unwrap();
        let initial_stderr = FixtureStderr(home.join("initial-child.stderr.log"));
        let child = Command::new("python3")
            .process_group(0)
            .arg(root.join("tests/fixtures/managed_transfer_child.py"))
            .env("PYTHONPATH", root.join("src"))
            .env("ATC_HOME", &home)
            .env("ATC_MAINTENANCE_SOCKET", adapter.owned_path().unwrap())
            .env("ATC_MAINTENANCE_OWNER", generation.0.to_string())
            .env("FIXTURE_MODE", "transaction")
            .stdout(Stdio::null())
            .stderr(Stdio::from(fs::File::create(&initial_stderr.0).unwrap()))
            .spawn()
            .unwrap();
        let group = crate::process_group::OwnedProcessGroup::capture(child.id()).unwrap();
        let child = Arc::new(Mutex::new(crate::owned_child::OwnedChild::new(child)));
        assert!(ledger
            .lock()
            .unwrap()
            .attach_process_group(generation, child.clone(), group)
            .is_ok());
        adapter.bind_managed_child(child).unwrap();
        adapter.bind_runtime_ledger(ledger.clone());
        adapter
            .bind_checkpoint_sources(payload.clone(), config.clone())
            .unwrap();
        let python = Command::new("python3")
            .args(["-c", "import sys; print(sys.executable)"])
            .output()
            .unwrap();
        let program = std::path::PathBuf::from(String::from_utf8(python.stdout).unwrap().trim());
        let script = format!(
            "import sys,os; os.environ['HOME']=os.environ['ATC_HOME']; sys.path.insert(0,{:?}); {}from atc.api.app import main; main()",
            root.join("src"),
            if fault { "sys.exit(23) if os.environ['ATC_REPLACEMENT_GENERATION']=='2' else None; " }
            else if case == "activation" { "from pathlib import Path; _read=Path.read_bytes; Path.read_bytes=lambda p: b'{}' if p.name=='transaction-state.json' else _read(p); " }
            else if case == "delayed_success" { "import time; time.sleep(3); " }
            else { "" }
        );
        adapter
            .bind_normal_command(program, vec!["-c".into(), script])
            .unwrap();
        // The ordinary source must acquire its HomeLease and answer the private,
        // generation-bound identity/fence protocol before begin creates the
        // ordinary-startup blocker. A spawned PID or a sleep is not readiness.
        assert!(!home.join(".atc/maintenance-intent.json").exists());
        adapter.fence(generation).unwrap();
        assert!(adapter.identity.is_some() && adapter.fenced);
        assert!(!home.join(".atc/maintenance-intent.json").exists());
        if case.starts_with("restore_") {
            adapter
                .begin(generation, Purpose::RestoreActivation)
                .unwrap();
            adapter.drain(generation).unwrap();
            adapter.stop_owned(generation).unwrap();
            adapter.acquire_home_lease().unwrap();
            adapter.checkpoint(Purpose::RestoreActivation).unwrap();
            let destination_home = home.join("destination");
            fs::create_dir_all(destination_home.join(".atc")).unwrap();
            let mut destination = NativeAdapter::provision_owned_journaled(
                generation,
                destination_home.join(".atc/maintenance-intent.json"),
            )
            .unwrap();
            use std::os::fd::AsRawFd;
            let destination_lease =
                fs::File::create(home.join(".atc-backend-destination.lock")).unwrap();
            assert_eq!(
                unsafe {
                    libc::flock(destination_lease.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB)
                },
                0
            );
            destination
                .owned
                .as_mut()
                .unwrap()
                .inherit_retained(destination_lease.as_raw_fd())
                .unwrap();
            destination
                .bind_normal_command("/bin/sh".into(), vec!["-c".into(), "exec sleep 30".into()])
                .unwrap();
            destination.start_normal(Generation(2)).unwrap();
            adapter.restored_destination = Some(Box::new(destination));
            fs::write(home.join(".atc/restored-source-checkpoint.json"),
                serde_json::json!({"version":1, "operation_id":"operation", "transaction_id":"transaction",
                    "source_generation":1, "state":"source_checkpointed", "runtime_enabled":false,
                    "agents_paused":true, "auto_resume":false, "destination":{"home":destination_home}}).to_string()).unwrap();
            assert!(adapter
                .restart_restored_source_paused("wrong", "transaction")
                .is_err());
            let result = adapter
                .restart_restored_source_paused("operation", "transaction")
                .unwrap();
            assert_eq!(result["native_generation"], 3);
            assert_eq!(result["admission_fenced"], true);
            assert!(ledger.lock().unwrap().owns(generation));
            assert_eq!(
                adapter.restart_restored_source_paused("operation", "transaction"),
                Err("restore_source_restart_already_attempted")
            );
            assert_eq!(fs::read(&payload).unwrap(), b"old");
            assert!(home.join(".atc/maintenance-intent.json").is_file());
            assert_eq!(
                adapter.stop_candidate(Generation(2)),
                Err("candidate_generation_mismatch")
            );
            assert!(adapter
                .commit_restored_source_rollback("wrong", "transaction", Generation(3))
                .is_err());
            assert!(adapter
                .commit_restored_source_rollback("operation", "transaction", Generation(2))
                .is_err());
            assert!(ledger.lock().unwrap().owns(generation));
            if case != "restore_rollback" {
                if case == "restore_commit_io" {
                    fs::write(home.join(".atc/transaction-state.pending"), b"uncertain").unwrap();
                }
                let failure = adapter.commit_restored_source_with_hook(
                    "operation",
                    "transaction",
                    Generation(3),
                    |stage| {
                        if case == format!("restore_{stage}") {
                            Err("injected_restore_boundary")
                        } else {
                            Ok(())
                        }
                    },
                );
                assert!(failure.is_err(), "{case}");
                assert!(ledger.lock().unwrap().owns(Generation(3)));
                assert_eq!(adapter.current_generation(), Generation(3));
                assert!(home.join(".atc/maintenance-intent.json").is_file());
                assert!(adapter
                    .commit_restored_source_rollback("operation", "transaction", Generation(3))
                    .is_err());
                if case != "restore_after_activation" {
                    let ready: serde_json::Value = serde_json::from_slice(
                        &adapter.owned_request("replacement_ready").unwrap(),
                    )
                    .unwrap();
                    assert_eq!(ready["admission_fenced"], true);
                }
                adapter
                    .managed_child
                    .as_ref()
                    .unwrap()
                    .lock()
                    .unwrap()
                    .terminate(Duration::from_secs(2))
                    .unwrap();
                drop(adapter);
                drop(ledger);
                fs::remove_dir_all(&home).unwrap();
                continue;
            }
            let committed = adapter
                .commit_restored_source_rollback("operation", "transaction", Generation(3))
                .unwrap();
            assert_eq!(committed["admission_fenced"], false);
            assert_eq!(committed["auto_resume"], false);
            assert!(ledger.lock().unwrap().owns(Generation(3)));
            assert_eq!(adapter.current_generation(), Generation(3));
            assert!(!home.join(".atc/maintenance-intent.json").exists());
            assert!(home
                .join(".atc/restored-source-rollback-commit.json")
                .is_file());
            assert!(home
                .join(".atc/native-history-1-3/native-checkpoint")
                .is_dir());
            assert!(adapter
                .restored_destination
                .as_ref()
                .unwrap()
                .owned
                .as_ref()
                .unwrap()
                .validate_retained_lease()
                .is_ok());
            assert!(adapter
                .commit_restored_source_rollback("operation", "transaction", Generation(3))
                .is_err());
            adapter.graceful_quit().unwrap();
            drop(adapter);
            fs::remove_dir_all(&home).unwrap();
            continue;
        }
        if matches!(case, "shell_runtime" | "shell_runtime_abort") {
            use std::os::{
                fd::{AsRawFd, BorrowedFd},
                unix::fs::MetadataExt,
            };
            adapter.begin(generation, Purpose::SignedUpdate).unwrap();
            adapter.drain(generation).unwrap();
            adapter.stop_owned(generation).unwrap();
            adapter.acquire_home_lease().unwrap();
            adapter.checkpoint(Purpose::SignedUpdate).unwrap();
            let lease = unsafe {
                BorrowedFd::borrow_raw(adapter.owned.as_ref().unwrap().retained_fd().unwrap())
            }
            .try_clone_to_owned()
            .unwrap();
            let lease: fs::File = lease.into();
            let meta = lease.metadata().unwrap();
            let identity = adapter.identity.clone().unwrap();
            let (channel, _peer) = std::os::unix::net::UnixStream::pair().unwrap();
            let port = std::net::TcpListener::bind("127.0.0.1:0")
                .unwrap()
                .local_addr()
                .unwrap()
                .port();
            let session = crate::shell_continuation::Session {
                continuation: crate::update_shell_stage::Continuation {
                    protocol: 1,
                    old_generation: 1,
                    generation: 2,
                    instance: identity.0,
                    backend_generation: identity.1,
                    version: "0.1.0".into(),
                    executable: std::env::current_exe().unwrap(),
                    home: home.clone(),
                    public_port: port,
                    lease_device: meta.dev(),
                    lease_inode: meta.ino(),
                    agents_paused: true,
                    admission_fenced: true,
                },
                channel,
                lease,
                parent: crate::shell_continuation::ParentExit::capture().unwrap(),
            };
            let new_ledger = Arc::new(Mutex::new(OwnedBackend::default()));
            let (program, args) = adapter.normal_command.clone().unwrap();
            let mut next = NativeAdapter::provision_shell_runtime(
                &session,
                &program,
                port,
                new_ledger.clone(),
            )
            .unwrap();
            // The test uses the repository's real Python entrypoint, not a packaged sidecar.
            next.normal_command = Some((program, args));
            next.start_shell_runtime(&session.continuation).unwrap();
            let receipt = next.shell_runtime_ready(&session.continuation).unwrap();
            receipt.validate(&session.continuation).unwrap();
            // Every identity/generation/UI/fence field is transaction-bound.
            for field in ["ui_ready", "agents_paused", "admission_fenced"] {
                let mut value = serde_json::to_value(&receipt).unwrap();
                value[field] = false.into();
                let changed: crate::shell_continuation::Ready =
                    serde_json::from_value(value).unwrap();
                assert!(changed.validate(&session.continuation).is_err());
            }
            for identity in [
                ("other", "new"),
                (
                    receipt.identity.0.as_str(),
                    session.continuation.backend_generation.as_str(),
                ),
            ] {
                let mut value = serde_json::to_value(&receipt).unwrap();
                value["identity"] = serde_json::json!(identity);
                let changed: crate::shell_continuation::Ready =
                    serde_json::from_value(value).unwrap();
                assert!(changed.validate(&session.continuation).is_err());
            }
            let mut stale = session.continuation.clone();
            stale.generation += 1;
            assert!(receipt.validate(&stale).is_err());
            assert!(session.parent.wait(Duration::from_millis(10)).is_err());
            assert!(!new_ledger.lock().unwrap().owns(Generation(2)));
            assert!(home.join(".atc/maintenance-intent.json").exists());
            // Independent reopen must still conflict with all inherited copies.
            let name = home.file_name().unwrap().to_str().unwrap();
            let rival = fs::File::open(
                home.parent()
                    .unwrap()
                    .join(format!(".atc-backend-{name}.lock")),
            )
            .unwrap();
            assert_ne!(
                unsafe { libc::flock(rival.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) },
                0
            );
            if case == "shell_runtime_abort" {
                next.stop_candidate(Generation(2)).unwrap();
                assert!(next.replacement.is_none());
                assert!(home.join(".atc/maintenance-intent.json").exists());
            } else {
                // Only the desktop supervisor calls activation after live commit + parent exit.
                next.activate_shell_runtime(&session.continuation).unwrap();
                assert!(new_ledger.lock().unwrap().owns(Generation(2)));
                assert_eq!(next.current_generation(), Generation(2));
                assert!(next.observed_child().is_some());
                assert!(!home.join(".atc/maintenance-intent.json").exists());
                assert!(next.activate_shell_runtime(&session.continuation).is_err());
                next.graceful_quit().unwrap();
            }
            drop(next);
            drop(session);
            drop(adapter);
            drop(new_ledger);
            drop(ledger);
            fs::remove_dir_all(home).unwrap();
            continue;
        }
        if !matches!(
            case,
            "success" | "delayed_success" | "rollback" | "shell_continuation"
        ) {
            adapter.begin(generation, Purpose::SignedUpdate).unwrap();
            adapter.drain(generation).unwrap();
            adapter.stop_owned(generation).unwrap();
            adapter.acquire_home_lease().unwrap();
            adapter.checkpoint(Purpose::SignedUpdate).unwrap();
            adapter.start_paused(Generation(2)).unwrap();
            adapter.readiness(Generation(2)).unwrap();
            // Stale stop must leave the live candidate and ownership untouched.
            assert!(adapter.stop_candidate(Generation(99)).is_err());
            assert!(adapter.replacement.is_some());
            adapter.normal_readiness(Generation(2)).unwrap();
            let mut saved_group = None;
            match case {
                "group" => {
                    let replacement = adapter.replacement.as_mut().unwrap();
                    saved_group = Some(std::mem::replace(&mut replacement.group, Err("injected")));
                }
                "ledger" => {
                    adapter.runtime_ledger = Some(Arc::new(Mutex::new(OwnedBackend::default())))
                }
                "commit" => {
                    fs::write(home.join(".atc/transaction-state.pending"), b"crash").unwrap()
                }
                _ => (),
            }
            let finish_result = adapter.finish_normal_with_hook(Generation(2), |stage| {
                if stage == case {
                    Err("injected_crash_boundary")
                } else {
                    Ok(())
                }
            });
            assert!(finish_result.is_err(), "{case}");
            assert!(home.join(".atc/maintenance-intent.json").is_file());
            assert!(crate::maintenance_journal::ensure_clear(
                &home.join(".atc/maintenance-intent.json")
            )
            .is_err());
            let transferred = matches!(
                case,
                "commit" | "activation" | "after_transfer" | "after_commit" | "after_activation"
            );
            assert_eq!(ledger.lock().unwrap().owns(Generation(2)), transferred);
            assert_eq!(
                adapter.current_generation(),
                if transferred {
                    Generation(2)
                } else {
                    generation
                }
            );
            if transferred {
                assert!(adapter.replacement.is_none());
                assert!(adapter.managed_child.is_some());
                // Admission stays fenced when durable commit or activation fails.
                if matches!(case, "activation" | "after_activation") {
                    assert!(adapter.owned_request("replacement_ready").is_err());
                } else {
                    let ready: serde_json::Value = serde_json::from_slice(
                        &adapter.owned_request("replacement_ready").unwrap(),
                    )
                    .unwrap();
                    assert_eq!(ready["admission_fenced"], true);
                }
                adapter
                    .managed_child
                    .as_ref()
                    .unwrap()
                    .lock()
                    .unwrap()
                    .terminate(Duration::from_secs(2))
                    .unwrap();
            } else {
                assert!(adapter.replacement.is_some());
                let mut first_stop = None;
                if let Some(group) = saved_group {
                    // A failed stop retains exact ownership even after termination;
                    // an uncertain process group must never authorize rollback.
                    let result = adapter.stop_candidate(Generation(2));
                    assert!(result.is_err(), "case={case} finish={finish_result:?}");
                    first_stop = Some(result);
                    assert!(adapter.replacement.is_some());
                    adapter.replacement.as_mut().unwrap().group = group;
                }
                let stop_result = adapter.stop_candidate(Generation(2));
                assert!(
                    stop_result.is_ok(),
                    "pretransfer cleanup: case={case} finish={finish_result:?} first_stop={first_stop:?} final_stop={stop_result:?}; first_candidate_io={:?}; generation={:?} ready={:?} stopped_candidate={} replacement={} managed_child={} runtime_ledger={} replacement_group_valid={:?}; candidate_stderr=[{}]",
                    adapter.replacement.as_ref().and_then(|replacement| replacement.adapter.owned.as_ref()).and_then(|owned| owned.first_exchange_failure),
                    adapter.current_generation(),
                    adapter.ready,
                    adapter.stopped_candidate,
                    adapter.replacement.is_some(),
                    adapter.managed_child.is_some(),
                    adapter.runtime_ledger.is_some(),
                    adapter.replacement.as_ref().map(|replacement| replacement.group.is_ok()),
                    candidate_stderr_summary(&home),
                );
            }
            drop(adapter);
            drop(ledger);
            fs::remove_dir_all(home).unwrap();
            continue;
        }
        let mut lifecycle = Lifecycle::new(generation);
        let result = lifecycle.execute_with_continuation(
            &mut adapter,
            Purpose::SignedUpdate,
            || {
                fs::write(&payload, b"new").unwrap();
                Ok(())
            },
            |owner, next| {
                if case == "shell_continuation" {
                    assert_eq!(next, Generation(2));
                    assert!(ledger.lock().unwrap().owns(generation));
                    assert_eq!(owner.current_generation(), generation);
                    assert_eq!(
                        owner.continue_installed_shell(Generation(99)),
                        Err("installed_shell_transaction_mismatch")
                    );
                    owner.continue_installed_shell(next)
                } else {
                    Ok(())
                }
            },
        );
        if fault || case == "shell_continuation" {
            let failure = result.unwrap_err();
            assert!(
                failure.rolled_back,
                "case={case} failure={failure:?}; generation={:?}; replacement={}; ready={:?}; stopped_candidate={}; startup2={} startup3={} transaction={}",
                adapter.current_generation(),
                adapter.replacement.is_some(),
                adapter.ready,
                adapter.stopped_candidate,
                fs::read_to_string(home.join(".atc/replacement-startup-2.log")).unwrap_or_else(|error| error.to_string()),
                fs::read_to_string(home.join(".atc/replacement-startup-3.log")).unwrap_or_else(|error| error.to_string()),
                fs::read_to_string(home.join(".atc/transaction-state.json")).unwrap_or_else(|error| error.to_string()),
            );
            if case == "shell_continuation" {
                assert_eq!(failure.reason, "installed_shell_continuation_unavailable");
            }
            assert_eq!(fs::read(&payload).unwrap(), b"old");
        } else {
            assert_eq!(result, Ok(Generation(2)));
        }
        let selected = if fault || case == "shell_continuation" {
            Generation(3)
        } else {
            Generation(2)
        };
        assert_eq!(adapter.current_generation(), selected);
        assert!(ledger.lock().unwrap().owns(selected));
        assert!(!ledger.lock().unwrap().owns(generation));
        assert!(adapter.runtime_observation_expected());
        assert!(!home.join(".atc-review.json").exists());
        adapter.graceful_quit().unwrap();
        drop(adapter);
        drop(ledger);
        fs::remove_dir_all(home).unwrap();
    }
}
