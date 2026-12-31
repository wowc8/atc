// Standalone integration executable: never linked into atc_lib or shipping atc.
// Including the desktop composes its REAL startup, continuation and Quit paths.
include!("../src/lib.rs");
#[path = "support/disposable.rs"]
mod disposable;

struct Acceptance {
    root: PathBuf,
    observe: bool,
}

fn validate_acceptance(app: &tauri::AppHandle) -> Result<(), String> {
    let a = app.state::<Acceptance>();
    disposable::validate(&a.root)?;
    disposable::require_driver(&a.root)?;
    let exe = tauri::utils::platform::current_exe().map_err(|_| "fixture_image_invalid")?;
    let bundle = tauri_plugin_updater::extract_path_from_executable(&exe)
        .map_err(|_| "fixture_image_invalid")?;
    if bundle != a.root.join("installed/ATC.app")
        || bundle.canonicalize().map_err(|_| "fixture_image_invalid")? != bundle
    {
        return Err("fixture_image_invalid".into());
    }
    Ok(())
}

#[tauri::command]
async fn acceptance_install(
    app: tauri::AppHandle,
    confirmed: bool,
    candidate_id: u64,
) -> Result<(), String> {
    if !confirmed {
        return Err("maintenance_confirmation_required".into());
    }
    validate_acceptance(&app)?;
    // No gate rewrite: a separate test-only caller owns disposable admission.
    signed_update::commit_prepared(app, candidate_id).await
}
#[tauri::command]
fn acceptance_status(app: tauri::AppHandle) -> Result<serde_json::Value, String> {
    validate_acceptance(&app)?;
    let state = app.state::<BackendState>();
    let mut owner = state
        .maintenance
        .try_lock()
        .map_err(|_| "maintenance_busy")?;
    let adapter = owner.as_mut().ok_or("maintenance_owner_missing")?;
    let identity = adapter.preflight()?;
    Ok(
        serde_json::json!({"pid":std::process::id(), "version":app.package_info().version.to_string(),
        "generation":adapter.current_generation().0, "identity":identity,
        "pending":app.state::<shell_desktop::DesktopContinuation>().is_pending(),
        "controller_ready":app.state::<Acceptance>().root.join("controller-ready").is_file(),
        "backend_pid":adapter.observed_child().and_then(|c| c.lock().ok().map(|c| c.id())),
        "observe":app.state::<Acceptance>().observe}),
    )
}
#[tauri::command]
fn acceptance_record(
    app: tauri::AppHandle,
    stage: String,
    value: serde_json::Value,
) -> Result<(), String> {
    use std::os::unix::fs::OpenOptionsExt;
    validate_acceptance(&app)?;
    if ![
        "ready",
        "prepared",
        "production_candidate_rejected",
        "confirmation_rejected",
        "stale_rejected",
        "install_error",
        "install_error_status",
        "error",
    ]
    .contains(&stage.as_str())
    {
        return Err("fixture_stage_invalid".into());
    }
    let a = app.state::<Acceptance>();
    let mut f = OpenOptions::new()
        .create(true)
        .append(true)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW)
        .open(a.root.join("receipts.jsonl"))
        .map_err(|_| "fixture_record_failed")?;
    writeln!(f, "{}", serde_json::json!({"stage":stage,"value":value,"pid":std::process::id(),"version":app.package_info().version.to_string()})).map_err(|_| "fixture_record_failed")?;
    f.sync_all().map_err(|_| "fixture_record_failed".into())
}

const SCRIPT: &str = r#"
if (!window.__ATC_ACCEPTANCE_STARTED__) { window.__ATC_ACCEPTANCE_STARTED__ = true;
setTimeout(async () => {
const invoke = window.__TAURI_INTERNALS__.invoke;
const record = (stage,value) => invoke('acceptance_record',{stage,value});
try {
  let status;
  for (let n=0;n<160;n++) {
    try { status=await invoke('acceptance_status'); if(!status.pending) break; } catch(e) {}
    await new Promise(r=>setTimeout(r,500));
  }
  if(!status || status.pending) throw Error('fixture_readiness_timeout');
  await record('ready',status);
  if(status.observe) return;
  for(let n=0;!status.controller_ready && n<100;n++) {
    await new Promise(r=>setTimeout(r,100)); status=await invoke('acceptance_status');
  }
  if(!status.controller_ready) throw Error('fixture_controller_not_ready');
  try { await invoke('updater_install_confirmed',{confirmed:true,candidateId:0}); throw Error('missing candidate accepted'); }
  catch(e) { if(String(e)!=='verified_update_required') throw e; await record('production_candidate_rejected',String(e)); }
  const prepared=await invoke('updater_prepare'); await record('prepared',prepared);
  if(prepared.install_enabled!==true) throw Error('production enablement unavailable');
  if(prepared.state!=='verified') throw Error('fixture_verified_candidate_required');
  try { await invoke('acceptance_install',{confirmed:false,candidateId:prepared.candidate_id}); throw Error('unconfirmed accepted'); }
  catch(e) { if(String(e)!=='maintenance_confirmation_required') throw e; await record('confirmation_rejected',String(e)); }
  try { await invoke('acceptance_install',{confirmed:true,candidateId:prepared.candidate_id+1}); throw Error('stale accepted'); }
  catch(e) { if(String(e)!=='updater_candidate_changed') throw e; await record('stale_rejected',String(e)); }
  // Success exits this OLD shell inside the shared transaction. There is no
  // old-webview completion receipt. The controller observes the NEW shell.
  try { await invoke('acceptance_install',{confirmed:true,candidateId:prepared.candidate_id}); }
  catch(e) {
    // Persist the original error before optional diagnostics touch the stopped backend.
    await record('install_error',{reason:String(e)});
    try { await record('install_error_status',{status:await invoke('acceptance_status')}); }
    catch(statusError) { await record('install_error_status',{status_error:String(statusError)}); }
  }
} catch(e) { await record('error',String(e)); }
},1000); }
"#;

