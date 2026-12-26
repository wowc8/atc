use super::*;
use crate::maintenance::{Lifecycle, Phase};
use std::os::unix::process::CommandExt;
use std::{
    fs,
    process::{Command, Stdio},
};

#[test]
fn signed_update_cannot_complete_as_restricted_restore_review() {
    let mut adapter = NativeAdapter::provision(Generation(7)).unwrap();
    assert_eq!(
        adapter.finish(Generation(8), Purpose::SignedUpdate),
        Err("normal_update_restart_not_bound")
    );
    assert!(adapter.candidate.is_none());
    assert!(adapter.journal.is_none());
}

#[test]
fn actual_execute_success_and_stopped_candidate_rollback() {
    for (fault, bundled, install_fault) in [
        (false, false, false),
        (true, false, false),
        (true, true, false),
        (true, true, true),
    ] {
        let bundle_resource = "Contents/Resources/data";
        let home = std::env::temp_dir().join(format!(
            "atc-finish-{}-{fault}-{bundled}",
            std::process::id()
        ));
        fs::create_dir(&home).unwrap();
        let home = home.canonicalize().unwrap();
        let bundle = home.join("Fixture.app");
        if bundled {
            fs::create_dir_all(bundle.join("Contents/MacOS")).unwrap();
            fs::create_dir_all(bundle.join("Contents/Resources")).unwrap();
            fs::write(bundle.join(bundle_resource), b"original signed resource").unwrap();
            fs::write(bundle.join("Contents/Info.plist"), b"<?xml version=\"1.0\"?><plist version=\"1.0\"><dict><key>CFBundleExecutable</key><string>Fixture</string><key>CFBundleIdentifier</key><string>test.atc.fixture</string><key>CFBundlePackageType</key><string>APPL</string></dict></plist>").unwrap();
            let c = home.join("fixture.c");
            fs::write(&c, b"int main(void) { return 0; }").unwrap();
            assert!(Command::new("/usr/bin/clang")
                .arg(&c)
                .arg("-o")
                .arg(bundle.join("Contents/MacOS/Fixture"))
                .status()
                .unwrap()
                .success());
            // Synthetic ad-hoc only; NOT Developer ID/distribution trust.
            assert!(Command::new("/usr/bin/codesign")
                .args(["--force", "--sign", "-"])
                .arg(&bundle)
                .status()
                .unwrap()
                .success());
            assert!(Command::new("/usr/bin/codesign")
                .args(["--verify", "--deep", "--strict"])
                .arg(&bundle)
                .status()
                .unwrap()
                .success());
        }
        fs::create_dir(home.join(".atc")).unwrap();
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
        let setup = Command::new("python3").args(["-c","import asyncio,sys; from atc.state.db import run_migrations; asyncio.run(run_migrations(sys.argv[1]))"]).arg(home.join("atc.db")).env("PYTHONPATH",root.join("src")).output().unwrap();
        assert!(
            setup.status.success(),
            "{}",
            String::from_utf8_lossy(&setup.stderr)
        );
        let payload = home.join("sidecar");
        let config = home.join("config.yaml");
        fs::write(&payload, b"exact old executable\0bytes").unwrap();
        fs::write(&config, b"exact old config\n").unwrap();

        let mut adapter = NativeAdapter::provision_owned_journaled(
            Generation(7),
            home.join(".atc/maintenance-intent.json"),
        )
        .unwrap();
        adapter
            .bind_checkpoint_sources(payload.clone(), config.clone())
            .unwrap();
        let python = Command::new("python3")
            .args(["-c", "import sys; print(sys.executable)"])
            .output()
            .unwrap();
        let program = std::path::PathBuf::from(String::from_utf8(python.stdout).unwrap().trim());
        // Actual restricted app; fault changes only first-generation readiness,
        // leaving its real lifespan and stop acknowledgement intact.
        let script = format!(
            r#"import sys,socket,json,runpy
sys.path.insert(0,{:?})
class FaultSocket(socket.socket):
 def sendall(self,data,*args):
  if data.startswith(b'{{'):
   obj=json.loads(data)
   if {} and obj.get('native_generation')==8: obj['ready']=False
   data=json.dumps(obj).encode()+b'\n'
  return super().sendall(data,*args)
socket.socket=FaultSocket
runpy.run_module('atc.core.paused_candidate',run_name='__main__')
"#,
            root.join("src").to_str().unwrap(),
            if fault { "True" } else { "False" }
        );
        adapter
            .bind_candidate_command(program, vec!["-c".into(), script])
            .unwrap();
        let child = Command::new("python3")
            .process_group(0)
            .arg(root.join("tests/fixtures/managed_transfer_child.py"))
            .env("PYTHONPATH", root.join("src"))
            .env("ATC_HOME", &home)
            .env("ATC_MAINTENANCE_SOCKET", adapter.owned_path().unwrap())
            .env("ATC_MAINTENANCE_OWNER", "7")
            .env("FIXTURE_MODE", "transaction")
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        // Establish real backend startup before Lifecycle reserves intent.
        let child = std::sync::Arc::new(std::sync::Mutex::new(
            crate::owned_child::OwnedChild::new(child),
        ));
        adapter.bind_managed_child(child.clone()).unwrap();
        adapter.fence(Generation(7)).unwrap();
        let mut lifecycle = Lifecycle::new(Generation(7));
        if bundled {
            // Select the synthetic native source before execution (test-only binding).
            adapter.checkpoint_sources.as_mut().unwrap().0 = bundle.clone();
        }
        let purpose = if install_fault {
            Purpose::SignedUpdate
        } else {
            Purpose::RestoreActivation
        };
        let result = lifecycle.execute(&mut adapter,purpose,|| {
            if bundled { fs::write(bundle.join(bundle_resource), b"mutated resource bytes!!").unwrap(); }
            fs::write(&payload,b"replacement payload").unwrap();
            fs::write(&config,b"replacement config").unwrap();
            let database = home.join("atc.db");
            let saved = home.join(".atc/native-checkpoint/database");
            assert_eq!(fs::read(&database).unwrap(),fs::read(&saved).unwrap());
            if fault {
                let mutation = Command::new("python3").args(["-c", "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute(\"PRAGMA application_id=123\"); c.commit(); c.close()"]).arg(&database).output().unwrap();
                assert!(mutation.status.success());
            }
            if install_fault { Err("signed_install_failed") } else { Ok(()) }
        });
        assert!(child
            .lock()
            .unwrap()
            .wait_natural(Duration::from_secs(2))
            .unwrap()
            .success());
        let generation = if fault {
            assert_eq!(result.unwrap_err().rolled_back, true);
            assert_eq!(lifecycle.phase(), Phase::RolledBack);
            if bundled {
                assert_eq!(
                    fs::read(bundle.join(bundle_resource)).unwrap(),
                    b"original signed resource"
                );
                assert!(Command::new("/usr/bin/codesign")
                    .args(["--verify", "--deep", "--strict"])
                    .arg(&bundle)
                    .status()
                    .unwrap()
                    .success());
                assert!(bundle.with_extension("atc-restore-pending").exists());
            } else {
                assert_eq!(fs::read(&payload).unwrap(), b"exact old executable\0bytes");
            }
            assert_eq!(fs::read(&config).unwrap(), b"exact old config\n");
            assert_eq!(
                fs::read(home.join("atc.db")).unwrap(),
                fs::read(home.join(".atc/native-checkpoint/database")).unwrap()
            );
            Generation(9)
        } else {
            assert_eq!(result.unwrap(), Generation(8));
            assert_eq!(lifecycle.phase(), Phase::Complete);
            Generation(8)
        };
        assert_eq!(adapter.acquire_home_lease(), Ok(()));
        adapter
            .candidate
            .as_mut()
            .unwrap()
            .validate_alive(generation)
            .unwrap();
        let state: serde_json::Value =
            serde_json::from_slice(&fs::read(home.join(".atc/transaction-state.json")).unwrap())
                .unwrap();
        assert_eq!(state["phase"], "finished_restricted_review_owned");
        assert!(crate::maintenance_journal::ensure_clear(
            &home.join(".atc/maintenance-intent.json")
        )
        .is_err());
        assert!(home.join(".atc-review.json").is_file());
        adapter.stop_candidate(generation).unwrap();
        assert!(adapter
            .finish(generation, Purpose::RestoreActivation)
            .is_err());
        drop(adapter);
        fs::remove_dir_all(&home).unwrap();
        fs::remove_file(home.parent().unwrap().join(format!(
            ".atc-backend-{}.lock",
            home.file_name().unwrap().to_str().unwrap()
        )))
        .unwrap();
    }
}

