//! Desktop half of the live continuation. UI acknowledgement is readiness only,
//! never consent, lease authority, or permission to resume agents.
use crate::{
    maintenance::{Backend, Generation},
    shell_continuation::Session,
    update_shell_stage as wire, BackendState,
};
use std::{
    sync::{
        atomic::{AtomicBool, Ordering},
        Mutex,
    },
    time::{Duration, Instant},
};
use tauri::Manager;

pub(crate) struct DesktopContinuation {
    session: Mutex<Option<Session>>,
    pub(crate) pending: AtomicBool,
    ui_ready: AtomicBool,
    port: Option<u16>,
}
impl DesktopContinuation {
    pub(crate) fn new(session: Option<Session>) -> Self {
        Self {
            port: session.as_ref().map(|s| s.continuation.public_port),
            pending: AtomicBool::new(session.is_some()),
            session: Mutex::new(session),
            ui_ready: AtomicBool::new(false),
        }
    }
    pub(crate) fn public_port(&self) -> Option<u16> {
        self.port
    }
    pub(crate) fn is_pending(&self) -> bool {
        self.pending.load(Ordering::SeqCst)
    }
}

#[tauri::command]
pub(crate) fn update_shell_ui_ready(state: tauri::State<'_, DesktopContinuation>) {
    state.ui_ready.store(true, Ordering::SeqCst);
}

pub(crate) fn start(app: &tauri::AppHandle) -> Result<(), &'static str> {
    let session = app
        .state::<DesktopContinuation>()
        .session
        .lock()
        .map_err(|_| "shell_session_poisoned")?
        .take()
        .ok_or("shell_session_missing")?;
    let program = session
        .continuation
        .executable
        .parent()
        .ok_or("shell_stage_image_mismatch")?
        .join("atc-server");
    let state = app.state::<BackendState>();
    let mut owner = crate::native_adapter::NativeAdapter::provision_shell_runtime(
        &session,
        &program,
        session.continuation.public_port,
        state.child.clone(),
    )?;
    #[cfg(target_os = "macos")]
    {
        let bundle =
            tauri_plugin_updater::extract_path_from_executable(&session.continuation.executable)
                .map_err(|_| "shell_stage_image_mismatch")?;
        owner.bind_checkpoint_sources(bundle, session.continuation.home.join("config.yaml"))?;
    }
    // Publish owner BEFORE spawn; startup failures retain exact child custody.
    *state.maintenance.lock().map_err(|_| "maintenance_busy")? = Some(owner);
    let app = app.clone();
    std::thread::spawn(move || supervise(&app, session));
    Ok(())
}

fn supervise(app: &tauri::AppHandle, mut session: Session) {
    let state = app.state::<BackendState>();
    let c = &session.continuation;
    let generation = Generation(c.generation);
    let mut committed = false;
    let result = (|| {
        state
            .maintenance
            .lock()
            .map_err(|_| "maintenance_busy")?
            .as_mut()
            .ok_or("maintenance_owner_missing")?
            .start_shell_runtime(c)?;
        let deadline = Instant::now() + Duration::from_secs(30);
        loop {
            if app
                .state::<DesktopContinuation>()
                .ui_ready
                .load(Ordering::SeqCst)
            {
                break;
            }
            if Instant::now() >= deadline {
                return Err("shell_ui_readiness_timeout");
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        let receipt = state
            .maintenance
            .lock()
            .map_err(|_| "maintenance_busy")?
            .as_mut()
            .ok_or("maintenance_owner_missing")?
            .shell_runtime_ready(c)?;
        wire::send(&mut session.channel, &receipt)?;
        let command: String = wire::receive(&mut session.channel)?;
        if command != "commit" {
            return Err("shell_continuation_aborted");
        }
        // Live command, not the record, authorizes this irreversible boundary.
        committed = true;
        // Readiness is rechecked on the live private backend channel at commit,
        // not inferred from the earlier GUI receipt or a durable record.
        state
            .maintenance
            .lock()
            .map_err(|_| "maintenance_busy")?
            .as_mut()
            .ok_or("maintenance_owner_missing")?
            .shell_runtime_ready(c)?;
        wire::persist(
            &c.home.join(format!(
                ".atc/installed-shell-{}-accepted.json",
                generation.0
            )),
            &receipt,
        )?;
        wire::send(&mut session.channel, &"committed_waiting_parent_exit")?;
        session.parent.wait(Duration::from_secs(30))?;
        state
            .maintenance
            .lock()
            .map_err(|_| "maintenance_busy")?
            .as_mut()
            .ok_or("maintenance_owner_missing")?
            .activate_shell_runtime(c)?;
        app.state::<DesktopContinuation>()
            .pending
            .store(false, Ordering::SeqCst);
        Ok::<(), &'static str>(())
    })();
    // The continuation skipped ordinary startup, including its observer. Keep
    // observing this shell's ledger after activation without ever reaping here.
    if result.is_ok() {
        loop {
            std::thread::sleep(Duration::from_millis(250));
            if state.quit_approved.load(Ordering::SeqCst) {
                break;
            }
            let Ok(owner) = state.maintenance.try_lock() else {
                continue;
            };
            let Some(owner) = owner.as_ref() else {
                continue;
            };
            if !owner.runtime_observation_expected() {
                continue;
            }
            let generation = owner.current_generation();
            if !state.child.lock().unwrap().owns(generation) {
                break;
            }
            let Some(child) = owner.observed_child() else {
                continue;
            };
            let observation = child.lock().unwrap().exited_without_reaping();
            if !matches!(observation, Ok(false)) {
                let durable = owner.report_runtime_death();
                *state.error.lock().unwrap() = Some(format!(
                    "Owned backend generation {} ended unexpectedly: {:?}; durable recovery blocker: {:?}",
                    generation.0, observation, durable));
                break;
            }
        }
    }
    if let Err(reason) = result {
        *state.error.lock().unwrap() = Some(format!("Installed shell continuation: {reason}"));
        if !committed {
            let cleanup = state
                .maintenance
                .lock()
                .map_err(|_| "maintenance_busy")
                .and_then(|mut owner| {
                    owner
                        .as_mut()
                        .ok_or("maintenance_owner_missing")?
                        .stop_candidate(generation)
                });
            // Acknowledgement means backend exact child/group stopped, not signal sent.
            if cleanup.is_ok() {
                let _ = wire::send(&mut session.channel, &"aborted");
                state.quit_approved.store(true, Ordering::SeqCst);
                app.exit(2);
            }
        }
        // Commit/cleanup uncertainty retains the owner, lease, intent and window.
    }
}
