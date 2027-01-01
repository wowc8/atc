//! Exact peer of atc.core.home_lock. No error-based fallback or migration.
use sha2::{Digest, Sha256};
use std::{
    ffi::CString,
    fs,
    os::unix::{ffi::OsStrExt, fs::DirBuilderExt, fs::MetadataExt},
    path::{Path, PathBuf},
};

/// Catch lock-location/open failures before the desktop creates any child.
/// This probe is NOT backend admission or old-process exit evidence. The backend
/// must still acquire and retain the canonical lease itself after native spawn.
pub fn preflight(home: &Path) -> Result<(), &'static str> {
    use std::os::{fd::AsRawFd, unix::fs::OpenOptionsExt};
    let path = lock_path(home, true)?;
    let file = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .mode(0o600)
        .open(&path)
        .map_err(|_| "backend_pre_admission_lock_open_failed")?;
    let actual = file
        .metadata()
        .map_err(|_| "backend_pre_admission_lock_invalid")?;
    let named = fs::symlink_metadata(&path).map_err(|_| "backend_pre_admission_lock_invalid")?;
    if !actual.is_file()
        || actual.nlink() != 1
        || (actual.dev(), actual.ino()) != (named.dev(), named.ino())
    {
        return Err("backend_pre_admission_lock_invalid");
    }
    if unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
        return Err("backend_pre_admission_lock_busy_or_unavailable");
    }
    Ok(())
}

pub fn lock_path(home: &Path, create: bool) -> Result<PathBuf, &'static str> {
    resolve(home, create, Path::new("/var/tmp"), None)
}

// The optional metadata decision is ONLY supplied by unit tests, never runtime/env.
fn resolve(
    home: &Path,
    create: bool,
    registry_parent: &Path,
    protected_override: Option<bool>,
) -> Result<PathBuf, &'static str> {
    let invalid = "backend_lock_location_invalid";
    if home.canonicalize().map_err(|_| invalid)? != home || !home.is_dir() {
        return Err(invalid);
    }
    let parent = home.parent().ok_or(invalid)?;
    let name = home.file_name().ok_or(invalid)?;
    let mut legacy_name = std::ffi::OsString::from(".atc-backend-");
    legacy_name.push(name);
    legacy_name.push(".lock");
    let legacy = parent.join(legacy_name);
    let info = fs::metadata(parent).map_err(|_| invalid)?;
    let uid = unsafe { libc::geteuid() };
    let c_parent = CString::new(parent.as_os_str().as_bytes()).map_err(|_| invalid)?;
    let protected = protected_override.unwrap_or_else(|| {
        uid != 0
            && info.uid() == 0
            && info.mode() & 0o022 == 0
            && unsafe { libc::access(c_parent.as_ptr(), libc::W_OK) } != 0
    });
    if !protected {
        return Ok(legacy);
    }
    if fs::metadata(home).map_err(|_| invalid)?.uid() != uid {
        return Err("backend_home_owner_mismatch");
    }
    match fs::symlink_metadata(legacy) {
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
        Err(_) => return Err(invalid),
        Ok(_) => return Err("backend_legacy_lock_requires_offline_reconciliation"),
    }
    let registry = registry_parent
        .canonicalize()
        .map_err(|_| invalid)?
        .join(format!("atc-home-leases-{uid}"));
    if create {
        match fs::DirBuilder::new().mode(0o700).create(&registry) {
            Ok(()) => {}
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {}
            Err(_) => return Err(invalid),
        }
    }
    let info = fs::symlink_metadata(&registry).map_err(|_| invalid)?;
    if !info.is_dir() || info.uid() != uid || info.mode() & 0o777 != 0o700 {
        return Err("backend_lock_registry_invalid");
    }
    Ok(registry.join(format!(
        "{:x}.lock",
        Sha256::digest(home.as_os_str().as_bytes())
    )))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::fd::AsRawFd;
    use std::os::unix::fs::{symlink, PermissionsExt};

    #[test]
    fn startup_probe_refuses_before_spawn_and_never_owns_admission() {
        let root = std::env::temp_dir().join(format!("atc-lock-preflight-{}", std::process::id()));
        fs::create_dir(&root).unwrap();
        let root = root.canonicalize().unwrap();
        let home = root.join("Madison");
        fs::create_dir(&home).unwrap();
        let lock = lock_path(&home, true).unwrap();
        // Native startup must not reserve a child or write a death intent on
        // these failures. No production subprocess is launched by this test.
        symlink(root.join("missing"), &lock).unwrap();
        assert_eq!(
            preflight(&home),
            Err("backend_pre_admission_lock_open_failed")
        );
        assert!(!home.join(".atc/maintenance-intent.json").exists());
        fs::remove_file(&lock).unwrap();
        preflight(&home).unwrap();
        let owner = fs::OpenOptions::new()
            .read(true)
            .write(true)
            .open(&lock)
            .unwrap();
        assert_eq!(
            unsafe { libc::flock(owner.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) },
            0
        );
        assert_eq!(
            preflight(&home),
            Err("backend_pre_admission_lock_busy_or_unavailable")
        );
        drop(owner);
        preflight(&home).unwrap();
        // The probe did not retain a second owner or change the home.
        assert_eq!(fs::read_dir(&home).unwrap().count(), 0);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn python_and_rust_registry_identity_and_exclusion_agree() {
        let root = std::env::temp_dir().join(format!("atc-lock-peer-{}", std::process::id()));
        fs::create_dir(&root).unwrap();
        let root = root.canonicalize().unwrap();
        let home = root.join("Madison-é");
        fs::create_dir(&home).unwrap();
        let lock = resolve(&home, true, &root, Some(true)).unwrap();
        let file = fs::OpenOptions::new()
            .create(true)
            .read(true)
            .write(true)
            .open(&lock)
            .unwrap();
        assert_eq!(
            unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) },
            0
        );
        let script = r#"import os,sys
