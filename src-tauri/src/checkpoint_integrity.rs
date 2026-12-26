//! Exact live-transaction checkpoint validation. No interrupted-checkpoint adoption.
use std::os::unix::fs::{MetadataExt, OpenOptionsExt, PermissionsExt};
use std::{
    fs::{self, File, OpenOptions},
    io::{self, Read, Write},
    path::Path,
};
pub(super) fn digest(bytes: &[u8]) -> String {
    use sha2::{Digest, Sha256};
    format!("{:x}", Sha256::digest(bytes))
}
fn read(path: &Path) -> io::Result<(Vec<u8>, u32)> {
    let mut file = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)?;
    let info = file.metadata()?;
    if !info.is_file() || info.nlink() != 1 {
        return Err(io::Error::other("invalid artifact"));
    }
    let mut bytes = Vec::new();
    file.read_to_end(&mut bytes)?;
    Ok((bytes, info.mode() & 0o777))
}
/// Compare all serialized fields (including unknown fields) to immutable native memory.
/// Restore consumes these verified buffers, never a reopened saved pathname.
pub(super) fn verify(parent: &Path, expected: &[u8]) -> Result<Vec<(Vec<u8>, u32)>, &'static str> {
    let check = || -> io::Result<Vec<(Vec<u8>, u32)>> {
        let directory = parent.join("native-checkpoint");
        if fs::symlink_metadata(&directory)?.file_type().is_symlink() {
            return Err(io::Error::other("checkpoint directory substituted"));
        }
        if read(&directory.join("complete.json"))?.0 != expected {
            return Err(io::Error::other("manifest mismatch"));
        }
        let manifest: serde_json::Value = serde_json::from_slice(expected)?;
        let mut verified = Vec::new();
        for entry in manifest["entries"]
            .as_array()
            .ok_or_else(|| io::Error::other("entries"))?
        {
            let name = entry["name"]
                .as_str()
                .ok_or_else(|| io::Error::other("name"))?;
            if entry["kind"] == "macos_appbundle" {
                super::bundle_checkpoint::verify(&directory.join(name), &entry["graph"])?;
                verified.push((Vec::new(), 0));
                continue;
            }
            let (bytes, mode) = read(&directory.join(name))?;
            if entry["bytes"] != bytes.len() as u64
                || entry["sha256"] != digest(&bytes)
                || entry["mode"] != mode
            {
                return Err(io::Error::other("artifact mismatch"));
            }
            verified.push((bytes, mode));
        }
        Ok(verified)
    };
    check().map_err(|_| "rollback_checkpoint_invalid")
}
pub(super) fn restore_set(
    verified: &[(Vec<u8>, u32)],
    targets: &[&Path],
) -> Result<(), &'static str> {
    let write = || -> io::Result<()> {
        let mut staged = Vec::new();
        for ((bytes, mode), target) in verified.iter().zip(targets) {
            if target.canonicalize()? != *target {
                return Err(io::Error::other("target path substituted"));
            }
            let temporary = target.with_extension("atc-restore-pending");
            let mut output = OpenOptions::new()
                .write(true)
                .create_new(true)
                .mode(0o600)
                .open(&temporary)?;
            output.write_all(bytes)?;
            output.set_permissions(fs::Permissions::from_mode(*mode))?;
            output.sync_all()?;
            staged.push((temporary, target));
        }
        // All writes/permissions/fsyncs have succeeded before the first live rename.
        // Commit remains per-file atomic; intent blocks startup after any late failure.
        for (temporary, target) in staged {
            fs::rename(temporary, target)?;
            File::open(target.parent().unwrap())?.sync_all()?;
        }
        Ok(())
    };
    write().map_err(|_| "transaction_restore_uncertain")
}
