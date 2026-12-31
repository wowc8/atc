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
const MAX_NODES: usize = 100_000;
const MAX_DEPTH: usize = 128;
const MAX_GRAPH_BYTES: usize = 64 * 1024 * 1024;
fn charge(used: &mut usize, amount: usize, limit: usize) -> io::Result<()> {
    *used = used.checked_add(amount).ok_or_else(invalid)?;
    if *used > limit {
        return Err(invalid());
    }
    Ok(())
}
/// Flat deterministic preorder; links are leaves. Charge discovered nodes before
/// retaining children, not after collecting an unbounded directory listing.
fn paths(
    root: &Path,
    node_limit: usize,
    depth_limit: usize,
) -> io::Result<Vec<std::path::PathBuf>> {
    let mut pending = vec![(root.to_path_buf(), 0usize)];
    let mut out = Vec::new();
    let mut nodes = 0;
    charge(&mut nodes, 1, node_limit)?;
    while let Some((path, depth)) = pending.pop() {
        if fs::symlink_metadata(&path)?.is_dir() {
            let mut children = Vec::new();
            for entry in fs::read_dir(&path)? {
                let entry = entry?;
                if depth >= depth_limit {
                    return Err(invalid());
                }
                charge(&mut nodes, 1, node_limit)?;
                children.push(entry.path());
            }
            children.sort();
            pending.extend(children.into_iter().rev().map(|p| (p, depth + 1)));
        }
        out.push(path);
    }
    Ok(out)
}
// Native read-only, no-follow metadata; no human-readable command output parsing.
#[cfg(target_os = "macos")]
fn metadata(path: &Path, budget: &mut usize) -> io::Result<Value> {
    use std::os::unix::ffi::OsStrExt;
    let p = std::ffi::CString::new(path.as_os_str().as_bytes()).map_err(|_| invalid())?;
    const LIMIT: usize = 16 * 1024 * 1024;
    let size =
        unsafe { libc::listxattr(p.as_ptr(), std::ptr::null_mut(), 0, libc::XATTR_NOFOLLOW) };
    if size < 0 || size as usize > LIMIT {
        return Err(invalid());
    }
    charge(budget, size as usize, MAX_GRAPH_BYTES)?;
    let mut names = vec![0u8; size as usize];
    if unsafe {
        libc::listxattr(
            p.as_ptr(),
            names.as_mut_ptr().cast(),
            names.len(),
            libc::XATTR_NOFOLLOW,
        )
    } != size
    {
        return Err(invalid());
    }
    let mut attrs = Vec::new();
    let mut total = 0usize;
    for name in names.split(|b| *b == 0).filter(|n| !n.is_empty()) {
        let n = std::ffi::CString::new(name).map_err(|_| invalid())?;
        let size = unsafe {
            libc::getxattr(
                p.as_ptr(),
                n.as_ptr(),
                std::ptr::null_mut(),
                0,
                0,
                libc::XATTR_NOFOLLOW,
            )
        };
        if size < 0 {
            return Err(invalid());
        }
        total = total.checked_add(size as usize).ok_or_else(invalid)?;
        if total > LIMIT {
            return Err(invalid());
        }
        charge(budget, size as usize, MAX_GRAPH_BYTES)?;
        let mut bytes = vec![0u8; size as usize];
        if unsafe {
            libc::getxattr(
                p.as_ptr(),
                n.as_ptr(),
                bytes.as_mut_ptr().cast(),
                bytes.len(),
                0,
                libc::XATTR_NOFOLLOW,
            )
        } != size
        {
            return Err(invalid());
        }
        attrs.push(
            json!({"name":name,"bytes":size,"sha256":super::checkpoint_integrity::digest(&bytes)}),
        );
    }
    attrs.sort_by_key(|a| a["name"].to_string());
    extern "C" {
        fn acl_get_link_np(path: *const libc::c_char, kind: libc::c_int) -> *mut libc::c_void;
        fn acl_to_text(acl: *mut libc::c_void, len: *mut libc::ssize_t) -> *mut libc::c_char;
        fn acl_free(value: *mut libc::c_void) -> libc::c_int;
    }
    let acl = unsafe { acl_get_link_np(p.as_ptr(), 0x100) }; // ACL_TYPE_EXTENDED
    if acl.is_null() {
        let error = io::Error::last_os_error();
        // Darwin returns ENOENT for an existing node with no extended ACL.
        if error.raw_os_error() == Some(libc::ENOENT) && fs::symlink_metadata(path).is_ok() {
            return Ok(json!({"acl":[],"xattrs":attrs}));
        }
        return Err(error);
    }
    let mut len = 0;
    let text = unsafe { acl_to_text(acl, &mut len) };
    unsafe {
        acl_free(acl);
    }
    if text.is_null() {
        return Err(io::Error::last_os_error());
    }
    let result = if len < 0 || len as usize > LIMIT {
        Err(invalid())
    } else {
        charge(budget, len as usize, MAX_GRAPH_BYTES).map(|()|
            json!({"acl":unsafe { std::slice::from_raw_parts(text.cast::<u8>(), len as usize) },"xattrs":attrs})
        )
    };
    unsafe {
        acl_free(text.cast());
    }
    result
}
#[cfg(not(target_os = "macos"))]
fn metadata(_: &Path, _: &mut usize) -> io::Result<Value> {
    Err(invalid())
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
/// Iterative DFS to avoid stack overflow on deep directory trees.
fn graph(root: &Path) -> io::Result<Value> {
    if root.canonicalize()? != root || !fs::symlink_metadata(root)?.is_dir() {
        return Err(invalid());
    }
    fn process_entry(
        root: &Path,
        path: &Path,
        out: &mut Vec<Value>,
        budget: &mut usize,
    ) -> io::Result<()> {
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
            use sha2::{Digest, Sha256};
            let mut hasher = Sha256::new();
            let mut buffer = [0u8; 64 * 1024];
            let mut length = 0u64;
            loop {
                let n = f.read(&mut buffer)?;
                if n == 0 {
                    break;
                }
                length += n as u64;
                hasher.update(&buffer[..n]);
            }
            let after = f.metadata()?;
            if after.ino() != m.ino()
                || after.dev() != m.dev()
                || after.mtime() != m.mtime()
                || after.mtime_nsec() != m.mtime_nsec()
                || after.ctime() != m.ctime()
                || after.ctime_nsec() != m.ctime_nsec()
                || after.mode() != m.mode()
                || length != m.len()
                || after.len() != length
            {
                return Err(invalid());
            }
            entry["kind"] = json!("file");
            entry["bytes"] = json!(length);
            entry["sha256"] = json!(format!("{:x}", hasher.finalize()));
        } else if m.is_dir() {
            entry["kind"] = json!("directory");
        } else {
            return Err(invalid());
        }
        entry["metadata"] = metadata(path, budget)?;
        #[cfg(target_os = "macos")]
        {
            entry["flags"] = json!(m.st_flags());
        }
        out.push(entry);
        Ok(())
    }
    let mut entries = Vec::new();
    let mut bytes = 0usize;
    let mut metadata_bytes = 0usize;
    for current in paths(root, MAX_NODES, MAX_DEPTH)? {
        process_entry(root, &current, &mut entries, &mut metadata_bytes)?;
        charge(
            &mut bytes,
            serde_json::to_vec(entries.last().ok_or_else(invalid)?)?.len(),
            MAX_GRAPH_BYTES,
        )?;
    }
    Ok(Value::Array(entries))
}
fn copy(source: &Path, target: &Path) -> io::Result<()> {
    let source_paths = paths(source, MAX_NODES, MAX_DEPTH)?;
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
    // ditto deliberately leaves existing directory metadata unchanged. The root
    // was exclusively reserved above, so copy its metadata through the supported
    // OS API as well. OS denial and any nonportable metadata still fail closed;
    // the caller must compare the complete graphs after this copy.
    #[cfg(target_os = "macos")]
    {
        use std::os::unix::ffi::OsStrExt;
        let from = std::ffi::CString::new(source.as_os_str().as_bytes()).map_err(|_| invalid())?;
        let to = std::ffi::CString::new(target.as_os_str().as_bytes()).map_err(|_| invalid())?;
        if unsafe {
            libc::copyfile(
                from.as_ptr(),
                to.as_ptr(),
                std::ptr::null_mut(),
                libc::COPYFILE_METADATA | libc::COPYFILE_NOFOLLOW,
            )
        } != 0
        {
            return Err(io::Error::last_os_error());
        }
    }
    fn sync(path: &Path) -> io::Result<()> {
        let m = fs::symlink_metadata(path)?;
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
    for path in source_paths.iter().rev() {
        times(
            path,
            &target.join(path.strip_prefix(source).map_err(|_| invalid())?),
        )?;
    }
    for path in paths(target, MAX_NODES, MAX_DEPTH)?.iter().rev() {
        sync(path)?;
    }
    File::open(target.parent().ok_or_else(invalid)?)?.sync_all()
}
// Keep the failing stage while exposing only fixed reason codes. Metadata and
// signature equality remain mandatory; diagnostic classification is no fallback.
pub(super) fn save(source: &Path, target: &Path) -> Result<Value, &'static str> {
    signature(source).map_err(|_| "maintenance_checkpoint_bundle_source_signature")?;
    let before = graph(source).map_err(|_| "maintenance_checkpoint_bundle_source_graph")?;
    copy(source, target).map_err(|_| "maintenance_checkpoint_bundle_copy")?;
    verify_graphs(source, target, &before)?;
    signature(target).map_err(|_| "maintenance_checkpoint_bundle_saved_signature")?;
    Ok(before)
}
fn verify_graphs(source: &Path, target: &Path, before: &Value) -> Result<(), &'static str> {
    if graph(source).map_err(|_| "maintenance_checkpoint_bundle_source_recheck")? != *before {
        return Err("maintenance_checkpoint_bundle_source_changed");
    }
    if graph(target).map_err(|_| "maintenance_checkpoint_bundle_saved_graph")? != *before {
        return Err("maintenance_checkpoint_bundle_saved_graph_mismatch");
    }
    Ok(())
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
    stage_with_verifier(source, target, expected, verify)
}
fn stage_with_verifier(
    source: &Path,
    target: &Path,
    expected: &Value,
    mut verify_bundle: impl FnMut(&Path, &Value) -> io::Result<()>,
) -> io::Result<std::path::PathBuf> {
    verify_bundle(source, expected)?;
    if target.canonicalize()? != target {
        return Err(invalid());
    }
    let staged = target.with_extension("atc-restore-pending");
    copy(source, &staged)?;
    // Reobserve the actual saved source, including its signature, after copying.
    // The destination must independently match the original retained graph too.
    verify_bundle(source, expected)?;
    verify_bundle(&staged, expected)?;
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
    fn restore_stage_rechecks_actual_source_and_destination_before_return() {
        // Exercise the real copier/graph with an unsigned benign fixture. The
        // verifier seam replaces only signature verification; production uses verify.
        for refusal in [None, Some(2), Some(3)] {
            let p = fixture();
            let source = p.join("saved");
            let target = p.join("installed");
            fs::create_dir(&source).unwrap();
            fs::create_dir(&target).unwrap();
            fs::write(source.join("resource"), b"checkpoint").unwrap();
            fs::write(target.join("resource"), b"live candidate").unwrap();
            fs::write(p.join("config"), b"live config").unwrap();
            fs::write(p.join("database"), b"live database").unwrap();
            let before = graph(&source).unwrap();
            let live = graph(&target).unwrap();
            let mut checked = Vec::new();
            let result = stage_with_verifier(&source, &target, &before, |path, expected| {
                checked.push(path.to_path_buf());
                assert_eq!(graph(path)?, *expected);
                if refusal == Some(checked.len()) {
                    return Err(invalid());
                }
                Ok(())
            });
            let pending = target.with_extension("atc-restore-pending");
            assert_eq!(checked[0], source);
            assert_eq!(checked[1], source);
            if refusal != Some(2) {
                assert_eq!(checked[2], pending);
            }
            assert_eq!(result.is_err(), refusal.is_some());
            assert!(pending.exists());
            assert_eq!(graph(&source).unwrap(), before);
            assert_eq!(graph(&pending).unwrap(), before);
            assert_eq!(graph(&target).unwrap(), live);
            assert_eq!(fs::read(p.join("config")).unwrap(), b"live config");
            assert_eq!(fs::read(p.join("database")).unwrap(), b"live database");
            // Pending evidence remains an exclusive-create blocker, even on error.
            assert!(
                stage_with_verifier(&source, &target, &before, |path, expected| {
                    if graph(path)? != *expected {
                        return Err(invalid());
                    }
                    Ok(())
                })
                .is_err()
            );
            fs::remove_dir_all(p).unwrap();
        }
    }
    #[test]
    fn restore_stage_refuses_postcopy_metadata_mismatch_and_retains_pending() {
        for changed_source in [true, false] {
            let p = fixture();
            let source = p.join("saved");
            let target = p.join("installed");
            fs::create_dir(&source).unwrap();
            fs::create_dir(&target).unwrap();
            fs::write(source.join("resource"), b"checkpoint").unwrap();
            fs::write(target.join("resource"), b"live candidate").unwrap();
            let expected = graph(&source).unwrap();
            let live = graph(&target).unwrap();
            let mut checks = 0;
            let result = stage_with_verifier(&source, &target, &expected, |path, before| {
                checks += 1;
                // Benign deterministic metadata fixture at the postcopy verifier
                // boundary: independently reject source and destination mismatch.
                if (changed_source && checks == 2) || (!changed_source && checks == 3) {
                    let resource = path.join("resource");
                    let mode = fs::metadata(&resource)?.permissions().mode() ^ 0o100;
                    fs::set_permissions(resource, fs::Permissions::from_mode(mode))?;
                }
                if graph(path)? != *before {
                    return Err(invalid());
                }
                Ok(())
            });
            assert!(result.is_err());
            assert_eq!(checks, if changed_source { 2 } else { 3 });
            assert_eq!(graph(&target).unwrap(), live);
            let staged = target.with_extension("atc-restore-pending");
            assert!(staged.exists());
            assert_eq!(graph(&source).unwrap() != expected, changed_source);
            assert_eq!(graph(&staged).unwrap() != expected, !changed_source);
            fs::remove_dir_all(p).unwrap();
        }
    }
    #[test]
    fn reserved_root_metadata_roundtrip_and_refusal() {
        let p = fixture();
        let source = p.join("Synthetic.app");
        let saved = p.join("Saved.app");
        fs::create_dir_all(source.join("Contents")).unwrap();
        fs::write(source.join("Contents/resource"), b"synthetic resource").unwrap();
        symlink("resource", source.join("Contents/link")).unwrap();
        assert!(Command::new("/usr/bin/xattr")
            .args(["-w", "com.atc.synthetic.root", "root metadata"])
            .arg(&source)
            .status()
            .unwrap()
            .success());
        assert!(Command::new("/bin/chmod")
            .args(["+a", "everyone allow readattr"])
            .arg(&source)
            .status()
            .unwrap()
            .success());
        fs::set_permissions(&source, fs::Permissions::from_mode(0o750)).unwrap();
        // Preflight the actual native no-follow observer, including missing-node refusal.
        assert_eq!(fs::symlink_metadata(&source).unwrap().uid(), unsafe {
            libc::geteuid()
        });
        let before = graph(&source).unwrap();
        assert!(!before[0]["metadata"]["xattrs"]
            .as_array()
            .unwrap()
            .is_empty());
        assert!(!before[0]["metadata"]["acl"].as_array().unwrap().is_empty());
        assert!(before.as_array().unwrap().iter().any(|e| {
            e["path"] == "Contents/link" && e["kind"] == "symlink" && e["link"] == "resource"
        }));
        assert!(graph(&p.join("missing")).is_err());
        copy(&source, &saved).unwrap();
        let after = graph(&source).unwrap();
        let copied = graph(&saved).unwrap();
        // Opt-in evidence contains only synthetic graph metadata and digests.
        if let Some(out) = std::env::var_os("ATC_SYNTHETIC_GRAPH_EVIDENCE") {
            let out = std::path::PathBuf::from(out);
            fs::create_dir(&out).unwrap();
            for (name, value) in [
                ("source-before", &before),
                ("source-after", &after),
                ("saved", &copied),
            ] {
                fs::write(
                    out.join(format!("{name}.json")),
                    serde_json::to_vec_pretty(value).unwrap(),
                )
                .unwrap();
            }
            fs::write(out.join("fixture-path.txt"), p.to_string_lossy().as_bytes()).unwrap();
        }
        assert_eq!(after, before, "copy changed source");
        assert_eq!(copied, before, "reserved destination root lost metadata");
        assert_eq!(verify_graphs(&source, &saved, &before), Ok(()));
        assert!(copy(&source, &saved).is_err(), "existing graph must refuse");
        assert!(Command::new("/usr/bin/xattr")
            .args(["-w", "com.atc.synthetic.root", "damaged"])
            .arg(&saved)
            .status()
            .unwrap()
            .success());
        assert_eq!(
            verify_graphs(&source, &saved, &before),
            Err("maintenance_checkpoint_bundle_saved_graph_mismatch")
        );
        assert_eq!(graph(&source).unwrap(), before);
        if let Some(out) = std::env::var_os("ATC_SYNTHETIC_GRAPH_EVIDENCE") {
            let out = std::path::PathBuf::from(out);
            fs::write(
                out.join("saved-after-damage.json"),
                serde_json::to_vec_pretty(&graph(&saved).unwrap()).unwrap(),
            )
            .unwrap();
            fs::write(
                out.join("refusal.txt"),
                "maintenance_checkpoint_bundle_saved_graph_mismatch\nsource unchanged\nexisting target refused\n",
            )
            .unwrap();
        }
        fs::remove_dir_all(p).unwrap();
    }
    #[test]
    fn checkpoint_diagnostics_distinguish_copy_and_graph_failures_without_relaxing_equality() {
        let p = fixture();
        let source = p.join("source");
        let target = p.join("saved");
        fs::create_dir(&source).unwrap();
        fs::write(source.join("resource"), b"preserved").unwrap();
        let before = graph(&source).unwrap();
        copy(&source, &target).unwrap();
        assert_eq!(verify_graphs(&source, &target, &before), Ok(()));
        // A metadata-only change must still refuse, even when all bytes match.
        fs::set_permissions(target.join("resource"), fs::Permissions::from_mode(0o700)).unwrap();
        assert_eq!(
            verify_graphs(&source, &target, &before),
            Err("maintenance_checkpoint_bundle_saved_graph_mismatch")
        );
        fs::write(source.join("resource"), b"changed").unwrap();
        assert_eq!(
            verify_graphs(&source, &target, &before),
            Err("maintenance_checkpoint_bundle_source_changed")
        );
        let changed = graph(&source).unwrap();
        fs::remove_dir_all(&target).unwrap();
        assert_eq!(
            verify_graphs(&source, &target, &changed),
            Err("maintenance_checkpoint_bundle_saved_graph")
        );
        fs::remove_dir_all(p).unwrap();
    }

    #[test]
    fn resource_caps_fail_closed() {
        let p = fixture();
        fs::create_dir(p.join("a")).unwrap();
        fs::write(p.join("a/file"), b"resource").unwrap();
        assert_eq!(paths(&p, 3, 2).unwrap().len(), 3);
        assert!(paths(&p, 2, 2).is_err());
        assert!(paths(&p, 3, 1).is_err());
        let mut used = MAX_GRAPH_BYTES - 1;
        charge(&mut used, 1, MAX_GRAPH_BYTES).unwrap();
        assert!(charge(&mut used, 1, MAX_GRAPH_BYTES).is_err());
        let mut overflow = usize::MAX;
        assert!(charge(&mut overflow, 1, usize::MAX).is_err());
        assert!(Command::new("/usr/bin/xattr")
            .args(["-w", "test.atc.cap", "value"])
            .arg(p.join("a/file"))
            .status()
            .unwrap()
            .success());
        let mut full = MAX_GRAPH_BYTES;
        assert!(metadata(&p.join("a/file"), &mut full).is_err());
        let mut deep = p.join("deep");
        for _ in 0..MAX_DEPTH {
            deep = deep.join("d");
        }
        fs::create_dir_all(&deep).unwrap();
        assert!(graph(&p).is_err());
        assert!(copy(&p, &p.with_extension("refused")).is_err());
        assert!(!p.with_extension("refused").exists());
        fs::remove_dir_all(p).unwrap();
    }
    #[test]
    fn signed_deep_save_subprocess() {
        const CHILD: &str = "ATC_DEEP_BUNDLE_CHILD";
        if std::env::var_os(CHILD).is_none() {
            let output = Command::new(std::env::current_exe().unwrap())
                .args([
                    "--exact",
                    "native_adapter::bundle_checkpoint::tests::signed_deep_save_subprocess",
                    "--nocapture",
                ])
                .env(CHILD, "1")
                .output()
                .unwrap();
            assert!(
                output.status.success(),
                "child {:?}: {} {}",
                output.status,
                String::from_utf8_lossy(&output.stdout),
                String::from_utf8_lossy(&output.stderr)
            );
            assert!(String::from_utf8_lossy(&output.stdout).contains("1 passed"));
            return;
        }
        let p = fixture();
        let app = p.join("Deep.app");
        fs::create_dir_all(app.join("Contents/MacOS")).unwrap();
        fs::write(app.join("Contents/Info.plist"), b"<?xml version=\"1.0\"?><plist version=\"1.0\"><dict><key>CFBundleExecutable</key><string>Deep</string><key>CFBundleIdentifier</key><string>test.atc.deep</string><key>CFBundlePackageType</key><string>APPL</string></dict></plist>").unwrap();
        assert!(Command::new("/usr/bin/clang")
            .args(["-x", "c", "-", "-o"])
            .arg(app.join("Contents/MacOS/Deep"))
            .stdin(std::process::Stdio::piped())
            .spawn()
            .map(|mut c| {
                use std::io::Write;
                c.stdin
                    .take()
                    .unwrap()
                    .write_all(b"int main(void){return 0;}")
                    .unwrap();
                c.wait().unwrap().success()
            })
            .unwrap());
        let mut deep = app.join("Contents/Resources");
        for _ in 0..48 {
            deep = deep.join("d");
        }
        fs::create_dir_all(&deep).unwrap();
        fs::write(deep.join("resource"), b"signed deep resource").unwrap();
        assert!(Command::new("/usr/bin/codesign")
            .args(["--force", "--sign", "-"])
            .arg(&app)
            .status()
            .unwrap()
            .success());
        signature(&app).unwrap();
        let expected = save(&app, &p.join("Saved.app")).unwrap();
        verify(&p.join("Saved.app"), &expected).unwrap();
        fs::remove_dir_all(p).unwrap();
    }
    #[test]
    fn metadata_damage_links_and_large_file_bound() {
        let p = fixture();
        let app = p.join("Graph.app");
        fs::create_dir(&app).unwrap();
        let file = app.join("resource");
        fs::write(&file, b"resource bytes").unwrap();
        assert!(Command::new("/bin/chmod")
            .args(["+a", "everyone allow read"])
            .arg(&file)
            .status()
            .unwrap()
            .success());
        assert!(Command::new("/usr/bin/xattr")
            .args(["-w", "test.atc.binding", "old"])
            .arg(&file)
            .status()
            .unwrap()
            .success());
        let expected = graph(&app).unwrap();
        let saved = p.join("saved.app");
        copy(&app, &saved).unwrap();
        assert_eq!(graph(&saved).unwrap(), expected);
        assert!(Command::new("/bin/chmod")
            .arg("-N")
            .arg(saved.join("resource"))
            .status()
            .unwrap()
            .success());
        assert_ne!(graph(&saved).unwrap(), expected);
        assert!(Command::new("/usr/bin/xattr")
            .args(["-w", "test.atc.binding", "new"])
            .arg(&file)
            .status()
            .unwrap()
            .success());
        assert_ne!(graph(&app).unwrap(), expected);
        fs::set_permissions(&file, fs::Permissions::from_mode(0o700)).unwrap();
        assert_ne!(graph(&app).unwrap(), expected);
        fs::write(p.join("outside"), b"foreign").unwrap();
        for link in ["../outside", "../Graph.app/../outside", "loop", "missing"] {
            symlink(link, app.join("loop")).unwrap();
            assert!(graph(&app).is_err(), "{link}");
            fs::remove_file(app.join("loop")).unwrap();
        }
        symlink("../outside", app.join("escape")).unwrap();
        symlink("escape/child", app.join("traversal")).unwrap();
        assert!(graph(&app).is_err());
        fs::remove_file(app.join("escape")).unwrap();
        fs::remove_file(app.join("traversal")).unwrap();
        // Sparse large resource: hashing must not allocate proportional to file length.
        File::create(app.join("large"))
            .unwrap()
            .set_len(256 * 1024 * 1024)
            .unwrap();
        let large = graph(&app).unwrap();
        assert!(large
            .as_array()
            .unwrap()
            .iter()
            .any(|e| e["bytes"] == 256u64 * 1024 * 1024));
        assert!(copy(&app, &saved).is_err());
        fs::remove_dir_all(p).unwrap();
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
