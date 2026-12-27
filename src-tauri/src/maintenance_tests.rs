use super::*;

#[derive(Default)]
struct Runtime {
    calls: Vec<&'static str>,
    fail: Option<&'static str>,
    fail_once: Option<&'static str>,
    work: Option<Work>,
    wrong_ready: bool,
    restore_mode: bool,
}
impl Runtime {
    fn call(&mut self, name: &'static str) -> Result<(), &'static str> {
        self.calls.push(name);
        if self.fail_once == Some(name) {
            self.fail_once = None;
            return Err(name);
        }
        if self.fail == Some(name) {
            Err(name)
        } else {
            Ok(())
        }
    }
}
impl Backend for Runtime {
    fn fence(&mut self, _: Generation) -> Result<(), &'static str> {
        self.call("fence")
    }
    fn drain(&mut self, _: Generation) -> Result<Work, &'static str> {
        self.call("drain")?;
        Ok(self.work.unwrap_or(Work::Idle))
    }
    fn stop_owned(&mut self, _: Generation) -> Result<(), &'static str> {
        self.call("stop")
    }
    fn acquire_home_lease(&mut self) -> Result<(), &'static str> {
        self.call("lease")
    }
    fn checkpoint(&mut self, _: Purpose) -> Result<(), &'static str> {
        self.call("checkpoint")
    }
    fn start_paused(&mut self, _: Generation) -> Result<(), &'static str> {
        self.call("start")
    }
    fn readiness(&mut self, expected: Generation) -> Result<Readiness, &'static str> {
        self.call("ready")?;
        Ok(Readiness {
            generation: if self.wrong_ready {
                Generation(expected.0 - 1)
            } else {
                expected
            },
            admission_fenced: true,
            agents_paused: true,
            recovery_review: self.restore_mode,
        })
    }
    fn stop_candidate(&mut self, _: Generation) -> Result<(), &'static str> {
        self.call("stop_candidate")
    }
    fn rollback(&mut self) -> Result<(), &'static str> {
        self.call("rollback")
    }
    fn finish(&mut self, _: Generation, _: Purpose) -> Result<(), &'static str> {
        self.call("finish")
    }
}
fn coordinator() -> Lifecycle {
    Lifecycle::new(Generation(40))
}

#[test]
fn unavailable_never_calls_operation() {
    for purpose in [Purpose::SignedUpdate, Purpose::RestoreActivation] {
        let mut called = false;
        let result = coordinator().execute(&mut Unavailable, purpose, || {
            called = true;
            Ok(())
        });
        assert_eq!(
            result.unwrap_err().reason,
            "maintenance_coordinator_unavailable"
        );
        assert!(!called);
    }
}

#[test]
fn installed_payload_acceptance_failure_rolls_back_before_candidate_start() {
    for reason in [
        "installed_version_mismatch",
        "installed_shell_version_mismatch",
        "installed_shell_receipt_invalid",
        "installed_bundle_check_timeout",
    ] {
        let mut runtime = Runtime::default();
        let mut lifecycle = coordinator();
        let failure = lifecycle
            .execute(&mut runtime, Purpose::SignedUpdate, || Err(reason))
            .unwrap_err();
        assert_eq!(failure.reason, reason);
        assert!(failure.rolled_back);
        assert_eq!(lifecycle.generation(), Generation(42));
        assert_eq!(
            runtime.calls,
            [
                "fence",
                "drain",
                "stop",
                "lease",
                "checkpoint",
                "stop_candidate",
                "rollback",
                "start",
                "ready",
                "finish"
            ]
        );
    }
}

#[test]
fn continuation_is_generation_bound_after_readiness_before_finish() {
    let mut runtime = Runtime::default();
    let mut lifecycle = coordinator();
    let result = lifecycle.execute_with_continuation(
        &mut runtime,
        Purpose::SignedUpdate,
        || Ok(()),
        |owner, next| {
            assert_eq!(next, Generation(41));
            assert_eq!(owner.calls.last(), Some(&"ready"));
            assert!(!owner.calls.contains(&"finish"));
            owner.call("continuation")
        },
    );
    assert_eq!(result, Ok(Generation(41)));
    assert_eq!(
        &runtime.calls[runtime.calls.len() - 3..],
        ["ready", "continuation", "finish"]
    );
}

