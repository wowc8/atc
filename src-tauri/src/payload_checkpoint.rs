//! Write-once single-file payload/config recovery evidence, under retained lease.
//! Incomplete directories are retained, never adopted as complete or auto-cleaned.
use crate::maintenance::{Generation, Purpose};
use std::{
    fs::{self, File, OpenOptions},
    io::{self, Write},
    path::Path,
};

// Static stage codes only: never expose bundle paths, xattrs or command output.
struct SaveError(&'static str);
impl From<io::Error> for SaveError {
    fn from(_: io::Error) -> Self {
        Self("maintenance_checkpoint_io")
    }
}
impl From<serde_json::Error> for SaveError {
    fn from(_: serde_json::Error) -> Self {
        Self("maintenance_checkpoint_io")
    }
}

#[cfg(test)]
pub(super) fn save(
    parent: &Path,
    generation: Generation,
    purpose: Purpose,
    payload: &Path,
    config: &Path,
) -> Result<(), &'static str> {
    save_complete(
        parent,
        generation,
        purpose,
        payload,
        config,
        config,
        &serde_json::json!("test"),
    )
    .map(|_| ())
}

pub(super) fn save_complete(
    parent: &Path,
    generation: Generation,
    purpose: Purpose,
    payload: &Path,
    config: &Path,
    database: &Path,
    identity: &serde_json::Value,
) -> Result<Vec<u8>, &'static str> {
    let directory = parent.join("native-checkpoint");
    let mut builder = fs::DirBuilder::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        builder.mode(0o700);
    }
    builder
        .create(&directory)
        .map_err(|_| "maintenance_checkpoint_exists")?;
    let result = (|| -> Result<Vec<u8>, SaveError> {
        File::open(parent)?.sync_all()?;
        let mut entries = Vec::new();
        for (source, name) in [
            (payload, "payload"),
            (config, "config.yaml"),
            (database, "database"),
        ] {
            #[cfg(target_os = "macos")]
            if name == "payload" && fs::symlink_metadata(source)?.is_dir() {
                let graph = super::bundle_checkpoint::save(source, &directory.join(name))
                    .map_err(SaveError)?;
                entries.push(serde_json::json!({"name":name,"source":source,"kind":"macos_appbundle","graph":graph}));
                continue;
            }
            let mut options = OpenOptions::new();
            options.read(true);
            #[cfg(unix)]
            {
                use std::os::unix::fs::OpenOptionsExt;
                options.custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK);
            }
            let mut input = options.open(source)?;
            let before = input.metadata()?;
            if !before.is_file() {
                return Err(io::Error::other("regular file required").into());
            }
            #[cfg(unix)]
            {
                use std::os::unix::fs::MetadataExt;
                if before.nlink() != 1 {
                    return Err(io::Error::other("single link required").into());
                }
            }
            let mut options = OpenOptions::new();
            options.write(true).create_new(true);
            #[cfg(unix)]
            {
                use std::os::unix::fs::OpenOptionsExt;
                options.mode(0o600);
            }
            let mut output = options.open(directory.join(name))?;
            let size = io::copy(&mut input, &mut output)?;
            let after = input.metadata()?;
            if size != before.len()
                || after.len() != before.len()
                || after.modified()? != before.modified()?
            {
                return Err(io::Error::other("source changed").into());
            }
            // Preserve executable permissions without copying ownership or special bits.
            #[cfg(unix)]
            {
                use std::os::unix::fs::{MetadataExt, PermissionsExt};
                output.set_permissions(fs::Permissions::from_mode(before.mode() & 0o777))?;
            }
            output.sync_all()?;
            use std::os::unix::fs::MetadataExt;
            entries.push(
                serde_json::json!({"name": name, "source": source, "bytes": size, "mode": before.mode() & 0o777,
                "sha256": super::checkpoint_integrity::digest(&fs::read(directory.join(name))?)}),
            );
        }
        File::open(&directory)?.sync_all()?;
        let bytes = serde_json::to_vec(&serde_json::json!({
            "protocol_version": 1, "generation": generation.0,
            "purpose": if purpose == Purpose::RestoreActivation { "restore_activation" } else { "signed_update" },
            "mode": if purpose == Purpose::RestoreActivation { "review" } else { "paused" },
            "activation_allowed": false, "entries": entries,
            "scope": if entries.iter().any(|e| e["kind"] == "macos_appbundle") { "macos_appbundle_config_closed_database" } else { "single_file_payload_config_closed_database" },
            "home": parent.parent(), "transaction": identity
        }))?;
        let mut options = OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let mut marker = options.open(directory.join("complete.pending"))?;
        marker.write_all(&bytes)?;
        marker.sync_all()?;
        fs::hard_link(
            directory.join("complete.pending"),
            directory.join("complete.json"),
        )?;
        fs::remove_file(directory.join("complete.pending"))?;
        File::open(&directory)?.sync_all()?;
        File::open(parent)?.sync_all()?;
        Ok(bytes)
    })();
    result.map_err(|error| error.0)
}

