use super::*;

// Exact independent trusted-command fault injection: the direct worker exits
// during receive, while a real descendant retains and answers on its socket.
#[test]
fn dead_direct_worker_with_descendant_socket_is_reaped_and_refused() {
    exercise("dead");
}

#[test]
fn trickled_stop_ack_uses_total_transaction_deadline() {
    exercise("trickle");
}

#[test]
fn startup_die_retains_ownership_until_reaped() {
    exercise("startupdie");
}
#[test]
fn startup_hang_retains_ownership_until_reaped() {
    exercise("hang");
}
#[test]
fn foreign_readiness_is_refused_and_reaped() {
    exercise("foreignready");
}

#[test]
fn delayed_startup_beyond_old_two_second_budget_is_accepted() {
    exercise("delayed");
}

fn exercise(mode: &str) {
    let home = std::env::temp_dir().join(format!("candidate-fix-{}-{mode}", std::process::id()));
    std::fs::create_dir_all(&home).unwrap();
    let lease = std::fs::File::create(home.join("lease")).unwrap();
    let script = r#"import os,socket,sys,json,time
home,lease,ipc,expected,http=sys.argv[1:]
s=socket.socket(fileno=int(ipc)); e=json.loads(expected)
e.update(ready=True,admission_fenced=True,agents_paused=True,recovery_review=True)
e['http_capability']='a'*64
mode=MODE
if mode=='startupdie': os._exit(7)
if mode=='hang': time.sleep(30)
if mode=='delayed':
 time.sleep(2.2); s.sendall(json.dumps(e).encode()+b'\n'); time.sleep(30)
if mode=='foreignready':
 e['native_generation']=999
 s.sendall(json.dumps(e).encode()+b'\n'); time.sleep(30)
if mode=='dead':
 if os.fork():
  time.sleep(.1); os._exit(0)
 time.sleep(.4); s.sendall(json.dumps(e).encode()+b'\n'); time.sleep(3); s.close(); os._exit(0)
elif mode=='trickle':
 s.sendall(json.dumps(e).encode()+b'\n')
 s.recv(4096)
 for b in b'stopped\n':
  s.sendall(bytes([b]));time.sleep(.5)
"#
    .replace("MODE", &format!("{mode:?}"));
    let mut candidate = Candidate::start(
        Path::new("/usr/bin/python3"),
        &["-c".into(), script],
        &home,
        lease.as_raw_fd(),
        Generation(8),
        "00000000-0000-4000-8000-000000000001",
    )
    .unwrap();
    let started = Instant::now();
    let ready = if mode == "hang" {
        candidate.readiness_with_budget(Generation(8), Duration::from_millis(200))
    } else {
        candidate.readiness(Generation(8))
    };
    if mode == "hang" {
        assert!(started.elapsed() < Duration::from_secs(1));
    }
    if mode == "delayed" {
        assert!(ready.is_ok());
        assert!(started.elapsed() >= Duration::from_secs(2));
    } else if mode == "dead" {
        assert_eq!(ready.unwrap_err(), "candidate_exited");
        let mut status = 0;
        assert_eq!(
            unsafe { libc::waitpid(candidate.child.id() as i32, &mut status, libc::WNOHANG) },
            -1
        );
        assert_eq!(
            std::io::Error::last_os_error().raw_os_error(),
            Some(libc::ECHILD)
        );
        assert!(candidate.child.try_wait().unwrap().unwrap().success());
        // A cached, reaped Child conveys NO authority to signal its old number.
        // The original implementation killed this surviving descendant here.
        assert_eq!(
            candidate.terminate_verified(),
            Err("candidate_group_uncertain_lease_retained")
        );
        assert_eq!(unsafe { libc::kill(-(candidate.child.id() as i32), 0) }, 0);
        assert!(candidate.retained_lease.is_some());
        // Retry must also refuse rather than signaling on Drop/second teardown.
        // Let this finite descendant exit naturally before final verification.
        std::thread::sleep(Duration::from_millis(1200));
    } else if mode == "trickle" {
        assert!(ready.is_ok());
        let now = Instant::now();
        assert!(candidate.stop(Generation(8)).is_err());
        assert!(now.elapsed() < Duration::from_millis(2500));
        unsafe {
            libc::kill(-(candidate.child.id() as i32), libc::SIGKILL);
        }
        candidate.child.wait().unwrap();
    } else {
        assert!(ready.is_err());
    }
    let pid = candidate.child.id() as i32;
    candidate.terminate_verified().unwrap();
    let mut status = 0;
    assert_eq!(
        unsafe { libc::waitpid(pid, &mut status, libc::WNOHANG) },
        -1
    );
    assert_eq!(
        std::io::Error::last_os_error().raw_os_error(),
        Some(libc::ECHILD)
    );
    assert_eq!(unsafe { libc::kill(-pid, 0) }, -1);
    // Refusal and stop timeout must leave durable blockers untouched.
    assert!(home.join(".atc-review.json").is_file());
    assert!(lease.metadata().is_ok());
    drop(candidate);
    drop(lease);
    std::fs::remove_dir_all(home).unwrap();
}
