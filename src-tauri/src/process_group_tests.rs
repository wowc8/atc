use super::*;
use crate::maintenance::{Generation, OwnedBackend};
use std::{
    os::unix::process::CommandExt,
    process::Command,
    time::{Duration, Instant},
};

#[test]
fn live_descendant_blocks_after_direct_child_exits() {
    // No production state, provider or network. Descendant exits on its own.
    let mut child = Command::new("/bin/sh")
        .args(["-c", "sleep 1 & exit 0"])
        .process_group(0)
        .spawn()
        .unwrap();
    let group = OwnedProcessGroup::capture(child.id()).unwrap();
    child.wait().unwrap();
    let start = Instant::now();
    assert_eq!(
        group.wait_absent(Duration::from_millis(30)),
        Err("owned_process_group_exit_timeout")
    );
    assert!(start.elapsed() < Duration::from_secs(1));
    group.wait_absent(Duration::from_secs(4)).unwrap();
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
