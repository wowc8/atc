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

pub struct OwnedTransport {
    #[cfg(unix)]
    directory: PathBuf,
    #[cfg(unix)]
    listener: UnixListener,
    #[cfg(unix)]
    stream: Option<UnixStream>,
    failed: bool,
}
impl OwnedTransport {
    pub fn create() -> Result<Self, &'static str> {
        #[cfg(unix)]
        {
            // Atomic exclusive directory creation, never adopt an existing path.
            let stamp = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map_err(|_| "maintenance_clock_unavailable")?
                .as_nanos();
            // Short path also works with Darwin's 104-byte sockaddr_un limit.
            let directory = PathBuf::from(format!("/tmp/atc-{}-{stamp}", std::process::id()));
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
                    directory: directory.clone(),
                    listener,
                    stream: None,
                    failed: false,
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
    pub fn exchange(&mut self, request: &[u8]) -> Result<Vec<u8>, &'static str> {
        if self.failed {
            return Err("maintenance_channel_closed");
        }
        let result = self.exchange_inner(request);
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
            let socket = self.stream.as_mut().unwrap();
            socket
                .set_write_timeout(Some(deadline.saturating_duration_since(Instant::now())))
                .map_err(|_| "maintenance_transport_timeout")?;
            socket
                .write_all(request)
                .and_then(|_| socket.write_all(b"\n"))
                .map_err(|_| "maintenance_transport_unavailable")?;
            let mut response = Vec::new();
            loop {
                let remaining = deadline.saturating_duration_since(Instant::now());
                if remaining.is_zero() {
                    return Err("maintenance_transport_timeout");
                }
                socket
                    .set_read_timeout(Some(remaining))
                    .map_err(|_| "maintenance_transport_timeout")?;
                let mut byte = [0];
                socket
                    .read_exact(&mut byte)
                    .map_err(|_| "maintenance_transport_unavailable")?;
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
impl Drop for OwnedTransport {
    fn drop(&mut self) {
        #[cfg(unix)]
        {
            let _ = std::fs::remove_file(self.directory.join("ipc"));
            let _ = std::fs::remove_dir(&self.directory);
        }
    }
}
