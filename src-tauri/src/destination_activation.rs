//! Cross-home handoff on the existing desktop owner. Never reconstruct lost custody.
use super::NativeAdapter;
use crate::maintenance::{Backend, Generation, Purpose};
use serde_json::{json, Value};
use std::{
    fs,
    io::Read,
    os::unix::fs::OpenOptionsExt,
    path::{Path, PathBuf},
    time::Duration,
};

fn read(path: &Path) -> Result<Value, &'static str> {
    let mut file = fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .map_err(|_| "destination_evidence_uncertain")?;
    if !file
        .metadata()
        .map_err(|_| "destination_evidence_uncertain")?
        .is_file()
    {
        return Err("destination_evidence_uncertain");
    }
    let mut bytes = Vec::new();
    file.by_ref()
        .take(65537)
        .read_to_end(&mut bytes)
        .map_err(|_| "destination_evidence_uncertain")?;
    if bytes.len() > 65536 {
        return Err("destination_evidence_uncertain");
    }
    serde_json::from_slice(&bytes).map_err(|_| "destination_evidence_uncertain")
}
fn publish(path: &Path, value: &Value) -> Result<(), &'static str> {
    super::restored_transaction::write_receipt(
        path,
        &serde_json::to_vec(value).map_err(|_| "destination_evidence_uncertain")?,
    )
}
fn absent(path: &Path) -> Result<(), &'static str> {
    match fs::symlink_metadata(path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        _ => Err("destination_recovery_required"),
    }
}
fn metadata(home: &Path) -> Result<PathBuf, &'static str> {
    if home
        .canonicalize()
        .map_err(|_| "destination_home_invalid")?
        != home
        || !fs::symlink_metadata(home.join(".atc"))
            .map_err(|_| "destination_home_invalid")?
            .is_dir()
    {
        return Err("destination_home_invalid");
    }
    Ok(home.join(".atc"))
}

