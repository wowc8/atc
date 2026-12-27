//! Native caller for the real offline paused generation, not runtime activation.
use crate::native_adapter::NativeAdapter;
use std::{
    io::Read,
    os::{
        fd::AsRawFd,
        unix::{net::UnixStream, process::CommandExt},
    },
    path::Path,
    process::{Command, Stdio},
    time::{Duration, Instant},
};

fn uuid(value: &str) -> bool {
    value.len() == 36
        && value.bytes().enumerate().all(|(i, b)| {
            if [8, 13, 18, 23].contains(&i) {
                b == b'-'
            } else {
                b.is_ascii_digit() || (b'a'..=b'f').contains(&b)
            }
        })
        && value.as_bytes()[14] == b'4'
        && matches!(value.as_bytes()[19], b'8' | b'9' | b'a' | b'b')
}

pub fn staged_home(
    source: &Path,
    operation: &str,
    transaction: &str,
) -> Result<std::path::PathBuf, &'static str> {
    if !uuid(operation) || !uuid(transaction) {
        return Err("activation_identity_invalid");
    }
    let home = source
        .join(".atc-restore-homes")
        .join(format!("review-{operation}"));
    if home.canonicalize().map_err(|_| "activation_home_invalid")? != home {
        return Err("activation_home_invalid");
    }
    Ok(home)
}

pub fn validate_receipt(
    body: &serde_json::Value,
    home: &Path,
    transaction: &str,
) -> Result<(), &'static str> {
    let candidate = home.with_file_name(format!(
        "{}-normal-{transaction}",
        home.file_name()
            .and_then(|s| s.to_str())
            .ok_or("activation_home_invalid")?
    ));
    if body["version"] != 1
        || body["state"] != "generation_materialized"
        || body["transaction_id"] != transaction
        || body["source_home"].as_str() != home.to_str()
        || body["home"].as_str() != candidate.to_str()
        || body["agents_paused"] != true
        || body["auto_resume"] != false
        || body["runtime_enabled"] != false
    {
        return Err("activation_receipt_invalid");
    }
    Ok(())
}

impl NativeAdapter {
    pub fn materialize_restored_generation(
        &mut self,
        operation: &str,
        transaction: &str,
    ) -> Result<serde_json::Value, &'static str> {
        // Read-only authentication of the production owner; no source fence, shutdown,
        // lease transfer or selected-home change occurs in offline materialization.
        if !uuid(operation) || !uuid(transaction) {
            return Err("activation_identity_invalid");
        }
        crate::maintenance_journal::ensure_clear(
            self.journal.as_ref().ok_or("maintenance_home_invalid")?,
        )?;
        self.preflight()?;
        let source = self
            .journal
            .as_ref()
            .and_then(|p| p.parent())
            .and_then(|p| p.parent())
            .ok_or("maintenance_home_invalid")?;
        let home = staged_home(source, operation, transaction)?;
        let (program, args) = self
            .normal_command
            .as_ref()
            .ok_or("normal_command_missing")?;
        run(program, args, &home, transaction)
    }
}