from pathlib import Path
from atc.core import home_lock
from atc.core.home_ownership import HomeLease
home=Path(sys.argv[1]); root=home.parent
original=Path.stat
def metadata(path,*args,**kwargs):
 result=original(path,*args,**kwargs)
 if path==root:
  fields=list(result);fields[0]=0o40755;fields[4]=0;return os.stat_result(fields)
 return result
Path.stat=metadata
access=os.access
os.access=lambda path,mode: False if path==root else access(path,mode)
home_lock.REGISTRY_PARENT=root
print(home_lock.lock_path(home),flush=True)
try: lease=HomeLease(home)
except BlockingIOError: sys.exit(42)
lease.close()
"#;
        let run = || {
            std::process::Command::new("python3")
                .args(["-c", script])
                .arg(&home)
                .output()
                .unwrap()
        };
        let blocked = run();
        assert_eq!(
            blocked.status.code(),
            Some(42),
            "{}",
            String::from_utf8_lossy(&blocked.stderr)
        );
        assert_eq!(
            String::from_utf8(blocked.stdout).unwrap().trim(),
            lock.to_str().unwrap()
        );
        drop(file);
        let released = run();
        assert!(
            released.status.success(),
            "{}",
            String::from_utf8_lossy(&released.stderr)
        );
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn protected_location_is_private_no_create_and_fail_closed() {
        let root = std::env::temp_dir().join(format!("atc-lock-location-{}", std::process::id()));
        fs::create_dir(&root).unwrap();
        let root = root.canonicalize().unwrap();
        let home = root.join("Madison");
        fs::create_dir(&home).unwrap();
        assert!(resolve(&home, false, &root, Some(true)).is_err());
        assert_eq!(fs::read_dir(&root).unwrap().count(), 1);
        let lock = resolve(&home, true, &root, Some(true)).unwrap();
        assert_eq!(lock, resolve(&home, false, &root, Some(true)).unwrap());
        assert_ne!(lock.parent(), home.parent());
        assert_eq!(fs::read_dir(&home).unwrap().count(), 0);
        let legacy = root.join(".atc-backend-Madison.lock");
        symlink(root.join("missing"), &legacy).unwrap();
        assert_eq!(
            resolve(&home, true, &root, Some(true)).unwrap_err(),
            "backend_legacy_lock_requires_offline_reconciliation"
        );
        fs::remove_file(&legacy).unwrap();
        fs::set_permissions(lock.parent().unwrap(), fs::Permissions::from_mode(0o755)).unwrap();
        assert_eq!(
            resolve(&home, true, &root, Some(true)).unwrap_err(),
            "backend_lock_registry_invalid"
        );
        fs::remove_dir_all(root).unwrap();
    }
}
