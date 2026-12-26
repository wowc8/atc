//! Opt-in real macOS updater fixture. Every override is compiled only into tests.
#[cfg(all(test, target_os = "macos"))]
mod tests {
    use atc_native_maintenance_contract::{
        maintenance::{Backend, Generation, Lifecycle, OwnedBackend, Purpose},
        native_adapter::NativeAdapter,
        owned_child::OwnedChild,
        process_group::OwnedProcessGroup,
    };
    use std::{
        fs,
        io::{Read, Write},
        net::TcpListener,
        os::unix::process::CommandExt,
        path::{Path, PathBuf},
        process::{Command, Stdio},
        sync::{Arc, Mutex},
        thread,
        time::Duration,
    };
    use tauri_plugin_updater::{Update, UpdaterExt};

    fn snapshot(root: &Path) -> std::collections::BTreeMap<PathBuf, Vec<u8>> {
        fn visit(
            root: &Path,
            path: &Path,
            files: &mut std::collections::BTreeMap<PathBuf, Vec<u8>>,
        ) {
            for entry in fs::read_dir(path).unwrap() {
                let path = entry.unwrap().path();
                if path.is_dir() {
                    visit(root, &path, files);
                } else {
                    files.insert(
                        path.strip_prefix(root).unwrap().to_path_buf(),
                        fs::read(path).unwrap(),
                    );
                }
            }
        }
        let mut files = std::collections::BTreeMap::new();
        visit(root, root, &mut files);
        files
    }
    fn checked(command: &mut Command) {
        let output = command.output().unwrap();
        assert!(
            output.status.success(),
            "command failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
    }
    fn bundle(home: &Path) -> PathBuf {
        let app = home.join("Fixture.app");
        fs::create_dir_all(app.join("Contents/MacOS")).unwrap();
        fs::create_dir_all(app.join("Contents/Resources")).unwrap();
        fs::write(app.join("Contents/Resources/data"), b"original").unwrap();
        fs::write(app.join("Contents/Info.plist"), b"<?xml version=\"1.0\"?><plist version=\"1.0\"><dict><key>CFBundleExecutable</key><string>Fixture</string><key>CFBundleIdentifier</key><string>test.atc.signedfixture</string><key>CFBundlePackageType</key><string>APPL</string></dict></plist>").unwrap();
        fs::write(home.join("fixture.c"), b"int main(void) { return 0; }").unwrap();
        checked(
            Command::new("/usr/bin/clang")
                .arg(home.join("fixture.c"))
                .arg("-o")
                .arg(app.join("Contents/MacOS/Fixture")),
        );
        sign_app(&app);
        app
    }
    fn sign_app(app: &Path) {
        checked(
            Command::new("/usr/bin/codesign")
                .args(["--force", "--sign", "-"])
                .arg(app),
        );
        checked(
            Command::new("/usr/bin/codesign")
                .args(["--verify", "--deep", "--strict"])
                .arg(app),
        );
    }
    // Actual TCP interruption; no transport exception is added to production code.
    fn serve(bytes: Vec<u8>, truncate: bool) -> (String, thread::JoinHandle<()>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}/fixture", listener.local_addr().unwrap());
        let worker = thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = [0; 4096];
            stream.read(&mut request).unwrap();
            write!(
                stream,
                "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                bytes.len()
            )
            .unwrap();
            let end = if truncate {
                bytes.len() / 2
            } else {
                bytes.len()
            };
            stream.write_all(&bytes[..end]).unwrap();
        });
        (url, worker)
    }
    fn update(
        app: &tauri::App<tauri::test::MockRuntime>,
        installed: &Path,
        url: &str,
        signature: &str,
    ) -> Update {
        app.updater_builder()
            .executable_path(installed.join("Contents/MacOS/Fixture"))
            .no_proxy()
            .timeout(Duration::from_secs(5))
            .build()
            .unwrap()
            .restore_update(serde_json::json!({"version":"9.0.0", "url":url,"signature":signature}))
            .unwrap()
            .unwrap()
    }

    // PR-safe coverage: public production configuration only, never signing custody.
    #[test]
    fn native_unsigned_rejection_preserves_bundle() {
        let config: serde_json::Value =
            serde_json::from_str(include_str!("../../src-tauri/tauri.conf.json")).unwrap();
        let mut context = tauri::test::mock_context(tauri::test::noop_assets());
        context
            .config_mut()
            .plugins
            .0
            .insert("updater".into(), config["plugins"]["updater"].clone());
        let app = tauri::test::mock_builder()
            .plugin(
                tauri_plugin_updater::Builder::new()
                    .pubkey(config["plugins"]["updater"]["pubkey"].as_str().unwrap())
                    .build(),
            )
            .build(context)
            .unwrap();
        let runtime = tokio::runtime::Runtime::new().unwrap();
        let temp = tempfile::Builder::new()
            .prefix("atc-native-unsigned-")
            .tempdir()
            .unwrap();
        let home = temp.path().canonicalize().unwrap();
        let installed = bundle(&home);
        let original = snapshot(&installed);
        let journal = home.join(".atc/maintenance-intent.json");
        let bytes = b"unsigned disposable updater payload".to_vec();
        for signature in ["", "invalid"] {
            let bad = update(&app, &installed, "http://127.0.0.1:1/unused", signature);
            assert!(bad.verify(&bytes).is_err());
            assert!(bad.install(&bytes).is_err());
            assert_eq!(snapshot(&installed), original);
            assert!(!journal.exists());
        }
        let (url, worker) = serve(bytes, true);
        let interrupted = update(&app, &installed, &url, "invalid");
        assert!(runtime
            .block_on(interrupted.download(|_, _| {}, || {}))
            .is_err());
        worker.join().unwrap();
        assert_eq!(snapshot(&installed), original);
        assert!(!journal.exists());
        drop(temp);
        assert!(!home.exists());
    }

    #[test]
    #[ignore = "explicit existing authorized signing custody required; disposable native app only"]
    fn native_signed_install_health_and_rollback() {
        let custody = PathBuf::from(
            std::env::var_os("ATC_SIGNED_FIXTURE_CUSTODY")
                .expect("explicit custody opt-in required"),
        );
        use std::os::unix::fs::{MetadataExt, PermissionsExt};
        for (name, mode) in [
            ("", 0o700),
            ("updater.key", 0o600),
            ("password", 0o600),
            ("updater.key.pub", 0o600),
        ] {
            let p = custody.join(name);
            let m = fs::symlink_metadata(p).unwrap();
            assert!(!m.file_type().is_symlink());
            assert_eq!(m.uid(), unsafe { libc_uid() });
            assert_eq!(m.permissions().mode() & 0o777, mode);
        }
        let public = fs::read_to_string(custody.join("updater.key.pub")).unwrap();
        let config: serde_json::Value =
            serde_json::from_str(include_str!("../../src-tauri/tauri.conf.json")).unwrap();
        assert_eq!(
            public.trim(),
            config["plugins"]["updater"]["pubkey"].as_str().unwrap()
        );
        let mut context = tauri::test::mock_context(tauri::test::noop_assets());
        context
            .config_mut()
            .plugins
            .0
            .insert("updater".into(), config["plugins"]["updater"].clone());
        let app = tauri::test::mock_builder()
            .plugin(
                tauri_plugin_updater::Builder::new()
                    .pubkey(public.trim())
                    .build(),
            )
            .build(context)
            .unwrap();
        let runtime = tokio::runtime::Runtime::new().unwrap();
        let root = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../..")
            .canonicalize()
            .unwrap();
        for fault in [false, true] {
            let temp = tempfile::Builder::new()
                .prefix("atc-native-signed-")
                .tempdir()
                .unwrap();
            let home = temp.path().canonicalize().unwrap();
            let installed = bundle(&home);
            let original = snapshot(&installed);
            fs::create_dir(home.join("candidate")).unwrap();
            checked(
                Command::new("/usr/bin/ditto")
                    .arg(&installed)
                    .arg(home.join("candidate/Fixture.app")),
            );
            fs::write(
                home.join("candidate/Fixture.app/Contents/Resources/data"),
                b"candidate",
            )
            .unwrap();
            sign_app(&home.join("candidate/Fixture.app"));
            let candidate = snapshot(&home.join("candidate/Fixture.app"));
            let artifact = home.join("candidate.tar.gz");
            checked(
                Command::new("/usr/bin/tar")
                    .arg("-czf")
                    .arg(&artifact)
                    .arg("-C")
                    .arg(home.join("candidate"))
                    .arg("Fixture.app"),
            );
            let signed = Command::new(custody.join("tooling/node_modules/.bin/tauri"))
                .args(["signer", "sign", "--app-version", "9.0.0"])
                .arg(&artifact)
                .env(
                    "TAURI_SIGNING_PRIVATE_KEY_PATH",
                    custody.join("updater.key"),
                )
                .env(
                    "TAURI_SIGNING_PRIVATE_KEY_PASSWORD",
                    fs::read_to_string(custody.join("password")).unwrap(),
                )
                .output()
                .unwrap();
            assert!(
                signed.status.success(),
                "authorized signer failed; diagnostics suppressed"
            );
            let signature = fs::read_to_string(home.join("candidate.tar.gz.sig")).unwrap();
            let bytes = fs::read(&artifact).unwrap();
            let journal = home.join(".atc/maintenance-intent.json");
            // Same pinned native Update API rejects signature and interrupted network before journal/mutation.
            let bad = update(&app, &installed, "http://127.0.0.1:1/unused", "invalid");
            assert!(bad.verify(&bytes).is_err());
            assert!(bad.install(&bytes).is_err());
            let (url, worker) = serve(bytes.clone(), true);
            let interrupted = update(&app, &installed, &url, &signature);
            assert!(runtime
                .block_on(interrupted.download(|_, _| {}, || {}))
                .is_err());
            worker.join().unwrap();
            assert_eq!(
                fs::read(installed.join("Contents/Resources/data")).unwrap(),
                b"original"
            );
            assert!(!journal.exists());
            assert_eq!(snapshot(&installed), original);
            println!("PASS invalid native signature/install + truncated native download: entire bundle unchanged, no journal");
            let (url, worker) = serve(bytes, false);
            let selected = update(&app, &installed, &url, &signature);
            let verified = runtime
                .block_on(selected.download(|_, _| {}, || {}))
                .unwrap();
            worker.join().unwrap();
            selected.verify(&verified).unwrap();
            fs::create_dir_all(home.join(".atc")).unwrap();
            checked(Command::new(std::env::var_os("ATC_FIXTURE_PYTHON").expect("explicit project Python required")).args(["-c","import asyncio,sys; from atc.state.db import run_migrations; asyncio.run(run_migrations(sys.argv[1]))"]).arg(home.join("atc.db")).env("PYTHONPATH",root.join("src")));
            let config = home.join("config.yaml");
            fs::write(&config, b"server:\n  host: 127.0.0.1\n  port: 0\n").unwrap();
            let ledger = Arc::new(Mutex::new(OwnedBackend::default()));
            let generation = ledger.lock().unwrap().reserve().unwrap();
            let mut adapter =
                NativeAdapter::provision_owned_journaled(generation, journal.clone()).unwrap();
            let child = Command::new(
                std::env::var_os("ATC_FIXTURE_PYTHON").expect("explicit project Python required"),
            )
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
            let group = OwnedProcessGroup::capture(child.id()).unwrap();
            let child = Arc::new(Mutex::new(OwnedChild::new(child)));
            assert!(ledger
                .lock()
                .unwrap()
                .attach_process_group(generation, child.clone(), group)
                .is_ok());
            adapter.bind_managed_child(child.clone()).unwrap();
            adapter.bind_runtime_ledger(ledger.clone());
            adapter
                .bind_checkpoint_sources(installed.clone(), config)
                .unwrap();
            let python = Command::new(
                std::env::var_os("ATC_FIXTURE_PYTHON").expect("explicit project Python required"),
            )
            .args(["-c", "import sys; print(sys.executable)"])
            .output()
            .unwrap();
            let script = format!("import sys,os; os.environ['HOME']=os.environ['ATC_HOME']; sys.path.insert(0,{:?}); {}from atc.api.app import main; main()",root.join("src"),if fault { "sys.exit(23) if os.environ['ATC_REPLACEMENT_GENERATION']=='2' else None; " } else { "" });
            adapter
                .bind_normal_command(
                    PathBuf::from(String::from_utf8(python.stdout).unwrap().trim()),
                    vec!["-c".into(), script],
                )
                .unwrap();
            adapter.fence(generation).unwrap();
            let mut lifecycle = Lifecycle::new(generation);
            let result = lifecycle.execute(&mut adapter, Purpose::SignedUpdate, || {
                selected
                    .install(&verified)
                    .map_err(|_| "signed_install_failed")?;
                assert_eq!(snapshot(&installed), candidate);
                assert!(child
                    .lock()
                    .unwrap()
                    .wait_natural(Duration::ZERO)
                    .unwrap()
                    .success());
                Ok(())
            });
            if fault {
                assert!(result.unwrap_err().rolled_back);
                assert_eq!(snapshot(&installed), original);
                assert_eq!(
                    fs::read(installed.join("Contents/Resources/data")).unwrap(),
                    b"original"
                );
            } else {
                assert_eq!(result, Ok(Generation(2)));
            }
            let expected = Generation(if fault { 3 } else { 2 });
            assert_eq!(adapter.current_generation(), expected);
            assert!(ledger.lock().unwrap().owns(expected));
            checked(
                Command::new("/usr/bin/codesign")
                    .args(["--verify", "--deep", "--strict"])
                    .arg(&installed),
            );
            adapter.graceful_quit().unwrap();
            assert!(!journal.exists());
            assert_eq!(adapter.acquire_home_lease(), Ok(()));
            // Prove Quit retained the canonical lease until its sole owner drops.
            let lock = home.parent().unwrap().join(format!(
                ".atc-backend-{}.lock",
                home.file_name().unwrap().to_str().unwrap()
            ));
            let contend = || {
                Command::new(std::env::var_os("ATC_FIXTURE_PYTHON").unwrap())
                    .args(["-c", "import fcntl,sys\nf=open(sys.argv[1],'r+')\ntry:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)\nexcept BlockingIOError:sys.exit(23)"])
                    .arg(&lock)
                    .status()
                    .unwrap()
            };
            assert_eq!(contend().code(), Some(23));
            drop(adapter);
            assert!(contend().success());
            drop(ledger);
            fs::remove_file(lock).unwrap();
            temp.close().unwrap();
            assert!(!home.exists());
            println!("PASS native Update::download/verify/install + Lifecycle/NativeAdapter {} + exact generation + strict codesign + Quit",if fault {"rollback"} else {"health"});
        }
    }
    unsafe fn libc_uid() -> u32 {
        extern "C" {
            fn getuid() -> u32;
        }
        getuid()
    }
}
