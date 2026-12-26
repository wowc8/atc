//! Write-once crash blocker, NOT a DB lease, checkpoint, or recovery authority.
//! Trusted native runtime directory only. Never delete/repair automatically.
use crate::maintenance::{Generation, Purpose};
use std::{
    fs::{self, OpenOptions},
    io::Write,
    path::Path,
};

/// Any entry (including corrupt, empty or dangling symlink) requires recovery.
/// Only absence permits ordinary native startup; IO uncertainty fails closed.
pub fn ensure_clear(path: &Path) -> Result<(), &'static str> {
    match fs::symlink_metadata(path) {
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(()),
        _ => Err("maintenance_recovery_required"),
    }
}

/// Reserve intent before fencing; fixed schema/size, exclusive no-clobber create,
/// file sync then parent sync. An interrupted/failed write retains the blocker.
/// Caller must run filesystem work on a blocking worker when invoked from async.
/// No checkpoint is claimed: every mutation stage still refuses in NativeAdapter.
pub fn reserve(path: &Path, current: Generation, purpose: Purpose) -> Result<(), &'static str> {
    let candidate = current.0.checked_add(1).ok_or("generation_exhausted")?;
    let rollback = current.0.checked_add(2).ok_or("generation_exhausted")?;
    let purpose = match purpose {
        Purpose::SignedUpdate => "signed_update",
        Purpose::RestoreActivation => "restore_activation",
    };
    reserve_kind(path, current, purpose, candidate, rollback)
}

pub fn validate_update(path: &Path, old: Generation, next: Generation) -> Result<(), &'static str> {
    let record: serde_json::Value =
        serde_json::from_slice(&fs::read(path).map_err(|_| "update_intent_uncertain")?)
            .map_err(|_| "update_intent_uncertain")?;
    if record["purpose"] != "signed_update"
        || record["current_generation"] != old.0
        || (record["candidate_generation"] != next.0 && record["rollback_generation"] != next.0)
    {
        return Err("update_intent_mismatch");
    }
    Ok(())
}

pub fn finish_update(path: &Path, old: Generation, next: Generation) -> Result<(), &'static str> {
    validate_update(path, old, next)?;
    fs::remove_file(path)
        .and_then(|_| fs::File::open(path.parent().unwrap())?.sync_all())
        .map_err(|_| "update_intent_uncertain")
}

pub fn reserve_quit(path: &Path, current: Generation) -> Result<(), &'static str> {
    reserve_kind(path, current, "normal_quit", current.0, current.0)
}

pub fn reserve_runtime_failure(path: &Path, current: Generation) -> Result<(), &'static str> {
    reserve_kind(path, current, "runtime_death", current.0, current.0)
}

/// Only a proven natural shutdown may clear its own quit intent. Update/recovery
/// blockers, including malformed records, are never cleared here.
pub fn finish_quit(path: &Path, current: Generation) -> Result<(), &'static str> {
    let record: serde_json::Value =
        serde_json::from_slice(&fs::read(path).map_err(|_| "quit_intent_uncertain")?)
            .map_err(|_| "quit_intent_uncertain")?;
    if record["purpose"] != "normal_quit" || record["current_generation"] != current.0 {
        return Err("quit_intent_mismatch");
    }
    fs::remove_file(path)
        .and_then(|_| fs::File::open(path.parent().unwrap())?.sync_all())
        .map_err(|_| "quit_intent_uncertain")
}

fn reserve_kind(
    path: &Path,
    current: Generation,
    purpose: &str,
    candidate: u64,
    rollback: u64,
) -> Result<(), &'static str> {
    let bytes = serde_json::to_vec(&serde_json::json!({
        "protocol_version": 1, "phase": "intent", "purpose": purpose,
        "current_generation": current.0, "candidate_generation": candidate,
        "rollback_generation": rollback, "checkpoint": "unavailable",
        "activation_allowed": false
    }))
    .map_err(|_| "maintenance_journal_invalid")?;
    if !path.is_absolute() || bytes.len() > 1024 {
        return Err("maintenance_journal_invalid");
    }
    let parent = path.parent().ok_or("maintenance_journal_invalid")?;
    let directory = fs::File::open(parent).map_err(|_| "maintenance_journal_io")?;
    let mut options = OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options
        .open(path)
        .map_err(|_| "maintenance_recovery_required")?;
    file.write_all(&bytes)
        .and_then(|()| file.sync_all())
        .and_then(|()| directory.sync_all())
        .map_err(|_| "maintenance_journal_io")
}

#[cfg(all(test, unix))]
#[path = "maintenance_journal_tests.rs"]
mod tests;
