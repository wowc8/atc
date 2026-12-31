// Prevents additional console window on Windows in release, DO NOT REMOVE!!
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    let arguments: Vec<_> = std::env::args_os().skip(1).collect();
    #[cfg(unix)]
    if let Some(result) = atc_lib::shell_continuation::accept(&arguments, || {
        let context: tauri::Context<tauri::Wry> = atc_lib::embedded_context();
        context.package_info().version.to_string()
    }) {
        match result {
            Ok(session) => atc_lib::run_continuation(session),
            Err(_) => std::process::exit(2),
        }
        return;
    }
    #[cfg(unix)]
    if let Some(result) = atc_lib::update_shell_stage::dispatch(&arguments, || {
        let context: tauri::Context<tauri::Wry> = atc_lib::embedded_context();
        context.package_info().version.to_string()
    }) {
        // Reserved staging never falls through to ordinary HOME/backend startup.
        std::process::exit(if result.is_ok() { 0 } else { 2 });
    }
    if let Some(response) = atc_lib::update_shell_probe::response(&arguments, || {
        // The release workflow overrides Tauri's version without rewriting Cargo.toml.
        // Read the NEW image's embedded context, never the old process or disk plist.
        let context: tauri::Context<tauri::Wry> = atc_lib::embedded_context();
        context.package_info().version.to_string()
    }) {
        use std::io::Write;
        let status = match response {
            Ok(bytes) if std::io::stdout().write_all(&bytes).is_ok() => 0,
            _ => 2,
        };
        // No Tauri setup, selected HOME access, lease acquisition or child spawn.
        std::process::exit(status);
    }
    atc_lib::run()
}
