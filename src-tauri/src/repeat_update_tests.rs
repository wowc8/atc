use super::*;
use crate::maintenance::{Lifecycle, OwnedBackend};
use std::{
    fs,
    os::unix::{fs::PermissionsExt, process::CommandExt},
    process::{Command, Stdio},
    sync::{Arc, Mutex},
};

fn exclusion(home: &std::path::Path) {
    let out=Command::new("python3").args(["-c", "import sys; from pathlib import Path; from atc.core.home_ownership import HomeLease; lease=HomeLease(Path(sys.argv[1]))"]).arg(home).output().unwrap();
    assert!(!out.status.success(), "canonical lease became acquirable");
    assert!(
        String::from_utf8_lossy(&out.stderr).contains("BlockingIOError"),
        "unexpected refusal: {}",
        String::from_utf8_lossy(&out.stderr)
    );
}
#[test]
fn independent_real_unlink_failure_retains_active_generation() {
    let case = "journal_cleanup";
    let fault = false;
    let home =
        std::env::temp_dir().join(format!("atc-independent393-{}-{case}", std::process::id()));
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
    let child = Command::new("python3")
        .process_group(0)
        .arg(root.join("tests/fixtures/managed_transfer_child.py"))
        .env("PYTHONPATH", root.join("src"))
        .env("ATC_HOME", &home)
        .env("ATC_MAINTENANCE_SOCKET", adapter.owned_path().unwrap())
        .env("ATC_MAINTENANCE_OWNER", generation.0.to_string())
        .env("FIXTURE_MODE", "transaction")
        .stdout(Stdio::null())
        .stderr(Stdio::null())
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
            else { "" }
        );
    adapter
        .bind_normal_command(program, vec!["-c".into(), script])
        .unwrap();

    adapter.fence(generation).unwrap();
    let watch = monitor(&home);
    adapter.begin(generation, Purpose::SignedUpdate).unwrap();
    adapter.drain(generation).unwrap();
    adapter.stop_owned(generation).unwrap();
    adapter.acquire_home_lease().unwrap();
    adapter.checkpoint(Purpose::SignedUpdate).unwrap();
    adapter.start_paused(Generation(2)).unwrap();
    adapter.readiness(Generation(2)).unwrap();

    exclusion(&home);
    assert!(adapter.stop_candidate(Generation(777)).is_err());
    let result = adapter.finish_normal_with_hook(Generation(2), |stage| {
        exclusion(&home);
        assert!(ledger.try_lock().is_err()); // transfer ledger remains serialized
        if stage == "after_activation" {
            fs::set_permissions(home.join(".atc"), fs::Permissions::from_mode(0o500)).unwrap();
        }
        Ok(())
    });
    fs::set_permissions(home.join(".atc"), fs::Permissions::from_mode(0o700)).unwrap();
    assert_eq!(result, Err("update_intent_uncertain"));
    assert!(home.join(".atc/maintenance-intent.json").is_file());
    assert!(ledger.lock().unwrap().owns(Generation(2)));
    assert_eq!(adapter.current_generation(), Generation(2));
    assert!(adapter.replacement.is_none());
    assert!(adapter.owned_request("replacement_ready").is_err()); // activation occurred
    exclusion(&home);
    eprintln!("REAL_UNLINK_FAILURE retained generation 2, active peer, intent and lease");

    adapter
        .managed_child
        .as_ref()
        .unwrap()
        .lock()
        .unwrap()
        .terminate(Duration::from_secs(2))
        .unwrap();
    fs::write(home.join("stop-monitor"), b"stop").unwrap();
    let watched = watch.wait_with_output().unwrap();
    eprintln!("{}", String::from_utf8_lossy(&watched.stdout));
    assert!(
        watched.status.success(),
        "continuous lease monitor found gap"
    );
    drop(adapter);
    drop(ledger);
    fs::remove_dir_all(home).unwrap();
}
#[test]
fn independent_repeated_updates() {
    let mut outcomes = Vec::new();
    for case in ["repeat_success", "repeat_after_rollback"] {
        let fault = case == "repeat_after_rollback";
        let home =
            std::env::temp_dir().join(format!("atc-independent393-{}-{case}", std::process::id()));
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
        let child = Command::new("python3")
            .process_group(0)
            .arg(root.join("tests/fixtures/managed_transfer_child.py"))
            .env("PYTHONPATH", root.join("src"))
            .env("ATC_HOME", &home)
            .env("ATC_MAINTENANCE_SOCKET", adapter.owned_path().unwrap())
            .env("ATC_MAINTENANCE_OWNER", generation.0.to_string())
            .env("FIXTURE_MODE", "transaction")
            .stdout(Stdio::null())
            .stderr(Stdio::null())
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
            else { "" }
        );
        adapter
            .bind_normal_command(program, vec!["-c".into(), script])
            .unwrap();

        adapter.fence(generation).unwrap();
        let watch = monitor(&home);
        let mut first = Lifecycle::new(generation);
        let one = first.execute(&mut adapter, Purpose::SignedUpdate, || Ok(()));
        if fault {
            assert!(one.unwrap_err().rolled_back);
        } else {
            assert_eq!(one, Ok(Generation(2)));
        }
        let selected = adapter.current_generation();
        exclusion(&home);
        let mut next = Lifecycle::new(selected);
        let two = next.execute(&mut adapter, Purpose::SignedUpdate, || Ok(()));
        eprintln!(
            "REPEATED_UPDATE {case}: {two:?}; adapter={:?}; ledger_owned={}",
            adapter.current_generation(),
            ledger.lock().unwrap().owns(selected)
        );
        // Failures are recorded and cleanup runs before the final assertion.
        let expected = Generation(selected.0 + 1);
        let repeat_ok = two == Ok(expected)
            && adapter.current_generation() == expected
            && ledger.lock().unwrap().owns(expected);
        assert!(home
            .join(format!(
                ".atc/native-history-1-{}/native-checkpoint/complete.json",
                selected.0
            ))
            .is_file());
        assert!(home
            .join(format!(
                ".atc/native-history-{}-{}/native-checkpoint/complete.json",
                selected.0, expected.0
            ))
            .is_file());

        adapter
            .managed_child
            .as_ref()
            .unwrap()
            .lock()
            .unwrap()
            .terminate(Duration::from_secs(2))
            .unwrap();
        fs::write(home.join("stop-monitor"), b"stop").unwrap();
        let watched = watch.wait_with_output().unwrap();
        eprintln!("{}", String::from_utf8_lossy(&watched.stdout));
        assert!(
            watched.status.success(),
            "continuous lease monitor found gap"
        );
        drop(adapter);
        drop(ledger);
        fs::remove_dir_all(home).unwrap();
        outcomes.push((case, repeat_ok));
    }
    assert!(
        outcomes.iter().all(|(_, ok)| *ok),
        "second update failures: {outcomes:?}"
    );
}

