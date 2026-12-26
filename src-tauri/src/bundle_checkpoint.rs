//! macOS bundle graph recovery. Only trusted native checkpoint sources reach this module.
//! No signing, key lookup, link dereferencing during copying, or interrupted adoption.
use serde_json::{json, Value};
#[cfg(target_os = "macos")]
use std::os::darwin::fs::MetadataExt as DarwinMetadataExt;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::{
    fs::{self, File, OpenOptions},
    io::{self, Read},
    path::Path,
    process::Command,
};
fn invalid() -> io::Error {
    io::Error::other("unsupported or changed bundle graph")
}
fn signature(root: &Path) -> io::Result<()> {
    if !Command::new("/usr/bin/codesign")
        .args(["--verify", "--deep", "--strict"])
        .arg(root)
        .output()?
        .status
        .success()
    {
        return Err(invalid());
    }
    Ok(())
}
/// Enumerate real directories without traversing links; accept relative links resolving
/// inside this exact bundle, including Versions/Current and framework facade links.
fn graph(root: &Path) -> io::Result<Value> {
    if root.canonicalize()? != root || !fs::symlink_metadata(root)?.is_dir() {
        return Err(invalid());
    }
    fn walk(root: &Path, path: &Path, out: &mut Vec<Value>) -> io::Result<()> {
        let m = fs::symlink_metadata(path)?;
        if m.mode() & 0o7000 != 0 {
            return Err(invalid());
        }
        let relative = path.strip_prefix(root).map_err(|_| invalid())?;
        let mut entry = json!({"path":relative,"mode":m.mode() & 0o777,"uid":m.uid(),"gid":m.gid(),"mtime":m.mtime(),"mtime_nsec":m.mtime_nsec()});
        if m.file_type().is_symlink() {
            let link = fs::read_link(path)?;
            if link.is_absolute() || !path.canonicalize()?.starts_with(root) {
                return Err(invalid());
            }
            entry["kind"] = json!("symlink");
            entry["link"] = json!(link);
        } else if m.is_file() {
            if m.nlink() != 1 {
                return Err(invalid());
            }
            let mut f = OpenOptions::new()
                .read(true)
                .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
                .open(path)?;
            let mut bytes = Vec::new();
            f.read_to_end(&mut bytes)?;
            if f.metadata()?.ino() != m.ino()
                || f.metadata()?.mtime_nsec() != m.mtime_nsec()
                || bytes.len() as u64 != m.len()
            {
                return Err(invalid());
            }
            entry["kind"] = json!("file");
            entry["bytes"] = json!(bytes.len());
            entry["sha256"] = json!(super::checkpoint_integrity::digest(&bytes));
        } else if m.is_dir() {
            entry["kind"] = json!("directory");
        } else {
            return Err(invalid());
        }
        // xattr -s inspects the link itself, never its referent. ditto preserves attributes/ACLs.
        let attrs = Command::new("/usr/bin/xattr")
            .args(["-s", "-l", "-x"])
            .arg(path)
            .output()?;
        if !attrs.status.success() {
            return Err(invalid());
        }
        entry["xattrs"] = json!(attrs.stdout);
        #[cfg(target_os = "macos")]
        {
            entry["flags"] = json!(m.st_flags());
        }
        out.push(entry);
        if m.is_dir() {
            let mut children = fs::read_dir(path)?.collect::<Result<Vec<_>, _>>()?;
            children.sort_by_key(|e| e.file_name());
            for child in children {
                walk(root, &child.path(), out)?;
            }
        }
        Ok(())
    }
    let mut entries = Vec::new();
    walk(root, root, &mut entries)?;
    Ok(json!(entries))
}
fn copy(source: &Path, target: &Path) -> io::Result<()> {
    // Exclusive reservation: never let ditto merge into a pre-existing graph.
    fs::create_dir(target)?;
    if !Command::new("/usr/bin/ditto")
        .args(["--rsrc", "--extattr", "--acl"])
        .arg(source)
        .arg(target)
        .output()?
        .status
        .success()
    {
        return Err(invalid());
    }
    fn sync(path: &Path) -> io::Result<()> {
        let m = fs::symlink_metadata(path)?;
        if m.is_dir() {
            for e in fs::read_dir(path)? {
                sync(&e?.path())?;
            }
        }
        if !m.file_type().is_symlink() {
            File::open(path)?.sync_all()?;
        }
        Ok(())
    }
    // ditto does not preserve symlink nanosecond timestamps. Restore them with
    // AT_SYMLINK_NOFOLLOW, postorder so parent timestamps remain exact as well.
    fn times(source: &Path, target: &Path) -> io::Result<()> {
        use std::os::unix::ffi::OsStrExt;
        let m = fs::symlink_metadata(source)?;
        if m.is_dir() {
            for e in fs::read_dir(source)? {
                let e = e?;
                times(&e.path(), &target.join(e.file_name()))?;
            }
        }
        let p = std::ffi::CString::new(target.as_os_str().as_bytes()).map_err(|_| invalid())?;
        let t = [
            libc::timespec {
                tv_sec: m.atime(),
                tv_nsec: m.atime_nsec(),
            },
            libc::timespec {
                tv_sec: m.mtime(),
                tv_nsec: m.mtime_nsec(),
            },
        ];
        if unsafe {
            libc::utimensat(
                libc::AT_FDCWD,
                p.as_ptr(),
                t.as_ptr(),
                libc::AT_SYMLINK_NOFOLLOW,
            )
        } != 0
        {
            return Err(io::Error::last_os_error());
        }
        Ok(())
    }
    times(source, target)?;
    sync(target)?;
    File::open(target.parent().ok_or_else(invalid)?)?.sync_all()
}
pub(super) fn save(source: &Path, target: &Path) -> io::Result<Value> {
    signature(source)?;
    let before = graph(source)?;
    copy(source, target)?;
    if graph(source)? != before || graph(target)? != before {
        return Err(invalid());
    }
    signature(target)?;
    Ok(before)
}
pub(super) fn verify(source: &Path, expected: &Value) -> io::Result<()> {
    if graph(source)? != *expected {
        return Err(invalid());
    }
    signature(source)
}
/// Fully stage and verify before replacement. Atomic exchange retains the displaced
/// candidate as evidence; unresolved intent remains the crash/restart blocker.
pub(super) fn stage(
    source: &Path,
    target: &Path,
    expected: &Value,
) -> io::Result<std::path::PathBuf> {
    verify(source, expected)?;
    if target.canonicalize()? != target {
        return Err(invalid());
    }
    let staged = target.with_extension("atc-restore-pending");
    copy(source, &staged)?;
    verify(&staged, expected)?;
    Ok(staged)
}
pub(super) fn commit(staged: &Path, target: &Path) -> io::Result<()> {
    #[cfg(target_os = "macos")]
    {
        use std::os::unix::ffi::OsStrExt;
        let a = std::ffi::CString::new(staged.as_os_str().as_bytes()).map_err(|_| invalid())?;
        let b = std::ffi::CString::new(target.as_os_str().as_bytes()).map_err(|_| invalid())?;
        if unsafe { libc::renamex_np(a.as_ptr(), b.as_ptr(), libc::RENAME_SWAP) } != 0 {
            return Err(io::Error::last_os_error());
        }
        File::open(target.parent().ok_or_else(invalid)?)?.sync_all()
    }
    #[cfg(not(target_os = "macos"))]
    {
        let _ = (staged, target);
        Err(invalid())
    }
}
#[cfg(all(test, target_os = "macos"))]
mod tests {
    use super::*;
    use std::os::unix::fs::{symlink, PermissionsExt};
    fn fixture() -> std::path::PathBuf {
        let p = std::env::temp_dir().join(format!(
            "atc-bundle-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir(&p).unwrap();
        p.canonicalize().unwrap()
    }
    #[test]
    fn framework_graph_roundtrip_and_failclosed_links() {
        let p = fixture();
        let app = p.join("Example.app");
        let framework = app.join("Contents/Frameworks/F.framework");
        fs::create_dir_all(framework.join("Versions/A/Resources")).unwrap();
        fs::create_dir_all(app.join("Contents/MacOS")).unwrap();
        fs::write(app.join("Contents/MacOS/Example"), b"old executable").unwrap();
        fs::set_permissions(
            app.join("Contents/MacOS/Example"),
            fs::Permissions::from_mode(0o755),
        )
        .unwrap();
        fs::write(framework.join("Versions/A/F"), b"framework bytes").unwrap();
        symlink("A", framework.join("Versions/Current")).unwrap();
        symlink("Versions/Current/F", framework.join("F")).unwrap();
        symlink("Versions/Current/Resources", framework.join("Resources")).unwrap();
        let expected = graph(&app).unwrap();
        let saved = p.join("saved.app");
        copy(&app, &saved).unwrap();
        assert_eq!(graph(&saved).unwrap(), expected);
        assert!(copy(&app, &saved).is_err());
        fs::write(app.join("Contents/MacOS/Example"), b"candidate").unwrap();
        let staged = p.join("staged.app");
        copy(&saved, &staged).unwrap();
        commit(&staged, &app).unwrap();
        assert_eq!(graph(&app).unwrap(), expected);
        assert!(staged.exists());
        assert!(saved.exists());
        fs::write(saved.join("Contents/MacOS/Example"), b"corrupt bytes").unwrap();
        assert_ne!(graph(&saved).unwrap(), expected);
        symlink("/etc/passwd", app.join("Contents/foreign")).unwrap();
        assert!(graph(&app).is_err());
        fs::remove_file(app.join("Contents/foreign")).unwrap();
        symlink("../../missing", app.join("Contents/foreign")).unwrap();
        assert!(graph(&app).is_err());
        assert!(signature(&app).is_err());
        fs::remove_dir_all(p).unwrap();
    }
}
