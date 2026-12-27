//! Explicit Settings continuation on the existing native transaction owner.
use crate::native_adapter::NativeAdapter;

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
