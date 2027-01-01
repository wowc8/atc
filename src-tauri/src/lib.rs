// Tauri 2 desktop shell — owns the Python backend sidecar.

mod confirmed_maintenance;
#[cfg(unix)]
mod fresh_recovery;
#[cfg(unix)]
mod fresh_recovery_commands;
#[cfg(unix)]
mod restore_confirmed;

#[cfg(unix)]
#[tauri::command]
async fn recovery_activate_confirmed(
    app: tauri::AppHandle,
    operation: String,
    transaction: String,
    confirmed: bool,
) -> Result<serde_json::Value, String> {
    if !confirmed {
        return Err("explicit_confirmation_required".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        // Same lock order as review/materialization; keep review excluded through handoff.
        let review = state.review.lock().map_err(|_| "review_busy")?;
        if review.is_some() {
            return Err("close_recovery_review_before_activation".to_string());
        }
        let mut owner = state.maintenance.lock().map_err(|_| "maintenance_busy")?;
        restore_confirmed::execute(
            owner.as_mut().ok_or("maintenance_owner_missing")?,
            confirmed,
            &operation,
            &transaction,
        )
        .map_err(str::to_string)
    })
    .await
    .map_err(|_| "activation_worker_failed".to_string())?
}

#[cfg(unix)]
mod review_activation;

#[cfg(unix)]
#[tauri::command]
async fn recovery_source_rollback_confirmed(
    app: tauri::AppHandle,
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
        if review.is_some() {
            return Err("close_recovery_review_before_rollback".to_string());
        }
        let mut owner = state.maintenance.lock().map_err(|_| "maintenance_busy")?;
        let result = restore_confirmed::recover_source(
            owner
                .as_mut()
                .ok_or("retained_custody_unavailable_no_crash_replay")?,
            confirmed,
            &operation,
            &transaction,
        )
        .map_err(str::to_string)?;
        // Only the acknowledged guarded continuation clears the terminal startup
        // error. A read-only readiness recheck never clears native uncertainty.
        *state.error.lock().map_err(|_| "startup_error_poisoned")? = None;
        Ok(result)
    })
    .await
    .map_err(|_| "recovery_worker_failed".to_string())?
}
mod signed_update;
pub mod update_shell_probe;
#[cfg(unix)]
pub mod update_shell_stage;

#[cfg(unix)]
#[tauri::command]
async fn recovery_review_open(
    app: tauri::AppHandle,
    home: String,
    confirmed: bool,
) -> Result<native_adapter::paused_candidate::inventory::ReviewInventory, String> {
    if !confirmed {
        return Err("explicit_confirmation_required".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        let mut session = state.review.lock().map_err(|_| "review_busy")?;
        if session.is_some() {
            return Err("review_already_open".to_string());
        }
        let mut owner = state.maintenance.lock().map_err(|_| "maintenance_busy")?;
        let mut opened = owner
            .as_mut()
            .ok_or("maintenance_owner_missing")?
            .open_review(std::path::Path::new(&home))
            .map_err(str::to_string)?;
        let inventory = opened.inventory().map_err(str::to_string)?;
        *session = Some(opened);
        Ok(inventory)
    })
    .await
    .map_err(|_| "review_worker_failed".to_string())?
}

#[cfg(unix)]
#[tauri::command]
async fn recovery_review_close(app: tauri::AppHandle) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        let mut session = state.review.lock().map_err(|_| "review_busy")?;
        if let Some(ref mut owned) = *session {
            owned.close().map_err(str::to_owned)?;
        }
        session.take();
        Ok(())
    })
    .await
    .map_err(|_| "review_close_worker_failed".to_string())?
}
#[cfg(unix)]
#[tauri::command]
async fn recovery_generation_materialize(
    app: tauri::AppHandle,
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
        if review.is_some() {
            return Err("close_recovery_review_before_materialization".to_string());
        }
        let mut owner = state.maintenance.lock().map_err(|_| "maintenance_busy")?;
        owner
            .as_mut()
            .ok_or("maintenance_owner_missing")?
            .materialize_restored_generation(&operation, &transaction)
            .map_err(str::to_string)
    })
    .await
    .map_err(|_| "generation_worker_failed".to_string())?
}