pub fn run(
    program: &Path,
    args: &[String],
    home: &Path,
    transaction: &str,
) -> Result<serde_json::Value, &'static str> {
    let (mut parent, channel) = UnixStream::pair().map_err(|_| "generation_channel_failed")?;
    parent
        .set_read_timeout(Some(Duration::from_secs(30)))
        .map_err(|_| "generation_channel_failed")?;
    let fd = channel.as_raw_fd();
    let mut command = Command::new(program);
    command
        .args(args)
        .arg("--maintenance-generation-worker")
        .arg(home)
        .arg(transaction)
        .arg(fd.to_string())
        .current_dir(home)
        .process_group(0)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    unsafe {
        command.pre_exec(move || {
            if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let mut child = command.spawn().map_err(|_| "generation_spawn_failed")?;
    drop(channel);
    // One absolute deadline includes transport and exact-child exit. Reading
    // bounded chunks prevents a slow sender from renewing the overall budget.
    let deadline = Instant::now() + Duration::from_secs(30);
    let result = (|| {
        let mut bytes = Vec::new();
        loop {
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                return Err("generation_timeout");
            }
            parent
                .set_read_timeout(Some(remaining))
                .map_err(|_| "generation_channel_failed")?;
            let mut chunk = [0; 4096];
            let count = parent
                .read(&mut chunk)
                .map_err(|_| "generation_channel_failed")?;
            if count == 0 {
                break;
            }
            bytes.extend_from_slice(&chunk[..count]);
            if bytes.len() > 65536 {
                return Err("generation_receipt_too_large");
            }
        }
        loop {
            if let Some(status) = child.try_wait().map_err(|_| "generation_wait_failed")? {
                if !status.success() {
                    return Err("generation_worker_failed");
                }
                break;
            }
            if Instant::now() >= deadline {
                return Err("generation_timeout");
            }
            std::thread::sleep(Duration::from_millis(5));
        }
        let receipt = serde_json::from_slice(&bytes).map_err(|_| "generation_receipt_invalid")?;
        validate_receipt(&receipt, home, transaction)?;
        Ok(receipt)
    })();
    // Only the exact still-unreaped worker anchors signal authority. Interrupted
    // filesystem work leaves the existing persistent blockers, never rollback/delete.
    if child
        .try_wait()
        .map_err(|_| "generation_wait_failed")?
        .is_none()
    {
        let pid = child.id() as i32;
        if unsafe { libc::getpgid(pid) } != pid {
            return Err("generation_group_uncertain");
        }
        if unsafe { libc::kill(-pid, libc::SIGKILL) } != 0 {
            return Err("generation_stop_failed");
        }
        child.wait().map_err(|_| "generation_wait_failed")?;
    }
    let pid = child.id() as i32;
    if unsafe { libc::kill(-pid, 0) } != -1
        || std::io::Error::last_os_error().raw_os_error() != Some(libc::ESRCH)
    {
        return Err("generation_group_not_absent");
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn real_native_selected_worker_materializes_paused_database() {
        let manifest = Path::new(env!("CARGO_MANIFEST_DIR"))
            .canonicalize()
            .unwrap();
        let root = manifest
            .ancestors()
            .find(|p| p.join("scripts/restore_wizard_fixture.py").is_file())
            .unwrap();
        let base = std::env::temp_dir().join(format!(
            "generation-0020-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir(&base).unwrap();
        let base = base.canonicalize().unwrap();
        let script = r#"import asyncio,sys,os,json
from pathlib import Path
from atc.backup import staging
from atc.backup.activation import activation_plan,prepare_activation
from atc.backup.planning import ProjectDecision,RootMapping
sys.path.insert(0,str(Path(sys.argv[2])/'scripts'))
from restore_wizard_fixture import provision
base=Path(sys.argv[1]); archive=asyncio.run(provision(base))
parent=base/'homes';parent.mkdir(mode=0o700)
inv=staging.inspect_staging_archive(archive)
approval=staging.plan_staging(inv,(ProjectDecision('p','map','/local/repo'),ProjectDecision('q','detach')),('/local',),(RootMapping('/old','/local'),))
h=parent/'review-5942d4a8-edea-47b9-8e51-8c8139667dba'
staging.stage_new_home(archive,approval,parent,h.name)
record=prepare_activation(h,activation_plan(h))
print(json.dumps({'home':str(h),'transaction':record['transaction_id'],'program':sys.executable}))
"#;
        let setup = Command::new("python3")
            .args(["-c", script])
            .arg(&base)
            .arg(root)
            .env("PYTHONPATH", root.join("src"))
            .output()
            .unwrap();
        assert!(
            setup.status.success(),
            "{}",
            String::from_utf8_lossy(&setup.stderr)
        );
        let fixture: serde_json::Value = serde_json::from_slice(&setup.stdout).unwrap();
        let home = Path::new(fixture["home"].as_str().unwrap());
        let transaction = fixture["transaction"].as_str().unwrap();
        let before = std::fs::read(home.join("atc.db")).unwrap();
        let receipt = run(
            Path::new(fixture["program"].as_str().unwrap()),
            &["-m".into(), "atc.server_main".into()],
            home,
            transaction,
        )
        .unwrap();
        assert_eq!(receipt["agents_paused"], true);
        assert_eq!(receipt["runtime_enabled"], false);
        assert_eq!(before, std::fs::read(home.join("atc.db")).unwrap());
        let candidate = Path::new(receipt["home"].as_str().unwrap());
        assert!(candidate.join(".atc-staging-incomplete.json").exists());
        assert!(home.join(".atc-activation-pending.json").exists());
        assert!(run(
            Path::new(fixture["program"].as_str().unwrap()),
            &["-m".into(), "atc.server_main".into()],
            home,
            transaction
        )
        .is_err());
        std::fs::remove_dir_all(&base).unwrap();
        assert!(!base.exists());
    }

    #[test]
    fn rejects_client_paths_before_filesystem_access() {
        for id in [
            "../other",
            "/tmp/home",
            "",
            "00000000-0000-0000-0000-000000000000",
        ] {
            assert_eq!(
                staged_home(Path::new("/missing"), id, id).unwrap_err(),
                "activation_identity_invalid"
            );
        }
    }
    #[test]
    fn receipt_cannot_claim_runtime_authority_or_other_transaction() {
        let home = Path::new("/tmp/review");
        let transaction = "00000000-0000-4000-8000-000000000001";
        let receipt = serde_json::json!({"version":1,"state":"generation_materialized","transaction_id":transaction,"source_home":"/tmp/review","home":format!("/tmp/review-normal-{transaction}"),"agents_paused":true,"auto_resume":false,"runtime_enabled":false});
        assert!(validate_receipt(&receipt, home, transaction).is_ok());
        for (key, value) in [
            ("runtime_enabled", serde_json::json!(true)),
            ("auto_resume", serde_json::json!(true)),
            ("agents_paused", serde_json::json!(false)),
            ("transaction_id", serde_json::json!("other")),
            ("home", serde_json::json!("/other")),
        ] {
            let mut changed = receipt.clone();
            changed[key] = value;
            assert!(validate_receipt(&changed, home, transaction).is_err());
        }
    }
}
