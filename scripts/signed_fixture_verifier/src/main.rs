//! Verification only: no key generation, signing, installer or production gate access.
use base64::{engine::general_purpose::STANDARD, Engine};
use minisign::{PublicKey, PublicKeyBox, SignatureBox};
use std::{fs, io::Cursor};
fn run() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 5 {
        return Err("expected payload signature public-key version".into());
    }
    let decode = |p: &str| -> Result<String, Box<dyn std::error::Error>> {
        Ok(String::from_utf8(
            STANDARD.decode(fs::read_to_string(p)?.trim())?,
        )?)
    };
    let pk = if args[3] == "--upstream-wrong-key" {
        // Public fixture from minisign 0.10.0 src/tests.rs:201. Never a signing key.
        PublicKey::from_base64("RWQf6LRCGA9i53mlYecO4IzT51TGPpvWucNSCh1CBM0QTaLn73Y7GFO3")?
    } else {
        PublicKeyBox::from_string(&decode(&args[3])?)?.into_public_key()?
    };
    let sig = SignatureBox::from_string(&decode(&args[2])?)?;
    minisign::verify(
        &pk,
        &sig,
        Cursor::new(fs::read(&args[1])?),
        true,
        false,
        false,
    )?;
    if !sig
        .trusted_comment()?
        .split_whitespace()
        .any(|s| s == format!("version:{}", args[4]))
    {
        return Err("signed version missing or mismatched".into());
    }
    Ok(())
}
fn main() {
    if run().is_err() {
        eprintln!("signature/version rejected (details suppressed)");
        std::process::exit(1);
    }
}
