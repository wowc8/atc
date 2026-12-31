// Compile the actual production modules without Tauri/PyInstaller startup.
#[path = "../../src-tauri/src/confirmed_maintenance.rs"]
pub mod confirmed_maintenance;
#[path = "../../src-tauri/src/fresh_recovery.rs"]
pub mod fresh_recovery;
#[path = "../../src-tauri/src/maintenance.rs"]
pub mod maintenance;
#[path = "../../src-tauri/src/maintenance_journal.rs"]
pub mod maintenance_journal;
#[path = "../../src-tauri/src/native_adapter.rs"]
pub mod native_adapter;
#[path = "../../src-tauri/src/owned_child.rs"]
pub mod owned_child;
#[path = "../../src-tauri/src/owned_transport.rs"]
pub mod owned_transport;
#[path = "../../src-tauri/src/process_group.rs"]
pub mod process_group;
#[path = "../../src-tauri/src/restore_confirmed.rs"]
pub mod restore_confirmed;
#[cfg(unix)]
#[path = "../../src-tauri/src/review_activation.rs"]
pub mod review_activation;
#[path = "../../src-tauri/src/shell_continuation.rs"]
pub mod shell_continuation;
#[path = "../../src-tauri/src/update_shell_stage.rs"]
pub mod update_shell_stage;
