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

impl Drop for NativeAdapter {
    fn drop(&mut self) {
        // Never add an unbounded destructor wait or discard an unresolved exact
        // child anchor. Persistent restore blockers remain authoritative on restart.
        if let Some(destination) = self.restored_destination.take() {
            // Explicit stop/recovery must resolve this custody; dropping a caller
            // is never permission to release a live candidate's native lease.
            std::mem::forget(destination);
        }
        if let Some(worker) = self.generation_worker.take() {
            std::mem::forget(worker);
        }
    }
}

impl NativeAdapter {
    /// Status only: retained Rust objects are not proof that a crashed peer can be adopted.
    pub fn restored_recovery_status(&self, startup_error: Option<String>) -> serde_json::Value {
        let parent = self.journal.as_ref().and_then(|path| path.parent());
        let uncertain = parent.is_none_or(|parent| {
            [
                "maintenance-intent.json",
                "restored-source-transaction.json",
            ]
            .iter()
            .any(|name| match std::fs::symlink_metadata(parent.join(name)) {
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => false,
                _ => true,
            })
        });
        let recovery = uncertain || startup_error.is_some() || self.generation_worker.is_some();
        serde_json::json!({
            "state": if recovery { "recovery_required" } else { "no_pending_source_transaction" },
            "recovery_required": recovery,
            "activation_allowed": false, "auto_resume": false,
            "reason": startup_error.unwrap_or_else(|| if recovery {
                "Retained transaction needs explicit custody reconciliation; do not delete blockers or restart agents.".into()
            } else {
                "No pending source transaction detected. Status grants no activation or recovery authority.".into()
            })
        })
    }

    pub(super) fn ensure_generation_cleanup(&self) -> Result<(), &'static str> {
        if self.generation_worker.is_some() {
            return Err("generation_cleanup_pending");
        }
        Ok(())
    }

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
        self.preflight_restored_policy()?;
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
        run(
            program,
            args,
            &home,
            transaction,
            &mut self.generation_worker,
        )
    }
}

pub fn run(
    program: &Path,
    args: &[String],
    home: &Path,
    transaction: &str,
    custody: &mut Option<crate::owned_child::OwnedChild>,
) -> Result<serde_json::Value, &'static str> {
    run_until(
        program,
        args,
        home,
        transaction,
        custody,
        Instant::now() + Duration::from_secs(30),
    )
}

fn run_until(
    program: &Path,
    args: &[String],
    home: &Path,
    transaction: &str,
    custody: &mut Option<crate::owned_child::OwnedChild>,
    deadline: Instant,
) -> Result<serde_json::Value, &'static str> {
    if custody.is_some() {
        return Err("generation_cleanup_pending");
    }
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
    let child = command.spawn().map_err(|_| "generation_spawn_failed")?;
    *custody = Some(crate::owned_child::OwnedChild::new(child));
    let child = custody.as_mut().unwrap();
    drop(channel);
    // Transport, normal exit and cleanup consume the same absolute budget.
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
        let status = child.wait_natural(deadline.saturating_duration_since(Instant::now()))?;
        if !status.success() {
            return Err("generation_worker_failed");
        }
        let receipt = serde_json::from_slice(&bytes).map_err(|_| "generation_receipt_invalid")?;
        validate_receipt(&receipt, home, transaction)?;
        Ok(receipt)
    })();
    finish_cleanup(custody, deadline)?;
    result
}

