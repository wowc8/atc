use super::*;
use std::collections::BTreeMap;

#[test]
fn durable_store_config_survives_launch_and_refuses_changed_identity() {
    let f = Fixture::new();
    let config = private_directory(&f.0.join("config")).unwrap();
    let store = private_directory(&f.0.join("store")).unwrap();
    assert_eq!(load_store_config(&config, &f.0), Ok(None));
    assert_eq!(
        save_store_config(&config, &store, &f.0, false),
        Err("explicit_confirmation_required")
    );
    assert!(!config.join("fresh-store.json").exists());
    save_store_config(&config, &store, &f.0, true).unwrap();
    assert_eq!(load_store_config(&config, &f.0), Ok(Some(store.clone())));
    // Ordinary launches have no environment override, including repeated cold reads.
    for _ in 0..2 {
        assert_eq!(launch_store(&config, &f.0, None), Ok(Some(store.clone())));
    }
    assert_eq!(
        launch_store(&config, &f.0, Some(&store)),
        Ok(Some(store.clone()))
    );
    assert_eq!(
        launch_store(&config, &f.0, Some(&f.0)),
        Err("fresh_store_config_environment_conflict")
    );
    assert!(save_store_config(&config, &store, &f.0, true).is_err());
    fs::rename(&store, f.0.join("old-store")).unwrap();
    private_directory(&store).unwrap();
    assert_eq!(
        load_store_config(&config, &f.0),
        Err("fresh_store_config_identity_changed")
    );
}

#[test]
fn durable_store_config_never_adopts_entries_or_falls_back_on_bad_config() {
    let f = Fixture::new();
    let config = private_directory(&f.0.join("config")).unwrap();
    let store = private_directory(&f.0.join("store")).unwrap();
    fs::write(store.join("unknown"), b"untouched").unwrap();
    assert_eq!(
        save_store_config(&config, &store, &f.0, true),
        Err("fresh_store_must_be_empty_no_migration")
    );
    assert!(!config.join("fresh-store.json").exists());
    fs::write(config.join("fresh-store.json"), b"invalid").unwrap();
    assert!(load_store_config(&config, &f.0).is_err());
    assert_eq!(fs::read(store.join("unknown")).unwrap(), b"untouched");
}

#[test]
fn durable_store_config_rejects_alias_permissions_missing_media_and_anchor() {
    use std::os::unix::fs::{symlink, PermissionsExt};
    let f = Fixture::new();
    let config = private_directory(&f.0.join("config")).unwrap();
    let store = private_directory(&f.0.join("store")).unwrap();
    let alias = f.0.join("alias");
    symlink(&store, &alias).unwrap();
    assert_eq!(
        save_store_config(&config, &alias, &f.0, true),
        Err("fresh_external_store_invalid")
    );
    fs::set_permissions(&store, fs::Permissions::from_mode(0o755)).unwrap();
    assert_eq!(
        save_store_config(&config, &store, &f.0, true),
        Err("fresh_external_store_invalid")
    );
    fs::set_permissions(&store, fs::Permissions::from_mode(0o700)).unwrap();
    save_store_config(&config, &store, &f.0, true).unwrap();
    assert_eq!(
        load_store_config(&config, &store),
        Err("fresh_store_config_invalid")
    );
    fs::rename(&store, f.0.join("unmounted")).unwrap();
    assert_eq!(
        load_store_config(&config, &f.0),
        Err("fresh_external_store_invalid")
    );
    let config_alias = f.0.join("config-alias");
    symlink(&config, &config_alias).unwrap();
    assert_eq!(
        load_store_config(&config_alias, &f.0),
        Err("fresh_store_config_invalid")
    );
}

struct Fixture(PathBuf);
impl Fixture {
    fn new() -> Self {
        Self::at_time(
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos(),
        )
    }

