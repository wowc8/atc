// Compile the actual production modules without Tauri/PyInstaller startup.
#[path = "../../src-tauri/src/maintenance.rs"]
pub mod maintenance;
#[path = "../../src-tauri/src/native_adapter.rs"]
pub mod native_adapter;
