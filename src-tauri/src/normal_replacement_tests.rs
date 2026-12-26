use super::*;
use crate::maintenance::{Lifecycle, OwnedBackend};
use std::{
    fs,
    os::unix::process::CommandExt,
    process::{Command, Stdio},
    sync::{Arc, Mutex},
};
#[test]
fn selected_normal_runtime_transfers_ledger_and_quits() {
    for fault in [false, true] {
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
            if fault { "sys.exit(23) if os.environ['ATC_REPLACEMENT_GENERATION']=='2' else None; " } else { "" }
        );
        adapter
            .bind_normal_command(program, vec!["-c".into(), script])
            .unwrap();
        adapter.fence(generation).unwrap();
        let mut lifecycle = Lifecycle::new(generation);
        let result = lifecycle.execute(&mut adapter, Purpose::SignedUpdate, || {
            fs::write(&payload, b"new").unwrap();
            Ok(())
        });
        if fault {
            assert!(result.unwrap_err().rolled_back);
            assert_eq!(fs::read(&payload).unwrap(), b"old");
        } else {
            assert_eq!(result, Ok(Generation(2)));
        }
        let selected = if fault { Generation(3) } else { Generation(2) };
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
