//! Native-only updater candidate custody. No paths, bytes or plugin resources cross IPC.
use crate::{
    maintenance::{Lifecycle, Purpose},
    BackendState,
};
use std::sync::Mutex;
use tauri::Manager;
use tauri_plugin_updater::{Update, UpdaterExt};

// Deliberately not a feature/env/webview switch. Replace only after the signed
// disposable installed-app acceptance matrix in the handoff is independently accepted.
const SIGNED_FIXTURE_ACCEPTED: bool = false;

#[derive(Default)]
pub(crate) struct Candidates(pub Mutex<Slot>);
#[derive(Default)]
pub(crate) struct Slot {
    epoch: u64,
    downloading: bool,
    committing: bool,
    cancel: Option<tokio::sync::oneshot::Sender<()>>,
    verified: Option<Verified>,
}
struct Verified {
    update: Update,
    bytes: Vec<u8>,
}
#[derive(serde::Serialize)]
pub(crate) struct Prepared {
    version: Option<String>,
    state: &'static str,
    install_enabled: bool,
    candidate_id: u64,
}

#[tauri::command]
pub(crate) async fn updater_prepare(app: tauri::AppHandle) -> Result<Prepared, String> {
    let (cancel_tx, cancel_rx) = tokio::sync::oneshot::channel();
    let epoch = {
        let state = app.state::<Candidates>();
        let mut slot = state.0.try_lock().map_err(|_| "updater_busy")?;
        if slot.downloading || slot.committing {
            return Err("updater_busy".into());
        }
        slot.epoch = slot.epoch.checked_add(1).ok_or("updater_epoch_exhausted")?;
        slot.verified = None;
        slot.downloading = true;
        slot.cancel = Some(cancel_tx);
        slot.epoch
    };
    let work = async {
        let update = app
            .updater_builder()
            .timeout(std::time::Duration::from_secs(60))
            .build()
            .map_err(|_| "updater_configuration_invalid")?
            .check()
            .await
            .map_err(|_| "updater_check_failed")?;
        let Some(update) = update else {
            return Ok(None);
        };
        // Bound transport independently; verification remains the pinned updater's API.
        if update.download_url.scheme() != "https" {
            return Err("updater_https_required");
        }
        let bytes = bounded_download(&update).await?;
        update
            .verify(&bytes)
            .map_err(|_| "updater_download_or_signature_failed")?;
        Ok::<_, &'static str>(Some(Verified { update, bytes }))
    };
    // Dropping either losing future drops the HTTP response/connection. No detached worker.
    let result = cancellable(work, cancel_rx, std::time::Duration::from_secs(60)).await;
    let state = app.state::<Candidates>();
    let mut slot = state.0.lock().map_err(|_| "updater_busy")?;
    slot.downloading = false;
    slot.cancel = None;
    if slot.epoch != epoch {
        return Err("updater_cancelled".into());
    }
    slot.downloading = false;
    slot.verified = result.map_err(str::to_string)?;
    Ok(Prepared {
        version: slot.verified.as_ref().map(|v| v.update.version.clone()),
        state: if slot.verified.is_some() {
            "verified"
        } else {
            "up_to_date"
        },
        install_enabled: SIGNED_FIXTURE_ACCEPTED && cfg!(target_os = "macos"),
        candidate_id: epoch,
    })
}

#[tauri::command]
pub(crate) fn updater_cancel(state: tauri::State<'_, Candidates>) -> Result<(), String> {
    let mut slot = state.0.try_lock().map_err(|_| "updater_busy")?;
    slot.cancel().map_err(str::to_string)
}
impl Slot {
    fn validate_commit(&self, candidate_id: u64) -> Result<(), &'static str> {
        if self.committing || self.downloading {
            return Err("updater_busy");
        }
        if candidate_id != self.epoch {
            return Err("updater_candidate_changed");
        }
        Ok(())
    }

    fn cancel(&mut self) -> Result<(), &'static str> {
        if self.committing {
            return Err("updater_installing");
        }
        self.epoch = self.epoch.checked_add(1).ok_or("updater_epoch_exhausted")?;
        self.verified = None;
        if let Some(cancel) = self.cancel.take() {
            let _ = cancel.send(());
        }
        // Keep admission closed until the old HTTP future is dropped and acknowledged.
        Ok(())
    }
}

