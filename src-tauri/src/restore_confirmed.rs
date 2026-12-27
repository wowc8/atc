//! Explicit Settings continuation on the existing native transaction owner.
use crate::native_adapter::NativeAdapter;

/// Retained-owner rollback only. Never reconstruct ownership from disk markers.
pub fn recover_source(
    owner: &mut NativeAdapter,
    confirmed: bool,
    operation: &str,
    transaction: &str,
) -> Result<serde_json::Value, &'static str> {
    if !confirmed {
        return Err("explicit_confirmation_required");
    }
    let ready = owner.restart_restored_source_paused(operation, transaction)?;
    let generation = ready["native_generation"]
        .as_u64()
        .ok_or("restore_generation_invalid")?;
    owner.commit_restored_source_rollback(
        operation,
        transaction,
        crate::maintenance::Generation(generation),
    )
}

pub fn execute(
    owner: &mut NativeAdapter,
    confirmed: bool,
    operation: &str,
    transaction: &str,
) -> Result<serde_json::Value, &'static str> {
    // Cancellation must be side-effect free, including before native preparation.
    if !confirmed {
        return Err("explicit_confirmation_required");
    }
    owner.stage_restored_candidate(operation, transaction)?;
    // Never retry, infer rollback, or discard custody on an uncertain acknowledgement.
    owner.activate_restored_destination(operation, transaction)
}