pub mod maintenance;

#[tauri::command]
async fn maintenance_confirmed(
    app: tauri::AppHandle,
    confirmed: bool,
    action: String,
) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<BackendState>();
        let mut adapter = state
            .maintenance
            .lock()
            .map_err(|_| "maintenance_busy".to_string())?;
        confirmed_maintenance::execute(
            adapter.as_mut().ok_or("maintenance_owner_missing")?,
            confirmed,
            &action,
        )
        .map_err(str::to_string)
    })
    .await
    .map_err(|_| "maintenance_worker_failed".to_string())?
}
pub mod maintenance_journal;
pub mod native_adapter;
pub mod owned_child;
pub mod owned_transport;
pub mod process_group;

use maintenance::OwnedBackend;
use std::{fs::OpenOptions, io::Write, path::PathBuf, sync::Mutex};
use tauri::Manager;
use tauri_plugin_shell::ShellExt;
type ManagedChild = std::sync::Arc<Mutex<owned_child::OwnedChild>>;

#[derive(Default)]
struct BackendState {
    public_port: native_adapter::backend_endpoint::Selection,
    error: Mutex<Option<String>>,
    quit_busy: std::sync::atomic::AtomicBool,
    quit_approved: std::sync::atomic::AtomicBool,
    quit_choice: std::sync::atomic::AtomicBool,
    quit_leave_work: std::sync::atomic::AtomicBool,
    quit_error: Mutex<Option<String>>,
    #[cfg(unix)]
    review: Mutex<Option<review_activation::ReviewSession>>,
    child: std::sync::Arc<Mutex<OwnedBackend<ManagedChild>>>,
    // Private trusted adapter only; no maintenance/install IPC is registered.
    maintenance: Mutex<Option<native_adapter::NativeAdapter>>,
}

/// Read-only recovery surface. Marker presence never grants process custody or replay.
#[tauri::command]
fn recovery_transaction_status(state: tauri::State<'_, BackendState>) -> serde_json::Value {
    let startup_error = state.error.lock().ok().and_then(|error| error.clone());
    let owner = state.maintenance.lock();
    match owner {
        Ok(owner) => match owner.as_ref() {
            Some(owner) => owner.restored_recovery_status(startup_error),
            None => serde_json::json!({
                "state": "custody_unavailable", "recovery_required": true,
                "activation_allowed": false, "auto_resume": false,
                "reason": startup_error.unwrap_or_else(|| "maintenance_owner_missing".into())
            }),
        },
        Err(_) => serde_json::json!({
            "state": "custody_uncertain", "recovery_required": true,
            "activation_allowed": false, "auto_resume": false,
            "reason": "maintenance_owner_poisoned"
        }),
    }
}

#[tauri::command]
fn ordinary_quit_status(state: tauri::State<'_, BackendState>) -> serde_json::Value {
    use std::sync::atomic::Ordering;
    serde_json::json!({
        "choice_required": state.quit_choice.load(Ordering::SeqCst),
        "busy": state.quit_busy.load(Ordering::SeqCst),
        "error": state.quit_error.lock().ok().and_then(|error| error.clone()),
    })
}

#[tauri::command]
fn ordinary_quit_decide(
    handle: tauri::AppHandle,
    state: tauri::State<'_, BackendState>,
    decision: String,
) -> Result<(), &'static str> {
    if apply_quit_decision(&state, &decision)? {
        handle.exit(0);
    }
    Ok(())
}

