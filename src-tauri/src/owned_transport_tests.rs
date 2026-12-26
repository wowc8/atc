#[cfg(unix)]
mod owned_tests {
    use super::super::*;
    use std::process::{Command, Stdio};
    fn child(adapter: &NativeAdapter, owner: u64, mode: &str) -> std::process::Child {
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let root = if root.ends_with("src-tauri") {
            root.parent().unwrap().to_path_buf()
        } else {
            root.join("../..").canonicalize().unwrap()
        };
        Command::new("python3")
            .arg(root.join("tests/fixtures/owned_transport_child.py"))
            .env("PYTHONPATH", root.join("src"))
            .env("ATC_MAINTENANCE_SOCKET", adapter.owned_path().unwrap())
            .env("ATC_MAINTENANCE_OWNER", owner.to_string())
            .env("ATC_MAINTENANCE_TOKEN", "fixture-private-do-not-reflect")
            .env("FIXTURE_MODE", mode)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap()
    }
    #[test]
    fn disposable_owned_child_identity_fence_status_and_refusal() {
        let mut adapter = NativeAdapter::provision_owned(Generation(7)).unwrap();
        let child = child(&adapter, 7, "normal");
        assert_eq!(
            adapter.fence(Generation(8)),
            Err("maintenance_generation_mismatch")
        );
        let result = adapter.fence(Generation(7));
        if result.is_ok() {
            assert_eq!(adapter.drain(Generation(7)), Ok(Work::Unknown));
            assert_eq!(
                adapter.stop_owned(Generation(7)),
                Err("owned_tree_exit_wait_unavailable")
            );
        }
        drop(adapter);
        let output = child.wait_with_output().unwrap();
        assert!(
            output.status.success(),
            "child failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        assert!(output.stdout.is_empty());
        assert!(output.stderr.is_empty());
        assert_eq!(result, Ok(()));
    }
    #[test]
    fn disposable_native_stop_snapshots_empty_inventory_but_keeps_shutdown_refused() {
        let mut adapter = NativeAdapter::provision_owned(Generation(7)).unwrap();
        let child = child(&adapter, 7, "checkpoint");
        assert_eq!(adapter.fence(Generation(7)), Ok(()));
        assert_eq!(adapter.drain(Generation(7)), Ok(Work::Idle));
        assert_eq!(
            adapter.stop_owned(Generation(7)),
            Err("owned_tree_exit_wait_unavailable")
        );
        drop(adapter);
        let output = child.wait_with_output().unwrap();
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        assert!(output.stdout.is_empty());
    }
    #[test]
    fn disposable_wrong_owner_and_timeout_fail_closed() {
        for mode in ["wrong-owner", "timeout"] {
            let mut adapter = NativeAdapter::provision_owned(Generation(7)).unwrap();
            let mut child = child(&adapter, 8, mode);
            let started = Instant::now();
            assert!(adapter.fence(Generation(7)).is_err());
            assert!(started.elapsed() < Duration::from_secs(3));
            assert!(!adapter.fenced);
            let _ = child.kill();
            let output = child.wait_with_output().unwrap();
            assert!(output.stdout.is_empty());
            assert!(output.stderr.is_empty());
        }
    }
}
