//! Only compiled into the explicit acceptance integration executable.
use std::{
    fs,
    io::Write,
    os::unix::{
        fs::{MetadataExt, OpenOptionsExt, PermissionsExt},
        io::AsRawFd,
    },
    path::{Path, PathBuf},
};

pub const CONSENT: &str = "--consent-disposable-signed-update";
#[derive(serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Fixture {
    pub consent: String,
    pub port: u16,
    pub reject_installed_probe: bool,
}

fn owned(path: &Path, directory: bool, mode: u32) -> Result<(), &'static str> {
    let m = fs::symlink_metadata(path).map_err(|_| "fixture_missing")?;
    if m.uid() != unsafe { libc::geteuid() }
        || m.mode() & 0o777 != mode
        || (!directory && m.nlink() != 1)
        || (if directory { !m.is_dir() } else { !m.is_file() })
    {
        return Err("fixture_not_private_owned");
    }
    Ok(())
}
pub fn initialize(port: u16, reject_installed_probe: bool) -> Result<PathBuf, &'static str> {
    if port == 0 {
        return Err("fixture_port_invalid");
    }
    let mut template = Path::new("/tmp")
        .to_path_buf()
        .canonicalize()
        .map_err(|_| "fixture_temp_invalid")?
        .join("atc-signed-acceptance-XXXXXX")
        .as_os_str()
        .as_encoded_bytes()
        .to_vec();
    template.push(0);
    let ptr = unsafe { libc::mkdtemp(template.as_mut_ptr().cast()) };
    if ptr.is_null() {
        return Err("fixture_create_failed");
    }
    let root = PathBuf::from(
        std::str::from_utf8(&template[..template.len() - 1]).map_err(|_| "fixture_temp_invalid")?,
    );
    for name in ["home", "tmux", "installed"] {
        fs::create_dir(root.join(name)).map_err(|_| "fixture_create_failed")?;
        fs::set_permissions(root.join(name), fs::Permissions::from_mode(0o700))
            .map_err(|_| "fixture_create_failed")?;
    }
    let mut f = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(root.join("fixture.json"))
        .map_err(|_| "fixture_create_failed")?;
    f.write_all(
        &serde_json::to_vec(&Fixture {
            consent: CONSENT.into(),
            port,
            reject_installed_probe,
        })
        .unwrap(),
    )
    .map_err(|_| "fixture_create_failed")?;
    f.sync_all().map_err(|_| "fixture_create_failed")?;
    Ok(root)
}
pub fn validate(root: &Path) -> Result<Fixture, &'static str> {
    let temp = Path::new("/tmp")
        .to_path_buf()
        .canonicalize()
        .map_err(|_| "fixture_temp_invalid")?;
    if root.parent() != Some(temp.as_path())
        || !root
            .file_name()
            .and_then(|n| n.to_str())
            .is_some_and(|n| n.starts_with("atc-signed-acceptance-"))
        || root.canonicalize().map_err(|_| "fixture_missing")? != root
    {
        return Err("fixture_root_invalid");
    }
    owned(root, true, 0o700)?;
    for name in ["home", "tmux", "installed"] {
        owned(&root.join(name), true, 0o700)?;
    }
    let config = root.join("fixture.json");
    owned(&config, false, 0o600)?;
    if fs::metadata(&config).map_err(|_| "fixture_missing")?.len() > 1024 {
        return Err("fixture_config_invalid");
    }
    let fixture: Fixture =
        serde_json::from_slice(&fs::read(config).map_err(|_| "fixture_missing")?)
            .map_err(|_| "fixture_config_invalid")?;
    if fixture.consent != CONSENT || fixture.port == 0 {
        return Err("fixture_consent_required");
    }
    Ok(fixture)
}
pub fn require_driver(root: &Path) -> Result<(), &'static str> {
    let path = root.join("driver.lock");
    owned(&path, false, 0o600)?;
    let f = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .custom_flags(libc::O_NOFOLLOW)
        .open(path)
        .map_err(|_| "fixture_driver_missing")?;
    // The controller holds this across old/new shells. This is serialization,
    // never authority to adopt a backend: the real private channel/lease does that.
    if unsafe { libc::flock(f.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0 {
        return Err("fixture_driver_missing");
    }
    if std::io::Error::last_os_error().kind() != std::io::ErrorKind::WouldBlock {
        return Err("fixture_driver_unknown");
    }
    Ok(())
}
pub fn self_test() {
    let root = initialize(18499, false).unwrap();
    assert_eq!(validate(&root).unwrap().port, 18499);
    assert!(require_driver(&root).is_err());
    let driver = fs::OpenOptions::new()
        .create_new(true)
        .read(true)
        .write(true)
        .mode(0o600)
        .open(root.join("driver.lock"))
        .unwrap();
    assert_eq!(
        unsafe { libc::flock(driver.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) },
        0
    );
    assert_eq!(require_driver(&root), Ok(()));
    drop(driver);
    assert_eq!(require_driver(&root), Err("fixture_driver_missing"));
    fs::set_permissions(root.join("home"), fs::Permissions::from_mode(0o755)).unwrap();
    assert_eq!(validate(&root).err(), Some("fixture_not_private_owned"));
    fs::set_permissions(root.join("home"), fs::Permissions::from_mode(0o700)).unwrap();
    fs::remove_dir(root.join("home")).unwrap();
    std::os::unix::fs::symlink(root.join("tmux"), root.join("home")).unwrap();
    assert_eq!(validate(&root).err(), Some("fixture_not_private_owned"));
    fs::remove_file(root.join("home")).unwrap();
    fs::remove_dir_all(root).unwrap();
    assert!(validate(Path::new("/Applications")).is_err());
    assert!(initialize(0, false).is_err());
}