// Returns whether the IPC caller should enter the shared ExitRequested path.
fn apply_quit_decision(state: &BackendState, decision: &str) -> Result<bool, &'static str> {
    use std::sync::atomic::Ordering;
    if state.quit_busy.load(Ordering::SeqCst) {
        return Err("quit_in_progress");
    }
    match decision {
        "cancel" => {
            state.quit_choice.store(false, Ordering::SeqCst);
            *state.quit_error.lock().map_err(|_| "quit_state_busy")? = None;
            return Ok(false);
        }
        "leave_work_running" => {
            if !state.quit_choice.swap(false, Ordering::SeqCst) {
                return Err("quit_choice_not_pending");
            }
            state.quit_leave_work.store(true, Ordering::SeqCst);
        }
        "retry" => {}
        _ => return Err("quit_decision_invalid"),
    }
    Ok(true)
}

// CloseRequested must be prevented before the runtime can destroy the webview.
// Auxiliary windows retain their normal close behavior; only main owns Quit UI.
fn route_main_close(
    state: &BackendState,
    label: &str,
    prevent_close: impl FnOnce(),
    request_exit: impl FnOnce(),
) {
    use std::sync::atomic::Ordering;
    if label == "main" && !state.quit_approved.load(Ordering::SeqCst) {
        prevent_close();
        request_exit();
    }
}

// Shared by every ExitRequested source, including menu/Cmd-Q and main close.
fn begin_ordinary_quit(state: &BackendState) -> Option<bool> {
    use std::sync::atomic::Ordering;
    if state.quit_choice.load(Ordering::SeqCst) || state.quit_busy.swap(true, Ordering::SeqCst) {
        return None;
    }
    let leave_work = state.quit_leave_work.swap(false, Ordering::SeqCst);
    *state.quit_error.lock().unwrap() = None;
    Some(leave_work)
}

#[tauri::command]
fn backend_startup_error(state: tauri::State<'_, BackendState>) -> Option<String> {
    state.error.lock().unwrap().clone()
}

#[tauri::command]
fn backend_public_port(state: tauri::State<'_, BackendState>) -> Result<u16, String> {
    state.public_port.0.map_err(str::to_string)
}

// Do not fall back to the inherited cwd (Finder can launch from /), or silently
// move existing ~/atc.db and config files to a new empty application data store.
fn runtime_home(home: PathBuf) -> std::io::Result<PathBuf> {
    if !home.is_absolute() || !home.is_dir() {
        return Err(std::io::Error::new(
            std::io::ErrorKind::NotFound,
            "ATC requires an existing absolute home directory",
        ));
    }
    Ok(home)
}

#[derive(serde::Serialize)]
struct UpdaterAvailability {
    available: bool,
    reason: &'static str,
    version: String,
    channel: &'static str,
}

fn release_channel(version: &str) -> &'static str {
    // Build metadata does not make a release a prerelease (SemVer 2).
    if version.split('+').next().unwrap_or(version).contains('-') {
        "prerelease"
    } else {
        "stable"
    }
}

#[tauri::command]
fn updater_availability(app: tauri::AppHandle) -> UpdaterAvailability {
    let version = app.package_info().version.to_string();
    UpdaterAvailability {
        available: signed_update::installation_available(),
        reason: "Signed installation requires a verified candidate, explicit confirmation and native maintenance admission on macOS.",
        channel: release_channel(&version),
        version,
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    run_with_continuation(None)
}

pub mod shell_continuation;
mod shell_desktop;
pub fn run_continuation(session: shell_continuation::Session) {
    run_with_continuation(Some(session))
}

/// Construct the embedded package context once per image. Repeated macOS macro
/// expansions emit duplicate Info.plist symbols when building executable targets.
pub fn embedded_context() -> tauri::Context<tauri::Wry> {
    tauri::generate_context!()
}

fn run_with_continuation(session: Option<shell_continuation::Session>) {
    let app = desktop_builder(session)
        .build(embedded_context())
        .expect("error while building tauri application");
    run_desktop(app);
}

fn desktop_handler() -> impl Fn(tauri::ipc::Invoke<tauri::Wry>) -> bool + Send + Sync + 'static {
    tauri::generate_handler![
        backend_startup_error,
        ordinary_quit_status,
        ordinary_quit_decide,
        backend_public_port,
        shell_desktop::update_shell_ui_ready,
        updater_availability,
        signed_update::updater_prepare,
        signed_update::updater_cancel,
        signed_update::updater_install_confirmed,
        maintenance_confirmed,
        recovery_transaction_status,
        recovery_activate_confirmed,
        recovery_source_rollback_confirmed,
        fresh_recovery_commands::recovery_fresh_store_configure_confirmed,
        fresh_recovery_commands::recovery_fresh_prepare_confirmed,
        fresh_recovery_commands::recovery_fresh_launch_confirmed,
        recovery_review_open,
        recovery_generation_materialize,
        recovery_review_close
    ]
}

