//! Trusted confirmed invocation; preflight is real, mutation remains gated.
use crate::{
    maintenance::{Backend, Generation, Lifecycle, Purpose, Readiness, Work},
    native_adapter::NativeAdapter,
};

pub fn execute(
    adapter: &mut NativeAdapter,
    confirmed: bool,
    action: &str,
) -> Result<(), &'static str> {
    if !confirmed {
        return Err("maintenance_confirmation_required");
    }
    let purpose = match action {
        "signed_update" => Purpose::SignedUpdate,
        "restore_review" => Purpose::RestoreActivation,
        _ => return Err("maintenance_action_invalid"),
    };
    let mut lifecycle = Lifecycle::new(adapter.current_generation());
    lifecycle
        .execute(&mut Gate(adapter), purpose, || Err("mutation_disabled"))
        .map(|_| ())
        .map_err(|failure| failure.reason)
}

// The real lifecycle reaches the trusted begin boundary, probes its exact owned
// private channel, and refuses BEFORE journal/fence/shutdown until full bundle
// preservation is implemented. No caller can opt out of this guard.
struct Gate<'a>(&'a mut NativeAdapter);
impl Backend for Gate<'_> {
    fn begin(&mut self, _: Generation, _: Purpose) -> Result<(), &'static str> {
        self.0.preflight()?;
        Err("complete_bundle_checkpoint_required")
    }
    fn fence(&mut self, _: Generation) -> Result<(), &'static str> {
        Err("mutation_disabled")
    }
    fn drain(&mut self, _: Generation) -> Result<Work, &'static str> {
        Err("mutation_disabled")
    }
    fn stop_owned(&mut self, _: Generation) -> Result<(), &'static str> {
        Err("mutation_disabled")
    }
    fn acquire_home_lease(&mut self) -> Result<(), &'static str> {
        Err("mutation_disabled")
    }
    fn checkpoint(&mut self, _: Purpose) -> Result<(), &'static str> {
        Err("mutation_disabled")
    }
    fn start_paused(&mut self, _: Generation) -> Result<(), &'static str> {
        Err("mutation_disabled")
    }
    fn readiness(&mut self, _: Generation) -> Result<Readiness, &'static str> {
        Err("mutation_disabled")
    }
    fn stop_candidate(&mut self, _: Generation) -> Result<(), &'static str> {
        Err("mutation_disabled")
    }
    fn rollback(&mut self) -> Result<(), &'static str> {
        Err("mutation_disabled")
    }
    fn finish(&mut self, _: Generation, _: Purpose) -> Result<(), &'static str> {
        Err("mutation_disabled")
    }
}
