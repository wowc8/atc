//! Pre-startup executable readiness, not a runtime owner or a lease-transfer receipt.
//! The installed image must answer before Tauri, HOME selection or backend startup.
use std::ffi::OsString;

pub const ARGUMENT: &str = "--atc-update-shell-probe";

#[derive(serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Receipt {
    protocol: u32,
    version: String,
    runtime_started: bool,
}

/// None preserves ordinary launch. A reserved malformed invocation exits rather
/// than accidentally starting a second desktop/backend against the selected home.
pub fn response(
    arguments: &[OsString],
    compiled_version: impl FnOnce() -> String,
) -> Option<Result<Vec<u8>, &'static str>> {
    if !arguments.iter().any(|arg| arg == ARGUMENT) {
        return None;
    }
    if arguments.len() != 1 || arguments[0] != ARGUMENT {
        return Some(Err("shell_probe_arguments_invalid"));
    }
    Some(
        serde_json::to_vec(&Receipt {
            protocol: 1,
            version: compiled_version(),
            runtime_started: false,
        })
        .map_err(|_| "shell_probe_encoding_failed"),
    )
}

pub(crate) fn validate(bytes: &[u8], version: &str) -> Result<(), &'static str> {
    let receipt: Receipt =
        serde_json::from_slice(bytes).map_err(|_| "installed_shell_receipt_invalid")?;
    if receipt.protocol != 1 || receipt.runtime_started {
        return Err("installed_shell_protocol_mismatch");
    }
    if receipt.version != version {
        return Err("installed_shell_version_mismatch");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn compiled_image_receipt_and_ordinary_launch_are_distinct() {
        assert!(response(&[], || panic!(
            "ordinary launch must not evaluate probe context"
        ))
        .is_none());
        assert!(response(&[OsString::from("ordinary")], || panic!("not a probe")).is_none());
        let receipt = response(&[OsString::from(ARGUMENT)], || "9.8.7-rc.1".to_string())
            .unwrap()
            .unwrap();
        assert_eq!(validate(&receipt, "9.8.7-rc.1"), Ok(()));
        assert_eq!(
            validate(&receipt, "not-this-image"),
            Err("installed_shell_version_mismatch")
        );
        assert_eq!(
            response(
                &[OsString::from(ARGUMENT), OsString::from("extra")],
                || panic!("invalid args must not evaluate context")
            ),
            Some(Err("shell_probe_arguments_invalid"))
        );
    }

    #[test]
    fn receipt_never_accepts_runtime_start_or_unknown_protocol() {
        for bytes in [
            &b"{\"protocol\":2,\"version\":\"1\",\"runtime_started\":false}"[..],
            &b"{\"protocol\":1,\"version\":\"1\",\"runtime_started\":true}"[..],
        ] {
            assert_eq!(
                validate(bytes, "1"),
                Err("installed_shell_protocol_mismatch")
            );
        }
        for bytes in [
            &b""[..],
            &b"{\"protocol\":1,\"version\":\"1\",\"runtime_started\":false,\"extra\":1}"[..],
        ] {
            assert_eq!(validate(bytes, "1"), Err("installed_shell_receipt_invalid"));
        }
    }
}
