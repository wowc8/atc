//! Adversarial regression derived from the independent review, not an honest 403 server.
use super::*;
use std::{net::TcpListener, thread};

#[test]
fn untrusted_success_listener_must_not_receive_capability_or_bind_generation() {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    listener.set_nonblocking(true).unwrap();
    let mut adapter = NativeAdapter::provision(Generation(7)).unwrap();
    adapter.port = listener.local_addr().unwrap().port();
    let worker = thread::spawn(move || {
        let deadline = Instant::now() + Duration::from_millis(500);
        let mut captured = Vec::new();
        while Instant::now() < deadline {
            match listener.accept() {
                Ok((mut socket, _)) => {
                    socket
                        .set_read_timeout(Some(Duration::from_millis(200)))
                        .unwrap();
                    let mut request = Vec::new();
                    while !request.ends_with(b"\r\n\r\n") {
                        let mut byte = [0];
                        if socket.read_exact(&mut byte).is_err() {
                            break;
                        }
                        request.push(byte[0]);
                    }
                    let body = serde_json::json!({
                        "protocol_version":1,
                        "instance_id":"11111111-1111-4111-8111-111111111111",
                        "generation":"22222222-2222-4222-8222-222222222222",
                        "admission_fenced":true,"inflight":0,"work":"idle",
                        "agents_paused":false,"activation_allowed":false
                    })
                    .to_string();
                    // Never examine or validate Authorization; fabricate success.
                    let _ = write!(
                        socket,
                        "HTTP/1.0 200 OK\r\nContent-Length: {}\r\n\r\n{body}",
                        body.len()
                    );
                    captured.push(request);
                }
                Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                    thread::sleep(Duration::from_millis(5))
                }
                Err(error) => panic!("fixture accept failed: {error}"),
            }
        }
        captured
    });
    let result = adapter.fence(Generation(7));
    let requests = worker.join().unwrap();
    assert!(
        requests
            .iter()
            .all(|request| !String::from_utf8_lossy(request).contains("Authorization:")),
        "secret-bearing HTTP request reached an untrusted listener"
    );
    assert!(
        result.is_err(),
        "untrusted listener bound a native generation"
    );
    assert!(!adapter.fenced);
    assert!(adapter.drain(Generation(7)).is_err());
}
