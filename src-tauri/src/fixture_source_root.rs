//! Source discovery for test fixtures compiled by either native entrypoint.
use std::path::{Path, PathBuf};

pub(crate) fn source_root(manifest_dir: &Path) -> PathBuf {
    // Desktop lives one level below the source root; native-maintenance two.
    // Require the fixture and Python source together, never the launch directory.
    manifest_dir
        .ancestors()
        .find(|root| {
            root.join("src-tauri/Cargo.toml").is_file()
                && root
                    .join("tests/fixtures/destination_activation_input.py")
                    .is_file()
                && root.join("src/atc/server_main.py").is_file()
        })
        .expect("test source root must contain native manifest, fixtures and Python source")
        .canonicalize()
        .expect("test source root must be canonicalizable")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fixture_source_root_supports_desktop_and_native_manifests() {
        let manifest = Path::new(env!("CARGO_MANIFEST_DIR"));
        let expected = manifest
            .ancestors()
            .find(|root| root.join("src-tauri/Cargo.toml").is_file())
            .expect("repository source root")
            .canonicalize()
            .unwrap();
        for entrypoint in ["src-tauri", "tests/native-maintenance"] {
            let root = source_root(&expected.join(entrypoint));
            assert_eq!(root, expected, "entrypoint: {entrypoint}");
            for required in [
                "tests/fixtures/destination_activation_input.py",
                "tests/fixtures/managed_transfer_child.py",
                "src/atc/server_main.py",
            ] {
                assert!(root.join(required).is_file(), "missing {required}");
            }
        }
        assert_eq!(source_root(manifest), expected);
    }
}
