use super::*;
use std::{
    fs,
    os::unix::process::CommandExt,
    process::{Command, Stdio},
};

#[test]
fn real_normal_quit_awaits_database_close_and_clears_only_quit_intent() {
    let home = std::env::temp_dir().join(format!("atc-normal-quit-{}", std::process::id()));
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
    let child = Command::new("python3")
        .process_group(0)
        .arg(root.join("tests/fixtures/managed_transfer_child.py"))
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
    adapter.fence(Generation(7)).unwrap();
    adapter.graceful_quit().unwrap();
    assert!(home.join("closed").is_file());
    assert!(!journal.exists());
    assert!(home.join(".atc/database-checkpoint.sqlite3").is_file());
    assert_eq!(adapter.acquire_home_lease(), Ok(()));
    assert!(child
        .lock()
        .unwrap()
        .wait_natural(Duration::ZERO)
        .unwrap()
        .success());
    drop(adapter);
    fs::remove_dir_all(home).unwrap();
}

#[test]
fn runtime_death_blocker_is_durable_and_not_a_quit_intent() {
    let home = std::env::temp_dir().join(format!("atc-runtime-death-{}", std::process::id()));
    fs::create_dir_all(&home).unwrap();
    let journal = home.join("intent.json");
    let adapter = NativeAdapter::provision_journaled(Generation(7), journal.clone()).unwrap();
    adapter.report_runtime_death().unwrap();
    assert!(crate::maintenance_journal::ensure_clear(&journal).is_err());
    assert_eq!(
        crate::maintenance_journal::finish_quit(&journal, Generation(7)),
        Err("quit_intent_mismatch")
    );
    assert!(journal.exists());
    fs::remove_dir_all(home).unwrap();
}
