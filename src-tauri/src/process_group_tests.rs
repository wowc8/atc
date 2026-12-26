use super::*;
use crate::maintenance::{Generation, OwnedBackend};
use std::{
    os::unix::process::CommandExt,
    process::Command,
    time::{Duration, Instant},
};

#[test]
fn live_descendant_blocks_after_direct_child_exits() {
    // Keep a parent outside the observed group to reap the surviving descendant.
    // An orphaned sleep depends on host init reaping: Darwin can return EPERM
    // for a zombie-only group. That must remain a production refusal, not absence.
    use std::io::{BufRead, BufReader, Write};
    use std::process::Stdio;
    let script = r#"
import os, subprocess, sys
read_fd, write_fd = os.pipe()
if os.fork() == 0:
    os.close(read_fd)
    descendant = subprocess.Popen(['/bin/sleep', '1'])
    os.setpgid(0, 0)  # Only the reaper leaves; the descendant stays in the group.
    os.write(write_fd, b'ready\n')
    os.close(write_fd)
    descendant.wait()
    os._exit(0)
os.close(write_fd)
assert os.read(read_fd, 6) == b'ready\n'
os.close(read_fd)
print('ready', flush=True)
assert sys.stdin.readline() == 'exit\n'
"#;
    let mut child = Command::new("python3")
        .args(["-c", script])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .process_group(0)
        .spawn()
        .unwrap();
    let group = OwnedProcessGroup::capture(child.id()).unwrap();
    let mut ready = String::new();
    BufReader::new(child.stdout.take().unwrap())
        .read_line(&mut ready)
        .unwrap();
    assert_eq!(ready, "ready\n");
    child.stdin.take().unwrap().write_all(b"exit\n").unwrap();
    assert!(child.wait().unwrap().success());
    let start = Instant::now();
    assert_eq!(
        group.wait_absent(Duration::from_millis(30)),
        Err("owned_process_group_exit_timeout")
    );
    assert!(start.elapsed() < Duration::from_secs(1));
    group.wait_absent(Duration::from_secs(4)).unwrap();
}

#[test]
fn unreaped_group_fails_closed_until_parent_reaps() {
    let mut child = Command::new("/bin/sleep")
        .arg("0.05")
        .process_group(0)
        .spawn()
        .unwrap();
    let group = OwnedProcessGroup::capture(child.id()).unwrap();
    std::thread::sleep(Duration::from_millis(200));
    // Do not wait/try_wait yet: retain the zombie to exercise Darwin's EPERM.
    // SAFETY: validated owned group, signal zero is observation only.
    let result = unsafe { kill(-group.pgid, 0) };
    let errno = std::io::Error::last_os_error().raw_os_error();
    eprintln!("unreaped group query: result={result}, errno={errno:?}");
    if result == -1 {
        assert_ne!(errno, Some(3), "unreaped group must not be absent");
    }
    assert!(group.wait_absent(Duration::ZERO).is_err());
    assert!(child.wait().unwrap().success());
    group.wait_absent(Duration::from_secs(1)).unwrap();
}

#[test]
fn owner_prerequisite_requires_exact_generation_and_keeps_reservation() {
    let mut child = Command::new("/bin/sleep")
        .arg("0.1")
        .process_group(0)
        .spawn()
        .unwrap();
    let group = OwnedProcessGroup::capture(child.id()).unwrap();
    let mut owner = OwnedBackend::default();
    let generation = owner.reserve().unwrap();
    owner.attach_process_group(generation, (), group).unwrap();
    assert_eq!(
        owner.verify_group_exit_prerequisite(Generation(99), Duration::ZERO),
        Err("ownership_mismatch")
    );
    assert!(owner
        .verify_group_exit_prerequisite(generation, Duration::from_millis(10))
        .is_err());
    child.wait().unwrap();
    owner
        .verify_group_exit_prerequisite(generation, Duration::from_secs(1))
        .unwrap();
    assert!(owner.owns(generation));
    assert!(owner.reserve().is_err());
    // Group absence does not invent the missing universal lease.
    use crate::maintenance::Backend;
    let mut adapter = crate::native_adapter::NativeAdapter::provision(generation).unwrap();
    assert_eq!(
        adapter.acquire_home_lease(),
        Err("native_home_lease_unavailable")
    );
}

#[test]
fn missing_group_and_invalid_identifiers_fail_closed() {
    assert!(OwnedProcessGroup::capture(0).is_err());
    assert!(OwnedProcessGroup::capture(u32::MAX).is_err());
    assert!(OwnedProcessGroup::capture(std::process::id()).is_err());
    let mut owner = OwnedBackend::default();
    let generation = owner.reserve().unwrap();
    owner.attach(generation, ()).unwrap();
    assert_eq!(
        owner.verify_group_exit_prerequisite(generation, Duration::ZERO),
        Err("owned_process_group_missing")
    );
}
