#[cfg(unix)]
mod owned_tests {
    use super::super::*;
    use std::process::{Command, Stdio};
    fn child(adapter: &NativeAdapter, owner: u64, mode: &str) -> std::process::Child {
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let root = if root.ends_with("src-tauri") {
            root.parent().unwrap().to_path_buf()
        } else {
            root.join("../..").canonicalize().unwrap()
        };
        Command::new("python3")
            .arg(root.join("tests/fixtures/owned_transport_child.py"))
            .env("PYTHONPATH", root.join("src"))
            .env("ATC_MAINTENANCE_SOCKET", adapter.owned_path().unwrap())
            .env("ATC_MAINTENANCE_OWNER", owner.to_string())
            .env("ATC_MAINTENANCE_TOKEN", "fixture-private-do-not-reflect")
            .env("FIXTURE_MODE", mode)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap()
    }
    #[test]
    fn disposable_owned_child_identity_fence_status_and_refusal() {
        let mut adapter = NativeAdapter::provision_owned(Generation(7)).unwrap();
        let child = child(&adapter, 7, "normal");
        assert_eq!(
            adapter.fence(Generation(8)),
            Err("maintenance_generation_mismatch")
        );
        let result = adapter.fence(Generation(7));
        if result.is_ok() {
            assert_eq!(adapter.drain(Generation(7)), Ok(Work::Unknown));
            assert_eq!(
                adapter.stop_owned(Generation(7)),
                Err("owned_tree_exit_wait_unavailable")
            );
        }
        drop(adapter);
        let output = child.wait_with_output().unwrap();
        assert!(
            output.status.success(),
            "child failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        assert!(output.stdout.is_empty());
        assert!(output.stderr.is_empty());
        assert_eq!(result, Ok(()));
    }
    #[test]
    fn disposable_native_stop_snapshots_empty_inventory_but_keeps_shutdown_refused() {
        let mut adapter = NativeAdapter::provision_owned(Generation(7)).unwrap();
        let child = child(&adapter, 7, "checkpoint");
        assert_eq!(adapter.fence(Generation(7)), Ok(()));
        assert_eq!(adapter.drain(Generation(7)), Ok(Work::Idle));
        assert_eq!(
            adapter.stop_owned(Generation(7)),
            Err("maintenance_journal_unavailable")
        );
        drop(adapter);
        let output = child.wait_with_output().unwrap();
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        assert!(output.stdout.is_empty());
    }
    #[test]
    fn native_managed_shutdown_retains_canonical_lease_and_refuses_failures() {
        for mode in [
            "normal",
            "finalizer-failure",
            "missing-descriptor",
            "wrong-inode",
        ] {
            let home = std::env::temp_dir().join(format!(
                "atc-native-transfer-{}-{}",
                std::process::id(),
                mode
            ));
            std::fs::create_dir(&home).unwrap();
            let home = home.canonicalize().unwrap();
            let root = {
                let manifest = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
                let root = if manifest.ends_with("src-tauri") {
                    manifest.parent().unwrap().to_path_buf()
                } else {
                    manifest.join("../..")
                };
                let root = root.canonicalize().unwrap();
                assert!(root
                    .join("tests/fixtures/managed_transfer_child.py")
                    .is_file());
                root
            };
            let mut adapter = NativeAdapter::provision_owned_journaled(
                Generation(7),
                home.join(".atc/maintenance-intent.json"),
            )
            .unwrap();
            let child = {
                use std::os::unix::process::CommandExt;
                Command::new("python3")
                    .process_group(0)
                    .arg(root.join("tests/fixtures/managed_transfer_child.py"))
                    .env("PYTHONPATH", root.join("src"))
                    .env("ATC_HOME", &home)
                    .env("ATC_MAINTENANCE_SOCKET", adapter.owned_path().unwrap())
                    .env("ATC_MAINTENANCE_OWNER", "7")
                    .env("FIXTURE_MODE", mode)
                    .stdout(Stdio::piped())
                    .stderr(Stdio::piped())
                    .spawn()
                    .unwrap()
            };
            let child = std::sync::Arc::new(std::sync::Mutex::new(
                crate::owned_child::OwnedChild::new(child),
            ));
            adapter.bind_managed_child(child.clone()).unwrap();
            assert_eq!(adapter.fence(Generation(7)), Ok(()));
            assert_eq!(
                adapter.stop_owned(Generation(8)),
                Err("maintenance_generation_mismatch")
            );
            let result = adapter.stop_owned(Generation(7));
            child
                .lock()
                .unwrap()
                .terminate(Duration::from_secs(2))
                .unwrap();
            assert!(
                home.join("closed").is_file(),
                "resource finalizer did not complete: mode={mode}, stop_owned={result:?}"
            );
            if mode == "normal" || mode == "wrong-inode" {
                if mode == "normal" {
                    assert_eq!(result, Ok(()));
                    assert_eq!(adapter.acquire_home_lease(), Ok(()));
                    let payload = home.join("old-sidecar");
                    let config = home.join("config.yaml");
                    std::fs::write(&payload, b"old executable payload").unwrap();
                    std::fs::write(&config, b"runtime: disabled\n").unwrap();
                    adapter
                        .bind_checkpoint_sources(payload.clone(), config.clone())
                        .unwrap();
                    assert_eq!(adapter.checkpoint(Purpose::RestoreActivation), Ok(()));
                    let saved = home.join(".atc/native-checkpoint");
                    assert_eq!(
                        std::fs::read(saved.join("payload")).unwrap(),
                        b"old executable payload"
                    );
                    assert_eq!(
                        std::fs::read(saved.join("config.yaml")).unwrap(),
                        b"runtime: disabled\n"
                    );
                    let manifest: serde_json::Value = serde_json::from_slice(
                        &std::fs::read(saved.join("complete.json")).unwrap(),
                    )
                    .unwrap();
                    assert_eq!(manifest["activation_allowed"], false);
                    assert_eq!(manifest["mode"], "review");
                    assert_eq!(
                        adapter.checkpoint(Purpose::RestoreActivation),
                        Err("maintenance_checkpoint_exists")
                    );
                    let setup = Command::new("python3").arg("-c").arg("import asyncio,sys; from atc.state.db import run_migrations; asyncio.run(run_migrations(sys.argv[1]))")
                        .arg(home.join("atc.db")).env("PYTHONPATH", root.join("src")).output().unwrap();
                    assert!(
                        setup.status.success(),
                        "{}",
                        String::from_utf8_lossy(&setup.stderr)
                    );
                    let python = Command::new("python3")
                        .args(["-c", "import sys; print(sys.executable)"])
                        .output()
                        .unwrap();
                    adapter.bind_candidate_command(std::path::PathBuf::from(String::from_utf8(python.stdout).unwrap().trim()), vec!["-c".into(), format!("import sys,runpy; sys.path.insert(0,{:?}); runpy.run_module('atc.core.paused_candidate',run_name='__main__')", root.join("src").to_str().unwrap())]).unwrap();
                    assert_eq!(
                        adapter.start_paused(Generation(9)),
                        Err("candidate_generation_mismatch")
                    );
                    assert_eq!(adapter.start_paused(Generation(8)), Ok(()));
                    assert_eq!(
                        adapter.readiness(Generation(9)),
                        Err("candidate_generation_mismatch")
                    );
                    assert_eq!(
                        adapter.readiness(Generation(8)),
                        Ok(Readiness {
                            generation: Generation(8),
                            admission_fenced: true,
                            agents_paused: true,
                            recovery_review: true
                        })
                    );
                    assert_eq!(
                        adapter.stop_candidate(Generation(9)),
                        Err("candidate_generation_mismatch")
                    );
                    assert_eq!(adapter.stop_candidate(Generation(8)), Ok(()));
                    assert!(home.join(".atc-review.json").is_file());
                    assert_eq!(adapter.acquire_home_lease(), Ok(()));
                    assert_eq!(
                        crate::maintenance_journal::ensure_clear(
                            &home.join(".atc/maintenance-intent.json")
                        ),
                        Err("maintenance_recovery_required")
                    );
                } else {
                    assert_eq!(result, Err("maintenance_lock_identity_mismatch"));
                    assert_eq!(
                        adapter.acquire_home_lease(),
                        Err("native_home_lease_unavailable")
                    );
                }
                let probe = Command::new("python3").arg("-c").arg("import sys; from pathlib import Path; from atc.core.home_ownership import HomeLease\ntry: HomeLease(Path(sys.argv[1]))\nexcept BlockingIOError: pass\nelse: raise AssertionError('lease escaped')")
                    .arg(&home).env("PYTHONPATH", root.join("src")).output().unwrap();
                assert!(
                    probe.status.success(),
                    "{}",
                    String::from_utf8_lossy(&probe.stderr)
                );
                let snapshot = Command::new("python3").arg("-c").arg("import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); assert c.execute('SELECT value FROM payload').fetchone()==('retained',); c.close()")
                    .arg(home.join(format!(".atc/database-checkpoint-{}.sqlite3", adapter.identity.as_ref().unwrap().1))).output().unwrap();
                assert!(snapshot.status.success());
            } else {
                assert!(result.is_err());
                assert_eq!(
                    adapter.acquire_home_lease(),
                    Err("native_home_lease_unavailable")
                );
            }
            drop(adapter);
            std::fs::remove_dir_all(&home).unwrap();
            std::fs::remove_file(home.parent().unwrap().join(format!(
                ".atc-backend-{}.lock",
                home.file_name().unwrap().to_str().unwrap()
            )))
            .unwrap();
        }
    }
    #[test]
    fn disposable_wrong_owner_and_timeout_fail_closed() {
        for mode in ["wrong-owner", "timeout"] {
            let mut adapter = NativeAdapter::provision_owned(Generation(7)).unwrap();
            let mut child = child(&adapter, 8, mode);
            let started = Instant::now();
            assert!(adapter.fence(Generation(7)).is_err());
            assert!(started.elapsed() < Duration::from_secs(3));
            assert!(!adapter.fenced);
            let _ = child.kill();
            let output = child.wait_with_output().unwrap();
            assert!(output.stdout.is_empty());
            assert!(output.stderr.is_empty());
        }
    }
}
