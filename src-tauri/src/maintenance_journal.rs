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
    for entry in [path.to_path_buf(), path.with_extension("cleanup-pending")] {
        match fs::symlink_metadata(entry) {
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => (),
            _ => return Err("maintenance_recovery_required"),
        }
    }
    Ok(())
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

pub fn validate_restore_rollback(
    path: &Path,
    old: Generation,
    next: Generation,
) -> Result<(), &'static str> {
    let record: serde_json::Value =
        serde_json::from_slice(&fs::read(path).map_err(|_| "restore_intent_invalid")?)
            .map_err(|_| "restore_intent_invalid")?;
    if record["purpose"] != "restore_activation"
        || record["current_generation"] != old.0
        || old.0.checked_add(2) != Some(next.0)
        || record["rollback_generation"] != next.0
        || record["candidate_generation"] != old.0 + 1
    {
        return Err("restore_intent_mismatch");
    }
    Ok(())
}

pub fn finish_restore_rollback(
    path: &Path,
    old: Generation,
    next: Generation,
) -> Result<(), &'static str> {
    validate_restore_rollback(path, old, next)?;
    let parent = path.parent().ok_or("maintenance_home_invalid")?;
    let receipt: serde_json::Value = serde_json::from_slice(
        &fs::read(parent.join("restored-source-rollback-commit.json"))
            .map_err(|_| "restore_commit_invalid")?,
    )
    .map_err(|_| "restore_commit_invalid")?;
    let phase: serde_json::Value = serde_json::from_slice(
        &fs::read(parent.join("transaction-state.json")).map_err(|_| "restore_commit_invalid")?,
    )
    .map_err(|_| "restore_commit_invalid")?;
    if receipt["source_generation"] != old.0
        || receipt["native_generation"] != next.0
        || receipt["state"] != "source_rollback_committed"
        || phase["phase"] != format!("restore_source_handoff_committed_{}", next.0)
        || crate::native_adapter::NativeAdapter::validate_restore_history(
            path, old, next, &receipt, &phase,
        )
        .is_err()
    {
        return Err("restore_commit_invalid");
    }
    clear_durably(path).map_err(|_| "restore_intent_uncertain")
}

/// Only called after the retained owner validated exact private activation,
/// both leases and immutable source history. This is not disk replay authority.
pub(crate) fn finish_destination_owned(
    path: &Path,
    old: Generation,
    next: Generation,
) -> Result<(), &'static str> {
    let parent = path.parent().ok_or("maintenance_home_invalid")?;
    let read = |path: &Path| -> Result<serde_json::Value, &'static str> {
        serde_json::from_slice(&fs::read(path).map_err(|_| "destination_completion_invalid")?)
            .map_err(|_| "destination_completion_invalid")
    };
    let intent = read(path)?;
    let selection = read(&parent.join("selected-home.json"))?;
    let ack = read(&parent.join("destination-activation-ack.json"))?;
    let phase = read(&parent.join("transaction-state.json"))?;
    let history = parent.join(format!("native-history-{}-{}", old.0, next.0));
    if old.0.checked_add(1) != Some(next.0)
        || intent["purpose"] != "restore_activation"
        || intent["current_generation"] != old.0
        || intent["candidate_generation"] != next.0
        || selection["source_generation"] != old.0
        || selection["native_generation"] != next.0
        || selection["source_home"].as_str() != parent.parent().and_then(|p| p.to_str())
        || ack
            != serde_json::json!({"activated":true,"selection":selection,"agents_paused":true,"auto_resume":false})
        || phase["phase"] != format!("restore_destination_handoff_committed_{}", next.0)
        || read(&history.join("maintenance-intent.json"))? != intent
        || read(&history.join("transaction-state.json"))? != phase
    {
        return Err("destination_completion_invalid");
    }
    clear_durably(path).map_err(|_| "destination_cleanup_uncertain")
}

pub fn finish_update(path: &Path, old: Generation, next: Generation) -> Result<(), &'static str> {
    validate_update(path, old, next)?;
    clear_durably(path).map_err(|_| "update_intent_uncertain")
}

// Establish a second durable blocker BEFORE unlinking intent. Open the parent
// before either unlink; read-denied directories therefore retain the original.
// On any fallible cleanup step the guard survives and ensure_clear refuses.
// Guard unlink is deliberately last: do NOT add a fallible sync after it.
// A crash may resurrect that last unlink (conservative recovery), never grant
// startup after a reported cleanup error.
fn clear_durably(path: &Path) -> std::io::Result<()> {
    clear_with_sync(path, |directory| directory.sync_all())
}

fn clear_with_sync(
    path: &Path,
    sync_after_unlink: impl FnOnce(&fs::File) -> std::io::Result<()>,
) -> std::io::Result<()> {
    let directory = fs::File::open(path.parent().unwrap())?;
    let guard = path.with_extension("cleanup-pending");
    fs::hard_link(path, &guard)?;
    directory.sync_all()?;
    fs::remove_file(path)?;
    sync_after_unlink(&directory)?;
    fs::remove_file(guard)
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
    clear_durably(path).map_err(|_| "quit_intent_uncertain")
}

fn reserve_kind(
    path: &Path,
    current: Generation,
    purpose: &str,
    candidate: u64,
    rollback: u64,
) -> Result<(), &'static str> {
    ensure_clear(path)?;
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
