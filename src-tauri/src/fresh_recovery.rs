//! Explicit fresh-home selection; never grants custody over either old runtime.
use serde_json::{json, Value};
use std::{
    fs,
    io::{Read, Write},
    os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
    process::{Command, Stdio},
};

const SELECTION: &str = "selected-fresh-home.json";
const ATTEMPT: &str = "fresh-preparation-attempt.json";
const WORKER_DEADLINE: std::time::Duration = std::time::Duration::from_secs(120);

#[cfg(test)]
#[path = "fresh_recovery_tests.rs"]
mod tests;

fn read(path: &Path) -> Result<Value, &'static str> {
    let mut file = fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .map_err(|_| "fresh_selection_evidence_invalid")?;
    if !file
        .metadata()
        .map_err(|_| "fresh_selection_evidence_invalid")?
        .is_file()
    {
        return Err("fresh_selection_evidence_invalid");
    }
    let mut bytes = Vec::new();
    Read::by_ref(&mut file)
        .take(65537)
        .read_to_end(&mut bytes)
        .map_err(|_| "fresh_selection_evidence_invalid")?;
    if bytes.len() > 65536 {
        return Err("fresh_selection_evidence_invalid");
    }
    serde_json::from_slice(&bytes).map_err(|_| "fresh_selection_evidence_invalid")
}

/// Operator-provisioned durable storage. Validation is read-only: never create,
/// chmod, canonicalize an alias into acceptance, or fall back to app-data on error.
/// The same configured path must be supplied on preparation, relaunch and startup.
/// Disjointness from BOTH originals is still enforced before worker publication.
pub fn configured_store(path: &Path) -> Result<PathBuf, &'static str> {
    let metadata = fs::symlink_metadata(path).map_err(|_| "fresh_external_store_invalid")?;
    if !path.is_absolute()
        || !metadata.is_dir()
        || metadata.uid() != unsafe { libc::geteuid() }
        || metadata.mode() & 0o077 != 0
        || path.canonicalize().ok().as_deref() != Some(path)
    {
        return Err("fresh_external_store_invalid");
    }
    Ok(path.to_path_buf())
}

/// Native launch preference, separate from backend config and original routing.
/// Write-once: no implicit switching, migration, or adoption of unknown entries.
pub fn save_store_config(
    config: &Path,
    store: &Path,
    anchor: &Path,
    confirmed: bool,
) -> Result<(), &'static str> {
    if !confirmed {
        return Err("explicit_confirmation_required");
    }
    let store = configured_store(store)?;
    if fs::read_dir(&store)
        .map_err(|_| "fresh_external_store_invalid")?
        .next()
        .is_some()
    {
        return Err("fresh_store_must_be_empty_no_migration");
    }
    let metadata = fs::metadata(&store).map_err(|_| "fresh_external_store_invalid")?;
    let mut file = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW)
        .open(config.join("fresh-store.json"))
        .map_err(|_| "fresh_store_config_exists_or_invalid")?;
    file.write_all(
        &serde_json::to_vec(&json!({"version":1,"store":store,"anchor":anchor,
        "device":metadata.dev(),"inode":metadata.ino()}))
        .unwrap(),
    )
    .and_then(|_| file.sync_all())
    .map_err(|_| "fresh_store_config_publish_uncertain")?;
    fs::File::open(config)
        .and_then(|f| f.sync_all())
        .map_err(|_| "fresh_store_config_publish_uncertain")
}

pub fn load_store_config(config: &Path, anchor: &Path) -> Result<Option<PathBuf>, &'static str> {
    match fs::symlink_metadata(config) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Ok(_) => {
            configured_store(config).map_err(|_| "fresh_store_config_invalid")?;
        }
        Err(_) => return Err("fresh_store_config_invalid"),
    }
    let path = config.join("fresh-store.json");
    match fs::symlink_metadata(&path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Ok(meta)
            if meta.is_file()
                && meta.uid() == unsafe { libc::geteuid() }
                && meta.mode() & 0o077 == 0 =>
        {
            ()
        }
        _ => return Err("fresh_store_config_invalid"),
    }
    configured_store(config).map_err(|_| "fresh_store_config_invalid")?;
    let record = read(&path)?;
    if record["version"] != 1 || record["anchor"].as_str() != anchor.to_str() {
        return Err("fresh_store_config_invalid");
    }
    let store = configured_store(Path::new(
        record["store"]
            .as_str()
            .ok_or("fresh_store_config_invalid")?,
    ))?;
    let meta = fs::metadata(&store).map_err(|_| "fresh_store_config_invalid")?;
    if record["device"].as_u64() != Some(meta.dev()) || record["inode"].as_u64() != Some(meta.ino())
    {
        return Err("fresh_store_config_identity_changed");
    }
    Ok(Some(store))
}

