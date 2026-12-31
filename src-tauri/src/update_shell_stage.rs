//! Installed-image staging under the original owner's continuously retained lease.
//! Records are evidence, never startup/replay authority. This protocol cannot activate.
use std::{
    ffi::OsString,
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    os::{
        fd::{AsRawFd, FromRawFd},
        unix::{
            fs::{MetadataExt, OpenOptionsExt},
            net::UnixStream,
        },
    },
    path::{Path, PathBuf},
    time::Duration,
};

pub const ARGUMENT: &str = "--atc-update-shell-stage";
const LIMIT: usize = 8192;

#[derive(Clone, Debug, PartialEq, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Continuation {
    pub protocol: u32,
    pub old_generation: u64,
    pub generation: u64,
    pub instance: String,
    pub backend_generation: String,
    pub version: String,
    pub executable: PathBuf,
    pub home: PathBuf,
    pub public_port: u16,
    pub lease_device: u64,
    pub lease_inode: u64,
    pub agents_paused: bool,
    pub admission_fenced: bool,
}

#[derive(Debug, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Staged {
    continuation: Continuation,
    state: String,
    runtime_started: bool,
    ownership_transferred: bool,
}

impl Continuation {
    pub(crate) fn validate(&self, version: &str, executable: &Path) -> Result<(), &'static str> {
        if self.protocol != 1
            || self.old_generation.checked_add(1) != Some(self.generation)
            || self.instance.is_empty()
            || self.instance.len() > 128
            || self.backend_generation.is_empty()
            || self.backend_generation.len() > 128
            || !self.home.is_absolute()
            || !self.executable.is_absolute()
            || !self.agents_paused
            || !self.admission_fenced
            || self.lease_inode == 0
            || self.public_port == 0
        {
            return Err("shell_stage_continuation_invalid");
        }
        if self.version.is_empty() || self.version != version || self.executable != executable {
            return Err("shell_stage_image_mismatch");
        }
        Ok(())
    }

    pub(crate) fn staged(&self) -> Staged {
        Staged {
            continuation: self.clone(),
            state: "lease_retained_runtime_not_started".into(),
            runtime_started: false,
            ownership_transferred: false,
        }
    }

    pub(crate) fn validate_receipt(&self, receipt: &Staged) -> Result<(), &'static str> {
        if receipt.continuation != *self
            || receipt.state != "lease_retained_runtime_not_started"
            || receipt.runtime_started
            || receipt.ownership_transferred
        {
            return Err("shell_stage_receipt_mismatch");
        }
        Ok(())
    }
}

pub(crate) fn configure(stream: &UnixStream) -> Result<(), &'static str> {
    stream
        .set_read_timeout(Some(Duration::from_secs(5)))
        .and_then(|()| stream.set_write_timeout(Some(Duration::from_secs(5))))
        .map_err(|_| "shell_stage_channel_invalid")
}

pub(crate) fn send<T: serde::Serialize>(
    stream: &mut impl Write,
    value: &T,
) -> Result<(), &'static str> {
    let bytes = serde_json::to_vec(value).map_err(|_| "shell_stage_encoding_failed")?;
    if bytes.len() > LIMIT {
        return Err("shell_stage_frame_too_large");
    }
    stream
        .write_all(&(bytes.len() as u32).to_be_bytes())
        .and_then(|()| stream.write_all(&bytes))
        .map_err(|_| "shell_stage_channel_failed")
}

pub(crate) fn receive<T: serde::de::DeserializeOwned>(
    stream: &mut impl Read,
) -> Result<T, &'static str> {
    let mut size = [0; 4];
    stream
        .read_exact(&mut size)
        .map_err(|_| "shell_stage_channel_failed")?;
    let size = u32::from_be_bytes(size) as usize;
    if size == 0 || size > LIMIT {
        return Err("shell_stage_frame_too_large");
    }
    let mut bytes = vec![0; size];
    stream
        .read_exact(&mut bytes)
        .map_err(|_| "shell_stage_channel_failed")?;
    serde_json::from_slice(&bytes).map_err(|_| "shell_stage_frame_invalid")
}

/// Exclusive durable publication. Existing/corrupt evidence is never overwritten.
/// A failed write remains an uncertainty record under the existing intent blocker.
pub(crate) fn persist<T: serde::Serialize>(path: &Path, value: &T) -> Result<(), &'static str> {
    let bytes = serde_json::to_vec(value).map_err(|_| "shell_stage_encoding_failed")?;
    if bytes.len() > LIMIT {
        return Err("shell_stage_frame_too_large");
    }
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(path)
        .map_err(|_| "shell_stage_record_exists_or_unavailable")?;
    file.write_all(&bytes)
        .and_then(|()| file.sync_all())
        .and_then(|()| File::open(path.parent().unwrap())?.sync_all())
        .map_err(|_| "shell_stage_record_uncertain")
}

