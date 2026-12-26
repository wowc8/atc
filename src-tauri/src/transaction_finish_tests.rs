use super::*;
use crate::maintenance::{Lifecycle, Phase};
use std::{
    fs,
    process::{Command, Stdio},
};

#[test]
fn actual_execute_success_and_stopped_candidate_rollback() {
    for fault in [false, true] {
        let home = std::env::temp_dir().join(format!("atc-finish-{}-{fault}", std::process::id()));
        fs::create_dir(&home).unwrap();
        let home = home.canonicalize().unwrap();
        fs::create_dir(home.join(".atc")).unwrap();
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../..")
            .canonicalize()
            .unwrap();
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
            Ok(())
        });
        let output = child.wait_with_output().unwrap();
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        let generation = if fault {
            assert_eq!(result.unwrap_err().rolled_back, true);
            assert_eq!(lifecycle.phase(), Phase::RolledBack);
            assert_eq!(fs::read(&payload).unwrap(), b"exact old executable\0bytes");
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