pub(super) fn retain_completed(
    parent: &Path,
    old: Generation,
    next: Generation,
) -> Result<(), &'static str> {
    let result = (|| -> io::Result<()> {
        let history = parent.join(format!("native-history-{}-{}", old.0, next.0));
        let mut builder = fs::DirBuilder::new();
        use std::os::unix::fs::DirBuilderExt;
        builder.mode(0o700).create(&history)?; // no clobber, even partial histories
        File::open(parent)?.sync_all()?;
        for name in ["maintenance-intent.json", "transaction-state.json"] {
            fs::hard_link(parent.join(name), history.join(name))?;
        }
        fs::rename(
            parent.join("native-checkpoint"),
            history.join("native-checkpoint"),
        )?;
        File::open(&history)?.sync_all()?;
        File::open(parent)?.sync_all()
    })();
    result.map_err(|_| "maintenance_history_uncertain")
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::os::unix::fs::{symlink, PermissionsExt};
    static NEXT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    fn fixture() -> std::path::PathBuf {
        let n = NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!("atc-payload-{}-{n}", std::process::id()));
        fs::create_dir(&path).unwrap();
        path
    }
    #[cfg(target_os = "macos")]
    #[test]
    fn bundle_stage_reason_survives_complete_checkpoint_boundary() {
        let root = fixture();
        let payload = root.join("unsigned.app");
        fs::create_dir(&payload).unwrap();
        fs::write(payload.join("original"), b"unchanged").unwrap();
        assert_eq!(
            save_complete(
                &root,
                Generation(1),
                Purpose::SignedUpdate,
                &payload,
                &root.join("config"),
                &root.join("database"),
                &serde_json::json!("fixture")
            ),
            Err("maintenance_checkpoint_bundle_source_signature")
        );
        assert!(root.join("native-checkpoint").is_dir());
        assert!(!root.join("native-checkpoint/complete.json").exists());
        assert_eq!(fs::read(payload.join("original")).unwrap(), b"unchanged");
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn checkpoint_rejects_symlink_and_keeps_partial_blocker() {
        let root = fixture();
        fs::write(root.join("actual"), b"old").unwrap();
        fs::write(root.join("config"), b"config").unwrap();
        symlink(root.join("actual"), root.join("payload")).unwrap();
        assert_eq!(
            save(
                &root,
                Generation(1),
                Purpose::RestoreActivation,
                &root.join("payload"),
                &root.join("config")
            ),
            Err("maintenance_checkpoint_io")
        );
        assert!(!root.join("native-checkpoint/complete.json").exists());
        assert_eq!(
            save(
                &root,
                Generation(1),
                Purpose::RestoreActivation,
                &root.join("actual"),
                &root.join("config")
            ),
            Err("maintenance_checkpoint_exists")
        );
        assert_eq!(fs::read(root.join("actual")).unwrap(), b"old");
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn checkpoint_preserves_executable_and_old_bytes_after_mutation() {
        let root = fixture();
        let payload = root.join("sidecar");
        let config = root.join("config");
        fs::write(&payload, b"old executable").unwrap();
        fs::set_permissions(&payload, fs::Permissions::from_mode(0o755)).unwrap();
        fs::write(&config, b"old configuration").unwrap();
        assert_eq!(
            save(
                &root,
                Generation(7),
                Purpose::SignedUpdate,
                &payload,
                &config
            ),
            Ok(())
        );
        fs::write(&payload, b"new executable").unwrap();
        fs::write(&config, b"new configuration").unwrap();
        let saved = root.join("native-checkpoint");
        assert_eq!(fs::read(saved.join("payload")).unwrap(), b"old executable");
        assert_eq!(
            fs::read(saved.join("config.yaml")).unwrap(),
            b"old configuration"
        );
        assert_eq!(
            fs::metadata(saved.join("payload"))
                .unwrap()
                .permissions()
                .mode()
                & 0o777,
            0o755
        );
        assert_eq!(
            fs::metadata(&saved).unwrap().permissions().mode() & 0o777,
            0o700
        );
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn checkpoint_missing_database_never_publishes_completion() {
        let root = fixture();
        fs::write(root.join("payload"), b"old").unwrap();
        fs::write(root.join("config"), b"config").unwrap();
        assert_eq!(
            save_complete(
                &root,
                Generation(1),
                Purpose::RestoreActivation,
                &root.join("payload"),
                &root.join("config"),
                &root.join("missing-db"),
                &serde_json::json!("fixture")
            ),
            Err("maintenance_checkpoint_io")
        );
        assert!(root.join("native-checkpoint/config.yaml").exists());
        assert!(!root.join("native-checkpoint/complete.json").exists());
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn checkpoint_missing_config_never_publishes_completion() {
        let root = fixture();
        fs::write(root.join("payload"), b"old").unwrap();
        assert_eq!(
            save(
                &root,
                Generation(1),
                Purpose::RestoreActivation,
                &root.join("payload"),
                &root.join("missing")
            ),
            Err("maintenance_checkpoint_io")
        );
        assert!(root.join("native-checkpoint/payload").exists());
        assert!(!root.join("native-checkpoint/complete.json").exists());
        fs::remove_dir_all(root).unwrap();
    }
}
