use super::*;
use std::{
    fs,
    os::unix::{fs::MetadataExt, process::CommandExt},
    process::Command,
};

#[test]
fn kernel_exit_watch_requires_actual_exit() {
    let child = Command::new("/bin/sleep").arg("0.2").spawn().unwrap();
    let watch = ParentExit::capture_process(child.id() as _, false).unwrap();
    let mut child = crate::owned_child::OwnedChild::new(child);
    assert_eq!(
        watch.wait(Duration::from_millis(5)),
        Err("shell_parent_exit_timeout")
    );
    assert!(child
        .wait_natural(Duration::from_secs(2))
        .unwrap()
        .success());
    watch.wait(Duration::from_secs(1)).unwrap();
}

#[test]
fn inherited_receiver_worker() {
    let Ok(mode) = std::env::var("ATC_CONTINUATION_TEST_MODE") else {
        return;
    };
    let args = [
        OsString::from(ARGUMENT),
        std::env::var_os("ATC_TEST_CHANNEL").unwrap(),
        std::env::var_os("ATC_TEST_LEASE").unwrap(),
    ];
    let result = accept(&args, || "1.2.3".into()).unwrap();
    match mode.as_str() {
        "start" => {
            let mut session = result.unwrap();
            for fd in [session.channel.as_raw_fd(), session.lease.as_raw_fd()] {
                assert_ne!(
                    unsafe { libc::fcntl(fd, libc::F_GETFD) } & libc::FD_CLOEXEC,
                    0
                );
            }
            wire::send(&mut session.channel, &"accepted").unwrap();
        }
        "abort" => assert!(matches!(result, Err("shell_continuation_start_required"))),
        "version" => assert_eq!(result.err(), Some("shell_stage_image_mismatch")),
        "disconnect" => assert!(result.is_err()),
        _ => panic!("unknown fixture mode"),
    }
}

#[test]
fn actual_inherited_channel_start_abort_disconnect_and_version() {
    for mode in ["start", "abort", "disconnect", "version"] {
        let home =
            std::env::temp_dir().join(format!("atc407-continuation-{}-{mode}", std::process::id()));
        fs::create_dir(&home).unwrap();
        let home = home.canonicalize().unwrap();
        let lock = home.parent().unwrap().join(format!(
            ".atc-backend-{}.lock",
            home.file_name().unwrap().to_str().unwrap()
        ));
        let lease = fs::OpenOptions::new()
            .create_new(true)
            .read(true)
            .write(true)
            .open(&lock)
            .unwrap();
        assert_eq!(
            unsafe { libc::flock(lease.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) },
            0
        );
        let meta = lease.metadata().unwrap();
        let c = Continuation {
            protocol: 1,
            old_generation: 1,
            generation: 2,
            instance: "instance".into(),
            backend_generation: "old".into(),
            version: if mode == "version" { "wrong" } else { "1.2.3" }.into(),
            executable: std::env::current_exe().unwrap().canonicalize().unwrap(),
            home: home.clone(),
            public_port: 18499,
            lease_device: meta.dev(),
            lease_inode: meta.ino(),
            agents_paused: true,
            admission_fenced: true,
        };
        let (mut channel, inherited) = UnixStream::pair().unwrap();
        wire::configure(&channel).unwrap();
        let (channel_fd, lease_fd) = (inherited.as_raw_fd(), lease.as_raw_fd());
        let mut command = Command::new(&c.executable);
        command
            .args([
                "--exact",
                "shell_continuation::functional_tests::inherited_receiver_worker",
                "--nocapture",
            ])
            .env("ATC_CONTINUATION_TEST_MODE", mode)
            .env("ATC_TEST_CHANNEL", channel_fd.to_string())
            .env("ATC_TEST_LEASE", lease_fd.to_string());
        unsafe {
            command.pre_exec(move || {
                for fd in [channel_fd, lease_fd] {
                    if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                        return Err(std::io::Error::last_os_error());
                    }
                }
                Ok(())
            });
        }
        let mut child = crate::owned_child::OwnedChild::new(command.spawn().unwrap());
        drop(inherited);
        wire::send(&mut channel, &c).unwrap();
        if mode != "version" {
            let staged: wire::Staged = wire::receive(&mut channel).unwrap();
            c.validate_receipt(&staged).unwrap();
            if mode != "disconnect" {
                wire::send(
                    &mut channel,
                    &if mode == "start" { "start" } else { "abort" },
                )
                .unwrap();
                if mode == "start" {
                    assert_eq!(wire::receive::<String>(&mut channel).unwrap(), "accepted");
                }
            }
        }
        // Only the disconnect case closes before receiver completion. In the
        // version case, keep the peer alive so channel validation cannot race
        // the intended image/version rejection.
        let channel = if mode == "disconnect" {
            drop(channel);
            None
        } else {
            Some(channel)
        };
        assert!(
            child
                .wait_natural(Duration::from_secs(3))
                .unwrap()
                .success(),
            "{mode}"
        );
        drop(channel);
        drop(lease);
        fs::remove_file(lock).unwrap();
        fs::remove_dir(home).unwrap();
    }
}