#[test]
fn checkpoint_corruption_refuses_before_first_restore_write() {
    for case in [
        "protocol_version",
        "purpose",
        "generation",
        "mode",
        "activation_allowed",
        "scope",
        "home",
        "transaction",
        "entries",
        "unknown",
        "payload",
        "config.yaml",
        "database",
        "missing_database",
        "symlink",
        "filesystem_failure",
    ] {
        let fault = true;
        let home = std::env::temp_dir().join(format!(
            "atc-checkpoint-negative-{}-{case}",
            std::process::id()
        ));
        fs::create_dir(&home).unwrap();
        let home = home.canonicalize().unwrap();
        fs::create_dir(home.join(".atc")).unwrap();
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
        let setup = Command::new("python3").args(["-c","import asyncio,sys; from atc.state.db import run_migrations; asyncio.run(run_migrations(sys.argv[1]))"]).arg(home.join("atc.db")).env("PYTHONPATH",root.join("src")).output().unwrap();
        assert!(
            setup.status.success(),
            "{}",
            String::from_utf8_lossy(&setup.stderr)
        );
        let payload = home.join("sidecar");
        let config = home.join("config.yaml");
        fs::write(&payload, b"exact old executable\0bytes").unwrap();
        fs::write(&config, b"exact old config\n").unwrap();

        let mut adapter = NativeAdapter::provision_owned_journaled(
            Generation(7),
            home.join(".atc/maintenance-intent.json"),
        )
        .unwrap();
        adapter
            .bind_checkpoint_sources(payload.clone(), config.clone())
            .unwrap();
        let python = Command::new("python3")
            .args(["-c", "import sys; print(sys.executable)"])
            .output()
            .unwrap();
        let program = std::path::PathBuf::from(String::from_utf8(python.stdout).unwrap().trim());
        // Actual restricted app; fault changes only first-generation readiness,
        // leaving its real lifespan and stop acknowledgement intact.
        let script = format!(
            r#"import sys,socket,json,runpy
sys.path.insert(0,{:?})
class FaultSocket(socket.socket):
 def sendall(self,data,*args):
  if data.startswith(b'{{'):
   obj=json.loads(data)
   if {} and obj.get('native_generation')==8: obj['ready']=False
   data=json.dumps(obj).encode()+b'\n'
  return super().sendall(data,*args)
socket.socket=FaultSocket
runpy.run_module('atc.core.paused_candidate',run_name='__main__')
"#,
            root.join("src").to_str().unwrap(),
            if fault { "True" } else { "False" }
        );
        adapter
            .bind_candidate_command(program, vec!["-c".into(), script])
            .unwrap();
        let child = Command::new("python3")
            .process_group(0)
            .arg(root.join("tests/fixtures/managed_transfer_child.py"))
            .env("PYTHONPATH", root.join("src"))
            .env("ATC_HOME", &home)
            .env("ATC_MAINTENANCE_SOCKET", adapter.owned_path().unwrap())
            .env("ATC_MAINTENANCE_OWNER", "7")
            .env("FIXTURE_MODE", "transaction")
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        // Establish real backend startup before Lifecycle reserves intent.
        let child = std::sync::Arc::new(std::sync::Mutex::new(
            crate::owned_child::OwnedChild::new(child),
        ));
        adapter.bind_managed_child(child.clone()).unwrap();
        adapter.fence(Generation(7)).unwrap();
        let mut lifecycle = Lifecycle::new(Generation(7));
        let result = lifecycle.execute(&mut adapter,Purpose::RestoreActivation,|| {
            fs::write(&payload,b"replacement payload").unwrap();
            fs::write(&config,b"replacement config").unwrap();
            let database = home.join("atc.db");
            let saved = home.join(".atc/native-checkpoint/database");
            assert_eq!(fs::read(&database).unwrap(),fs::read(&saved).unwrap());
            // Deliberate byte damage is restored before rollback's real review startup.
            if fault {
                let mutation = Command::new("python3").args(["-c", "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute(\"PRAGMA application_id=123\"); c.commit(); c.close()"]).arg(&database).output().unwrap();
                assert!(mutation.status.success());
            }
            let saved=home.join(".atc/native-checkpoint");
            if ["payload", "config.yaml", "database"].contains(&case) {
                let path=saved.join(case); let mut bytes=fs::read(&path).unwrap(); bytes[0]^=1; fs::write(path,bytes).unwrap();
            } else if case=="missing_database" { fs::remove_file(saved.join("database")).unwrap();
            } else if case=="filesystem_failure" { fs::write(config.with_extension("atc-restore-pending"),b"occupied").unwrap();
            } else if case=="symlink" { fs::remove_file(saved.join("payload")).unwrap(); std::os::unix::fs::symlink(&payload,saved.join("payload")).unwrap();
            } else {
                let path=saved.join("complete.json"); let mut m:serde_json::Value=serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
                m[case]=serde_json::json!("foreign-checkpoint"); fs::write(path,m.to_string()).unwrap();
            }
            Ok(())
        });
        assert!(child
            .lock()
            .unwrap()
            .wait_natural(Duration::from_secs(2))
            .unwrap()
            .success());
        let failure = result.unwrap_err();
        assert!(!failure.rolled_back, "{case}: {failure:?}");
        assert_eq!(
            failure.reason,
            if case == "filesystem_failure" {
                "transaction_restore_uncertain"
            } else {
                "rollback_checkpoint_invalid"
            },
            "{case}"
        );
        assert_eq!(lifecycle.phase(), Phase::Blocked);
        assert_eq!(
            fs::read(&payload).unwrap(),
            b"replacement payload",
            "{case}"
        );
        assert_eq!(fs::read(&config).unwrap(), b"replacement config", "{case}");
        assert!(adapter.candidate.is_none());
        assert_eq!(adapter.acquire_home_lease(), Ok(()));
        assert!(home.join(".atc/maintenance-intent.json").exists());
        drop(adapter);
        fs::remove_dir_all(&home).unwrap();
        fs::remove_file(home.parent().unwrap().join(format!(
            ".atc-backend-{}.lock",
            home.file_name().unwrap().to_str().unwrap()
        )))
        .unwrap();
    }
}
