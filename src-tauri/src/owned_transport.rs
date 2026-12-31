//! Native-created private AF_UNIX rendezvous. Same-UID processes are trusted.
//! No TCP, bearer, custom crypto, or filesystem endpoint supplied by the webview.
use std::io::{Read, Write};
use std::time::{Duration, Instant};
#[cfg(unix)]
use std::{
    os::unix::{
        fs::DirBuilderExt,
        net::{UnixListener, UnixStream},
    },
    path::PathBuf,
};

// Test-only, bounded first-observation evidence; never retain frames or error text.
#[cfg(test)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum ExchangePhase {
    WriteTimeout,
    RequestWrite,
    NewlineWrite,
    ReadTimeout,
    ResponseRead,
}
#[cfg(test)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) struct ExchangeFailure {
    operation: &'static str,
    phase: ExchangePhase,
    kind: std::io::ErrorKind,
    os_code: Option<i32>,
}
#[cfg(test)]
fn diagnostic_operation(request: &[u8]) -> &'static str {
    let value: serde_json::Value = match serde_json::from_slice(request) {
        Ok(value) => value,
        Err(_) => return "other",
    };
    match value.get("operation").and_then(|value| value.as_str()) {
        Some("fence") => "fence",
        Some("status") => "status",
        Some("checkpoint_database") => "checkpoint_database",
        Some("shutdown") => "shutdown",
        _ => "other",
    }
}
#[cfg(test)]
fn record_exchange_failure(
    first: &mut Option<ExchangeFailure>,
    operation: &'static str,
    phase: ExchangePhase,
    error: &std::io::Error,
) {
    if first.is_none() {
        *first = Some(ExchangeFailure {
            operation,
            phase,
            kind: error.kind(),
            os_code: error.raw_os_error(),
        });
    }
}

