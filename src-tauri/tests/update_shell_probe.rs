//! Execute the actual newly compiled native image, without entering Tauri startup.
#[cfg(unix)]
#[path = "../src/owned_child.rs"]
mod owned_child;

#[cfg(unix)]
#[test]
fn installed_image_answers_before_home_or_backend_startup() {
    use std::{
        io::Read,
        os::unix::process::CommandExt,
        process::{Command, Stdio},
        time::Duration,
    };
    let root = std::env::temp_dir().join(format!("atc-image-probe-{}", std::process::id()));
    std::fs::create_dir(&root).unwrap();
    let bundle = root.join("New.app/Contents/MacOS");
    std::fs::create_dir_all(&bundle).unwrap();
    let executable = bundle.join("atc");
    std::fs::copy(env!("CARGO_BIN_EXE_atc"), &executable).unwrap();
    // Deliberately nonexistent selected-home paths; a startup must not create them.
    for malformed in [false, true] {
        let mut command = Command::new(&executable);
        command
            .arg(atc_lib::update_shell_probe::ARGUMENT)
            .env_clear()
            .env("HOME", root.join("unused-home"))
            .env("ATC_HOME", root.join("unused-atc"))
            .env("TMUX_TMPDIR", root.join("unused-tmux"))
            .process_group(0)
            .current_dir(&root)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        if malformed {
            command.arg("unexpected");
        }
        let mut child = command.spawn().unwrap();
        let mut output = child.stdout.take().unwrap();
        let mut owned = owned_child::OwnedChild::new(child);
        let status = match owned.wait_natural(Duration::from_secs(10)) {
            Ok(status) => status,
            Err(reason) => {
                let cleanup = owned.terminate(Duration::from_secs(2));
                panic!("probe failed: {reason}; exact-group cleanup: {cleanup:?}");
            }
        };
        let mut bytes = Vec::new();
        output.read_to_end(&mut bytes).unwrap();
        if malformed {
            assert_eq!(status.code(), Some(2));
            assert!(bytes.is_empty());
        } else {
            assert!(status.success());
            let receipt: serde_json::Value = serde_json::from_slice(&bytes).unwrap();
            assert_eq!(receipt["protocol"], 1);
            assert_eq!(receipt["runtime_started"], false);
            // Release TAURI_CONFIG overrides Cargo's development package version.
            let context: tauri::Context<tauri::Wry> = tauri::generate_context!();
            assert_eq!(
                receipt["version"],
                context.package_info().version.to_string()
            );
        }
        for name in ["unused-home", "unused-atc", "unused-tmux"] {
            assert!(!root.join(name).exists(), "probe touched {name}");
        }
    }
    std::fs::remove_dir_all(root).unwrap();
}