/// Shared explicit configuration resolver, evaluated before any default-store writes.
pub fn launch_store(
    config: &Path,
    anchor: &Path,
    environment: Option<&Path>,
) -> Result<Option<PathBuf>, &'static str> {
    if let Some(saved) = load_store_config(config, anchor)? {
        if environment.is_some_and(|path| path != saved) {
            return Err("fresh_store_config_environment_conflict");
        }
        return Ok(Some(saved));
    }
    environment.map(configured_store).transpose()
}

/// A selected data-only recovery is a separate home namespace, not authority to
/// ignore original-home blockers. Providers/config discovery must not use the
/// preserved user's HOME. Never change the desktop anchor or ordinary launches.
pub fn isolate_selected_runtime(command: &mut Command, selected: Option<&Path>, home: &Path) {
    if selected.is_some() {
        command.env("HOME", home);
    }
}

pub fn private_directory(path: &Path) -> Result<PathBuf, &'static str> {
    match fs::DirBuilder::new().mode(0o700).create(path) {
        Ok(()) => (),
        Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => (),
        Err(_) => return Err("fresh_selection_directory_invalid"),
    }
    let metadata = fs::symlink_metadata(path).map_err(|_| "fresh_selection_directory_invalid")?;
    if !metadata.is_dir()
        || metadata.uid() != unsafe { libc::geteuid() }
        || metadata.mode() & 0o077 != 0
    {
        return Err("fresh_selection_directory_invalid");
    }
    path.canonicalize()
        .map_err(|_| "fresh_selection_directory_invalid")
}

fn absent(path: &Path) -> Result<(), &'static str> {
    match fs::symlink_metadata(path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        _ => Err("fresh_selection_incomplete_or_exists"),
    }
}

fn validate(root: &Path, anchor: &Path, record: &Value) -> Result<PathBuf, &'static str> {
    let home = PathBuf::from(record["home"].as_str().ok_or("fresh_selection_invalid")?);
    let home_metadata = fs::symlink_metadata(&home).map_err(|_| "fresh_selection_invalid")?;
    let store_metadata = fs::symlink_metadata(root).map_err(|_| "fresh_selection_invalid")?;
    if !home_metadata.is_dir()
        || !store_metadata.is_dir()
        || root.canonicalize().ok().as_deref() != Some(root)
        || record["home_device"].as_u64() != Some(home_metadata.dev())
        || record["home_inode"].as_u64() != Some(home_metadata.ino())
        || record["store_device"].as_u64() != Some(store_metadata.dev())
        || record["store_inode"].as_u64() != Some(store_metadata.ino())
    {
        return Err("fresh_selection_root_changed");
    }
    if home.parent() != Some(root)
        || home.canonicalize().ok().as_ref() != Some(&home)
        || record["anchor_home"].as_str() != anchor.to_str()
        || record["version"] != 1
        || record["state"] != "fresh_home_selected"
        || record["policy"]["home"].as_str() != home.to_str()
        || record["policy"]["state"] != "fresh_source_prepared"
        || record["policy"]["agents_paused"] != true
        || record["policy"]["auto_resume"] != false
        || fs::symlink_metadata(home.join(".atc"))
            .map_err(|_| "fresh_selection_invalid")?
            .file_type()
            .is_symlink()
        || read(&home.join(".atc/fresh-source-recovery.json"))? != record["policy"]
    {
        return Err("fresh_selection_invalid");
    }
    absent(&home.join(".atc-staging-incomplete.json"))?;
    absent(&root.join(format!(
        ".atc-stage-{}.json",
        home.file_name().unwrap().to_string_lossy()
    )))?;
    Ok(home)
}

