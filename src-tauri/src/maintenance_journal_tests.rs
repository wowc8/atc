use super::*;
use crate::maintenance::{Backend, Generation, Lifecycle, Phase, Purpose};

fn directory() -> std::path::PathBuf {
    use std::sync::atomic::{AtomicU64, Ordering};
    static NEXT: AtomicU64 = AtomicU64::new(0);
    // Clock resolution does not guarantee uniqueness between parallel tests.
    // Never adopt a stale directory: retry only exclusive-create collisions.
    for _ in 0..128 {
        let path = std::env::temp_dir().join(format!(
            "atc-journal-{}-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos(),
            NEXT.fetch_add(1, Ordering::Relaxed),
        ));
        match std::fs::create_dir(&path) {
            Ok(()) => return path,
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(error) => panic!("journal fixture directory: {error}"),
        }
    }
    panic!("journal fixture directory collision retry exhausted")
}

#[test]
fn parallel_journal_fixture_directories_are_exclusive() {
    let barrier = std::sync::Arc::new(std::sync::Barrier::new(32));
    let workers: Vec<_> = (0..32)
        .map(|_| {
            let barrier = barrier.clone();
            std::thread::spawn(move || {
                barrier.wait();
                directory()
            })
        })
        .collect();
    let paths: Vec<_> = workers
        .into_iter()
        .map(|worker| worker.join().unwrap())
        .collect();
    let unique: std::collections::HashSet<_> = paths.iter().collect();
    assert_eq!(unique.len(), 32);
    for path in paths {
        assert_eq!(std::fs::read_dir(&path).unwrap().count(), 0);
        std::fs::remove_dir(path).unwrap();
    }
}

#[test]
fn intent_is_private_bounded_no_clobber_and_blocks_restart() {
    use std::os::unix::fs::PermissionsExt;
    let dir = directory();
    let path = dir.join("intent.json");
    ensure_clear(&path).unwrap();
    reserve(&path, Generation(7), Purpose::SignedUpdate).unwrap();
    let bytes = std::fs::read(&path).unwrap();
    assert!(bytes.len() < 1024);
    assert_eq!(
        std::fs::metadata(&path).unwrap().permissions().mode() & 0o777,
        0o600
    );
    let value: serde_json::Value = serde_json::from_slice(&bytes).unwrap();
    assert_eq!(value["current_generation"], 7);
    assert_eq!(value["candidate_generation"], 8);
    assert_eq!(value["rollback_generation"], 9);
    assert_eq!(value["checkpoint"], "unavailable");
    assert!(reserve(&path, Generation(8), Purpose::RestoreActivation).is_err());
    assert_eq!(bytes, std::fs::read(&path).unwrap());
    assert!(ensure_clear(&path).is_err());
    std::fs::remove_dir_all(dir).unwrap();
}

#[test]
fn post_unlink_sync_error_keeps_durable_guard_and_refuses_new_transaction() {
    let dir = directory();
    let path = dir.join("intent.json");
    reserve(&path, Generation(1), Purpose::SignedUpdate).unwrap();
    let bytes = fs::read(&path).unwrap();
    assert!(clear_with_sync(&path, |_| Err(std::io::Error::other("sync failure"))).is_err());
    assert!(!path.exists());
    assert_eq!(
        fs::read(path.with_extension("cleanup-pending")).unwrap(),
        bytes
    );
    assert_eq!(ensure_clear(&path), Err("maintenance_recovery_required"));
    assert_eq!(
        reserve(&path, Generation(2), Purpose::SignedUpdate),
        Err("maintenance_recovery_required")
    );
    fs::remove_dir_all(dir).unwrap();
}

#[test]
fn malformed_directory_symlink_and_overflow_fail_closed() {
    let dir = directory();
    let path = dir.join("intent.json");
    std::fs::write(&path, b"{").unwrap();
    assert!(ensure_clear(&path).is_err());
    std::fs::remove_file(&path).unwrap();
    std::os::unix::fs::symlink(dir.join("absent"), &path).unwrap();
    assert!(ensure_clear(&path).is_err());
    assert!(reserve(&path, Generation(1), Purpose::SignedUpdate).is_err());
    std::fs::remove_file(&path).unwrap();
    assert!(reserve(&path, Generation(u64::MAX), Purpose::SignedUpdate).is_err());
    assert!(!path.exists());
    assert!(ensure_clear(&dir).is_err());
    std::fs::remove_dir_all(dir).unwrap();
}

#[test]
fn actual_native_lifecycle_journals_before_unavailable_transport() {
    // Provisioning pins the canonical home above .atc, not the temp parent.
    let dir = directory().canonicalize().unwrap();
    let journal_dir = dir.join(".atc");
    std::fs::create_dir(&journal_dir).unwrap();
    let path = journal_dir.join("intent.json");
    let mut adapter = crate::native_adapter::NativeAdapter::provision_owned_journaled(
        Generation(1),
        path.clone(),
    )
    .unwrap();
    let mut lifecycle = Lifecycle::new(Generation(1));
    // The owned channel has no peer; intent must survive the bounded failure.
    let result = lifecycle.execute(&mut adapter, Purpose::RestoreActivation, || {
        panic!("must not mutate")
    });
    assert!(result.is_err());
    assert_eq!(lifecycle.phase(), Phase::Blocked);
    assert!(path.exists());
    assert!(
        crate::native_adapter::NativeAdapter::provision_journaled(Generation(1), path.clone())
            .is_err()
    );
    assert_eq!(
        adapter.checkpoint(Purpose::RestoreActivation),
        Err("native_home_lease_unavailable")
    );
    std::fs::remove_dir_all(dir).unwrap();
}
