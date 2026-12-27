use super::*;
use std::collections::BTreeMap;

struct Fixture(PathBuf);
impl Fixture {
    fn new() -> Self {
        let root = std::env::temp_dir().join(format!(
            "atc-fresh-native-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        Self(private_directory(&root).unwrap())
    }
}
impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}
fn snapshot(root: &Path) -> BTreeMap<PathBuf, Vec<u8>> {
    let mut result = BTreeMap::new();
    for entry in fs::read_dir(root).unwrap() {
        let path = entry.unwrap().path();
        if path.is_dir() {
            result.extend(snapshot(&path));
        } else {
            result.insert(path.clone(), fs::read(path).unwrap());
        }
    }
    result
}
fn python() -> PathBuf {
    std::env::var_os("ATC_TEST_PYTHON")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("python3"))
}
fn repo() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .find(|path| path.join("src/atc/server_main.py").is_file())
        .expect("repository containing the actual selected sidecar dispatch")
        .canonicalize()
        .unwrap()
}
fn provision(root: &Path) {
    let mut command = Command::new(python());
    command
        .current_dir(repo())
        .args(["-m", "tests.fixtures.fresh_recovery_fixture"])
        .arg(root);
    bounded_worker(
        &mut command,
        &root.join("fixture-receipt"),
        std::time::Duration::from_secs(30),
    )
    .unwrap();
}

#[test]
fn native_fresh_cli_selection_durability_and_resolver_refusals() {
    let f = Fixture::new();
    provision(&f.0);
    let source = f.0.join("source");
    let destination = f.0.join("destination");
    let store = private_directory(&f.0.join("store")).unwrap();
    let before = (snapshot(&source), snapshot(&destination));
    assert_eq!(resolve(&store, &f.0), Ok(None));
    assert_eq!(
        prepare_and_select(
            &python(),
            &[],
            &store,
            &f.0,
            &source,
            "operation",
            "transaction",
            false
        ),
        Err("explicit_confirmation_required")
    );
    assert!(!store.join(ATTEMPT).exists());
    let prefix = vec!["-m".into(), "atc.server_main".into()];
    let result = prepare_and_select(
        &python(),
        &prefix,
        &store,
        &f.0,
        &source,
        "operation",
        "transaction",
        true,
    )
    .unwrap();
    let home = PathBuf::from(result["home"].as_str().unwrap());
    assert_eq!(resolve(&store, &f.0), Ok(Some(home.clone())));
    assert_eq!(result["agents_paused"], true);
    assert_eq!(result["auto_resume"], false);
    assert!(!store.join(ATTEMPT).exists());
    assert_eq!((snapshot(&source), snapshot(&destination)), before);
    let selected = fs::read(store.join(SELECTION)).unwrap();
    assert!(prepare_and_select(
        &python(),
        &prefix,
        &store,
        &f.0,
        &source,
        "operation",
        "transaction",
        true
    )
    .is_err());
    assert_eq!(fs::read(store.join(SELECTION)).unwrap(), selected);
    assert!(resolve(&store, &source).is_err());
    fs::write(home.join(".atc-staging-incomplete.json"), b"retain").unwrap();
    assert!(resolve(&store, &f.0).is_err());
    fs::remove_file(home.join(".atc-staging-incomplete.json")).unwrap();
    fs::rename(&home, store.join("retained-home")).unwrap();
    fs::create_dir(&home).unwrap();
    assert_eq!(resolve(&store, &f.0), Err("fresh_selection_root_changed"));
    assert_eq!((snapshot(&source), snapshot(&destination)), before);
}

#[test]
fn native_fresh_refusal_retains_originals_and_blocks_replay_and_startup() {
    let f = Fixture::new();
    provision(&f.0);
    let source = f.0.join("source");
    let destination = f.0.join("destination");
    let store = private_directory(&f.0.join("store")).unwrap();
    let before = (snapshot(&source), snapshot(&destination));
    let prefix = vec!["-m".into(), "atc.server_main".into()];
    for original in [&source, &destination] {
        let nested = private_directory(&original.join("nested-store")).unwrap();
        assert_eq!(
            prepare_and_select(
                &python(),
                &prefix,
                &nested,
                &f.0,
                &source,
                "operation",
                "transaction",
                true
            ),
            Err("fresh_recovery_store_overlaps_original_home")
        );
        assert!(!nested.join(ATTEMPT).exists());
    }
    assert_eq!((snapshot(&source), snapshot(&destination)), before);
    assert_eq!(
        prepare_and_select(
            &python(),
            &prefix,
            &store,
            &f.0,
            &source,
            "wrong",
            "transaction",
            true
        ),
        Err("fresh_recovery_refused_check_leases_runtime_and_binding")
    );
    assert_eq!((snapshot(&source), snapshot(&destination)), before);
    let attempt = fs::read(store.join(ATTEMPT)).unwrap();
    assert_eq!(
        resolve(&store, &f.0),
        Err("fresh_recovery_attempt_unresolved_no_replay")
    );
    assert_eq!(
        prepare_and_select(
            &python(),
            &prefix,
            &store,
            &f.0,
            &source,
            "operation",
            "transaction",
            true
        ),
        Err("fresh_recovery_attempt_unresolved_no_replay")
    );
    assert_eq!(fs::read(store.join(ATTEMPT)).unwrap(), attempt);
    assert!(!store.join(SELECTION).exists());
}

#[test]
fn native_fresh_worker_deadline_and_receipt_limit() {
    let f = Fixture::new();
    let mut command = Command::new("/bin/sh");
    command.args(["-c", "printf partial; sleep 30"]);
    let start = std::time::Instant::now();
    assert_eq!(
        bounded_worker(
            &mut command,
            &f.0.join("timeout"),
            std::time::Duration::from_millis(100)
        ),
        Err("fresh_recovery_worker_timeout_no_replay")
    );
    assert!(start.elapsed() < std::time::Duration::from_secs(3));
    assert_eq!(fs::read(f.0.join("timeout")).unwrap(), b"partial");
    let mut command = Command::new(python());
    command.args(["-c", "import sys; sys.stdout.write('x'*100000)"]);
    assert_eq!(
        bounded_worker(
            &mut command,
            &f.0.join("oversize"),
            std::time::Duration::from_secs(5)
        ),
        Err("fresh_recovery_receipt_invalid")
    );
    assert!(fs::metadata(f.0.join("oversize")).unwrap().len() <= 65536);
}

#[test]
fn native_fresh_startup_rejects_partial_and_symlink_selection() {
    let f = Fixture::new();
    fs::write(f.0.join(SELECTION), b"{").unwrap();
    assert!(resolve(&f.0, &f.0).is_err());
    fs::remove_file(f.0.join(SELECTION)).unwrap();
    std::os::unix::fs::symlink("missing", f.0.join(SELECTION)).unwrap();
    assert!(resolve(&f.0, &f.0).is_err());
}
