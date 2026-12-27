//! Durable candidate readiness evidence, never activation or crash-replay authority.
use crate::maintenance::Generation;
use std::path::Path;

pub(in crate::native_adapter) fn record(
    checkpoint: &serde_json::Value,
    operation: &str,
    transaction: &str,
    old: Generation,
    next: Generation,
    home: &Path,
    identity: &(String, String),
) -> Result<serde_json::Value, &'static str> {
    if old.0.checked_add(1) != Some(next.0)
        || operation.is_empty()
        || transaction.is_empty()
        || checkpoint["version"] != 1
        || checkpoint["state"] != "source_checkpointed"
        || checkpoint["operation_id"] != operation
        || checkpoint["transaction_id"] != transaction
        || checkpoint["source_generation"].as_u64() != Some(old.0)
        || checkpoint["runtime_enabled"] != false
        || checkpoint["agents_paused"] != true
        || checkpoint["auto_resume"] != false
        || checkpoint["destination"]["home"].as_str() != home.to_str()
        || checkpoint["destination"]["identity"]["instance_id"].as_str()
            != Some(identity.0.as_str())
        || checkpoint["destination"]["identity"]["generation"].as_str() != Some(identity.1.as_str())
        || identity.0.is_empty()
        || identity.1.is_empty()
    {
        return Err("restore_ready_binding_mismatch");
    }
    Ok(serde_json::json!({
        "version":1, "state":"destination_ready_paused",
        "operation_id":operation, "transaction_id":transaction,
        "source_generation":old.0, "native_generation":next.0,
        "destination":checkpoint["destination"], "identity":[identity.0, identity.1],
        "admission_fenced":true, "agents_paused":true, "auto_resume":false,
        "selected":false, "activation_allowed":false, "automatic_replay_allowed":false
    }))
}

pub(super) fn persist(
    parent: &Path,
    ready: &serde_json::Value,
    generation: Generation,
) -> Result<(), &'static str> {
    // Exclusive file+directory sync must precede phase publication. On either
    // uncertain write leave all evidence in place; caller retains live custody.
    super::super::restored_transaction::write_receipt(
        &parent.join("restored-destination-ready.json"),
        &serde_json::to_vec(ready).map_err(|_| "restore_ready_binding_invalid")?,
    )?;
    super::super::transaction_files::phase(
        parent,
        &format!("restore_destination_ready_paused_{}", generation.0),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ready_persistence_is_private_exclusive_and_retains_uncertain_evidence() {
        use std::os::unix::fs::PermissionsExt;
        for case in ["success", "receipt_collision", "phase_collision"] {
            let root = std::env::temp_dir().join(format!(
                "atc-ready-{}-{}-{case}",
                std::process::id(),
                std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .unwrap()
                    .as_nanos()
            ));
            std::fs::create_dir(&root).unwrap();
            let receipt = root.join("restored-destination-ready.json");
            let phase = root.join("transaction-state.json");
            std::fs::write(&phase, b"previous-phase").unwrap();
            if case == "receipt_collision" {
                std::fs::write(&receipt, b"retained-receipt").unwrap();
            }
            if case == "phase_collision" {
                std::fs::write(root.join("transaction-state.pending"), b"uncertain-phase").unwrap();
            }
            let ready = bind(&checkpoint(), 8).unwrap();
            let result = persist(&root, &ready, Generation(8));
            if case == "receipt_collision" {
                assert_eq!(result, Err("restore_checkpoint_receipt_uncertain"));
                assert_eq!(std::fs::read(&receipt).unwrap(), b"retained-receipt");
                assert_eq!(std::fs::read(&phase).unwrap(), b"previous-phase");
            } else {
                assert_eq!(
                    std::fs::metadata(&receipt).unwrap().permissions().mode() & 0o777,
                    0o600
                );
                let disk: serde_json::Value =
                    serde_json::from_slice(&std::fs::read(&receipt).unwrap()).unwrap();
                assert_eq!(disk, ready);
                if case == "phase_collision" {
                    assert_eq!(result, Err("transaction_state_uncertain"));
                    assert_eq!(std::fs::read(&phase).unwrap(), b"previous-phase");
                    assert_eq!(
                        std::fs::read(root.join("transaction-state.pending")).unwrap(),
                        b"uncertain-phase"
                    );
                } else {
                    assert_eq!(result, Ok(()));
                    let phase: serde_json::Value =
                        serde_json::from_slice(&std::fs::read(&phase).unwrap()).unwrap();
                    assert_eq!(phase["phase"], "restore_destination_ready_paused_8");
                    assert_eq!(phase["activation_allowed"], false);
                    assert_eq!(phase["automatic_replay_allowed"], false);
                    assert!(persist(&root, &ready, Generation(8)).is_err());
                }
            }
            std::fs::remove_dir_all(root).unwrap();
        }
    }
    fn checkpoint() -> serde_json::Value {
        serde_json::json!({"version":1,"state":"source_checkpointed",
            "operation_id":"op","transaction_id":"tx","source_generation":7,
            "runtime_enabled":false,"agents_paused":true,"auto_resume":false,
            "destination":{"home":"/isolated/destination",
                "identity":{"instance_id":"instance","generation":"fresh"}}})
    }
    fn bind(c: &serde_json::Value, next: u64) -> Result<serde_json::Value, &'static str> {
        record(
            c,
            "op",
            "tx",
            Generation(7),
            Generation(next),
            Path::new("/isolated/destination"),
            &("instance".into(), "fresh".into()),
        )
    }
    #[test]
    fn ready_binding_is_exact_and_never_activation_authority() {
        let receipt = bind(&checkpoint(), 8).unwrap();
        assert_eq!(receipt["native_generation"], 8);
        assert_eq!(receipt["destination"], checkpoint()["destination"]);
        for key in [
            "selected",
            "activation_allowed",
            "automatic_replay_allowed",
            "auto_resume",
        ] {
            assert_eq!(receipt[key], false);
        }
        assert_eq!(receipt["admission_fenced"], true);
        assert_eq!(receipt["agents_paused"], true);
    }
    #[test]
    fn ready_binding_refuses_stale_boolean_and_mismatched_transaction() {
        for (key, value) in [
            ("version", serde_json::json!(true)),
            ("source_generation", serde_json::json!(true)),
            ("source_generation", serde_json::json!(6)),
            ("operation_id", serde_json::json!("other")),
            ("transaction_id", serde_json::json!("other")),
            ("runtime_enabled", serde_json::json!(true)),
            ("agents_paused", serde_json::json!(false)),
            ("auto_resume", serde_json::json!(true)),
        ] {
            let mut c = checkpoint();
            c[key] = value;
            assert_eq!(bind(&c, 8), Err("restore_ready_binding_mismatch"), "{key}");
        }
        for next in [7, 9, u64::MAX] {
            assert!(bind(&checkpoint(), next).is_err());
        }
    }
    #[test]
    fn ready_binding_refuses_wrong_home_or_runtime_identity() {
        for (key, value) in [
            ("home", serde_json::json!("/other")),
            (
                "identity",
                serde_json::json!({"instance_id":"instance","generation":"stale"}),
            ),
            (
                "identity",
                serde_json::json!({"instance_id":"other","generation":"fresh"}),
            ),
            (
                "identity",
                serde_json::json!({"instance_id":"","generation":""}),
            ),
        ] {
            let mut c = checkpoint();
            c["destination"][key] = value;
            assert!(bind(&c, 8).is_err());
        }
    }
}