fn arguments(arguments: &[OsString]) -> Option<Result<(i32, i32), &'static str>> {
    if !arguments.iter().any(|arg| arg == ARGUMENT) {
        return None;
    }
    let parse = || {
        if arguments.len() != 3 || arguments[0] != ARGUMENT {
            return Err("shell_stage_arguments_invalid");
        }
        let fd = |index: usize| {
            arguments[index]
                .to_str()
                .and_then(|value| value.parse::<i32>().ok())
                .filter(|fd| *fd > 2)
                .ok_or("shell_stage_arguments_invalid")
        };
        let (channel, lease) = (fd(1)?, fd(2)?);
        if channel == lease {
            return Err("shell_stage_arguments_invalid");
        }
        Ok((channel, lease))
    };
    Some(parse())
}

fn duplicate(fd: i32) -> Result<File, &'static str> {
    let fd = unsafe { libc::fcntl(fd, libc::F_DUPFD_CLOEXEC, 3) };
    if fd < 0 {
        return Err("shell_stage_descriptor_invalid");
    }
    Ok(unsafe { File::from_raw_fd(fd) })
}

/// Reserved pre-Tauri receiver. It never opens the DB, starts a backend, selects a
/// home, clears intent or adopts a process from disk. EOF/timeout is an abort.
/// The inherited lease is held THROUGH acknowledgement and bounded abort waiting.
pub fn dispatch(
    arguments: &[OsString],
    compiled_version: impl FnOnce() -> String,
) -> Option<Result<(), &'static str>> {
    let descriptors = self::arguments(arguments)?;
    Some((|| {
        use std::os::fd::IntoRawFd;
        let (channel, lease) = descriptors?;
        let channel = duplicate(channel)?;
        let lease = duplicate(lease)?;
        let mut channel = unsafe { UnixStream::from_raw_fd(channel.into_raw_fd()) };
        channel
            .peer_addr()
            .map_err(|_| "shell_stage_channel_invalid")?;
        configure(&channel)?;
        let continuation: Continuation = receive(&mut channel)?;
        let executable = std::env::current_exe()
            .and_then(|path| path.canonicalize())
            .map_err(|_| "shell_stage_image_mismatch")?;
        continuation.validate(&compiled_version(), &executable)?;
        validate_lease(&continuation, &lease)?;
        send(&mut channel, &continuation.staged())?;
        // Deliberately only abort is understood in this staging protocol. A future
        // transfer protocol must separately prove backend/private-channel custody.
        let command: String = receive(&mut channel)?;
        if command != "abort" {
            return Err("shell_stage_transfer_not_supported");
        }
        send(&mut channel, &"aborted")?;
        drop(lease);
        Ok(())
    })())
}

pub(crate) fn validate_lease(
    continuation: &Continuation,
    lease: &File,
) -> Result<(), &'static str> {
    if continuation
        .home
        .canonicalize()
        .map_err(|_| "shell_stage_home_invalid")?
        != continuation.home
    {
        return Err("shell_stage_home_invalid");
    }
    let name = continuation
        .home
        .file_name()
        .and_then(|name| name.to_str())
        .ok_or("shell_stage_home_invalid")?;
    let lock = continuation
        .home
        .parent()
        .ok_or("shell_stage_home_invalid")?
        .join(format!(".atc-backend-{name}.lock"));
    let held = lease.metadata().map_err(|_| "shell_stage_lease_invalid")?;
    let actual = fs::symlink_metadata(lock).map_err(|_| "shell_stage_lease_invalid")?;
    if !held.is_file()
        || !actual.is_file()
        || held.nlink() != 1
        || held.dev() != continuation.lease_device
        || held.ino() != continuation.lease_inode
        || held.dev() != actual.dev()
        || held.ino() != actual.ino()
    {
        return Err("shell_stage_lease_mismatch");
    }
    // Duplicates retain the same open description. Never LOCK_UN or reopen by path.
    if unsafe { libc::flock(lease.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
        return Err("shell_stage_lease_not_exclusive");
    }
    Ok(())
}

#[cfg(test)]
#[path = "update_shell_stage_tests.rs"]
mod tests;
