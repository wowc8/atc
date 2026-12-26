use super::*;
use crate::maintenance::{Lifecycle, Phase};
use std::{net::TcpListener, thread};

const INSTANCE: &str = "11111111-1111-4111-8111-111111111111";
const BACKEND: &str = "22222222-2222-4222-8222-222222222222";
fn fixture(body: String) -> (NativeAdapter, thread::JoinHandle<String>) {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let port = listener.local_addr().unwrap().port();
    let worker = thread::spawn(move || {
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
        let _ = write!(
            socket,
            "HTTP/1.0 200 OK\r\nContent-Length: {}\r\n\r\n{body}",
            body.len()
        );
        String::from_utf8(request).unwrap()
    });
    let mut adapter = NativeAdapter::provision(Generation(7)).unwrap();
    adapter.port = port;
    (adapter, worker)
}
fn identity(instance: &str, generation: &str) -> String {
    serde_json::json!({"instance_id":instance,"generation":generation}).to_string()
}

#[test]
fn response_limit_and_timeout_are_bounded() {
    let (adapter, worker) = fixture("x".repeat(17000));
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
fn discovery_cannot_authorize_maintenance_or_mutation() {
    let (mut adapter, worker) = fixture(identity(INSTANCE, BACKEND));
    assert_eq!(
        adapter.fence(Generation(6)),
        Err("maintenance_generation_mismatch")
    );
    assert_eq!(
        adapter.drain(Generation(7)),
        Err("maintenance_fence_required")
    );
    let mut lifecycle = Lifecycle::new(Generation(7));
    assert_eq!(
        adapter.fence(Generation(7)),
        Err("maintenance_owned_transport_unavailable")
    );
    let result = lifecycle.execute(&mut adapter, Purpose::SignedUpdate, || {
        panic!("mutation reached")
    });
    assert_eq!(
        result.unwrap_err().reason,
        "maintenance_journal_unavailable"
    );
    assert_eq!(lifecycle.phase(), Phase::Blocked);
    assert!(!adapter.fenced);
    assert!(!worker.join().unwrap().contains("Authorization"));
    assert_eq!(
        adapter.stop_owned(Generation(7)),
        Err("owned_tree_exit_wait_unavailable")
    );
}

#[test]
fn maintenance_requests_refuse_even_with_preselected_identity() {
    let mut adapter = NativeAdapter::provision(Generation(7)).unwrap();
    adapter.identity = Some((INSTANCE.into(), BACKEND.into()));
    // Port zero cannot have a listener; the stable reason proves pre-connect refusal.
    adapter.port = 0;
    for (method, path, auth) in [
        ("POST", "/api/maintenance/fence", true),
        ("GET", "/api/maintenance/status", true),
        ("POST", "/api/maintenance/fence", false),
        ("GET", "/api/readiness", true),
    ] {
        assert_eq!(
            adapter.request(method, path, auth),
            Err("maintenance_owned_transport_unavailable")
        );
    }
    assert_eq!(
        adapter.fence(Generation(7)),
        Err("maintenance_owned_transport_unavailable")
    );
    adapter.fenced = true; // Even corrupted/stale local state cannot restore HTTP delivery.
    assert_eq!(
        adapter.drain(Generation(7)),
        Err("maintenance_owned_transport_unavailable")
    );
}

#[test]
fn uuid_structure_is_strict_for_both_identity_fields() {
    for bad in [
        "------------------------------------",
        "111111111111411181111111111111111111",
        "1111111-11111-4111-8111-111111111111",
        "11111111-1111-4111-8111-11111111111g",
        "11111111-1111-4111-8111-111111111111\n",
    ] {
        for (instance, generation) in [(bad, BACKEND), (INSTANCE, bad)] {
            let (mut adapter, worker) = fixture(identity(instance, generation));
            assert_eq!(
                adapter.fence(Generation(7)),
                Err("maintenance_identity_invalid")
            );
            assert!(adapter.identity.is_none());
            assert!(!adapter.fenced);
            worker.join().unwrap();
        }
    }
}

#[test]
fn status_contract_parser_still_rejects_optimism_and_stale_identity() {
    let mut adapter = NativeAdapter::provision(Generation(7)).unwrap();
    adapter.identity = Some((INSTANCE.into(), BACKEND.into()));
    let base = serde_json::json!({"protocol_version":1,"instance_id":INSTANCE,"generation":BACKEND,"admission_fenced":true,"inflight":0,"work":"idle","agents_paused":false,"activation_allowed":false});
    assert_eq!(adapter.status(base.to_string().as_bytes()), Ok(Work::Idle));
    for (key, value) in [
        ("protocol_version", serde_json::json!(2)),
        ("instance_id", serde_json::json!(BACKEND)),
        ("generation", serde_json::json!(INSTANCE)),
        ("admission_fenced", serde_json::json!(false)),
        ("agents_paused", serde_json::json!(true)),
        ("activation_allowed", serde_json::json!(true)),
        ("inflight", serde_json::json!(1)),
        ("work", serde_json::json!("optimistic")),
    ] {
        let mut bad = base.clone();
        bad[key] = value;
        assert!(adapter.status(bad.to_string().as_bytes()).is_err());
    }
}
