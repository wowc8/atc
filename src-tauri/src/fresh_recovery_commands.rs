//! Desktop wrappers: explicit preparation/selection followed by a separate relaunch.
use crate::{fresh_recovery, BackendState};
use std::path::PathBuf;
use tauri::Manager;

pub fn selection_root(app: &tauri::AppHandle) -> Result<PathBuf, String> {
    // Read preferences without creating anything; Finder does not inherit shell env.
    let data = app
        .path()
        .app_data_dir()
        .map_err(|_| "fresh_store_unavailable")?;
    let anchor = app
        .path()
        .home_dir()
        .map_err(|_| "fresh_anchor_invalid")?
        .canonicalize()
        .map_err(|_| "fresh_anchor_invalid")?;
    let environment = std::env::var_os("ATC_FRESH_RECOVERY_STORE").map(PathBuf::from);
    if let Some(saved) = fresh_recovery::launch_store(
        &data.join("launch-preferences"),
        &anchor,
        environment.as_deref(),
    )
    .map_err(str::to_string)?
    {
        return Ok(saved);
    }
    let data = app
        .path()
        .app_data_dir()
        .map_err(|_| "fresh_store_unavailable")?;
    std::fs::create_dir_all(&data).map_err(|_| "fresh_store_unavailable")?;
    fresh_recovery::private_directory(&data.join("fresh-recovery")).map_err(str::to_string)
}

#[tauri::command]
pub fn recovery_fresh_store_configure_confirmed(
    app: tauri::AppHandle,
    store: String,
    confirmed: bool,
) -> Result<String, String> {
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
    if std::env::var_os("ATC_FRESH_RECOVERY_STORE").is_some() {
        return Err("fresh_store_remove_environment_before_configuring".into());
    }
    let store =
        fresh_recovery::configured_store(std::path::Path::new(&store)).map_err(str::to_string)?;
    let anchor = app
        .path()
        .home_dir()
        .map_err(|_| "fresh_anchor_invalid")?
        .canonicalize()
        .map_err(|_| "fresh_anchor_invalid")?;
    let data = app
        .path()
        .app_data_dir()
        .map_err(|_| "fresh_store_unavailable")?;
    // Do not hide an earlier selection, attempt, or uncertain default-store entry.
    let previous = data.join("fresh-recovery");
    match std::fs::symlink_metadata(&previous) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => (),
        Ok(_) => {
            let previous = fresh_recovery::configured_store(&previous).map_err(str::to_string)?;
            if std::fs::read_dir(previous)
                .map_err(|_| "fresh_store_unavailable")?
                .next()
                .is_some()
            {
                return Err("fresh_store_existing_default_no_migration".into());
            }
        }
        Err(_) => return Err("fresh_store_unavailable".into()),
    }
    std::fs::create_dir_all(&data).map_err(|_| "fresh_store_unavailable")?;
    let config = fresh_recovery::private_directory(&data.join("launch-preferences"))
        .map_err(str::to_string)?;
    fresh_recovery::save_store_config(&config, &store, &anchor, confirmed)
        .map_err(str::to_string)?;
    Ok(store.to_string_lossy().into_owned())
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