#[test]
fn continuation_failure_stops_candidate_before_rollback_without_replay() {
    for cleanup_fails in [false, true] {
        let mut runtime = Runtime {
            fail: if cleanup_fails {
                Some("stop_candidate")
            } else {
                None
            },
            ..Runtime::default()
        };
        let mut lifecycle = coordinator();
        let mut calls = 0;
        let failure = lifecycle
            .execute_with_continuation(
                &mut runtime,
                Purpose::SignedUpdate,
                || Ok(()),
                |owner, next| {
                    calls += 1;
                    assert_eq!(next, Generation(41));
                    owner.call("continuation")?;
                    Err("shell_handoff_failed")
                },
            )
            .unwrap_err();
        assert_eq!(calls, 1);
        assert_eq!(failure.rolled_back, !cleanup_fails);
        let at = runtime
            .calls
            .iter()
            .position(|c| *c == "continuation")
            .unwrap();
        assert_eq!(runtime.calls[at + 1], "stop_candidate");
        if cleanup_fails {
            assert_eq!(failure.reason, "stop_candidate");
            assert!(!runtime.calls.contains(&"rollback"));
            assert!(!runtime.calls.contains(&"finish"));
        } else {
            assert_eq!(failure.reason, "shell_handoff_failed");
            assert_eq!(
                &runtime.calls[at + 1..],
                ["stop_candidate", "rollback", "start", "ready", "finish"]
            );
            assert_eq!(lifecycle.generation(), Generation(42));
        }
    }
}

#[test]
fn continuation_is_not_called_when_install_or_readiness_fails() {
    for apply_fails in [false, true] {
        let mut runtime = Runtime {
            wrong_ready: !apply_fails,
            ..Runtime::default()
        };
        let mut called = false;
        let result = coordinator().execute_with_continuation(
            &mut runtime,
            Purpose::SignedUpdate,
            || {
                if apply_fails {
                    Err("install_failed")
                } else {
                    Ok(())
                }
            },
            |_, _| {
                called = true;
                Ok(())
            },
        );
        assert!(result.is_err());
        assert!(!called);
    }
}

#[test]
fn success_orders_fence_drain_exit_lease_checkpoint_apply_paused_restart_ready() {
    let mut runtime = Runtime::default();
    let mut lifecycle = coordinator();
    let result = lifecycle
        .execute(&mut runtime, Purpose::SignedUpdate, || Ok(()))
        .unwrap();
    assert_eq!(result, Generation(41));
    assert_eq!(lifecycle.phase(), Phase::Complete);
    assert_eq!(
        runtime.calls,
        [
            "fence",
            "drain",
            "stop",
            "lease",
            "checkpoint",
            "start",
            "ready",
            "finish"
        ]
    );
}

#[test]
fn active_and_unknown_work_never_stop_or_apply() {
    for work in [Work::Active, Work::Unknown] {
        let mut runtime = Runtime {
            work: Some(work),
            ..Runtime::default()
        };
        let mut called = false;
        let mut lifecycle = coordinator();
        let error = lifecycle
            .execute(&mut runtime, Purpose::SignedUpdate, || {
                called = true;
                Ok(())
            })
            .unwrap_err();
        assert_eq!(
            error.reason,
            if work == Work::Active {
                "active_work"
            } else {
                "work_state_unknown"
            }
        );
        assert!(!error.rolled_back);
        assert!(!called);
        assert_eq!(runtime.calls, ["fence", "drain"]);
        assert_eq!(lifecycle.phase(), Phase::Blocked);
    }
}

#[test]
fn prerequisites_fail_closed_before_operation() {
    for stage in ["fence", "drain", "stop", "lease", "checkpoint"] {
        let mut runtime = Runtime {
            fail: Some(stage),
            ..Runtime::default()
        };
        let mut called = false;
        let error = coordinator()
            .execute(&mut runtime, Purpose::SignedUpdate, || {
                called = true;
                Ok(())
            })
            .unwrap_err();
        assert_eq!(error.reason, stage);
        assert!(!called);
        assert!(!runtime.calls.contains(&"rollback"));
        assert!(!runtime.calls.contains(&"start"));
    }
}

