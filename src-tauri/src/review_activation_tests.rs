#[cfg(test)]
mod tests {
    use super::*;
    use std::process::Command;
    #[test]
    fn real_review_http_preserves_both_homes_and_rejects_changed_stage() {
        // This module is compiled by both src-tauri/ and tests/native-maintenance/.
        // Anchor discovery to the compiling manifest, never the process cwd or an
        // installed Python package, and validate the fixture's source inputs.
        let manifest = Path::new(env!("CARGO_MANIFEST_DIR"))
            .canonicalize()
            .expect("compiling manifest directory must exist");
        let root = manifest
            .ancestors()
            .find(|candidate| {
                candidate.join("src/atc/backup/staging.py").is_file()
                    && candidate
                        .join("scripts/restore_wizard_fixture.py")
                        .is_file()
                    && candidate.join("src-tauri/Cargo.toml").is_file()
                    && candidate
                        .join("tests/native-maintenance/Cargo.toml")
                        .is_file()
            })
            .expect("manifest must be inside an ATC source root with review fixtures")
            .to_path_buf();
        let base = std::env::temp_dir().join(format!("activation-{}", std::process::id()));
        std::fs::create_dir_all(&base).unwrap();
        let base = base.canonicalize().unwrap();
        let source = base.join("source");
        let home = base.join("staged");
        std::fs::create_dir_all(&source).unwrap();
        std::fs::create_dir_all(&home).unwrap();
        std::fs::write(source.join("atc.db"), b"untouched source sentinel").unwrap();
        let script = r#"import asyncio,sys,sqlite3
from pathlib import Path
from atc.backup import staging
from atc.backup.planning import ProjectDecision,RootMapping
sys.path.insert(0,sys.argv[2]+'/scripts')
from restore_wizard_fixture import provision
h=Path(sys.argv[1]); h.rmdir()
f=h.parent/'archive-fixture';f.mkdir()
archive=asyncio.run(provision(f))
inv=staging.inspect_staging_archive(archive)
approval=staging.plan_staging(inv,(ProjectDecision('p','map','/local/repo'),ProjectDecision('q','detach')),('/local',),(RootMapping('/old','/local'),))
staging.stage_new_home(archive,approval,h.parent,h.name)
with sqlite3.connect(h/'atc.db') as db:
 assert db.execute("select repo_path from projects where id='p'").fetchone()==('/local/repo',)
"#;
        let setup = Command::new("python3")
            .args(["-c", script])
            .arg(&home)
            .arg(&root)
            .env("PYTHONPATH", root.join("src"))
            .output()
            .unwrap();
        assert!(
            setup.status.success(),
            "{}",
            String::from_utf8_lossy(&setup.stderr)
        );
        let source_bytes = std::fs::read(home.join("source.db")).unwrap();
        std::fs::write(source.join("atc.db"), &source_bytes).unwrap();
        let python = Command::new("python3")
            .args(["-c", "import sys;print(sys.executable)"])
            .output()
            .unwrap();
        let program = std::path::PathBuf::from(String::from_utf8(python.stdout).unwrap().trim());
        let (program, args) = match std::env::var_os("ATC_TEST_SIDECAR") {
            Some(binary) => (
                std::path::PathBuf::from(binary),
                vec!["--maintenance-review-worker".into()],
            ),
            None => (
                program,
                vec!["-m".into(), "atc.core.paused_candidate".into()],
            ),
        };
        let before = std::fs::read(home.join("atc.db")).unwrap();
        let marker = std::fs::read(home.join(".atc-review.json")).unwrap();
        let mut session =
            ReviewSession::open(&program, &args, &source, &home, Generation(2)).unwrap();
        let probe = || {
            Command::new("python3").args(["-c", "import fcntl,sys; f=open(sys.argv[1],'a'); fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)"]).arg(base.join(".atc-backend-staged.lock")).status().unwrap().success()
        };
        assert!(!probe(), "competing process acquired active destination");
        let inventory = session.inventory().unwrap();
        let decoded = serde_json::to_value(inventory).unwrap();
        assert_eq!(decoded["activation_allowed"], false);
        assert_eq!(decoded["schema"], "supported_exact_schema");
        assert!(decoded["projects"].is_array());
        assert!(decoded["context"].is_array());
        assert!(!decoded.to_string().contains("HTTP/1.1"));
        assert!(!decoded.to_string().contains("http_capability"));
        assert!(ReviewSession::open(&program, &args, &source, &home, Generation(3)).is_err());
        session.close().unwrap();
        drop(session);
        assert!(probe(), "destination remained locked after verified close");
        assert_eq!(before, std::fs::read(home.join("atc.db")).unwrap());
        assert_eq!(
            marker,
            std::fs::read(home.join(".atc-review.json")).unwrap()
        );
        assert_eq!(std::fs::read(source.join("atc.db")).unwrap(), source_bytes);
        let mut reopened =
            ReviewSession::open(&program, &args, &source, &home, Generation(4)).unwrap();
        assert!(!reopened.inventory().unwrap().activation_allowed);
        reopened.close().unwrap();
        drop(reopened);
        assert!(probe(), "destination remained locked after reopen/close");
        assert_eq!(before, std::fs::read(home.join("atc.db")).unwrap());
        assert_eq!(
            marker,
            std::fs::read(home.join(".atc-review.json")).unwrap()
        );
        std::fs::write(home.join("mapping-audit.json"), b"changed").unwrap();
        assert!(matches!(
            ReviewSession::open(&program, &args, &source, &home, Generation(4)),
            Err("review_artifact_changed")
        ));
        std::fs::remove_dir_all(base).unwrap();
    }
}