fn finish_cleanup(
    custody: &mut Option<crate::owned_child::OwnedChild>,
    deadline: Instant,
) -> Result<(), &'static str> {
    // OwnedChild never signals after reaping, retains on observation/kill errors,
    // and polls rather than blocking in wait(). Expired transport leaves zero
    // cleanup budget, not a fresh timeout. Clear only on verified group absence.
    if let Some(child) = custody.as_mut() {
        child.terminate(deadline.saturating_duration_since(Instant::now()))?;
    }
    *custody = None;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn selected_wrapper_exit_with_live_descendant_retains_custody_and_blocks_lifecycle() {
        let mut adapter = NativeAdapter::provision(crate::maintenance::Generation(1)).unwrap();
        // Close the receipt fd before forking: EOF must not conceal a live worker.
        // Descendant self-exits; no signal using the reaped leader is permitted.
        let args = vec!["-c".into(), "eval \"exec $3>&-\"; sleep 2 & exit 0".into()];
        let result = run_until(
            Path::new("/bin/bash"),
            &args,
            &std::env::temp_dir(),
            "unused",
            &mut adapter.generation_worker,
            Instant::now() + Duration::from_millis(100),
        );
        assert!(result.is_err());
        assert!(adapter.generation_worker.is_some());
        assert_eq!(adapter.preflight(), Err("generation_cleanup_pending"));
        assert_eq!(adapter.graceful_quit(), Err("generation_cleanup_pending"));
        assert_eq!(
            adapter.check(crate::maintenance::Generation(1)),
            Err("generation_cleanup_pending")
        );
        assert_eq!(
            run(
                Path::new("/missing"),
                &[],
                Path::new("/missing"),
                "unused",
                &mut adapter.generation_worker
            ),
            Err("generation_cleanup_pending")
        );
        // Observation-only recovery after reap; terminate cannot signal a reused ID.
        finish_cleanup(
            &mut adapter.generation_worker,
            Instant::now() + Duration::from_secs(3),
        )
        .unwrap();
        assert!(adapter.generation_worker.is_none());
    }

    #[test]
    fn inherited_worker_socket_timeout_shares_cleanup_deadline() {
        let mut custody = None;
        let start = Instant::now();
        let result = run_until(
            Path::new("/bin/bash"),
            &["-c".into(), "sleep 2 & exit 0".into()],
            &std::env::temp_dir(),
            "unused",
            &mut custody,
            start + Duration::from_millis(100),
        );
        assert!(result.is_err());
        assert!(start.elapsed() < Duration::from_millis(500));
        // Only the exact test group is eligible for bounded cleanup. Darwin can
        // refuse a vanished zombie's group identity, so retained custody is valid.
        finish_cleanup(&mut custody, Instant::now() + Duration::from_secs(3)).unwrap();
        assert!(custody.is_none());
    }

    #[test]
    fn expired_cleanup_budget_does_not_start_a_new_wait_budget() {
        let child = Command::new("/bin/sh")
            .args(["-c", "exec sleep 30"])
            .process_group(0)
            .spawn()
            .unwrap();
        let mut custody = Some(crate::owned_child::OwnedChild::new(child));
        let start = Instant::now();
        let result = finish_cleanup(&mut custody, start - Duration::from_secs(1));
        let elapsed = start.elapsed();
        // Zero budget can leave SIGKILL pending. A second terminate would signal
        // again, not just observe; Darwin can reject that with EPERM during exit.
        // Reap the exact fixture child without signaling before final cleanup.
        if let Some(child) = custody.as_mut() {
            use std::os::unix::process::ExitStatusExt;
            let status = child.wait_natural(Duration::from_secs(2)).unwrap();
            assert_eq!(status.signal(), Some(libc::SIGKILL));
        }
        finish_cleanup(&mut custody, Instant::now()).unwrap();
        assert!(elapsed < Duration::from_millis(250));
        assert!(matches!(result, Ok(()) | Err("owned_child_exit_timeout")));
        assert!(custody.is_none());
    }

    #[test]
    fn expired_cleanup_retains_custody_until_unreaped_group_member_is_collected() {
        let leader = Command::new("/bin/sleep")
            .arg("30")
            .process_group(0)
            .spawn()
            .unwrap();
        // A separately owned zombie deterministically prevents group absence;
        // no orphan/init timing or second terminating signal is needed.
        let member = Command::new("/bin/sh")
            .args(["-c", "exit 0"])
            .process_group(leader.id() as i32)
            .spawn()
            .unwrap();
        let mut member = crate::owned_child::OwnedChild::new(member);
        let mut custody = Some(crate::owned_child::OwnedChild::new(leader));
        let deadline = Instant::now() + Duration::from_secs(2);
        while !member.exited_without_reaping().unwrap() {
            assert!(Instant::now() < deadline);
            std::thread::sleep(Duration::from_millis(5));
        }
        let start = Instant::now();
        let result = finish_cleanup(&mut custody, start - Duration::from_secs(1));
        let elapsed = start.elapsed();
        let retained = custody.is_some();
        let leader_exit = custody
            .as_mut()
            .unwrap()
            .wait_natural(Duration::from_secs(2));
        // Collect the separate member even if the assertions below regress.
        let member_exit = member.wait_natural(Duration::from_secs(2));
        finish_cleanup(&mut custody, Instant::now()).unwrap();
        assert_eq!(result, Err("owned_child_exit_timeout"));
        assert!(elapsed < Duration::from_millis(250));
        assert!(retained);
        assert_eq!(leader_exit, Err("owned_child_group_survived_natural_exit"));
        assert!(member_exit.unwrap().success());
        assert!(custody.is_none());
    }

    #[test]
    fn uncertain_group_cleanup_retains_exact_child() {
        // Deliberately no private group: cleanup must refuse signal authority.
        let child = Command::new("/bin/sh")
            .args(["-c", "sleep 0.1"])
            .spawn()
            .unwrap();
        let mut custody = Some(crate::owned_child::OwnedChild::new(child));
        assert_eq!(
            finish_cleanup(&mut custody, Instant::now()),
            Err("owned_child_group_uncertain")
        );
        assert!(custody.is_some());
        custody
            .as_mut()
            .unwrap()
            .wait_natural(Duration::from_secs(2))
            .unwrap();
        finish_cleanup(&mut custody, Instant::now()).unwrap();
        assert!(custody.is_none());
    }

    #[test]
    fn recovery_status_never_grants_activation_or_clears_lost_custody() {
        let base = std::env::temp_dir().join(format!("atc-recovery-status-{}", std::process::id()));
        std::fs::create_dir_all(base.join(".atc")).unwrap();
        let base = base.canonicalize().unwrap();
        let adapter = NativeAdapter::provision_owned_journaled(
            crate::maintenance::Generation(1),
            base.join(".atc/maintenance-intent.json"),
        )
        .unwrap();
        let clear = adapter.restored_recovery_status(None);
        assert_eq!(clear["recovery_required"], false);
        assert_eq!(clear["activation_allowed"], false);
        let pending = base.join(".atc/restored-source-transaction.json");
        std::fs::write(&pending, b"partial and untrusted").unwrap();
        let blocked = adapter.restored_recovery_status(None);
        assert_eq!(blocked["recovery_required"], true);
        assert_eq!(blocked["auto_resume"], false);
        assert_eq!(std::fs::read(&pending).unwrap(), b"partial and untrusted");
        std::fs::remove_file(&pending).unwrap();
        std::os::unix::fs::symlink(base.join("absent"), &pending).unwrap();
        assert_eq!(
            adapter.restored_recovery_status(None)["recovery_required"],
            true
        );
        std::fs::remove_file(&pending).unwrap();
        assert_eq!(
            adapter.restored_recovery_status(Some("lost peer".into()))["recovery_required"],
            true
        );
        drop(adapter);
        std::fs::remove_dir_all(base).unwrap();
    }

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
        let mut custody = None;
        let receipt = run(
            Path::new(fixture["program"].as_str().unwrap()),
            &["-m".into(), "atc.server_main".into()],
            home,
            transaction,
            &mut custody,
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
            transaction,
            &mut custody,
        )
        .is_err());
        assert!(custody.is_none());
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