impl NativeAdapter {
    /// Durable routing is evidence, never child adoption. Incomplete/ambiguous
    /// selection refuses startup rather than silently reopening the old source.
    pub fn resolve_runtime_home(source: &Path) -> Result<PathBuf, &'static str> {
        let selection = source.join(".atc/selected-home.json");
        match fs::symlink_metadata(&selection) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(source.into()),
            _ => {}
        }
        let record = read(&selection)?;
        let home = PathBuf::from(
            record["home"]
                .as_str()
                .ok_or("destination_selection_invalid")?,
        );
        let parent = metadata(&home)?;
        metadata(source)?;
        if record["version"] != 1
            || record["state"] != "destination_selected"
            || record["source_home"].as_str() != source.to_str()
            || home == source
            || record["native_generation"].as_u64().is_none()
            || record["source_generation"]
                .as_u64()
                .and_then(|n| n.checked_add(1))
                != record["native_generation"].as_u64()
            || record["agents_paused"] != true
            || record["auto_resume"] != false
            || read(&source.join(".atc/selected-home-complete.json"))? != record
            || read(&parent.join("destination-selection.json"))? != record
            || read(&parent.join("destination-complete.json"))? != record
        {
            return Err("destination_recovery_required");
        }
        crate::maintenance_journal::ensure_clear(&source.join(".atc/maintenance-intent.json"))?;
        crate::maintenance_journal::ensure_clear(&parent.join("maintenance-intent.json"))?;
        for path in [
            home.join(".atc-staging-incomplete.json"),
            home.parent().unwrap().join(format!(
                ".atc-stage-{}.json",
                home.file_name()
                    .unwrap()
                    .to_str()
                    .ok_or("destination_home_invalid")?
            )),
        ] {
            absent(&path)?;
        }
        // Chained selections require a new explicit transaction/routing design.
        absent(&parent.join("selected-home.json"))?;
        Ok(home)
    }

    /// Full retained-custody continuation. Errors AFTER transfer keep the exact
    /// destination authoritative; callers must not automatically rollback/replay.
    pub fn activate_restored_destination(
        &mut self,
        operation: &str,
        transaction: &str,
    ) -> Result<Value, &'static str> {
        self.activate_destination_with_hook(operation, transaction, |_| Ok(()))
    }

    pub(super) fn activate_destination_with_hook(
        &mut self,
        operation: &str,
        transaction: &str,
        boundary: impl Fn(&str) -> Result<(), &'static str>,
    ) -> Result<Value, &'static str> {
        if self.purpose != Some(Purpose::RestoreActivation)
            || self.rolled_back
            || self.replacement.is_some()
        {
            return Err("destination_not_ready");
        }
        let old = self.current;
        let next = Generation(old.0.checked_add(1).ok_or("generation_exhausted")?);
        self.acquire_home_lease()?;
        let journal = self.journal.clone().ok_or("maintenance_home_invalid")?;
        let source = journal
            .parent()
            .and_then(|p| p.parent())
            .ok_or("maintenance_home_invalid")?
            .to_path_buf();
        let parent = metadata(&source)?;
        let checkpoint = read(&parent.join("restored-source-checkpoint.json"))?;
        super::checkpoint_integrity::verify(
            &parent,
            self.checkpoint_record
                .as_deref()
                .ok_or("restore_source_not_checkpointed")?,
        )?;
        let intent = read(&journal)?;
        if intent["purpose"] != "restore_activation"
            || intent["current_generation"] != old.0
            || intent["candidate_generation"] != next.0
            || intent["rollback_generation"].as_u64() != old.0.checked_add(2)
        {
            return Err("restore_intent_mismatch");
        }
        let destination = self
            .restored_destination
            .as_mut()
            .ok_or("restore_candidate_custody_missing")?;
        if destination.ready != Some(next) || self.stopped_candidate {
            return Err("destination_not_ready");
        }
        destination.acquire_home_lease()?;
        destination.normal_readiness(next)?;
        let home = destination
            .journal
            .as_ref()
            .and_then(|p| p.parent())
            .and_then(|p| p.parent())
            .ok_or("destination_home_invalid")?
            .to_path_buf();
        let dest_parent = metadata(&home)?;
        let replacement = destination
            .replacement
            .as_ref()
            .ok_or("replacement_missing")?;
        let identity = replacement
            .adapter
            .identity
            .as_ref()
            .ok_or("restore_identity_missing")?;
        let ready = super::restored_candidate::restored_ready::record(
            &checkpoint,
            operation,
            transaction,
            old,
            next,
            &home,
            identity,
        )?;
        if read(&parent.join("restored-destination-ready.json"))? != ready
            || read(&parent.join("transaction-state.json"))?["phase"]
                != format!("restore_destination_ready_paused_{}", next.0)
            || read(&home.join("generation-receipt.json"))? != checkpoint["destination"]
        {
            return Err("destination_binding_mismatch");
        }
        crate::maintenance_journal::ensure_clear(&dest_parent.join("maintenance-intent.json"))?;
        let policy: Value = {
            let mut value = checkpoint["destination"].clone();
            value
                .as_object_mut()
                .ok_or("destination_binding_mismatch")?
                .remove("state");
            value.as_object_mut().unwrap().remove("database_sha256");
            value
        };
        let reservation = home.parent().unwrap().join(format!(
            ".atc-stage-{}.json",
            home.file_name()
                .unwrap()
                .to_str()
                .ok_or("destination_home_invalid")?
        ));
        let blocker = home.join(".atc-staging-incomplete.json");
        if read(&blocker)? != policy || read(&reservation)? != policy {
            return Err("destination_binding_mismatch");
        }
        let selection = json!({"version":1,"state":"destination_selected", "source_home":source,
            "home":home,"operation_id":operation,"transaction_id":transaction,
            "source_generation":old.0,"native_generation":next.0,"identity":identity,
            "checkpoint_sha256":super::checkpoint_integrity::digest(self.checkpoint_record.as_deref().unwrap()),
            "source_checkpoint_sha256":super::checkpoint_integrity::digest(&fs::read(parent.join("restored-source-checkpoint.json")).map_err(|_| "restore_checkpoint_missing")?),
            "destination":checkpoint["destination"],"agents_paused":true,"auto_resume":false});
        let ledger = self
            .runtime_ledger
            .clone()
            .ok_or("runtime_ledger_missing")?;
        let mut ledger = ledger.lock().map_err(|_| "runtime_ledger_poisoned")?;
        ledger.verify_child_identity(old, |child| {
            self.managed_child
                .as_ref()
                .is_some_and(|owned| std::sync::Arc::ptr_eq(child, owned))
        })?;
        ledger.verify_group_exit_prerequisite(old, Duration::from_secs(2))?;
        let group = replacement
            .group
            .as_ref()
            .map_err(|_| "replacement_group_uncertain")?
            .clone();
        // Refuse collisions before writing any selection or changing ownership.
        for path in [
            parent.join("selected-home.json"),
            parent.join("selected-home-complete.json"),
            dest_parent.join("destination-selection.json"),
            dest_parent.join("destination-complete.json"),
        ] {
            absent(&path)?;
        }
        publish(&parent.join("selected-home.json"), &selection)?;
        publish(&dest_parent.join("destination-selection.json"), &selection)?;
        boundary("before_transfer")?;
        ledger
            .replace_stopped(old, next, replacement.child.clone(), group)
            .map_err(|_| "ownership_mismatch")?;
        // No fallible operation between ledger transfer and changing the adapter's
        // actual child/channel/lease/root. Old source authority remains retained.
        let mut replacement = destination.replacement.take().unwrap();
        let source_transport = self.owned.take();
        self.managed_child = Some(replacement.child);
        self.owned = replacement.adapter.owned.take();
        self.identity = replacement.adapter.identity.take();
        self.current = next;
        self.journal = Some(dest_parent.join("maintenance-intent.json"));
        self.database = None;
        self.ready = None;
        // Retain source canonical lease in the emptied destination holder. It is
        // now recovery history, never the live runtime owner.
        destination.owned = source_transport;
        destination.journal = Some(journal.clone());
        destination.ready = None;
        drop(ledger);
        boundary("after_transfer")?;
        super::transaction_files::phase(
            &parent,
            &format!("restore_destination_handoff_committed_{}", next.0),
        )?;
        boundary("after_commit")?;
        // Lost acknowledgement may follow admission opening.
        self.destination_may_be_admitted = true;
        let reply = self.owned_request("destination_activate")?;
        boundary("activation_ack_lost")?;
        let ack: Value =
            serde_json::from_slice(&reply).map_err(|_| "destination_activation_invalid")?;
        let expected = json!({"activated":true,"selection":selection,"agents_paused":true,"auto_resume":false});
        if ack != expected {
            return Err("destination_activation_invalid");
        }
        publish(&parent.join("destination-activation-ack.json"), &ack)?;
        publish(&dest_parent.join("destination-activation-ack.json"), &ack)?;
        // Admission may already be open even if either publication failed.
        boundary("after_activation")?;
        super::payload_checkpoint::retain_completed(&parent, old, next)?;
        let history = parent.join(format!("native-history-{}-{}", old.0, next.0));
        super::checkpoint_integrity::verify(&history, self.checkpoint_record.as_deref().unwrap())?;
        if read(&parent.join("selected-home.json"))? != selection
            || read(&dest_parent.join("destination-selection.json"))? != selection
            || read(&parent.join("destination-activation-ack.json"))? != expected
            || read(&dest_parent.join("destination-activation-ack.json"))? != expected
            || read(&blocker)? != policy
            || read(&reservation)? != policy
        {
            return Err("destination_completion_invalid");
        }
        self.owned.as_ref().unwrap().validate_retained_lease()?;
        self.restored_destination
            .as_ref()
            .unwrap()
            .owned
            .as_ref()
            .unwrap()
            .validate_retained_lease()?;
        // Preserve the exact reservations before removing them. BOTH routing
        // records remain startup blockers until both completion records are synced.
        for (path, name) in [
            (&blocker, "generation-blocker.json"),
            (&reservation, "generation-reservation.json"),
        ] {
            fs::hard_link(path, history.join(name)).map_err(|_| "destination_cleanup_uncertain")?;
        }
        fs::File::open(&history)
            .and_then(|f| f.sync_all())
            .map_err(|_| "destination_cleanup_uncertain")?;
        boundary("before_cleanup")?;
        fs::remove_file(&blocker)
            .and_then(|_| fs::File::open(&home)?.sync_all())
            .and_then(|_| fs::remove_file(&reservation))
            .and_then(|_| fs::File::open(home.parent().unwrap())?.sync_all())
            .map_err(|_| "destination_cleanup_uncertain")?;
        crate::maintenance_journal::finish_destination_owned(&journal, old, next)?;
        boundary("after_cleanup")?;
        publish(&parent.join("selected-home-complete.json"), &selection)?;
        publish(&dest_parent.join("destination-complete.json"), &selection)?;
        // Completed history owns no live candidate; release retired source.
        drop(self.restored_destination.take());
        self.fenced = false;
        self.purpose = None;
        // New operations must checkpoint destination configuration, never source.
        if let Some((_, config)) = self.checkpoint_sources.as_mut() {
            *config = home.join("config.yaml");
        }
        Ok(
            json!({"state":"destination_activated","native_generation":next.0,"home":home,
            "agents_paused":true,"auto_resume":false,"admission_fenced":false}),
        )
    }
}