pub struct OwnedTransport {
    #[cfg(test)]
    pub(crate) first_exchange_failure: Option<ExchangeFailure>,
    #[cfg(unix)]
    directory: PathBuf,
    #[cfg(unix)]
    listener: UnixListener,
    #[cfg(unix)]
    stream: Option<UnixStream>,
    failed: bool,
    #[cfg(unix)]
    retained: Vec<std::fs::File>,
    lease_validated: bool,
    root: Option<(PathBuf, std::fs::File)>,
}
impl OwnedTransport {
    #[cfg(unix)]
    pub(crate) fn inherit_retained(&mut self, fd: i32) -> Result<(), &'static str> {
        use std::os::fd::FromRawFd;
        let fd = unsafe { libc::fcntl(fd, libc::F_DUPFD_CLOEXEC, 0) };
        if fd < 0 {
            return Err("candidate_lease_failed");
        }
        self.retained
            .push(unsafe { std::fs::File::from_raw_fd(fd) });
        self.lease_validated = true;
        self.validate_retained_lease()
    }
    pub fn create() -> Result<Self, &'static str> {
        #[cfg(unix)]
        {
            // Atomic exclusive directory creation, never adopt an existing path.
            let stamp = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map_err(|_| "maintenance_clock_unavailable")?
                .as_nanos();
            // Short path also works with Darwin's 104-byte sockaddr_un limit.
            static NEXT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
            let sequence = NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
            let directory = PathBuf::from(format!(
                "/tmp/atc-{}-{stamp}-{sequence}",
                std::process::id()
            ));
            std::fs::DirBuilder::new()
                .mode(0o700)
                .create(&directory)
                .map_err(|_| "maintenance_private_directory_unavailable")?;
            let result = (|| {
                let listener = UnixListener::bind(directory.join("ipc"))
                    .map_err(|_| "maintenance_private_channel_unavailable")?;
                listener
                    .set_nonblocking(true)
                    .map_err(|_| "maintenance_private_channel_unavailable")?;
                Ok(Self {
                    #[cfg(test)]
                    first_exchange_failure: None,
                    directory: directory.clone(),
                    listener,
                    stream: None,
                    failed: false,
                    retained: Vec::new(),
                    lease_validated: false,
                    root: None,
                })
            })();
            if result.is_err() {
                let _ = std::fs::remove_dir_all(&directory);
            }
            result
        }
        #[cfg(not(unix))]
        {
            Err("maintenance_owned_transport_unavailable")
        }
    }
    pub fn path(&self) -> String {
        #[cfg(unix)]
        {
            self.directory.join("ipc").to_string_lossy().into_owned()
        }
        #[cfg(not(unix))]
        {
            String::new()
        }
    }
    #[cfg(unix)]
    pub fn retained_fd(&self) -> Result<i32, &'static str> {
        use std::os::fd::AsRawFd;
        self.validate_retained_lease()?;
        Ok(self.retained[0].as_raw_fd())
    }
    /// Receive only after exact-generation shutdown acknowledgement. Retain every
    /// installed fd even on validation failure; never unlock/reopen the lease.
    pub fn receive_lease(
        &mut self,
        home: &std::path::Path,
        device: u64,
        inode: u64,
    ) -> Result<(), &'static str> {
        #[cfg(unix)]
        {
            use std::os::{
                fd::{AsRawFd, FromRawFd},
                unix::fs::MetadataExt,
            };
            if self.failed || (!self.lease_validated && !self.retained.is_empty()) {
                return Err("maintenance_lease_state_invalid");
            }
            // The inherited duplicate is already validated and remains held by
            // the server/queued SCM_RIGHTS while adopting its shutdown return.
            if self.lease_validated {
                self.retained.clear();
                self.lease_validated = false;
            }
            let result = (|| {
                let stream = self.stream.as_ref().ok_or("maintenance_channel_closed")?;
                // Do not set SO_RCVTIMEO here: Darwin can reject it after the
                // sender exits even when a valid SCM_RIGHTS message is queued.
                // poll + MSG_DONTWAIT bounds waiting without modifying the socket.
                let deadline = Instant::now() + Duration::from_secs(2);
                loop {
                    let remaining = deadline.saturating_duration_since(Instant::now());
                    if remaining.is_zero() {
                        return Err("maintenance_transport_timeout");
                    }
                    let mut ready = libc::pollfd {
                        fd: stream.as_raw_fd(),
                        events: libc::POLLIN,
                        revents: 0,
                    };
                    let result =
                        unsafe { libc::poll(&mut ready, 1, remaining.as_millis().max(1) as i32) };
                    if result > 0 {
                        break;
                    }
                    if result == 0 {
                        return Err("maintenance_transport_timeout");
                    }
                    if std::io::Error::last_os_error().kind() != std::io::ErrorKind::Interrupted {
                        return Err("maintenance_lease_receive_failed");
                    }
                }
                let mut byte = [0u8];
                let mut iov = libc::iovec {
                    iov_base: byte.as_mut_ptr().cast(),
                    iov_len: 1,
                };
                // Aligned storage, enough for multiple descriptors to detect extras.
                let mut control = [0usize; 64];
                let mut msg: libc::msghdr = unsafe { std::mem::zeroed() };
                msg.msg_iov = &mut iov;
                msg.msg_iovlen = 1;
                msg.msg_control = control.as_mut_ptr().cast();
                msg.msg_controllen = std::mem::size_of_val(&control) as _;
                let count =
                    unsafe { libc::recvmsg(stream.as_raw_fd(), &mut msg, libc::MSG_DONTWAIT) };
                if count < 0 {
                    return Err("maintenance_lease_receive_failed");
                }
                // Darwin echoes the input MSG_DONTWAIT flag in msg_flags.
                // It is not an ancillary error; MSG_CTRUNC and every other
                // returned flag remain fail-closed.
                msg.msg_flags &= !libc::MSG_DONTWAIT;
                let mut headers = 0;
                // Darwin may report the sender's full cmsg_len on MSG_CTRUNC.
                // Bound traversal BEFORE adopting anything, but retain the actual
                // installed prefix so malformed input cannot release the lock.
                let available = (msg.msg_controllen as usize).min(std::mem::size_of_val(&control));
                let mut unexpected = msg.msg_flags != 0;
                let mut offset = 0usize;
                unsafe {
                    let data_offset = libc::CMSG_LEN(0) as usize;
                    while offset < available {
                        if available - offset < std::mem::size_of::<libc::cmsghdr>() {
                            unexpected = true;
                            break;
                        }
                        let header =
                            (control.as_ptr().cast::<u8>().add(offset)).cast::<libc::cmsghdr>();
                        let value = std::ptr::read_unaligned(header);
                        headers += 1;
                        let declared = value.cmsg_len as usize;
                        if declared < data_offset || available - offset < data_offset {
                            unexpected = true;
                            break;
                        }
                        let bounded = declared.min(available - offset);
                        if declared > bounded {
                            unexpected = true;
                        }
                        let length = bounded - data_offset;
                        if value.cmsg_level == libc::SOL_SOCKET
                            && value.cmsg_type == libc::SCM_RIGHTS
                        {
                            if length % std::mem::size_of::<libc::c_int>() != 0 {
                                unexpected = true;
                            }
                            for index in 0..length / std::mem::size_of::<libc::c_int>() {
                                let fd = std::ptr::read_unaligned(
                                    control
                                        .as_ptr()
                                        .cast::<u8>()
                                        .add(offset + data_offset)
                                        .cast::<libc::c_int>()
                                        .add(index),
                                );
                                // Only bounded kernel-installed descriptors become owned.
                                if fd < 0
                                    || self.retained.iter().any(|file| file.as_raw_fd() == fd)
                                    || libc::fcntl(fd, libc::F_GETFD) < 0
                                {
                                    unexpected = true;
                                    continue;
                                }
                                self.retained.push(std::fs::File::from_raw_fd(fd));
                                if libc::fcntl(fd, libc::F_SETFD, libc::FD_CLOEXEC) < 0 {
                                    unexpected = true;
                                }
                            }
                        } else {
                            unexpected = true;
                        }
                        if declared > bounded {
                            break;
                        }
                        let step = libc::CMSG_SPACE((declared - data_offset) as _) as usize;
                        if step == 0 || step > available - offset {
                            break;
                        }
                        offset += step;
                    }
                }
                if count != 1
                    || byte != *b"L"
                    || msg.msg_flags != 0
                    || headers != 1
                    || self.retained.len() != 1
                    || unexpected
                {
                    return Err("maintenance_lease_descriptor_invalid");
                }
                let info = self.retained[0]
                    .metadata()
                    .map_err(|_| "maintenance_lock_invalid")?;
                let canonical = home
                    .canonicalize()
                    .map_err(|_| "maintenance_home_invalid")?;
                if canonical != home {
                    return Err("maintenance_home_invalid");
                }
                let lock = home
                    .parent()
                    .ok_or("maintenance_home_invalid")?
                    .join(format!(
                        ".atc-backend-{}.lock",
                        home.file_name()
                            .ok_or("maintenance_home_invalid")?
                            .to_str()
                            .ok_or("maintenance_home_invalid")?
                    ));
                let path_info =
                    std::fs::symlink_metadata(lock).map_err(|_| "maintenance_lock_invalid")?;
                if !info.is_file()
                    || info.nlink() != 1
                    || !path_info.is_file()
                    || info.dev() != device
                    || info.ino() != inode
                    || info.dev() != path_info.dev()
                    || info.ino() != path_info.ino()
                {
                    return Err("maintenance_lock_identity_mismatch");
                }
                // Same open description is already locked; this does not unlock.
                if unsafe {
                    libc::flock(self.retained[0].as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB)
                } != 0
                {
                    return Err("maintenance_lock_not_exclusive");
                }
                self.lease_validated = true;
                Ok(())
            })();
            if result.is_err() {
                self.failed = true;
            }
            result
        }
        #[cfg(not(unix))]
        {
            let _ = (home, device, inode);
            Err("maintenance_owned_transport_unavailable")
        }
    }
    /// Distinct resource-only receipt; no descriptor, lease validation or replay.
    /// Timeout retains this exact pending stream so Quit can retry the same wait.
    pub(crate) fn await_ordinary_quit(&mut self) -> Result<(), &'static str> {
        #[cfg(unix)]
        {
            use std::os::fd::AsRawFd;
            if self.failed {
                return Err("ordinary_quit_channel_failed");
            }
            let stream = self
                .stream
                .as_mut()
                .ok_or("ordinary_quit_channel_missing")?;
            let mut ready = libc::pollfd {
                fd: stream.as_raw_fd(),
                events: libc::POLLIN,
                revents: 0,
            };
            let result = unsafe { libc::poll(&mut ready, 1, 2000) };
            if result <= 0 {
                return Err("ordinary_quit_resources_pending_retry");
            }
            let mut byte = [0u8];
            let count = unsafe {
                libc::recv(
                    stream.as_raw_fd(),
                    byte.as_mut_ptr().cast(),
                    1,
                    libc::MSG_DONTWAIT,
                )
            };
            if count == 1 && byte == *b"Q" {
                return Ok(());
            }
            self.failed = true;
            Err("ordinary_quit_resources_unverified")
        }
        #[cfg(not(unix))]
        {
            Err("maintenance_owned_transport_unavailable")
        }
    }
    pub(crate) fn pin_root(&mut self, home: &std::path::Path) -> Result<(), &'static str> {
        use std::os::unix::fs::OpenOptionsExt;
        let file = std::fs::OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW)
            .open(home)
            .map_err(|_| "maintenance_home_invalid")?;
        self.root = Some((home.to_path_buf(), file));
        self.validate_root()
    }
    /// Duplicate the already validated capability, never reopen its pathname.
    pub(crate) fn inherit_root(&mut self, source: &Self) -> Result<(), &'static str> {
        source.validate_root()?;
        let (home, file) = source.root.as_ref().ok_or("maintenance_root_pin_missing")?;
        self.root = Some((
            home.clone(),
            file.try_clone().map_err(|_| "maintenance_home_invalid")?,
        ));
        self.validate_root()
    }
    fn validate_root(&self) -> Result<(), &'static str> {
        use std::os::unix::fs::MetadataExt;
        if let Some((home, file)) = &self.root {
            let held = file.metadata().map_err(|_| "maintenance_home_invalid")?;
            let actual = std::fs::symlink_metadata(home).map_err(|_| "maintenance_home_invalid")?;
            if !actual.is_dir()
                || held.dev() != actual.dev()
                || held.ino() != actual.ino()
                || home
                    .canonicalize()
                    .map_err(|_| "maintenance_home_invalid")?
                    != *home
            {
                return Err("maintenance_root_identity_changed");
            }
        }
        Ok(())
    }
    pub fn validate_retained_lease(&self) -> Result<(), &'static str> {
        self.validate_root()?;
        if self.lease_validated && !self.failed {
            Ok(())
        } else {
            Err("native_home_lease_unavailable")
        }
    }
    /// Startup rendezvous only: no frame is sent, so cancellation/expiry leaves
    /// the listener, exact child ownership and retained lease available to recovery.
    #[cfg(unix)]
    pub fn await_startup_peer(
        &mut self,
        deadline: Instant,
        mut check: impl FnMut() -> Result<(), &'static str>,
    ) -> Result<(), &'static str> {
        use std::os::fd::AsRawFd;
        if self.failed {
            return Err("maintenance_channel_closed");
        }
        while self.stream.is_none() {
            check()?;
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                return Err("replacement_startup_timeout");
            }
            match self.listener.accept() {
                Ok((stream, _)) => {
                    stream
                        .set_nonblocking(false)
                        .map_err(|_| "maintenance_transport_unavailable")?;
                    self.stream = Some(stream);
                }
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                    let mut poll = libc::pollfd {
                        fd: self.listener.as_raw_fd(),
                        events: libc::POLLIN,
                        revents: 0,
                    };
                    let rc = unsafe {
                        libc::poll(&mut poll, 1, remaining.as_millis().clamp(1, 50) as i32)
                    };
                    if rc < 0
                        && std::io::Error::last_os_error().kind() != std::io::ErrorKind::Interrupted
                    {
                        return Err("maintenance_transport_unavailable");
                    }
                }
                Err(_) => return Err("maintenance_transport_unavailable"),
            }
        }
        check()
    }
    pub fn exchange(&mut self, request: &[u8]) -> Result<Vec<u8>, &'static str> {
        if self.failed {
            return Err("maintenance_channel_closed");
        }
        let result = self.exchange_inner(request);
        // No peer accepted means no frame was sent and no late reply exists.
        // Preserve the same private listener for retry during slow child startup.
        // Once a stream exists, every error remains permanently fail-closed.
        #[cfg(unix)]
        if result == Err("maintenance_transport_timeout") && self.stream.is_none() {
            return result;
        }
        // Never reuse a timed-out stream: a late reply could bind another request.
        if result.is_err() {
            self.failed = true;
            #[cfg(unix)]
            {
                self.stream = None;
            }
        }
        result
    }
    fn exchange_inner(&mut self, request: &[u8]) -> Result<Vec<u8>, &'static str> {
        #[cfg(unix)]
        {
            if request.len() > 1024 {
                return Err("maintenance_request_too_large");
            }
            let deadline = Instant::now() + Duration::from_secs(2);
            if self.stream.is_none() {
                loop {
                    match self.listener.accept() {
                        Ok((stream, _)) => {
                            stream
                                .set_nonblocking(false)
                                .map_err(|_| "maintenance_transport_unavailable")?;
                            self.stream = Some(stream);
                            break;
                        }
                        Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                            if Instant::now() >= deadline {
                                return Err("maintenance_transport_timeout");
                            }
                            std::thread::sleep(Duration::from_millis(5));
                        }
                        Err(_) => return Err("maintenance_transport_unavailable"),
                    }
                }
            }
            #[cfg(test)]
            let operation = diagnostic_operation(request);
            let socket = self.stream.as_mut().unwrap();
            socket
                .set_write_timeout(Some(deadline.saturating_duration_since(Instant::now())))
                .map_err(|_error| {
                    #[cfg(test)]
                    record_exchange_failure(
                        &mut self.first_exchange_failure,
                        operation,
                        ExchangePhase::WriteTimeout,
                        &_error,
                    );
                    "maintenance_transport_timeout"
                })?;
            socket.write_all(request).map_err(|_error| {
                #[cfg(test)]
                record_exchange_failure(
                    &mut self.first_exchange_failure,
                    operation,
                    ExchangePhase::RequestWrite,
                    &_error,
                );
                "maintenance_transport_unavailable"
            })?;
            socket.write_all(b"\n").map_err(|_error| {
                #[cfg(test)]
                record_exchange_failure(
                    &mut self.first_exchange_failure,
                    operation,
                    ExchangePhase::NewlineWrite,
                    &_error,
                );
                "maintenance_transport_unavailable"
            })?;
            // Darwin may reject SO_RCVTIMEO after the peer has closed, even
            // with its final response already queued. Ordinary Quit can finish
            // resources immediately, so read that exchange via poll/recv only.
            let ordinary_quit = serde_json::from_slice::<serde_json::Value>(request)
                .ok()
                .and_then(|value| {
                    value["operation"].as_str().map(|operation| {
                        matches!(
                            operation,
                            "ordinary_quit" | "ordinary_quit_leave_work_running"
                        )
                    })
                })
                .unwrap_or(false);
            let mut response = Vec::new();
            loop {
                let remaining = deadline.saturating_duration_since(Instant::now());
                if remaining.is_zero() {
                    return Err("maintenance_transport_timeout");
                }
                let mut byte = [0];
                if ordinary_quit {
                    use std::os::fd::AsRawFd;
                    let mut ready = libc::pollfd {
                        fd: socket.as_raw_fd(),
                        events: libc::POLLIN,
                        revents: 0,
                    };
                    let rc =
                        unsafe { libc::poll(&mut ready, 1, remaining.as_millis().max(1) as i32) };
                    if rc == 0 {
                        return Err("maintenance_transport_timeout");
                    }
                    if rc < 0 {
                        if std::io::Error::last_os_error().kind() == std::io::ErrorKind::Interrupted
                        {
                            continue;
                        }
                        return Err("maintenance_transport_unavailable");
                    }
                    let count = unsafe {
                        libc::recv(
                            socket.as_raw_fd(),
                            byte.as_mut_ptr().cast(),
                            1,
                            libc::MSG_DONTWAIT,
                        )
                    };
                    if count != 1 {
                        return Err("maintenance_transport_unavailable");
                    }
                } else {
                    socket.set_read_timeout(Some(remaining)).map_err(|_error| {
                        #[cfg(test)]
                        record_exchange_failure(
                            &mut self.first_exchange_failure,
                            operation,
                            ExchangePhase::ReadTimeout,
                            &_error,
                        );
                        "maintenance_transport_timeout"
                    })?;
                    socket.read_exact(&mut byte).map_err(|_error| {
                        #[cfg(test)]
                        record_exchange_failure(
                            &mut self.first_exchange_failure,
                            operation,
                            ExchangePhase::ResponseRead,
                            &_error,
                        );
                        "maintenance_transport_unavailable"
                    })?;
                }
                if byte[0] == b'\n' {
                    return Ok(response);
                }
                response.push(byte[0]);
                if response.len() > 16384 {
                    return Err("maintenance_response_too_large");
                }
            }
        }
        #[cfg(not(unix))]
        {
            let _ = request;
            Err("maintenance_owned_transport_unavailable")
        }
    }
}
#[cfg(all(test, unix))]
mod startup_tests {
    use super::*;
    #[test]
    fn startup_expiry_and_cancellation_preserve_listener() {
        let mut transport = OwnedTransport::create().unwrap();
        assert_eq!(
            transport.await_startup_peer(Instant::now(), || Ok(())),
            Err("replacement_startup_timeout")
        );
        assert!(!transport.failed);
        assert_eq!(
            transport.await_startup_peer(Instant::now() + Duration::from_secs(30), || Err(
                "startup_cancelled"
            )),
            Err("startup_cancelled")
        );
        assert!(!transport.failed);
        let _peer = UnixStream::connect(transport.path()).unwrap();
        transport
            .await_startup_peer(Instant::now() + Duration::from_secs(1), || Ok(()))
            .unwrap();
        assert!(transport.stream.is_some());
    }
}
impl Drop for OwnedTransport {
    fn drop(&mut self) {
        #[cfg(unix)]
        {
            let _ = std::fs::remove_file(self.directory.join("ipc"));
            let _ = std::fs::remove_dir(&self.directory);
        }
    }
}