fn fixture_handler() -> impl Fn(tauri::ipc::Invoke<tauri::Wry>) -> bool + Send + Sync + 'static {
    tauri::generate_handler![acceptance_install, acceptance_status, acceptance_record]
}

fn run_acceptance(
    session: Option<shell_continuation::Session>,
    observe: bool,
) -> Result<(), String> {
    let exe = tauri::utils::platform::current_exe().map_err(|_| "fixture_image_invalid")?;
    let bundle = tauri_plugin_updater::extract_path_from_executable(&exe)
        .map_err(|_| "fixture_image_invalid")?;
    let root = bundle
        .parent()
        .and_then(|p| p.parent())
        .ok_or("fixture_root_invalid")?
        .to_path_buf();
    let fixture = disposable::validate(&root)?;
    disposable::require_driver(&root)?;
    if bundle != root.join("installed/ATC.app") {
        return Err("fixture_image_invalid".into());
    }
    if let Some(s) = session.as_ref() {
        if s.continuation.home != root.join("home") || s.continuation.public_port != fixture.port {
            return Err("fixture_continuation_mismatch".into());
        }
    } else {
        // Occupied means stop. No signals or reuse of another listener.
        std::net::TcpListener::bind(("127.0.0.1", fixture.port))
            .map_err(|_| "fixture_port_occupied")?;
    }
    // The test target owns an empty disposable environment even when invoked
    // manually. In particular, no selected-home or provider credentials survive.
    for (key, _) in std::env::vars_os() {
        std::env::remove_var(key);
    }
    std::env::set_var("PATH", "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin");
    std::env::set_var("HOME", root.join("home"));
    std::env::set_var("ATC_HOME", root.join("home"));
    std::env::set_var("TMUX_TMPDIR", root.join("tmux"));
    std::env::set_var("ATC_SERVER_PORT", fixture.port.to_string());
    let production_handler = desktop_handler();
    let acceptance_handler = fixture_handler();
    let app = desktop_builder(session)
        .manage(Acceptance { root, observe })
        .invoke_handler(move |invoke| {
            if [
                "acceptance_install",
                "acceptance_status",
                "acceptance_record",
            ]
            .contains(&invoke.message.command())
            {
                acceptance_handler(invoke)
            } else {
                production_handler(invoke)
            }
        })
        .on_page_load(|window, _| {
            let _ = window.eval(SCRIPT);
        })
        .build(embedded_context())
        .map_err(|_| "fixture_build_failed")?;
    run_desktop(app);
    Ok(())
}
fn main() {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let version = || {
        let c: tauri::Context<tauri::Wry> = embedded_context();
        c.package_info().version.to_string()
    };
    if args.is_empty() || args == ["--self-test"] {
        disposable::self_test();
        println!("disposable authority tests passed; no desktop launched");
        return;
    }
    if args == ["--atc-acceptance-describe"] {
        let c = embedded_context();
        println!(
            "{}",
            serde_json::json!({"nonshipping_acceptance":true,
            "version":c.package_info().version.to_string(),
            "updater":c.config().plugins.0.get("updater")})
        );
        return;
    }
    if (args.len() == 3 || (args.len() == 4 && args[3] == "--reject-installed-probe"))
        && args[0] == "--initialize-owned-fixture"
        && args[2] == disposable::CONSENT
    {
        let port = args[1].to_str().unwrap_or("").parse().unwrap_or(0);
        match disposable::initialize(port, args.len() == 4) {
            Ok(root) => println!("{}", root.display()),
            Err(e) => {
                eprintln!("{e}");
                std::process::exit(2)
            }
        }
        return;
    }
    if let Some(response) = update_shell_probe::response(&args, version) {
        // Test-only post-install fault, after genuine signed bytes were installed.
        // Never changes production verification or any shipping entrypoint.
        let reject = std::env::current_exe()
            .ok()
            .and_then(|exe| tauri_plugin_updater::extract_path_from_executable(&exe).ok())
            .and_then(|bundle| bundle.parent().and_then(|p| p.parent()).map(PathBuf::from))
            .and_then(|root| disposable::validate(&root).ok())
            .is_some_and(|fixture| fixture.reject_installed_probe);
        if reject {
            std::process::exit(2);
        }
        match response {
            Ok(bytes) => {
                std::io::stdout().write_all(&bytes).unwrap();
            }
            Err(_) => std::process::exit(2),
        };
        return;
    }
    if let Some(result) = update_shell_stage::dispatch(&args, version) {
        std::process::exit(if result.is_ok() { 0 } else { 2 });
    }
    if let Some(result) = shell_continuation::accept(&args, version) {
        let result = result
            .map_err(str::to_string)
            .and_then(|session| run_acceptance(Some(session), true));
        if let Err(e) = result {
            eprintln!("{e}");
            std::process::exit(2)
        }
        return;
    }
    let observe = args.len() == 2 && args[0] == "--observe-disposable";
    if (args.len() == 1 || observe) && args.last().is_some_and(|s| s == disposable::CONSENT) {
        if let Err(e) = run_acceptance(None, observe) {
            eprintln!("{e}");
            std::process::exit(2)
        }
        return;
    }
    eprintln!("explicit disposable consent required");
    std::process::exit(2);
}