#[test]
fn operation_failure_rolls_back_before_starting_a_fresh_paused_generation() {
    let mut runtime = Runtime::default();
    let mut lifecycle = coordinator();
    let error = lifecycle
        .execute(&mut runtime, Purpose::SignedUpdate, || {
            Err("install_failed")
        })
        .unwrap_err();
    assert_eq!(
        error,
        Failure {
            reason: "install_failed",
            rolled_back: true
        }
    );
    assert_eq!(
        runtime.calls,
        [
            "fence",
            "drain",
            "stop",
            "lease",
            "checkpoint",
            "stop_candidate",
            "rollback",
            "start",
            "ready",
            "finish"
        ]
    );
    assert_eq!(lifecycle.generation(), Generation(42));
    assert_eq!(lifecycle.phase(), Phase::RolledBack);
}

#[test]
fn stale_readiness_cannot_commit_or_report_successful_rollback() {
    let mut runtime = Runtime {
        wrong_ready: true,
        ..Runtime::default()
    };
    let mut lifecycle = coordinator();
    let error = lifecycle
        .execute(&mut runtime, Purpose::SignedUpdate, || Ok(()))
        .unwrap_err();
    assert_eq!(error.reason, "rollback_readiness_mismatch");
    assert!(!error.rolled_back);
    assert!(!runtime.calls.contains(&"finish"));
    assert_eq!(lifecycle.phase(), Phase::Blocked);
}

#[test]
fn candidate_must_be_stopped_before_rollback_can_write() {
    let mut runtime = Runtime {
        fail: Some("stop_candidate"),
        ..Runtime::default()
    };
    let error = coordinator()
        .execute(&mut runtime, Purpose::SignedUpdate, || Err("apply"))
        .unwrap_err();
    assert_eq!(error.reason, "stop_candidate");
    assert!(!error.rolled_back);
    assert!(!runtime.calls.contains(&"rollback"));
}

#[test]
fn rollback_write_failure_never_restarts() {
    let mut runtime = Runtime {
        fail: Some("rollback"),
        ..Runtime::default()
    };
    let error = coordinator()
        .execute(&mut runtime, Purpose::SignedUpdate, || Err("apply"))
        .unwrap_err();
    assert_eq!(error.reason, "rollback");
    assert!(!runtime.calls.contains(&"start"));
}

#[test]
fn partial_start_is_stopped_before_rollback() {
    let mut runtime = Runtime {
        fail: Some("start"),
        ..Runtime::default()
    };
    let error = coordinator()
        .execute(&mut runtime, Purpose::SignedUpdate, || Ok(()))
        .unwrap_err();
    assert!(!error.rolled_back);
    let first_start = runtime.calls.iter().position(|c| *c == "start").unwrap();
    assert_eq!(
        &runtime.calls[first_start..first_start + 3],
        ["start", "stop_candidate", "rollback"]
    );
}

#[test]
fn failed_candidate_readiness_recovers_only_with_a_new_verified_generation() {
    let mut runtime = Runtime {
        fail_once: Some("ready"),
        ..Runtime::default()
    };
    let mut lifecycle = coordinator();
    let error = lifecycle
        .execute(&mut runtime, Purpose::SignedUpdate, || Ok(()))
        .unwrap_err();
    assert_eq!(
        error,
        Failure {
            reason: "ready",
            rolled_back: true
        }
    );
    assert_eq!(lifecycle.generation(), Generation(42));
    assert_eq!(lifecycle.phase(), Phase::RolledBack);
    assert_eq!(
        &runtime.calls[6..],
        [
            "ready",
            "stop_candidate",
            "rollback",
            "start",
            "ready",
            "finish"
        ]
    );
}

#[test]
fn partial_candidate_start_recovers_only_after_confirmed_stop() {
    let mut runtime = Runtime {
        fail_once: Some("start"),
        ..Runtime::default()
    };
    let error = coordinator()
        .execute(&mut runtime, Purpose::SignedUpdate, || Ok(()))
        .unwrap_err();
    assert_eq!(
        error,
        Failure {
            reason: "start",
            rolled_back: true
        }
    );
    assert_eq!(
        &runtime.calls[5..],
        [
            "start",
            "stop_candidate",
            "rollback",
            "start",
            "ready",
            "finish"
        ]
    );
}

#[test]
fn finish_failure_never_reports_success() {
    let mut runtime = Runtime {
        fail: Some("finish"),
        ..Runtime::default()
    };
    let error = coordinator()
        .execute(&mut runtime, Purpose::SignedUpdate, || Ok(()))
        .unwrap_err();
    assert!(!error.rolled_back);
    assert_eq!(error.reason, "finish");
    assert!(!runtime.calls.contains(&"rollback"));
    assert!(!runtime.calls.contains(&"stop_candidate"));
}