    fn at_time(timestamp: u128) -> Self {
        use std::sync::atomic::{AtomicU64, Ordering};
        static NEXT: AtomicU64 = AtomicU64::new(0);
        loop {
            let root = std::env::temp_dir().join(format!(
                "atc-fresh-native-{}-{}-{}",
                std::process::id(),
                timestamp,
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            // Clock readings can coincide across test threads. Claim a new root
            // exclusively; production private_directory deliberately permits reuse.
            match fs::DirBuilder::new().mode(0o700).create(&root) {
                Ok(()) => return Self(root.canonicalize().unwrap()),
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(error) => panic!("create fixture {}: {error}", root.display()),
            }
        }
    }
}

#[test]
fn fixture_parallel_roots_are_disjoint_with_identical_clock_readings() {
    use std::sync::{Arc, Barrier};
    let barrier = Arc::new(Barrier::new(8));
    let workers: Vec<_> = (0..8)
        .map(|_| {
            let barrier = barrier.clone();
            std::thread::spawn(move || {
                barrier.wait();
                let fixture = Fixture::at_time(0);
                fs::write(fixture.0.join("marker"), b"owned").unwrap();
                fixture
            })
        })
        .collect();
    let mut fixtures: Vec<_> = workers.into_iter().map(|w| w.join().unwrap()).collect();
    let paths: std::collections::BTreeSet<_> = fixtures.iter().map(|f| f.0.clone()).collect();
    assert_eq!(paths.len(), fixtures.len());
    drop(fixtures.pop().unwrap());
    for fixture in fixtures {
        assert_eq!(fs::read(fixture.0.join("marker")).unwrap(), b"owned");
        assert_eq!(fs::read_dir(&fixture.0).unwrap().count(), 1);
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
fn selected_runtime_isolates_only_new_child_home_not_ordinary_startup() {
    let mut command = Command::new("unused-no-spawn");
    command.env("HOME", "/preserved-original");
    isolate_selected_runtime(&mut command, None, Path::new("/ordinary"));
    let home = |command: &Command| {
        command
            .get_envs()
            .find(|(key, _)| *key == "HOME")
            .and_then(|(_, value)| value)
            .unwrap()
            .to_os_string()
    };
    assert_eq!(home(&command), "/preserved-original");
    isolate_selected_runtime(
        &mut command,
        Some(Path::new("/selected")),
        Path::new("/fresh-home"),
    );
    assert_eq!(home(&command), "/fresh-home");
}

#[test]
fn external_store_requires_existing_private_canonical_directory_without_writes() {
    use std::os::unix::fs::PermissionsExt;
    let f = Fixture::new();
    let store = private_directory(&f.0.join("external")).unwrap();
    let before = snapshot(&f.0);
    assert_eq!(configured_store(&store), Ok(store.clone()));
    for invalid in [
        PathBuf::from("relative"),
        f.0.join("missing"),
        store.join(".."),
    ] {
        assert_eq!(
            configured_store(&invalid),
            Err("fresh_external_store_invalid")
        );
    }
    assert_eq!(snapshot(&f.0), before);
    assert!(!f.0.join("missing").exists());
    let alias = f.0.join("alias");
    std::os::unix::fs::symlink(&store, &alias).unwrap();
    assert_eq!(
        configured_store(&alias),
        Err("fresh_external_store_invalid")
    );
    fs::set_permissions(&store, fs::Permissions::from_mode(0o755)).unwrap();
    assert_eq!(
        configured_store(&store),
        Err("fresh_external_store_invalid")
    );
    assert_eq!(fs::metadata(&store).unwrap().mode() & 0o777, 0o755);
}

#[test]
fn native_fresh_whole_user_home_external_store_preserves_originals() {
    let f = Fixture::new();
    provision(&f.0);
    // The preserved source IS the entire simulated user home, not a child of it.
    let anchor = f.0.join("source");
    let destination = f.0.join("destination");
    fs::create_dir_all(anchor.join("Library/Application Support/ATC")).unwrap();
    fs::write(anchor.join("personal-file"), b"untouched").unwrap();
    let store = private_directory(&f.0.join("external-volume-store")).unwrap();
    let before = (snapshot(&anchor), snapshot(&destination));
    let root = configured_store(&store).unwrap();
    let result = prepare_and_select(
        &python(),
        &["-m".into(), "atc.server_main".into()],
        &root,
        &anchor,
        &anchor,
        "operation",
        "transaction",
        true,
    )
    .unwrap();
    let home = PathBuf::from(result["home"].as_str().unwrap());
    assert!(home.starts_with(&store));
    assert!(!home.starts_with(&anchor));
    // Same configuration on a fresh startup resolves the durable selection.
    assert_eq!(
        resolve(&configured_store(&store).unwrap(), &anchor),
        Ok(Some(home))
    );
    assert_eq!(result["agents_paused"], true);
    assert_eq!(result["auto_resume"], false);
    assert_eq!((snapshot(&anchor), snapshot(&destination)), before);
    assert!(!anchor
        .join("Library/Application Support/ATC/fresh-recovery")
        .exists());
    assert!(!store.join(ATTEMPT).exists());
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
