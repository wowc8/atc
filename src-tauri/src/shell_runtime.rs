//! Backend spawned by the new shell itself; no cross-process Child adoption.
use super::*;
use crate::{shell_continuation::Ready, update_shell_stage::Continuation};
use std::{os::fd::AsRawFd, path::Path};

impl NativeAdapter {
    pub(crate) fn provision_shell_runtime(
        session: &crate::shell_continuation::Session,
        program: &Path,
        port: u16,
        ledger: RuntimeLedger,
    ) -> Result<Self, &'static str> {
        let c = &session.continuation;
        crate::update_shell_stage::validate_lease(c, &session.lease)?;
        let journal = c.home.join(".atc/maintenance-intent.json");
        crate::maintenance_journal::validate_update(
            &journal,
            Generation(c.old_generation),
            Generation(c.generation),
        )?;
        let mut owner = Self::provision_owned(Generation(c.old_generation))?;
        owner.journal = Some(journal);
        owner.owned.as_mut().unwrap().pin_root(&c.home)?;
        owner
            .owned
            .as_mut()
            .unwrap()
            .inherit_retained(session.lease.as_raw_fd())?;
        owner.bind_public_port(port)?;
        owner.bind_normal_command(program.to_path_buf(), vec![])?;
        owner.bind_candidate_command(
            program.to_path_buf(),
            vec!["--maintenance-review-worker".into()],
        )?;
        owner.bind_runtime_ledger(ledger);
        owner.identity = Some((c.instance.clone(), c.backend_generation.clone()));
        owner.purpose = Some(Purpose::SignedUpdate);
        owner.fenced = true;
        Ok(owner)
    }

    pub(crate) fn start_shell_runtime(&mut self, c: &Continuation) -> Result<(), &'static str> {
        self.start_normal(Generation(c.generation))
    }

    pub(crate) fn shell_runtime_ready(&mut self, c: &Continuation) -> Result<Ready, &'static str> {
        self.normal_readiness(Generation(c.generation))?;
        let identity = self
            .replacement
            .as_ref()
            .unwrap()
            .adapter
            .identity
            .clone()
            .unwrap();
        let receipt = Ready {
            continuation: c.clone(),
            identity,
            ui_ready: true,
            agents_paused: true,
            admission_fenced: true,
        };
        receipt.validate(c)?;
        Ok(receipt)
    }

    /// Called only after the live commit message AND kernel-observed old-shell
    /// exit. The new shell already owns this exact child and private transport.
    pub(crate) fn activate_shell_runtime(&mut self, c: &Continuation) -> Result<(), &'static str> {
        self.shell_runtime_ready(c)?;
        let generation = Generation(c.generation);
        let replacement = self.replacement.as_ref().ok_or("replacement_missing")?;
        let group = replacement
            .group
            .as_ref()
            .map_err(|_| "replacement_group_uncertain")?
            .clone();
        let ledger = self
            .runtime_ledger
            .as_ref()
            .ok_or("runtime_ledger_missing")?
            .clone();
        let mut ledger = ledger.lock().map_err(|_| "runtime_ledger_poisoned")?;
        ledger.reserve_continuation(generation)?;
        ledger
            .attach_process_group(generation, replacement.child.clone(), group)
            .map_err(|_| "ownership_mismatch")?;
        let mut replacement = self.replacement.take().unwrap();
        self.managed_child = Some(replacement.child);
        self.owned = replacement.adapter.owned.take();
        self.identity = replacement.adapter.identity.take();
        self.current = generation;
        self.ready = None;
        let journal = self.journal.as_ref().unwrap();
        let parent = journal.parent().unwrap();
        transaction_files::phase(
            parent,
            &format!("normal_handoff_committed_{}", generation.0),
        )?;
        let response: serde_json::Value =
            serde_json::from_slice(&self.owned_request("replacement_activate")?)
                .map_err(|_| "replacement_activation_invalid")?;
        if response["activated"] != true {
            return Err("replacement_activation_refused");
        }
        let journal = self.journal.as_ref().unwrap();
        payload_checkpoint::retain_completed(
            journal.parent().unwrap(),
            Generation(c.old_generation),
            generation,
        )?;
        crate::maintenance_journal::finish_update(
            journal,
            Generation(c.old_generation),
            generation,
        )?;
        self.fenced = false;
        self.purpose = None;
        Ok(())
    }
}