fn monitor(home: &std::path::Path) -> std::process::Child {
    let code = "import sys,fcntl,time,os; from pathlib import Path\nh=Path(sys.argv[1]); p=h.parent/('.atc-backend-'+h.name+'.lock'); fd=os.open(p,os.O_RDWR); n=0\nwhile not (h/'stop-monitor').exists():\n try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)\n except BlockingIOError: n+=1\n else: print('LEASE GAP',flush=True); sys.exit(7)\n time.sleep(.001)\nprint('EXCLUSION_SAMPLES',n,flush=True)";
    Command::new("python3")
        .args(["-c", code])
        .arg(home)
        .stdout(Stdio::piped())
        .spawn()
        .unwrap()
}

#[test]
fn independent_directory_open_failure_retains_blocker() {
    let case = "directory_sync_cleanup";
    let fault = false;
    let home =
        std::env::temp_dir().join(format!("atc-independent393-{}-{case}", std::process::id()));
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
    let child = Command::new("python3")
        .process_group(0)
        .arg(root.join("tests/fixtures/managed_transfer_child.py"))
        .env("PYTHONPATH", root.join("src"))
        .env("ATC_HOME", &home)
        .env("ATC_MAINTENANCE_SOCKET", adapter.owned_path().unwrap())
        .env("ATC_MAINTENANCE_OWNER", generation.0.to_string())
        .env("FIXTURE_MODE", "transaction")
        .stdout(Stdio::null())
        .stderr(Stdio::null())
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
            else { "" }
        );
    adapter
        .bind_normal_command(program, vec!["-c".into(), script])
        .unwrap();

    adapter.fence(generation).unwrap();
    let watch = monitor(&home);
    adapter.begin(generation, Purpose::SignedUpdate).unwrap();
    adapter.drain(generation).unwrap();
    adapter.stop_owned(generation).unwrap();
    adapter.acquire_home_lease().unwrap();
    adapter.checkpoint(Purpose::SignedUpdate).unwrap();
    adapter.start_paused(Generation(2)).unwrap();
    adapter.readiness(Generation(2)).unwrap();

    exclusion(&home);
    assert!(adapter.stop_candidate(Generation(777)).is_err());
    let result = adapter.finish_normal_with_hook(Generation(2), |stage| {
        exclusion(&home);
        assert!(ledger.try_lock().is_err()); // transfer ledger remains serialized
        if stage == "after_activation" {
            fs::set_permissions(home.join(".atc"), fs::Permissions::from_mode(0o300)).unwrap();
        }
        Ok(())
    });
    fs::set_permissions(home.join(".atc"), fs::Permissions::from_mode(0o700)).unwrap();
    assert_eq!(result, Err("update_intent_uncertain"));
    assert!(home.join(".atc/maintenance-intent.json").is_file());
    assert!(
        crate::maintenance_journal::ensure_clear(&home.join(".atc/maintenance-intent.json"))
            .is_err()
    );
    assert!(ledger.lock().unwrap().owns(Generation(2)));
    assert_eq!(adapter.current_generation(), Generation(2));
    assert!(adapter.replacement.is_none());
    assert!(adapter.owned_request("replacement_ready").is_err()); // activation occurred
    exclusion(&home);
    eprintln!("REAL_DIRECTORY_OPEN_FAILURE retained generation 2, active peer, intent and lease");

    adapter
        .managed_child
        .as_ref()
        .unwrap()
        .lock()
        .unwrap()
        .terminate(Duration::from_secs(2))
        .unwrap();
    fs::write(home.join("stop-monitor"), b"stop").unwrap();
    let watched = watch.wait_with_output().unwrap();
    eprintln!("{}", String::from_utf8_lossy(&watched.stdout));
    assert!(
        watched.status.success(),
        "continuous lease monitor found gap"
    );
    drop(adapter);
    drop(ledger);
    fs::remove_dir_all(home).unwrap();
}
