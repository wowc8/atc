# Signed updater fixture — bounded preparation, NOT activation acceptance

> Historical lower-layer report. The subsequent actual native Update +
> Lifecycle/NativeAdapter disposable install, healthy activation, candidate-failure
> rollback and natural Quit evidence is in
> [feedback-native-signed-fixture.md](feedback-native-signed-fixture.md).
> That follow-up supersedes the native-fixture implementation gaps listed here;
> packaged/UI/distribution acceptance and the production HOLD remain outstanding.

Base: `4bcc2e874a085e78a1886a46dbfa77def47abfdf` (merged #393).
Branch: `sol/signed-fixture-acceptance`. Production gate remains **false**.

## Executed evidence

Read ATC native-signed-updater-custody guidance, existing authorization and
`../evidence/atc-updater-key-provisioning.md` workspace custody report (outside
this worktree). Existing authorized key reused; no key generated, rotated,
exported, or uploaded. No secret values displayed. Protected directory/file
ownership and 0700/0600 permissions checked before signing. Existing Tauri CLI
2.13.1 signs only a new benign text tarball under a disposable temporary home;
password travels in child environment, never argv. Signer stdout/stderr suppressed.

Reproduce from this worktree (explicit custody opt-in):

```sh
python3 scripts/signed_artifact_fixture.py \
  --custody "$HOME/.local/share/atc-updater-signing" \
  --output evidence/signed-fixture-results.json
```

`evidence/signed-fixture-results.json` records successful execution:
- Actual authorized artifact signature verified by established minisign 0.10.0;
  signed version binding required, legacy signatures disabled.
- Tampered payload, malformed signature, missing signature, wrong public key and
  wrong signed version rejected; disposable installed file unchanged.
- Wrong key is a published public test fixture from minisign 0.10.0 tests.rs:201,
  not a newly generated/provider key; no test private key used.
- Actual loopback HTTP interruption with declared full Content-Length and half
  body rejected by the HTTP client. This is transport evidence for the fixture,
  **not the production reqwest/HTTPS transport**.
- Signature verified again before private filtered extraction; installed benign
  file matched candidate, then checkpoint restoration matched original bytes.
- Disposable directory removed. Rust formatting and Python compilation passed.

These are **real signing + verification + disposable filegraph** tests, not a
claim that `Update::install`, `Lifecycle` or `NativeAdapter` ran. The payload is
explicitly not ATC.app; no application launches or production installs occurred.
No production Rust/config/workflow changed. Initial fixture run exposed an ambient
Cargo target directory; fixed by selecting an explicit worktree-local target.

## What is externally blocked, versus unfinished implementation

**Not blocked:** signing authorization, protected local key/password availability,
public-key provisioning, established signing tooling, or Actions secret names.
Fresh `gh secret list` metadata retained signing-secret timestamps
2026-12-26T07:47:17Z / 07:47:18Z, matching provisioning evidence. Secret values
cannot be remotely read back; this is metadata only.

**External publication prerequisite:** fresh GitHub environments API returned
`{"names":[],"total_count":0}`. The protected `updater-publication` environment
and independent reviewer require authorized administrator configuration. This
blocks publication, **not local disposable harness implementation**. No protection
was changed and no release/feed dispatch occurred.

**Implementation/acceptance still owed (do not call these missing authorization):**
1. Construct an actual Tauri Update through the pinned native updater with a
   frozen, correctly versioned ATC.app signed artifact, and exercise the same
   Update object across download/verify/install. This harness uses minisign
   interoperability, not the native Update API.
2. Run its real platform install only against a disposable app/home, under the
   existing authoritative admission fence, drain, stopped DB/owned-process ledger,
   canonical lease, checkpoint and private generation-bound readiness owner.
3. Demonstrate successful native install/new generation and real partial installer
   failure/rollback through Lifecycle/NativeAdapter; test rollback faults, changed
   checkpoints, active/unknown work, concurrency, cancellation and restricted review.
4. Run native registered IPC/webview confirmation and genuine Quit/idle-WebSocket
   drain. #389 remains OPEN at `97133d4f7dceea232986dacf9e1526370af86291`, not
   included in this #393 base. Do not infer its behavior from ordinary handoff.
5. Apple Developer ID/notarization and supported layout/architecture acceptance,
   independent review and exact-head CI. Ad-hoc trust cannot satisfy this gate.

## Decision

**HOLD / production acceptance false.** Lower signing/filegraph layer is now
reproducible and passed, but actual installed-app updater acceptance is incomplete.
No production installation/feed/release/protection change, key rotation, merge,
or production lifecycle interruption was performed. This draft is deliberately
not sufficient evidence to turn on `SIGNED_FIXTURE_ACCEPTED`.