#[tauri::command]
pub(crate) async fn updater_install_confirmed(
    app: tauri::AppHandle,
    confirmed: bool,
    candidate_id: u64,
) -> Result<(), String> {
    install_gate(confirmed).map_err(str::to_string)?;
    if !confirmed {
        return Err("maintenance_confirmation_required".into());
    }
    // Before journal, fence, drain or shutdown; unavailable acceptance cannot
    // interrupt a live backend. No frontend-supplied flag can change this gate.
    if !SIGNED_FIXTURE_ACCEPTED || !cfg!(target_os = "macos") {
        return Err("signed_fixture_acceptance_required".into());
    }
    let verified = {
        let candidates = app.state::<Candidates>();
        let mut slot = candidates.0.try_lock().map_err(|_| "updater_busy")?;
        slot.validate_commit(candidate_id).map_err(str::to_string)?;
        let verified = slot.verified.take().ok_or("verified_update_required")?;
        slot.committing = true;
        verified
    };
    tauri::async_runtime::spawn_blocking(move || {
        let _commit = CommitGuard(app.clone());
        let state = app.state::<BackendState>();
        let mut owner = state
            .maintenance
            .try_lock()
            .map_err(|_| "maintenance_busy")?;
        let adapter = owner.as_mut().ok_or("maintenance_owner_missing")?;
        adapter.preflight()?;
        let mut lifecycle = Lifecycle::new(adapter.current_generation());
        lifecycle
            .execute(adapter, Purpose::SignedUpdate, || {
                // install re-verifies these same bytes with this same Update object's key.
                verified
                    .update
                    .install(&verified.bytes)
                    .map_err(|_| "signed_install_failed")
            })
            .map(|_| ())
            .map_err(|failure| failure.reason)
    })
    .await
    .map_err(|_| "updater_worker_failed".to_string())?
    .map_err(str::to_string)
}