#[cfg(test)]
mod diagnostic_tests {
    use super::*;
    #[test]
    fn first_io_observation_is_typed_and_never_overwritten() {
        let mut first = None;
        let error = std::io::Error::from_raw_os_error(libc::EPIPE);
        record_exchange_failure(&mut first, "shutdown", ExchangePhase::RequestWrite, &error);
        let saved = first;
        record_exchange_failure(
            &mut first,
            "status",
            ExchangePhase::ResponseRead,
            &std::io::Error::new(std::io::ErrorKind::UnexpectedEof, "private payload"),
        );
        assert_eq!(first, saved);
        let first = first.unwrap();
        assert_eq!(first.operation, "shutdown");
        assert_eq!(first.phase, ExchangePhase::RequestWrite);
        assert_eq!(first.kind, error.kind());
        assert_eq!(first.os_code, Some(libc::EPIPE));
        assert!(!format!("{first:?}").contains("private payload"));
    }
    #[test]
    fn operation_names_are_allowlisted_not_echoed() {
        for name in ["fence", "status", "checkpoint_database", "shutdown"] {
            let request = serde_json::to_vec(&serde_json::json!({"operation": name})).unwrap();
            assert_eq!(diagnostic_operation(&request), name);
        }
        assert_eq!(
            diagnostic_operation(br#"{"operation":"private payload"}"#),
            "other"
        );
        assert_eq!(diagnostic_operation(b"invalid private payload"), "other");
    }
}