// Also reused by the nonshipping Cargo integration target. All startup and
// awaited Quit behavior stays shared with the ordinary desktop.
fn desktop_builder(session: Option<shell_continuation::Session>) -> tauri::Builder<tauri::Wry> {
    let continuation = shell_desktop::DesktopContinuation::new(session);
    let mut backend_state = BackendState::default();
    if let Some(port) = continuation.public_port() {
        backend_state.public_port = native_adapter::backend_endpoint::Selection(Ok(port));
    }
    tauri::Builder::default()
            .manage(backend_state)
            .manage(continuation)
            .manage(signed_update::Candidates::default())
            .invoke_handler(desktop_handler())
            .on_window_event(|window, event| {
                if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                    let handle = window.app_handle();
                    route_main_close(
                        &handle.state::<BackendState>(),
                        window.label(),
                        || api.prevent_close(),
                        || handle.exit(0),
                    );
                }
            })
            .on_menu_event(|handle, event| {
                if event.id().as_ref() == "atc-awaited-quit" {
                    // Route menu and Cmd-Q through the preventable ExitRequested path.
                    handle.exit(0);
                }
            })
            .setup(|app| {
                #[cfg(target_os = "macos")]
                {
                    use tauri::menu::{Menu, MenuItem, MenuItemKind};
                    // Muda's predefined macOS Quit calls NSApplication terminate:
                    // directly, bypassing the awaited Tauri exit handshake.
                    let menu = Menu::default(app.handle())?;
                    for top in menu.items()? {
                        if let MenuItemKind::Submenu(submenu) = top {
                            for (index, item) in submenu.items()?.into_iter().enumerate() {
                                if let MenuItemKind::Predefined(predefined) = item {
                                    if predefined.text()?.starts_with("Quit ") {
                                        submenu.remove_at(index)?;
                                        let quit = MenuItem::with_id(app, "atc-awaited-quit", "Quit ATC", true, Some("CmdOrCtrl+Q"))?;
                                        submenu.insert(&quit, index)?;
                                    }
                                }
                            }
                        }
                    }
                    app.set_menu(menu)?;
                }
                #[cfg(desktop)]
                {
                    app.handle().plugin(tauri_plugin_process::init())?;
                    app.handle().plugin(tauri_plugin_shell::init())?;
                    // Registration is safe without a key/feed. Check-only permission;
                    // custom install IPC retains explicit consent and native lifecycle admission.
                    app.handle()
                        .plugin(tauri_plugin_updater::Builder::new().build())?;

                    // Keep the window alive on setup failure so the startup gate can
                    // show a useful error instead of an invisible crash/spinner.
                    let start = || -> Result<(), Box<dyn std::error::Error>> {
                        if app.state::<shell_desktop::DesktopContinuation>().is_pending() {
                            return shell_desktop::start(app.handle()).map_err(|e| std::io::Error::other(e).into());
                        }
                        let public_port = app.state::<BackendState>().public_port.0
                            .map_err(std::io::Error::other)?;
                        let source = runtime_home(app.path().home_dir()?)?.canonicalize()?;
                        let fresh_root = fresh_recovery_commands::selection_root(app.handle())
                            .map_err(std::io::Error::other)?;
                        let selected = fresh_recovery::resolve(&fresh_root, &source)
                            .map_err(std::io::Error::other)?;
                        // Explicit new-store selection is NOT authority over the blocked
                        // original homes. Ordinary launch still takes a fresh backend lease.
                        let home = native_adapter::NativeAdapter::resolve_runtime_home(
                            selected.as_deref().unwrap_or(&source),
                        ).map_err(std::io::Error::other)?;
                        let journal = home.join(".atc").join("maintenance-intent.json");
                        maintenance_journal::ensure_clear(&journal)
                            .map_err(std::io::Error::other)?;
                        // Trusted lifecycle fact: no child/reservation exists yet.
                        // A lock permission failure here is a startup error, not
                        // runtime death. This probe never substitutes for admission.
                        #[cfg(unix)]
                        owned_transport::home_lock::preflight(&home)
                            .map_err(std::io::Error::other)?;
                        let logs = home.join(".atc").join("logs");
                        std::fs::create_dir_all(&logs)?;
                        let log_path = logs.join("desktop-backend.log");
                        let mut log = OpenOptions::new()
                            .create(true)
                            .truncate(true)
                            .write(true)
                            .open(&log_path)?;
                        writeln!(log, "Starting atc-server in {}", home.display())?;
                        let command = app
                            .shell()
                            .sidecar("atc-server")?
                            .current_dir(&home)
                            // PyInstaller's bootloader has a worker child; own the
                            // group so normal app exit does not leave that listener.
                            .set_process_group(true);
                        let generation = app
                            .state::<BackendState>()
                            .child
                            .lock()
                            .unwrap()
                            .reserve()
                            .map_err(std::io::Error::other)?;
                        let mut adapter =
                            match native_adapter::NativeAdapter::provision_owned_journaled(
                                generation, journal,
                            ) {
                                Ok(adapter) => adapter,
                                Err(reason) => {
                                    let _ = app
                                        .state::<BackendState>()
                                        .child
                                        .lock()
                                        .unwrap()
                                        .cancel(generation);
                                    return Err(std::io::Error::other(reason).into());
                                }
                            };
                        #[cfg(unix)]
                        {
                            let executable = tauri::utils::platform::current_exe()?;
                            adapter.bind_public_port(public_port).map_err(std::io::Error::other)?;
                            #[cfg(target_os = "macos")]
                            {
                                let bundle = tauri_plugin_updater::extract_path_from_executable(
                                    &executable,
                                )?;
                                if bundle.extension().is_some_and(|e| e == "app")
                                    && executable.parent()
                                        == Some(bundle.join("Contents/MacOS").as_path())
                                {
                                    adapter
                                        .bind_checkpoint_sources(
                                            bundle.canonicalize()?,
                                            home.join("config.yaml"),
                                        )
                                        .map_err(std::io::Error::other)?;
                                }
                            }
                            let selected = executable
                                .parent()
                                .ok_or_else(|| std::io::Error::other("sidecar_parent_missing"))?
                                .join("atc-server");
                            if selected.is_file() {
                                adapter.bind_normal_command(selected.clone(), vec![]).map_err(std::io::Error::other)?;
                                adapter.bind_runtime_ledger(app.state::<BackendState>().child.clone());
                                adapter
                                    .bind_candidate_command(
                                        selected,
                                        vec!["--maintenance-review-worker".into()],
                                    )
                                    .map_err(std::io::Error::other)?;
                            }
                        }
                        // Do not inherit an operator capability or provision a bearer
                        // until maintenance has a trusted owned-child transport.
                        let command = command
                            .env("ATC_HOME", &home)
                            .env("ATC_SERVER_PORT", public_port.to_string())
                            .env("ATC_MAINTENANCE_TOKEN", "")
                            .env("ATC_MAINTENANCE_SOCKET", adapter.owned_path().unwrap())
                            .env("ATC_MAINTENANCE_OWNER", generation.0.to_string());
                        let mut command: std::process::Command = command.into();
                        fresh_recovery::isolate_selected_runtime(
                            &mut command, selected.as_deref(), &home,
                        );
                        #[cfg(unix)]
                        {
                            use std::os::unix::process::CommandExt;
                            command.process_group(0);
                        }
                        command
                            .stdout(std::process::Stdio::piped())
                            .stderr(std::process::Stdio::piped());
                        // All fallible log cloning happens before a child exists.
                        let outputs = [log.try_clone()?, log.try_clone()?];
                        let mut child = match command.spawn() {
                            Ok(spawned) => spawned,
                            Err(error) => {
                                let _ = app
                                    .state::<BackendState>()
                                    .child
                                    .lock()
                                    .unwrap()
                                    .cancel(generation);
                                return Err(error.into());
                            }
                        };
                        // Capture only the actual native spawn result. A fast-exited
                        // leader or unsupported platform keeps ordinary cleanup, but
                        // cannot satisfy the later group-exit prerequisite.
                        let group = process_group::OwnedProcessGroup::capture(child.id()).ok();
                        // Drain pipes without giving a background thread wait/reap authority.
                        for (pipe, mut output) in [
                            child
                                .stdout
                                .take()
                                .map(|p| Box::new(p) as Box<dyn std::io::Read + Send>),
                            child
                                .stderr
                                .take()
                                .map(|p| Box::new(p) as Box<dyn std::io::Read + Send>),
                        ]
                        .into_iter()
                        .flatten()
                        .zip(outputs)
                        {
                            let handle = app.handle().clone();
                            std::thread::spawn(move || {
                                let mut pipe = pipe;
                                if let Err(error) = std::io::copy(&mut pipe, &mut output) {
                                    let state = handle.state::<BackendState>();
                                    // Pipe readers never wait/reap or affect signal authority.
                                    // Keep the generation guard through publication so a stale
                                    // drain cannot overwrite a replacement's error state.
                                    let owner = state.child.lock().unwrap();
                                    if owner.owns(generation) {
                                        *state.error.lock().unwrap() = Some(format!(
                                            "Owned backend generation {} log drain failed: {error}",
                                            generation.0
                                        ));
                                    }
                                }
                            });
                        }
                        let child =
                            std::sync::Arc::new(Mutex::new(owned_child::OwnedChild::new(child)));
                        let attachment = {
                            let state = app.state::<BackendState>();
                            let mut owner = state.child.lock().unwrap();
                            match group {
                                Some(group) => {
                                    owner.attach_process_group(generation, child.clone(), group)
                                }
                                None => owner.attach(generation, child.clone()),
                            }
                        };
                        if let Err(child) = attachment {
                            // Never overwrite an owned handle, even on a rejected attach.
                            let _ = child
                                .lock()
                                .unwrap()
                                .terminate(std::time::Duration::from_secs(2));
                            return Err(std::io::Error::other(
                                "Backend ownership changed during spawn",
                            )
                            .into());
                        }
                        // Binding cannot strand a raw child: the desktop ledger already owns it.
                        adapter
                            .bind_managed_child(child.clone())
                            .map_err(std::io::Error::other)?;
                        *app.state::<BackendState>().maintenance.lock().unwrap() = Some(adapter);
                        #[cfg(unix)]
                        {
                            let handle = app.handle().clone();
                            std::thread::spawn(move || loop {
                                std::thread::sleep(std::time::Duration::from_millis(250));
                                let state = handle.state::<BackendState>();
                                // Serialize observations with maintenance/quit, without reaping.
                                let Ok(adapter) = state.maintenance.try_lock() else { continue };
                                if adapter.as_ref().is_some_and(|a| !a.runtime_observation_expected()) { continue; }
                                let Some(current) = adapter.as_ref() else { continue };
                                let generation = current.current_generation();
                                let Some(child) = current.observed_child() else { continue };
                                if state.quit_approved.load(std::sync::atomic::Ordering::SeqCst)
                                    || !state.child.lock().unwrap().owns(generation) { break; }
                                let observation = child.lock().unwrap().exited_without_reaping();
                                match observation {
                                    Ok(false) => continue,
                                    outcome => {
                                        let durable = adapter.as_ref().ok_or("maintenance_owner_missing")
                                            .and_then(|a| a.report_runtime_death());
                                        *state.error.lock().unwrap() = Some(format!(
                                            "Owned backend generation {} ended unexpectedly: {:?}; durable recovery blocker: {:?}",
                                            generation.0, outcome, durable));
                                        break;
                                    }
                                }
                            });
                        }
                        Ok(())
                    };
                    if let Err(error) = start() {
                        *app.state::<BackendState>().error.lock().unwrap() =
                            Some(format!("Unable to start ATC backend: {error}"));
                    }
                }
                Ok(())
            })
}

