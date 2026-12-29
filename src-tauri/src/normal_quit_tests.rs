use super::*;
use std::{
    fs,
    os::unix::process::CommandExt,
    process::{Command, Stdio},
};

#[test]
fn helper_only_shutdown_channel_refusal_retains_quit_and_maintenance_fence() {
    // Synthetic peer models owned_transport.serve closing on prepare refusal.
    // Python inventory tests establish that helper-only data causes this close;
    // this test establishes native behavior, not provider cleanup or app exit.
    use std::io::{BufRead, BufReader, Write};
    use std::os::unix::net::UnixStream;
    for ordinary_quit in [true, false] {
        let home = std::env::temp_dir().join(format!(
            "atc-helper-refusal-{ordinary_quit}-{}",
            std::process::id()
        ));
        fs::create_dir_all(home.join(".atc")).unwrap();
        let home = home.canonicalize().unwrap();
        let journal = home.join(".atc/maintenance-intent.json");
        let mut adapter =
            NativeAdapter::provision_owned_journaled(Generation(7), journal.clone()).unwrap();
        adapter.identity = Some(("instance".into(), "generation".into()));
        let path = adapter.owned_path().unwrap();
        let peer = std::thread::spawn(move || {
            let mut socket = UnixStream::connect(path).unwrap();
            socket
                .set_read_timeout(Some(Duration::from_secs(3)))
                .unwrap();
            let mut reader = BufReader::new(socket.try_clone().unwrap());
            let operations: &[&str] = if ordinary_quit {
                &[
                    "fence",
                    "status",
                    "status",
                    "checkpoint_database",
                    "shutdown",
                ]
            } else {
                &["fence", "status", "checkpoint_database", "shutdown"]
            };
            for operation in operations {
                let mut line = String::new();
                reader.read_line(&mut line).unwrap();
                let frame: serde_json::Value = serde_json::from_str(&line).unwrap();
                assert_eq!(frame["operation"], *operation);
                if *operation == "shutdown" {
                    return; // No success frame and no lease descriptor.
                }
                let response = serde_json::json!({
                    "protocol_version": 1, "instance_id": "instance",
                    "generation": "generation", "admission_fenced": true,
                    "inflight": 0, "work": "idle", "agents_paused": false,
                    "activation_allowed": false, "database_source": "synthetic-checkpoint"
                });
                writeln!(socket, "{response}").unwrap();
            }
        });
        let result = if ordinary_quit {
            adapter.graceful_quit()
        } else {
            adapter.begin(Generation(7), Purpose::SignedUpdate).unwrap();
            adapter.fence(Generation(7)).unwrap();
            adapter.stop_owned(Generation(7))
        };
        peer.join().unwrap();
        assert_eq!(result, Err("maintenance_transport_unavailable"));
        assert!(adapter.fenced);
        assert!(!adapter.runtime_observation_expected());
        assert_eq!(
            adapter.acquire_home_lease(),
            Err("native_home_lease_unavailable")
        );
        let intent = fs::read(&journal).unwrap();
        assert!(crate::maintenance_journal::ensure_clear(&journal).is_err());
        assert_eq!(
            adapter.graceful_quit(),
            Err("maintenance_recovery_required")
        );
        assert_eq!(fs::read(&journal).unwrap(), intent);
        assert!(adapter.fenced);
        drop(adapter);
        fs::remove_dir_all(home).unwrap();
    }
}

#[test]
fn real_normal_quit_awaits_database_close_and_clears_only_quit_intent() {
    normal_quit(false, false);
}

#[test]
fn quit_during_backend_admission_must_not_strand_intent() {
    normal_quit(true, false);
}

#[test]
fn pending_startup_quit_can_retry_without_intent_or_channel_poison() {
    normal_quit(true, true);
}

