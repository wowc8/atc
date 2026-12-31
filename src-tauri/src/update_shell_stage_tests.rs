use super::*;
use std::io::Cursor;

fn continuation() -> Continuation {
    Continuation {
        protocol: 1,
        old_generation: 7,
        generation: 8,
        instance: "retained-instance".into(),
        backend_generation: "ready-backend-generation".into(),
        version: "9.8.7-rc.2".into(),
        executable: "/Applications/ATC.app/Contents/MacOS/ATC".into(),
        home: "/private/disposable/home".into(),
        public_port: 18499,
        lease_device: 1,
        lease_inode: 42,
        agents_paused: true,
        admission_fenced: true,
    }
}

#[test]
fn ordinary_launch_and_malformed_reserved_arguments_never_evaluate_context() {
    assert!(dispatch(&[], || panic!("ordinary context")).is_none());
    for args in [
        vec![ARGUMENT],
        vec![ARGUMENT, "0", "4"],
        vec![ARGUMENT, "3", "3"],
        vec![ARGUMENT, "3", "-1"],
        vec![ARGUMENT, "3", "4", "extra"],
        vec!["extra", ARGUMENT, "4"],
    ] {
        let args: Vec<_> = args.into_iter().map(OsString::from).collect();
        assert_eq!(
            dispatch(&args, || panic!("invalid context")),
            Some(Err("shell_stage_arguments_invalid"))
        );
    }
    assert_eq!(
        arguments(&[ARGUMENT.into(), "3".into(), "4".into()]),
        Some(Ok((3, 4)))
    );
}

#[test]
fn image_and_generation_are_bound_to_continuation() {
    let record = continuation();
    assert_eq!(record.validate(&record.version, &record.executable), Ok(()));
    assert_eq!(
        record.validate("old-shell-version", &record.executable),
        Err("shell_stage_image_mismatch")
    );
    assert_eq!(
        record.validate(&record.version, Path::new("/other/image")),
        Err("shell_stage_image_mismatch")
    );
    for change in [0, 1, 2, 3, 4, 5, 6, 7] {
        let mut changed = record.clone();
        match change {
            0 => changed.protocol = 2,
            1 => changed.generation = 9,
            2 => changed.old_generation = u64::MAX,
            3 => changed.agents_paused = false,
            4 => changed.admission_fenced = false,
            5 => changed.instance.clear(),
            6 => changed.backend_generation.clear(),
            _ => changed.home = "relative".into(),
        }
        assert_eq!(
            changed.validate(&record.version, &record.executable),
            Err("shell_stage_continuation_invalid")
        );
    }
}

#[test]
fn staged_receipt_is_exact_and_cannot_claim_runtime_or_transfer() {
    let record = continuation();
    assert_eq!(record.validate_receipt(&record.staged()), Ok(()));
    for change in 0..6 {
        let mut receipt = record.staged();
        match change {
            0 => receipt.runtime_started = true,
            1 => receipt.ownership_transferred = true,
            2 => receipt.continuation.generation += 1,
            3 => receipt.continuation.version = "old-shell-version".into(),
            4 => receipt.continuation.lease_inode += 1,
            _ => receipt.state = "ready".into(),
        }
        assert_eq!(
            record.validate_receipt(&receipt),
            Err("shell_stage_receipt_mismatch")
        );
    }
}

#[test]
fn bounded_frames_roundtrip_without_processes_or_files() {
    let record = continuation();
    let mut bytes = Vec::new();
    send(&mut bytes, &record).unwrap();
    let decoded: Continuation = receive(&mut Cursor::new(bytes)).unwrap();
    assert_eq!(record, decoded);
    let mut receipt_bytes = Vec::new();
    send(&mut receipt_bytes, &record.staged()).unwrap();
    let receipt: Staged = receive(&mut Cursor::new(receipt_bytes)).unwrap();
    assert_eq!(record.validate_receipt(&receipt), Ok(()));
    let mut oversized = Vec::new();
    assert_eq!(
        send(&mut oversized, &"x".repeat(LIMIT)),
        Err("shell_stage_frame_too_large")
    );
    assert!(oversized.is_empty());
}

#[test]
fn truncated_oversized_and_unknown_field_frames_fail_closed() {
    for size in [0, LIMIT as u32 + 1, u32::MAX] {
        assert_eq!(
            receive::<Continuation>(&mut Cursor::new(size.to_be_bytes())),
            Err("shell_stage_frame_too_large")
        );
    }
    assert_eq!(
        receive::<Continuation>(&mut Cursor::new(vec![0, 0, 0, 8, b'{'])),
        Err("shell_stage_channel_failed")
    );
    let mut value = serde_json::to_value(continuation()).unwrap();
    value["automatic_replay_allowed"] = true.into();
    let mut bytes = Vec::new();
    send(&mut bytes, &value).unwrap();
    assert_eq!(
        receive::<Continuation>(&mut Cursor::new(bytes)),
        Err("shell_stage_frame_invalid")
    );
}
