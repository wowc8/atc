//! Durable progress is evidence, never authority to replay an interrupted mutation.
use std::{
    fs::{self, File, OpenOptions},
    io::Write,
    path::Path,
};

pub fn phase(parent: &Path, phase: &str) -> Result<(), &'static str> {
    let result = (|| -> std::io::Result<()> {
        let path = parent.join("transaction-state.json");
        let temporary = parent.join("transaction-state.pending");
        use std::os::unix::fs::OpenOptionsExt;
        let mut file = OpenOptions::new()
            .write(true)
            .mode(0o600)
            .create_new(true)
            .open(&temporary)?;
        file.write_all(serde_json::json!({"version":1,"phase":phase,"activation_allowed":false,"automatic_replay_allowed":false}).to_string().as_bytes())?;
        file.sync_all()?;
        fs::rename(temporary, path)?;
        File::open(parent)?.sync_all()
    })();
    result.map_err(|_| "transaction_state_uncertain")
}

pub fn replace(source: &Path, target: &Path) -> Result<(), &'static str> {
    let result = (|| -> std::io::Result<()> {
        use std::os::unix::fs::{MetadataExt, OpenOptionsExt, PermissionsExt};
        let mut input = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(source)?;
        let info = input.metadata()?;
        if !info.is_file() || info.nlink() != 1 {
            return Err(std::io::Error::other("invalid source"));
        }
        let temporary = target.with_extension("atc-restore-pending");
        let mut output = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&temporary)?;
        std::io::copy(&mut input, &mut output)?;
        output.set_permissions(fs::Permissions::from_mode(info.mode() & 0o777))?;
        output.sync_all()?;
        fs::rename(temporary, target)?;
        File::open(target.parent().unwrap())?.sync_all()
    })();
    result.map_err(|_| "transaction_restore_uncertain")
}