fn normal_quit(early: bool, pending: bool) {
    let home = std::env::temp_dir().join(format!(
        "atc-normal-quit-{early}-{pending}-{}",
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
    let setup = Command::new("python3").args(["-c", "import asyncio,sys; from atc.state.db import run_migrations; asyncio.run(run_migrations(sys.argv[1]))"]).arg(home.join("atc.db")).env("PYTHONPATH",root.join("src")).output().unwrap();
    assert!(
        setup.status.success(),
        "{}",
        String::from_utf8_lossy(&setup.stderr)
    );
    let journal = home.join(".atc/maintenance-intent.json");
    let mut adapter =
        NativeAdapter::provision_owned_journaled(Generation(7), journal.clone()).unwrap();
    if pending {
        assert_eq!(
            adapter.graceful_quit(),
            Err("maintenance_transport_timeout")
        );
        assert!(!journal.exists());
        assert!(adapter.runtime_observation_expected());
    }
    // Same unchanged production fixture and 300ms pre-import delay as review391-fixed.
    let script = format!(
        "import time,runpy;time.sleep({});runpy.run_path({:?},run_name='__main__')",
        if early { "0.3" } else { "0" },
        root.join("tests/fixtures/managed_transfer_child.py")
    );
    let child = Command::new("python3")
        .process_group(0)
        .args(["-c", &script])
        .env("PYTHONPATH", root.join("src"))
        .env("ATC_HOME", &home)
        .env("ATC_MAINTENANCE_SOCKET", adapter.owned_path().unwrap())
        .env("ATC_MAINTENANCE_OWNER", "7")
        .env("FIXTURE_MODE", "transaction")
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let child = std::sync::Arc::new(std::sync::Mutex::new(crate::owned_child::OwnedChild::new(
        child,
    )));
    adapter.bind_managed_child(child.clone()).unwrap();
    if !early {
        adapter.fence(Generation(7)).unwrap();
    }
    let result = adapter.graceful_quit();
    // Reap naturally even on regression failure; never use cleanup as success.
    let status = child.lock().unwrap().wait_natural(Duration::from_secs(1));
    assert_eq!(
        result,
        Ok(()),
        "early Quit must not poison backend admission"
    );
    assert!(status.unwrap().success());
    assert!(home.join("closed").is_file());
    assert!(!journal.exists());
    let backend_generation = &adapter.identity.as_ref().unwrap().1;
    assert!(home
        .join(format!(
            ".atc/database-checkpoint-{backend_generation}.sqlite3"
        ))
        .is_file());
    assert_eq!(adapter.acquire_home_lease(), Ok(()));
    assert!(child
        .lock()
        .unwrap()
        .wait_natural(Duration::ZERO)
        .unwrap()
        .success());
    let lock = home.parent().unwrap().join(format!(
        ".atc-backend-{}.lock",
        home.file_name().unwrap().to_str().unwrap()
    ));
    let contend = || {
        Command::new("python3")
            .args(["-c", "import fcntl,sys\nf=open(sys.argv[1],'r+')\ntry:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)\nexcept BlockingIOError:sys.exit(23)"])
            .arg(&lock)
            .status()
            .unwrap()
    };
    assert_eq!(contend().code(), Some(23));
    drop(adapter);
    assert!(contend().success());
    fs::remove_dir_all(home).unwrap();
    fs::remove_file(lock).unwrap();
}

#[test]
fn runtime_death_blocker_is_durable_and_not_a_quit_intent() {
    let home = std::env::temp_dir().join(format!("atc-runtime-death-{}", std::process::id()));
    fs::create_dir_all(&home).unwrap();
    let journal = home.join("intent.json");
    let mut adapter = NativeAdapter::provision_journaled(Generation(7), journal.clone()).unwrap();
    adapter.report_runtime_death().unwrap();
    let retained = fs::read(&journal).unwrap();
    assert_eq!(
        adapter.graceful_quit(),
        Err("maintenance_recovery_required")
    );
    assert_eq!(fs::read(&journal).unwrap(), retained);
    assert!(crate::maintenance_journal::ensure_clear(&journal).is_err());
    assert_eq!(
        crate::maintenance_journal::finish_quit(&journal, Generation(7)),
        Err("quit_intent_mismatch")
    );
    assert!(journal.exists());
    fs::remove_dir_all(home).unwrap();
}