fn run_desktop(app: tauri::App<tauri::Wry>) {
    app.run(|handle, event| {
        if let tauri::RunEvent::ExitRequested { api, .. } = event {
            use std::sync::atomic::Ordering;
            let state = handle.state::<BackendState>();
            if state.quit_approved.load(Ordering::SeqCst) {
                return;
            }
            api.prevent_exit();
            let Some(leave_work) = begin_ordinary_quit(&state) else {
                return;
            };
            let handle = handle.clone();
            tauri::async_runtime::spawn_blocking(move || {
                let state = handle.state::<BackendState>();
                // No take/drop on refusal: exact child, adapter and lease stay owned.
                let result = (|| {
                    if state.review.lock().map_err(|_| "review_busy")?.is_some() {
                        return Err("close_recovery_review_before_quit");
                    }
                    if handle
                        .state::<shell_desktop::DesktopContinuation>()
                        .is_pending()
                    {
                        return Err("installed_shell_continuation_pending");
                    }
                    let mut adapter = state.maintenance.lock().map_err(|_| "maintenance_busy")?;
                    if let Some(adapter) = adapter.as_mut() {
                        adapter.quit_leaving_work(leave_work)?;
                    }
                    state.quit_approved.store(true, Ordering::SeqCst);
                    Ok::<(), &'static str>(())
                })();
                match result {
                    Ok(()) => handle.exit(0),
                    Err(reason) => {
                        state.quit_choice.store(
                            reason == "quit_active_work_choice_required",
                            Ordering::SeqCst,
                        );
                        *state.quit_error.lock().unwrap() = Some(reason.to_string());
                        state.quit_busy.store(false, Ordering::SeqCst);
                    }
                }
            });
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn channel_obeys_semver_prerelease_not_build_metadata() {
        assert_eq!(release_channel("1.0.0"), "stable");
        assert_eq!(release_channel("1.0.0+build-with-hyphen"), "stable");
        assert_eq!(release_channel("1.0.0-rc.28"), "prerelease");
        assert_eq!(release_channel("1.0.0-beta.2+build"), "prerelease");
    }

    #[test]
    fn desktop_uses_existing_absolute_home_without_moving_legacy_files() {
        let home = std::env::temp_dir();
        assert_eq!(runtime_home(home.clone()).unwrap(), home);
    }

    #[test]
    fn invalid_home_never_falls_back_to_launch_directory() {
        assert!(runtime_home(PathBuf::from("relative-home")).is_err());
        assert!(runtime_home(std::env::temp_dir().join("atc-nonexistent-home-346")).is_err());
    }
}

#[cfg(test)]
mod close_routing_tests {
    use super::*;
    use std::{cell::Cell, sync::atomic::Ordering};

    // Exercise the same synchronous seam registered with desktop_builder. The
    // exit callback enters the same admission gate as real ExitRequested.
    fn close(state: &BackendState, label: &str) -> (bool, Option<bool>) {
        let prevented = Cell::new(false);
        let attempt = Cell::new(None);
        route_main_close(
            state,
            label,
            || prevented.set(true),
            || {
                assert!(
                    prevented.get(),
                    "prevent destruction before requesting exit"
                );
                attempt.set(begin_ordinary_quit(state));
            },
        );
        (prevented.get(), attempt.get())
    }

    #[test]
    fn close_routing_pending_consent_repeated_close_and_cancel() {
        let state = BackendState::default();
        state.quit_choice.store(true, Ordering::SeqCst);
        *state.quit_error.lock().unwrap() = Some("quit_active_work_choice_required".into());
        for _ in 0..3 {
            assert_eq!(close(&state, "main"), (true, None));
            assert!(state.quit_choice.load(Ordering::SeqCst));
            assert!(!state.quit_busy.load(Ordering::SeqCst));
            assert_eq!(
                state.quit_error.lock().unwrap().as_deref(),
                Some("quit_active_work_choice_required")
            );
        }
        assert!(!apply_quit_decision(&state, "cancel").unwrap());
        assert!(!state.quit_choice.load(Ordering::SeqCst));
        assert!(state.quit_error.lock().unwrap().is_none());
        assert!(!state.quit_approved.load(Ordering::SeqCst));
        assert_eq!(close(&state, "main"), (true, Some(false)));
    }

    #[test]
    fn close_routing_busy_failure_retry_and_approved_exit() {
        let state = BackendState::default();
        assert_eq!(close(&state, "main"), (true, Some(false)));
        for _ in 0..3 {
            assert_eq!(close(&state, "main"), (true, None));
        }
        assert_eq!(
            apply_quit_decision(&state, "retry"),
            Err("quit_in_progress")
        );
        // A refused worker publishes error and releases busy, as run_desktop does.
        *state.quit_error.lock().unwrap() = Some("ordinary_quit_resources_pending_retry".into());
        state.quit_busy.store(false, Ordering::SeqCst);
        assert!(!state.quit_approved.load(Ordering::SeqCst));
        assert!(apply_quit_decision(&state, "retry").unwrap());
        assert_eq!(close(&state, "main"), (true, Some(false)));
        assert!(state.quit_error.lock().unwrap().is_none());
        assert_eq!(close(&state, "main"), (true, None));
        state.quit_approved.store(true, Ordering::SeqCst);
        assert_eq!(close(&state, "main"), (false, None));
    }

    #[test]
    fn close_routing_admission_busy_refusal_can_retry_from_close() {
        let state = BackendState::default();
        assert_eq!(close(&state, "main"), (true, Some(false)));
        *state.quit_error.lock().unwrap() = Some("ordinary_quit_busy_retry".into());
        state.quit_busy.store(false, Ordering::SeqCst);
        assert!(!state.quit_approved.load(Ordering::SeqCst));
        // A new close retries the same path without granting leave-work consent.
        assert_eq!(close(&state, "main"), (true, Some(false)));
        assert!(!state.quit_choice.load(Ordering::SeqCst));
        assert_eq!(close(&state, "main"), (true, None));
    }

    #[test]
    fn close_routing_explicit_consent_uses_shared_serialized_quit() {
        let state = BackendState::default();
        state.quit_choice.store(true, Ordering::SeqCst);
        assert_eq!(close(&state, "main"), (true, None));
        assert!(apply_quit_decision(&state, "leave_work_running").unwrap());
        assert_eq!(close(&state, "main"), (true, Some(true)));
        assert_eq!(close(&state, "main"), (true, None));
        assert!(!state.quit_leave_work.load(Ordering::SeqCst));
    }

    #[test]
    fn close_routing_auxiliary_and_recovery_review_windows_close_normally() {
        for label in ["recovery-review", "auxiliary"] {
            let state = BackendState::default();
            state.quit_choice.store(true, Ordering::SeqCst);
            assert_eq!(close(&state, label), (false, None));
            assert!(!state.quit_busy.load(Ordering::SeqCst));
            assert!(state.quit_choice.load(Ordering::SeqCst));
        }
    }
}
