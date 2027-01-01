//! Separate destination lease. Source adapter and its canonical lease are never moved.
use crate::{maintenance::Generation, native_adapter::paused_candidate::Candidate};
use sha2::{Digest, Sha256};
use std::{
    fs::{File, OpenOptions},
    os::{
        fd::AsRawFd,
        unix::fs::{MetadataExt, OpenOptionsExt},
    },
    path::Path,
};

#[cfg(test)]
include!("review_activation_tests.rs");

pub struct ReviewSession {
    candidate: Candidate,
    _destination_lease: File,
    generation: Generation,
}
impl ReviewSession {
    pub fn open(
        program: &Path,
        args: &[String],
        source: &Path,
        destination: &Path,
        generation: Generation,
    ) -> Result<Self, &'static str> {
        // The Settings default is a dedicated direct child, not arbitrary source overlap.
        // Canonicalization below excludes symlink aliases; receipt validation still binds
        // every staged artifact before any candidate starts, with its own destination lease.
        let dedicated_child = destination.parent()
            == Some(source.join(".atc-restore-homes").as_path())
            && destination
                .file_name()
                .and_then(|v| v.to_str())
                .is_some_and(|name| {
                    let Some(id) = name.strip_prefix("review-") else {
                        return false;
                    };
                    id.len() == 36
                        && id.bytes().enumerate().all(|(i, b)| {
                            if [8, 13, 18, 23].contains(&i) {
                                b == b'-'
                            } else {
                                b.is_ascii_digit() || (b'a'..=b'f').contains(&b)
                            }
                        })
                        && id.as_bytes()[14] == b'4'
                        && matches!(id.as_bytes()[19], b'8' | b'9' | b'a' | b'b')
                });
        if source.canonicalize().map_err(|_| "review_home_invalid")? != source {
            return Err("review_home_invalid");
        }
        if destination
            .canonicalize()
            .map_err(|_| "review_home_invalid")?
            != destination
            || destination == source
            || source.starts_with(destination)
            || (destination.starts_with(source) && !dedicated_child)
        {
            return Err("review_home_invalid");
        }
        let source_db =
            std::fs::metadata(source.join("atc.db")).map_err(|_| "review_home_invalid")?;
        let destination_db =
            std::fs::metadata(destination.join("atc.db")).map_err(|_| "review_home_invalid")?;
        if source_db.dev() == destination_db.dev() && source_db.ino() == destination_db.ino() {
            return Err("review_home_invalid");
        }
        let parent = destination.parent().ok_or("review_home_invalid")?;
        let name = destination
            .file_name()
            .and_then(|v| v.to_str())
            .ok_or("review_home_invalid")?;
        for blocker in [
            destination.join(".atc-staging-incomplete.json"),
            destination.join(".atc-activation-pending.json"),
            parent.join(format!(".atc-stage-{name}.json")),
            destination.join(".atc/maintenance-intent.json"),
        ] {
            if std::fs::symlink_metadata(blocker).is_ok() {
                return Err("review_home_blocked");
            }
        }
        let lock = crate::owned_transport::home_lock::lock_path(destination, true)?;
        let lease = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW)
            .open(&lock)
            .map_err(|_| "review_lease_invalid")?;
        let info = lease.metadata().map_err(|_| "review_lease_invalid")?;
        let path_info = std::fs::symlink_metadata(&lock).map_err(|_| "review_lease_invalid")?;
        if !info.is_file()
            || info.nlink() != 1
            || info.ino() != path_info.ino()
            || info.dev() != path_info.dev()
            || unsafe { libc::flock(lease.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0
        {
            return Err("review_home_busy");
        }
        // Recheck under the same canonical destination lease used by preparation.
        // A reservation may be published between the initial check and flock.
        match std::fs::symlink_metadata(destination.join(".atc-activation-pending.json")) {
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            _ => return Err("review_home_blocked"),
        }
        let open = |name: &str| -> Result<File, &'static str> {
            let path = destination.join(name);
            let file = OpenOptions::new()
                .read(true)
                .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
                .open(&path)
                .map_err(|_| "review_receipt_missing")?;
            let info = file.metadata().map_err(|_| "review_file_invalid")?;
            let actual = std::fs::symlink_metadata(&path).map_err(|_| "review_file_invalid")?;
            if !info.is_file()
                || info.nlink() != 1
                || info.ino() != actual.ino()
                || info.dev() != actual.dev()
            {
                return Err("review_file_invalid");
            }
            Ok(file)
        };
        let read = |name: &str| -> Result<Vec<u8>, &'static str> {
            use std::io::Read;
            let mut bytes = Vec::new();
            open(name)?
                .take(65537)
                .read_to_end(&mut bytes)
                .map_err(|_| "review_file_invalid")?;
            if bytes.len() > 65536 {
                return Err("review_metadata_too_large");
            }
            Ok(bytes)
        };
        let receipt: serde_json::Value = serde_json::from_slice(&read("activation-receipt.json")?)
            .map_err(|_| "review_receipt_invalid")?;
        if receipt["version"] != 1 {
            return Err("review_receipt_invalid");
        }
        for name in [
            "source.db",
            "atc.db",
            "mapping-audit.json",
            ".atc-review.json",
        ] {
            use std::io::Read;
            let mut file = open(name)?;
            let before = file.metadata().map_err(|_| "review_file_invalid")?;
            let mut hasher = Sha256::new();
            let mut buffer = [0u8; 65536];
            loop {
                let count = file.read(&mut buffer).map_err(|_| "review_file_invalid")?;
                if count == 0 {
                    break;
                }
                hasher.update(&buffer[..count]);
            }
            let after = file.metadata().map_err(|_| "review_file_invalid")?;
            let current = std::fs::symlink_metadata(destination.join(name))
                .map_err(|_| "review_file_invalid")?;
            if before.len() != after.len()
                || before.mtime() != after.mtime()
                || before.mtime_nsec() != after.mtime_nsec()
                || before.ctime() != after.ctime()
                || before.ctime_nsec() != after.ctime_nsec()
                || current.ino() != after.ino()
                || current.dev() != after.dev()
            {
                return Err("review_artifact_changed");
            }
            let digest = format!("{:x}", hasher.finalize());
            if receipt["files"][name].as_str() != Some(digest.as_str()) {
                return Err("review_artifact_changed");
            }
        }
        let identity = serde_json::from_slice(&read(".atc-review.json")?)
            .map_err(|_| "review_identity_invalid")?;
        let mut candidate = Candidate::start_existing(
            program,
            args,
            destination,
            lease.as_raw_fd(),
            generation,
            identity,
        )?;
        if let Err(reason) = candidate
            .readiness(generation)
            .and_then(|_| candidate.review_inventory(generation).map(|_| ()))
        {
            // Candidate Drop kills/reaps its exact process group; no home writes/restore.
            let _ = candidate.stop(generation);
            return Err(reason);
        }
        Ok(Self {
            candidate,
            _destination_lease: lease,
            generation,
        })
    }
    pub fn close(&mut self) -> Result<(), &'static str> {
        match self.candidate.stop(self.generation) {
            Ok(()) => Ok(()),
            Err(_) => self.candidate.terminate_verified(),
        }
    }
    pub fn inventory(
        &mut self,
    ) -> Result<crate::native_adapter::paused_candidate::inventory::ReviewInventory, &'static str>
    {
        self.candidate.review_inventory(self.generation)
    }
}
