//! Desktop wrappers: explicit preparation/selection followed by a separate relaunch.
use crate::{fresh_recovery, BackendState};
use std::path::PathBuf;
use tauri::Manager;

pub fn selection_root(app: &tauri::AppHandle) -> Result<PathBuf, String> {
    // Read this BEFORE touching app-data: the legacy original can be the whole
    // user home. No pointer, directory or relocation writes belong in that home.
    if let Some(path) = std::env::var_os("ATC_FRESH_RECOVERY_STORE") {
        return fresh_recovery::configured_store(std::path::Path::new(&path))
            .map_err(str::to_string);
    }
    let data = app
        .path()
        .app_data_dir()
        .map_err(|_| "fresh_store_unavailable")?;
    std::fs::create_dir_all(&data).map_err(|_| "fresh_store_unavailable")?;
    fresh_recovery::private_directory(&data.join("fresh-recovery")).map_err(str::to_string)
}

#[tauri::command]
pub async fn recovery_fresh_prepare_confirmed(
    app: tauri::AppHandle,
    source: String,
    operation: String,
    transaction: String,
    confirmed: bool,
) -> Result<serde_json::Value, String> {
    if !confirmed {
        return Err("explicit_confirmation_required".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        let review = state.review.lock().map_err(|_| "review_busy")?;
        let owner = state.maintenance.lock().map_err(|_| "maintenance_busy")?;
        let child = state.child.lock().map_err(|_| "backend_owner_uncertain")?;
        if review.is_some()
            || owner.is_some()
            || !child.is_vacant()
            || state.quit_busy.load(std::sync::atomic::Ordering::SeqCst)
        {
            return Err("fresh_recovery_requires_no_retained_desktop_runtime".to_string());
        }
        let anchor = app
            .path()
            .home_dir()
            .map_err(|_| "fresh_anchor_invalid")?
            .canonicalize()
            .map_err(|_| "fresh_anchor_invalid")?;
        let root = selection_root(&app)?;
        let executable =
            tauri::utils::platform::current_exe().map_err(|_| "fresh_sidecar_unavailable")?;
        let program = executable
            .parent()
            .ok_or("fresh_sidecar_unavailable")?
            .join("atc-server");
        fresh_recovery::prepare_and_select(
            &program,
            &[],
            &root,
            &anchor,
            std::path::Path::new(&source),
            &operation,
            &transaction,
            confirmed,
        )
        .map_err(str::to_string)
    })
    .await
    .map_err(|_| "fresh_recovery_worker_failed".to_string())?
}

#[tauri::command]
pub fn recovery_fresh_launch_confirmed(
    app: tauri::AppHandle,
    confirmed: bool,
) -> Result<(), String> {
    if !confirmed {
        return Err("explicit_confirmation_required".into());
    }
    let state = app.state::<BackendState>();
    let review = state.review.lock().map_err(|_| "review_busy")?;
    let owner = state.maintenance.lock().map_err(|_| "maintenance_busy")?;
    let child = state.child.lock().map_err(|_| "backend_owner_uncertain")?;
    if review.is_some()
        || owner.is_some()
        || !child.is_vacant()
        || state.quit_busy.load(std::sync::atomic::Ordering::SeqCst)
    {
        return Err("fresh_recovery_requires_no_retained_desktop_runtime".into());
    }
    let anchor = app
        .path()
        .home_dir()
        .map_err(|_| "fresh_anchor_invalid")?
        .canonicalize()
        .map_err(|_| "fresh_anchor_invalid")?;
    let root = selection_root(&app)?;
    fresh_recovery::resolve(&root, &anchor)
        .map_err(str::to_string)?
        .ok_or("fresh_selection_missing")?;
    // There is no child/adapter here to drop or bypass. The next desktop uses
    // ordinary startup provisioning, generation reservation and fresh HomeLease.
    app.restart();
}
