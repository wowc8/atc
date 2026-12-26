#[cfg(test)]
mod tests {
    use super::*;
    use std::process::Command;
    #[test]
    fn real_review_http_preserves_both_homes_and_rejects_changed_stage() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../..")
            .canonicalize()
            .unwrap();
        let base = std::env::temp_dir().join(format!("activation-{}", std::process::id()));
        std::fs::create_dir_all(&base).unwrap();
        let base = base.canonicalize().unwrap();
        let source = base.join("source");
        let home = base.join("staged");
        std::fs::create_dir_all(&source).unwrap();
        std::fs::create_dir_all(&home).unwrap();
        std::fs::write(source.join("atc.db"), b"untouched source sentinel").unwrap();
        let script = r#"import asyncio,sys,json,hashlib,uuid
from pathlib import Path
from atc.state.db import run_migrations
h=Path(sys.argv[1]);asyncio.run(run_migrations(str(h/'atc.db')))
(h/'source.db').write_bytes((h/'atc.db').read_bytes())
(h/'mapping-audit.json').write_text('{}')
(h/'.atc-review.json').write_text(json.dumps(dict(version=1,mode='review',instance_id=str(uuid.uuid4()),generation=str(uuid.uuid4()))))
(h/'activation-receipt.json').write_text(json.dumps(dict(version=1,files={n:hashlib.sha256((h/n).read_bytes()).hexdigest() for n in ['source.db','atc.db','mapping-audit.json','.atc-review.json']})))
"#;
        let setup = Command::new("python3")
            .args(["-c", script])
            .arg(&home)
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
        let args = vec!["-m".into(), "atc.core.paused_candidate".into()];
        let before = std::fs::read(home.join("atc.db")).unwrap();
        let marker = std::fs::read(home.join(".atc-review.json")).unwrap();
        let mut session =
            ReviewSession::open(&program, &args, &source, &home, Generation(2)).unwrap();
        assert!(session.inventory().unwrap().contains("activation_allowed"));
        assert!(ReviewSession::open(&program, &args, &source, &home, Generation(3)).is_err());
        drop(session);
        assert_eq!(before, std::fs::read(home.join("atc.db")).unwrap());
        assert_eq!(
            marker,
            std::fs::read(home.join(".atc-review.json")).unwrap()
        );
        assert_eq!(std::fs::read(source.join("atc.db")).unwrap(), source_bytes);
        std::fs::write(home.join("mapping-audit.json"), b"changed").unwrap();
        assert!(matches!(
            ReviewSession::open(&program, &args, &source, &home, Generation(4)),
            Err("review_artifact_changed")
        ));
        std::fs::remove_dir_all(base).unwrap();
    }
}
