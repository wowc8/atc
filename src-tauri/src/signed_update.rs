//! Native-only updater candidate custody. No paths, bytes or plugin resources cross IPC.
use crate::{
    maintenance::{Lifecycle, Purpose},
    BackendState,
};
use std::sync::Mutex;
use tauri::Manager;
use tauri_plugin_updater::{Update, UpdaterExt};

// Deliberately not a feature/env/webview switch. Replace only after the signed
// disposable installed-app acceptance matrix in the handoff is independently accepted.
const SIGNED_FIXTURE_ACCEPTED: bool = false;

#[derive(Default)]
pub(crate) struct Candidates(pub Mutex<Slot>);
#[derive(Default)]
pub(crate) struct Slot {
    epoch: u64,
    downloading: bool,
    verified: Option<Verified>,
}
struct Verified {
    update: Update,
    bytes: Vec<u8>,
}
#[derive(serde::Serialize)]
pub(crate) struct Prepared {
    version: Option<String>,
    state: &'static str,
    install_enabled: bool,
}

#[tauri::command]
pub(crate) async fn updater_prepare(app: tauri::AppHandle) -> Result<Prepared, String> {
    let epoch = {
        let state = app.state::<Candidates>();
        let mut slot = state.0.lock().map_err(|_| "updater_busy")?;
        if slot.downloading {
            return Err("updater_busy".into());
        }
        slot.epoch = slot.epoch.checked_add(1).ok_or("updater_epoch_exhausted")?;
        slot.verified = None;
        slot.downloading = true;
        slot.epoch
    };
    let result = async {
        let update = app
            .updater_builder()
            .timeout(std::time::Duration::from_secs(60))
            .build()
            .map_err(|_| "updater_configuration_invalid")?
            .check()
            .await
            .map_err(|_| "updater_check_failed")?;
        let Some(update) = update else {
            return Ok(None);
        };
        // Established plugin verifies the configured signature before returning bytes.
        // The exact Update (including target/install context) stays paired with bytes.
        let bytes = update
            .download(|_, _| {}, || {})
            .await
            .map_err(|_| "updater_download_or_signature_failed")?;
        Ok::<_, &'static str>(Some(Verified { update, bytes }))
    }
    .await;
    let state = app.state::<Candidates>();
    let mut slot = state.0.lock().map_err(|_| "updater_busy")?;
    if slot.epoch != epoch {
        return Err("updater_cancelled".into());
    }
    slot.downloading = false;
    slot.verified = result.map_err(str::to_string)?;
    Ok(Prepared {
        version: slot.verified.as_ref().map(|v| v.update.version.clone()),
        state: if slot.verified.is_some() {
            "verified"
        } else {
            "up_to_date"
        },
        install_enabled: SIGNED_FIXTURE_ACCEPTED && cfg!(target_os = "macos"),
    })
}

#[tauri::command]
pub(crate) fn updater_cancel(state: tauri::State<'_, Candidates>) -> Result<(), String> {
    let mut slot = state.0.lock().map_err(|_| "updater_busy")?;
    slot.cancel().map_err(str::to_string)
}
impl Slot {
    fn cancel(&mut self) -> Result<(), &'static str> {
        self.epoch = self.epoch.checked_add(1).ok_or("updater_epoch_exhausted")?;
        self.verified = None;
        self.downloading = false;
        Ok(())
    }
}

#[tauri::command]
pub(crate) async fn updater_install_confirmed(
    app: tauri::AppHandle,
    confirmed: bool,
) -> Result<(), String> {
    if !confirmed {
        return Err("maintenance_confirmation_required".into());
    }
    // Before journal, fence, drain or shutdown; unavailable acceptance cannot
    // interrupt a live backend. No frontend-supplied flag can change this gate.
    if !SIGNED_FIXTURE_ACCEPTED || !cfg!(target_os = "macos") {
        return Err("signed_fixture_acceptance_required".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let candidates = app.state::<Candidates>();
        // Hold through commit: cancellation wins before this lock, never during mutation.
        let mut slot = candidates.0.lock().map_err(|_| "updater_busy")?;
        let verified = slot.verified.take().ok_or("verified_update_required")?;
        let state = app.state::<BackendState>();
        let mut owner = state.maintenance.lock().map_err(|_| "maintenance_busy")?;
        let adapter = owner.as_mut().ok_or("maintenance_owner_missing")?;
        adapter.preflight()?;
        let mut lifecycle = Lifecycle::new(adapter.current_generation());
        lifecycle
            .execute(adapter, Purpose::SignedUpdate, || {
                // install re-verifies these same bytes with this same Update object's key.
                verified
                    .update
                    .install(&verified.bytes)
                    .map_err(|_| "signed_install_failed")
            })
            .map(|_| ())
            .map_err(|failure| failure.reason)
    })
    .await
    .map_err(|_| "updater_worker_failed".to_string())?
    .map_err(str::to_string)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn cancel_invalidates_inflight_completion_without_filesystem_mutation() {
        let home = std::env::temp_dir().join(format!("atc-update-cancel-{}", std::process::id()));
        std::fs::create_dir(&home).unwrap();
        let app = home.join("Fixture.app");
        std::fs::create_dir(&app).unwrap();
        std::fs::write(app.join("resource"), b"canonical bundle").unwrap();
        std::fs::write(home.join("database"), b"canonical database").unwrap();
        let mut slot = Slot {
            epoch: 7,
            downloading: true,
            verified: None,
        };
        let inflight = slot.epoch;
        slot.cancel().unwrap();
        assert_ne!(inflight, slot.epoch);
        assert!(!slot.downloading);
        assert!(slot.verified.is_none());
        assert!(!home.join("maintenance-intent.json").exists());
        assert_eq!(
            std::fs::read(app.join("resource")).unwrap(),
            b"canonical bundle"
        );
        assert_eq!(
            std::fs::read(home.join("database")).unwrap(),
            b"canonical database"
        );
        std::fs::remove_dir_all(home).unwrap();
    }
}
