use super::*;
use crate::maintenance::{Lifecycle, Phase};
use std::{net::TcpListener, thread};

const INSTANCE: &str = "11111111-1111-4111-8111-111111111111";
const BACKEND: &str = "22222222-2222-4222-8222-222222222222";
fn status(work: &str, inflight: u64) -> String {
    serde_json::json!({"protocol_version":1,"instance_id":INSTANCE,"generation":BACKEND,
        "admission_fenced":true,"inflight":inflight,"work":work,
        "agents_paused":false,"activation_allowed":false})
    .to_string()
}
fn fixture(replies: Vec<(u16, String)>) -> (NativeAdapter, thread::JoinHandle<Vec<String>>) {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let port = listener.local_addr().unwrap().port();
    let worker = thread::spawn(move || {
        let mut requests = vec![];
        for (code, body) in replies {
            let (mut socket, _) = listener.accept().unwrap();
            socket
                .set_read_timeout(Some(Duration::from_secs(3)))
                .unwrap();
            let mut request = Vec::new();
            while !request.ends_with(b"\r\n\r\n") {
                let mut byte = [0];
                socket.read_exact(&mut byte).unwrap();
                request.push(byte[0]);
            }
            requests.push(String::from_utf8(request).unwrap());
            write!(
                socket,
                "HTTP/1.0 {code} Test\r\nContent-Length: {}\r\n\r\n{body}",
                body.len()
            )
            .unwrap();
        }
        requests
    });
    (
        NativeAdapter {
            token: "fixture-private-capability-32-characters".into(),
            current: Generation(7),
            port,
            identity: None,
            fenced: false,
        },
        worker,
    )
}
fn identity() -> String {
    serde_json::json!({"instance_id":INSTANCE,"generation":BACKEND}).to_string()
}

#[test]
fn response_limit_and_timeout_are_bounded() {
    let (adapter, worker) = fixture(vec![(200, "x".repeat(17000))]);
    assert_eq!(
        adapter.request("GET", "/api/readiness", false),
        Err("maintenance_response_too_large")
    );
    worker.join().unwrap();
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let mut adapter = NativeAdapter::provision(Generation(7)).unwrap();
    adapter.port = listener.local_addr().unwrap().port();
    let worker = thread::spawn(move || {
        let (_socket, _) = listener.accept().unwrap();
        thread::sleep(Duration::from_millis(2300));
    });
    let start = Instant::now();
    assert!(adapter.request("GET", "/api/readiness", false).is_err());
    assert!(start.elapsed() < Duration::from_secs(3));
    worker.join().unwrap();
}

#[test]
fn real_loopback_authentication_uuid_binding_and_status() {
    let (mut adapter, worker) = fixture(vec![
        (503, identity()),
        (200, status("active", 1)),
        (200, status("idle", 0)),
    ]);
    assert_eq!(
        adapter.fence(Generation(6)),
        Err("maintenance_generation_mismatch")
    );
    assert_eq!(
        adapter.drain(Generation(7)),
        Err("maintenance_fence_required")
    );
    adapter.fence(Generation(7)).unwrap();
    assert_eq!(adapter.drain(Generation(7)), Ok(Work::Idle));
    let requests = worker.join().unwrap();
    assert!(!requests[0].contains("Authorization"));
    assert!(requests[1].starts_with(&format!(
        "POST /api/maintenance/fence?instance_id={INSTANCE}&generation={BACKEND} "
    )));
    assert!(requests[1].contains(&format!("Authorization: Bearer {}", adapter.token)));
    assert!(requests[2].starts_with("GET /api/maintenance/status?"));
}

#[test]
fn busy_unknown_and_idle_all_refuse_before_mutation() {
    for (work, expected) in [
        ("active", "active_work"),
        ("unknown", "work_state_unknown"),
        ("idle", "owned_tree_exit_wait_unavailable"),
    ] {
        let (mut adapter, worker) = fixture(vec![
            (503, identity()),
            (200, status(work, 0)),
            (200, status(work, 0)),
        ]);
        let mut lifecycle = Lifecycle::new(Generation(7));
        let result = lifecycle.execute(&mut adapter, Purpose::SignedUpdate, || {
            panic!("mutation reached")
        });
        assert_eq!(result.unwrap_err().reason, expected);
        assert_eq!(lifecycle.phase(), Phase::Blocked);
        assert!(adapter.fenced);
        worker.join().unwrap();
    }
}

#[test]
fn stale_malformed_and_optimistic_responses_refuse() {
    for bad in [
        status("idle", 1),
        status("unrecognized", 0),
        status("idle", 0).replace(BACKEND, INSTANCE),
        status("idle", 0).replace(
            "\"activation_allowed\":false",
            "\"activation_allowed\":true",
        ),
    ] {
        let (mut adapter, worker) = fixture(vec![(503, identity()), (200, bad)]);
        assert!(adapter.fence(Generation(7)).is_err());
        assert!(!adapter.fenced);
        worker.join().unwrap();
    }
}

#[test]
fn wrong_listener_cannot_authorize_fence() {
    let (mut adapter, worker) = fixture(vec![(503, identity()), (403, "{}".into())]);
    assert_eq!(
        adapter.fence(Generation(7)),
        Err("maintenance_request_refused")
    );
    worker.join().unwrap();
}

#[test]
fn capability_is_ephemeral_and_not_inherited() {
    let a = NativeAdapter::provision(Generation(1)).unwrap();
    let b = NativeAdapter::provision(Generation(2)).unwrap();
    assert_eq!(a.capability().len(), 64);
    assert_ne!(a.capability(), b.capability());
}
