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
        if destination
            .canonicalize()
            .map_err(|_| "review_home_invalid")?
            != destination
            || destination == source
            || source.starts_with(destination)
            || destination.starts_with(source)
        {
            return Err("review_home_invalid");
        }
        let parent = destination.parent().ok_or("review_home_invalid")?;
        let name = destination
            .file_name()
            .and_then(|v| v.to_str())
            .ok_or("review_home_invalid")?;
        for blocker in [
            destination.join(".atc-staging-incomplete.json"),
            parent.join(format!(".atc-stage-{name}.json")),
            destination.join(".atc/maintenance-intent.json"),
        ] {
            if std::fs::symlink_metadata(blocker).is_ok() {
                return Err("review_home_blocked");
            }
        }
        let lock = parent.join(format!(".atc-backend-{name}.lock"));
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
        let read = |name: &str| -> Result<Vec<u8>, &'static str> {
            let path = destination.join(name);
            if !std::fs::symlink_metadata(&path)
                .map_err(|_| "review_receipt_missing")?
                .is_file()
            {
                return Err("review_file_invalid");
            }
            std::fs::read(path).map_err(|_| "review_file_invalid")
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
            let digest = format!("{:x}", Sha256::digest(read(name)?));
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
    pub fn inventory(&mut self) -> Result<String, &'static str> {
        self.candidate.review_inventory(self.generation)
    }
}