/// A new route in the desktop's private store, not deletion/rewrite of old routing.
pub fn resolve(root: &Path, anchor: &Path) -> Result<Option<PathBuf>, &'static str> {
    absent(&root.join(ATTEMPT)).map_err(|_| "fresh_recovery_attempt_unresolved_no_replay")?;
    match fs::symlink_metadata(root.join(SELECTION)) {
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        _ => (),
    }
    validate(root, anchor, &read(&root.join(SELECTION))?).map(Some)
}

/// Poll both process and nonblocking receipt pipe; neither output nor inherited
/// pipes can bypass the wall-clock deadline. Errors retain the attempt and home.
fn bounded_worker(
    command: &mut Command,
    receipt: &Path,
    deadline: std::time::Duration,
) -> Result<Vec<u8>, &'static str> {
    use std::os::{fd::AsRawFd, unix::process::CommandExt};
    let mut evidence = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(receipt)
        .map_err(|_| "fresh_recovery_receipt_invalid")?;
    command
        .process_group(0)
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    let mut child = command
        .spawn()
        .map_err(|_| "fresh_recovery_worker_failed")?;
    let result = (|| {
        let mut pipe = child.stdout.take().ok_or("fresh_recovery_worker_failed")?;
        let fd = pipe.as_raw_fd();
        if unsafe { libc::fcntl(fd, libc::F_SETFL, libc::O_NONBLOCK) } == -1 {
            return Err("fresh_recovery_worker_failed");
        }
        let start = std::time::Instant::now();
        let mut bytes = Vec::new();
        let mut eof = false;
        loop {
            if start.elapsed() >= deadline {
                return Err("fresh_recovery_worker_timeout_no_replay");
            }
            let mut buffer = [0u8; 8192];
            match pipe.read(&mut buffer) {
                Ok(0) => eof = true,
                Ok(n) => {
                    if bytes.len() + n > 65536 {
                        return Err("fresh_recovery_receipt_invalid");
                    }
                    evidence
                        .write_all(&buffer[..n])
                        .map_err(|_| "fresh_recovery_receipt_invalid")?;
                    bytes.extend_from_slice(&buffer[..n]);
                }
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => (),
                Err(_) => return Err("fresh_recovery_receipt_invalid"),
            }
            if let Some(status) = child
                .try_wait()
                .map_err(|_| "fresh_recovery_worker_failed")?
            {
                if !status.success() {
                    return Err("fresh_recovery_refused_check_leases_runtime_and_binding");
                }
                if eof {
                    return Ok(bytes);
                }
            }
            std::thread::sleep(std::time::Duration::from_millis(10));
        }
    })();
    if result.is_err() {
        // Only this newly spawned worker group, never either old runtime.
        unsafe {
            libc::kill(-(child.id() as i32), libc::SIGKILL);
        }
        let _ = child.kill();
        let start = std::time::Instant::now();
        while start.elapsed() < std::time::Duration::from_secs(1) {
            if !matches!(child.try_wait(), Ok(None)) {
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(10));
        }
    }
    evidence
        .sync_all()
        .map_err(|_| "fresh_recovery_receipt_invalid")?;
    result
}