// Every install entry calls this before candidate consumption, spawn, journal or backend access.
fn install_gate(confirmed: bool) -> Result<(), &'static str> {
    if !confirmed {
        return Err("maintenance_confirmation_required");
    }
    if !SIGNED_FIXTURE_ACCEPTED || !cfg!(target_os = "macos") {
        return Err("signed_fixture_acceptance_required");
    }
    Ok(())
}
struct CommitGuard(tauri::AppHandle);
impl Drop for CommitGuard {
    fn drop(&mut self) {
        if let Ok(mut slot) = self.0.state::<Candidates>().0.lock() {
            slot.committing = false;
        }
    }
}
async fn cancellable<T>(
    work: impl std::future::Future<Output = Result<T, &'static str>>,
    cancel: tokio::sync::oneshot::Receiver<()>,
    deadline: std::time::Duration,
) -> Result<T, &'static str> {
    tokio::select! {
        _ = cancel => Err("updater_cancelled"),
        result = tokio::time::timeout(deadline, work) => result.unwrap_or(Err("updater_timeout")),
    }
}
const MAX_PAYLOAD: usize = 128 * 1024 * 1024;
async fn bounded_download(update: &Update) -> Result<Vec<u8>, &'static str> {
    let mut client = reqwest::Client::builder()
        .https_only(true)
        .timeout(std::time::Duration::from_secs(60));
    if update.no_proxy {
        client = client.no_proxy();
    } else if let Some(proxy) = &update.proxy {
        client =
            client.proxy(reqwest::Proxy::all(proxy.as_str()).map_err(|_| "updater_proxy_invalid")?);
    }
    let response = client
        .build()
        .map_err(|_| "updater_transport_failed")?
        .get(update.download_url.clone())
        .headers(update.headers.clone())
        .send()
        .await
        .map_err(|_| "updater_transport_failed")?;
    read_bounded(response, MAX_PAYLOAD).await
}
async fn read_bounded(
    mut response: reqwest::Response,
    limit: usize,
) -> Result<Vec<u8>, &'static str> {
    if !response.status().is_success() {
        return Err("updater_transport_failed");
    }
    if response.content_length().is_some_and(|n| n > limit as u64) {
        return Err("updater_payload_too_large");
    }
    // Allocate at most limit, never Vec's geometric growth beyond the payload budget.
    let mut bytes = Vec::with_capacity(limit);
    while let Some(chunk) = response
        .chunk()
        .await
        .map_err(|_| "updater_transport_failed")?
    {
        if chunk.len() > limit - bytes.len() {
            return Err("updater_payload_too_large");
        }
        bytes.extend_from_slice(&chunk);
    }
    Ok(bytes)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn response_fixture(
        headers: &'static str,
        body: &'static [u8],
    ) -> (String, std::thread::JoinHandle<()>) {
        use std::io::{Read, Write};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        let thread = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            stream
                .set_read_timeout(Some(std::time::Duration::from_secs(2)))
                .unwrap();
            let mut request = [0; 4096];
            stream.read(&mut request).unwrap();
            stream.write_all(headers.as_bytes()).unwrap();
            stream.write_all(body).unwrap();
        });
        (url, thread)
    }
    #[tokio::test]
    async fn streaming_cap_covers_declared_and_missing_content_length() {
        for (headers, body) in [
            (
                "HTTP/1.1 200 OK\r\nContent-Length: 999999\r\n\r\n",
                &b""[..],
            ),
            (
                "HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n",
                &b"123456789"[..],
            ),
            (
                "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n",
                &b"9\r\n123456789\r\n0\r\n\r\n"[..],
            ),
        ] {
            let (url, server) = response_fixture(headers, body);
            let response = reqwest::get(url).await.unwrap();
            assert_eq!(
                read_bounded(response, 8).await,
                Err("updater_payload_too_large")
            );
            tokio::task::spawn_blocking(move || server.join().unwrap())
                .await
                .unwrap();
        }
    }
    #[tokio::test]
    async fn cancel_and_timeout_drop_actual_stream_before_retry() {
        use std::io::{Read, Write};
        for timeout in [false, true] {
            for _ in 0..3 {
                let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
                let url = format!("http://{}", listener.local_addr().unwrap());
                let server = std::thread::spawn(move || {
                    let (mut stream, _) = listener.accept().unwrap();
                    stream
                        .set_read_timeout(Some(std::time::Duration::from_secs(2)))
                        .unwrap();
                    let mut request = [0; 4096];
                    stream.read(&mut request).unwrap();
                    stream
                        .write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nx")
                        .unwrap();
                    // Incomplete body: cancellation must close the transport, not leave a worker.
                    assert_eq!(stream.read(&mut request).unwrap(), 0);
                });
                let response = reqwest::get(url).await.unwrap();
                let (tx, rx) = tokio::sync::oneshot::channel();
                if !timeout {
                    tx.send(()).unwrap();
                }
                let result = cancellable(
                    read_bounded(response, 128),
                    rx,
                    std::time::Duration::from_millis(20),
                )
                .await;
                assert_eq!(
                    result,
                    Err(if timeout {
                        "updater_timeout"
                    } else {
                        "updater_cancelled"
                    })
                );
                tokio::task::spawn_blocking(move || server.join().unwrap())
                    .await
                    .unwrap();
            }
        }
    }
    #[test]
    fn candidate_confirmation_and_nonblocking_commit_admission() {
        let mut slot = Slot {
            epoch: 9,
            ..Default::default()
        };
        assert_eq!(slot.validate_commit(8), Err("updater_candidate_changed"));
        assert_eq!(slot.validate_commit(9), Ok(()));
        slot.committing = true;
        assert_eq!(slot.validate_commit(9), Err("updater_busy"));
        assert_eq!(slot.cancel(), Err("updater_installing"));
        assert_eq!(slot.epoch, 9);
        slot.committing = false;
        slot.downloading = true;
        slot.cancel().unwrap();
        assert_eq!(slot.validate_commit(slot.epoch), Err("updater_busy"));
    }
    #[test]
    fn install_gate_fails_closed_before_any_mutation() {
        let home = std::env::temp_dir().join(format!("atc-update-gate-{}", std::process::id()));
        std::fs::create_dir(&home).unwrap();
        let resource = home.join("bundle-resource");
        let database = home.join("database");
        let journal = home.join("maintenance-intent.json");
        std::fs::write(&resource, b"original bundle").unwrap();
        std::fs::write(&database, b"original database").unwrap();
        for (confirmed, expected) in [
            (false, "maintenance_confirmation_required"),
            (true, "signed_fixture_acceptance_required"),
        ] {
            let result = install_gate(confirmed).map(|_| {
                std::fs::write(&journal, b"intent").unwrap();
                std::fs::write(&resource, b"mutated").unwrap();
                std::fs::write(&database, b"mutated").unwrap();
            });
            assert_eq!(result, Err(expected));
            assert!(!journal.exists());
            assert_eq!(std::fs::read(&resource).unwrap(), b"original bundle");
            assert_eq!(std::fs::read(&database).unwrap(), b"original database");
        }
        std::fs::remove_dir_all(home).unwrap();
    }
    #[test]
    fn cancel_invalidates_inflight_completion_without_filesystem_mutation() {
        let home = std::env::temp_dir().join(format!("atc-update-cancel-{}", std::process::id()));
        std::fs::create_dir(&home).unwrap();
        let app = home.join("Fixture.app");
        std::fs::create_dir(&app).unwrap();
        std::fs::write(app.join("resource"), b"canonical bundle").unwrap();
        std::fs::write(home.join("database"), b"canonical database").unwrap();
        let mut slot = Slot {
            epoch: 7,
            downloading: true,
            verified: None,
            ..Default::default()
        };
        let inflight = slot.epoch;
        slot.cancel().unwrap();
        assert_ne!(inflight, slot.epoch);
        assert!(slot.downloading); // old transport still owns the admission permit
        assert!(slot.verified.is_none());
        assert!(!home.join("maintenance-intent.json").exists());
        assert_eq!(
            std::fs::read(app.join("resource")).unwrap(),
            b"canonical bundle"
        );
        assert_eq!(
            std::fs::read(home.join("database")).unwrap(),
            b"canonical database"
        );
        std::fs::remove_dir_all(home).unwrap();
    }
}