#[test]
fn restore_requires_persistent_review_mode() {
    let mut runtime = Runtime::default();
    let error = coordinator()
        .execute(&mut runtime, Purpose::RestoreActivation, || Ok(()))
        .unwrap_err();
    assert_eq!(error.reason, "rollback_readiness_mismatch");
    assert!(!runtime.calls.contains(&"finish"));
    let mut runtime = Runtime {
        restore_mode: true,
        ..Runtime::default()
    };
    assert!(coordinator()
        .execute(&mut runtime, Purpose::RestoreActivation, || Ok(()))
        .is_ok());
}

#[test]
fn readiness_must_be_paused_fenced_and_generation_bound() {
    let expected = Generation(7);
    let valid = Readiness {
        generation: expected,
        admission_fenced: true,
        agents_paused: true,
        recovery_review: true,
    };
    assert!(valid.accepts(expected, Purpose::RestoreActivation));
    assert!(!Readiness {
        admission_fenced: false,
        ..valid
    }
    .accepts(expected, Purpose::SignedUpdate));
    assert!(!Readiness {
        agents_paused: false,
        ..valid
    }
    .accepts(expected, Purpose::SignedUpdate));
    assert!(!valid.accepts(Generation(8), Purpose::SignedUpdate));
}

#[test]
fn coordinator_is_single_use_even_after_failure() {
    let mut lifecycle = coordinator();
    let _ = lifecycle.execute(&mut Unavailable, Purpose::SignedUpdate, || Ok(()));
    let error = lifecycle
        .execute(&mut Runtime::default(), Purpose::SignedUpdate, || {
            panic!("must not run")
        })
        .unwrap_err();
    assert_eq!(error.reason, "maintenance_already_started");
}

#[test]
fn generations_must_not_wrap() {
    let mut lifecycle = Lifecycle::new(Generation(u64::MAX - 1));
    let mut runtime = Runtime::default();
    let error = lifecycle
        .execute(&mut runtime, Purpose::SignedUpdate, || {
            panic!("must not run")
        })
        .unwrap_err();
    assert_eq!(error.reason, "generation_exhausted");
    assert!(runtime.calls.is_empty());
}

#[test]
fn owned_process_never_adopts_external_or_duplicate_children() {
    let mut owned = OwnedBackend::default();
    let generation = owned.reserve().unwrap();
    assert!(owned.reserve().is_err());
    assert_eq!(owned.attach(Generation(999), "foreign"), Err("foreign"));
    assert!(owned.attach(generation, "owned").is_ok());
    assert_eq!(owned.attach(generation, "duplicate"), Err("duplicate"));
    assert!(owned.confirm_stopped(Generation(999)).is_none());
    assert_eq!(owned.take(), Some("owned"));
    assert!(owned.take().is_none());
}

#[test]
fn old_receiver_cannot_remove_new_child() {
    let mut owned = OwnedBackend::default();
    let first = owned.reserve().unwrap();
    owned.attach(first, 10).unwrap();
    assert_eq!(owned.confirm_stopped(first), Some(10));
    let second = owned.reserve().unwrap();
    owned.attach(second, 20).unwrap();
    assert_ne!(first, second);
    assert!(owned.confirm_stopped(first).is_none());
    assert_eq!(owned.take(), Some(20));
}

#[test]
fn failed_spawn_releases_reservation_but_never_reuses_generation() {
    let mut owned = OwnedBackend::<()>::default();
    let first = owned.reserve().unwrap();
    assert!(owned.cancel(Generation(0)).is_err());
    owned.cancel(first).unwrap();
    let second = owned.reserve().unwrap();
    assert!(second.0 > first.0);
}

#[test]
fn panic_leaves_transaction_fenced_and_not_reusable() {
    let mut lifecycle = coordinator();
    let mut runtime = Runtime::default();
    let panic = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        let _ = lifecycle.execute(&mut runtime, Purpose::SignedUpdate, || {
            panic!("installer panic")
        });
    }));
    assert!(panic.is_err());
    assert_eq!(lifecycle.phase(), Phase::Applying);
    assert!(!runtime.calls.contains(&"finish"));
    assert_eq!(
        lifecycle
            .execute(&mut runtime, Purpose::SignedUpdate, || Ok(()))
            .unwrap_err()
            .reason,
        "maintenance_already_started"
    );
}