/// Runs only the selected installed sidecar. Caller excludes native review/quit and
/// refuses any retained desktop child. The worker obtains BOTH original leases.
pub fn prepare_and_select(
    program: &Path,
    prefix: &[String],
    root: &Path,
    anchor: &Path,
    source: &Path,
    operation: &str,
    transaction: &str,
    confirmed: bool,
) -> Result<Value, &'static str> {
    if !confirmed {
        return Err("explicit_confirmation_required");
    }
    if operation.is_empty() || transaction.is_empty() {
        return Err("fresh_recovery_binding_invalid");
    }
    absent(&root.join(SELECTION))?;
    if root.canonicalize().ok().as_deref() != Some(root)
        || anchor.canonicalize().ok().as_deref() != Some(anchor)
        || source.canonicalize().ok().as_deref() != Some(source)
    {
        return Err("fresh_recovery_binding_invalid");
    }
    // Refuse before writing even attempt evidence inside either preserved home.
    let binding = read(&source.join(".atc/restored-source-transaction.json"))?;
    let destination = PathBuf::from(
        binding["destination"]["home"]
            .as_str()
            .ok_or("fresh_recovery_binding_invalid")?,
    );
    if [source, destination.as_path()]
        .iter()
        .any(|home| root.starts_with(home) || home.starts_with(root))
    {
        return Err("fresh_recovery_store_overlaps_original_home");
    }
    let nonce = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|_| "fresh_recovery_clock_invalid")?
        .as_nanos();
    let output = root.join(format!("home-{}-{nonce}", std::process::id()));
    absent(&root.join(ATTEMPT)).map_err(|_| "fresh_recovery_attempt_unresolved_no_replay")?;
    let mut attempt = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(root.join(ATTEMPT))
        .map_err(|_| "fresh_recovery_attempt_unresolved_no_replay")?;
    attempt
        .write_all(
            &serde_json::to_vec(&json!({"output":output,"source":source,
        "operation":operation,"transaction":transaction,"state":"unresolved_no_replay"}))
            .unwrap(),
        )
        .and_then(|_| attempt.sync_all())
        .map_err(|_| "fresh_recovery_attempt_publish_failed")?;
    fs::File::open(root)
        .and_then(|f| f.sync_all())
        .map_err(|_| "fresh_recovery_attempt_publish_failed")?;
    let mut command = Command::new(program);
    command
        .args(prefix)
        .arg("--recovery-fresh-source")
        .arg("--source")
        .arg(source)
        .arg("--output")
        .arg(&output)
        .arg("--operation")
        .arg(operation)
        .arg("--transaction")
        .arg(transaction)
        .arg("--confirm-discard-destination")
        .env_remove("ATC_MAINTENANCE_SOCKET")
        .env_remove("ATC_MAINTENANCE_OWNER")
        .env_remove("ATC_MAINTENANCE_TOKEN")
        .stdin(Stdio::null());
    let receipt = bounded_worker(
        &mut command,
        &root.join("fresh-worker-receipt.json"),
        WORKER_DEADLINE,
    )?;
    let policy: Value =
        serde_json::from_slice(&receipt).map_err(|_| "fresh_recovery_receipt_invalid")?;
    if policy["source_home"].as_str() != source.to_str()
        || policy["operation_id"] != operation
        || policy["transaction_id"] != transaction
        || policy["home"].as_str() != output.to_str()
    {
        return Err("fresh_recovery_receipt_invalid");
    }
    let home_metadata = fs::symlink_metadata(&output).map_err(|_| "fresh_selection_invalid")?;
    let store_metadata = fs::symlink_metadata(root).map_err(|_| "fresh_selection_invalid")?;
    let record = json!({"version":1,"state":"fresh_home_selected", "anchor_home":anchor,
        "home": output, "policy":policy, "home_device":home_metadata.dev(),
        "home_inode":home_metadata.ino(), "store_device":store_metadata.dev(),
        "store_inode":store_metadata.ino()});
    validate(root, anchor, &record)?;
    // Exclusive publication: crash/partial write blocks startup and cannot be replayed.
    let mut file = fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW)
        .open(root.join(SELECTION))
        .map_err(|_| "fresh_selection_publish_failed")?;
    file.write_all(&serde_json::to_vec(&record).map_err(|_| "fresh_selection_publish_failed")?)
        .and_then(|_| file.sync_all())
        .map_err(|_| "fresh_selection_publish_failed")?;
    fs::File::open(root)
        .and_then(|file| file.sync_all())
        .map_err(|_| "fresh_selection_publish_failed")?;
    fs::remove_file(root.join(ATTEMPT)).map_err(|_| "fresh_selection_publish_failed")?;
    fs::File::open(root)
        .and_then(|f| f.sync_all())
        .map_err(|_| "fresh_selection_publish_failed")?;
    resolve(root, anchor)?;
    Ok(
        json!({"state":"fresh_home_selected", "home":output, "agents_paused":true,
        "auto_resume":false, "restart_required":true}),
    )
}
