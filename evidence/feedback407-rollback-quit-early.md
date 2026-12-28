# Sol ordinary Quit diagnosis — early evidence report

Base: exact 2aa28078029e78d9b72a3620dab8d377b672d80c. Read the full
`../evidence/feedback407-native-2aa2807-sol-30267/report.md`, receipts,
controller/result logs, metadata observers/collectors and current completion ledger.
This report is separate from implementation and does not alter those artifacts.

The demonstrated failure is the first ordinary menu command, targeting PID33372,
returning osascript status1. It is not the 35-second kernel-exit wait. Both the
baseline and rollback status receipts identify33372; there is no demonstrated
wrong-PID substitution. The captured stderr was discarded by the controller, so
missing menu/window, AX failure, shell exit during the command and native Quit
lifecycle failure cannot yet be distinguished. old_exit=null is the finally-time
snapshot, not proof of the later shell lifetime. Later orphan backend evidence
does not establish which menu/lifecycle event occurred. No product fix justified.

Approved read-only process inventory found no competing controller/build/signer
or source writer. Three historical Python processes64132/64136/64138 reference
this checkout; they are not assumed owned and remain untouched. Initial tracked
tree clean; historical untracked tests/native-maintenance/target retained. User
assigns Sol exclusive coding for this bounded task; prior owner released it.

Plan: a diagnostic-only change retaining ordinary Quit command stdout/stderr,
phase/timestamps and exact target/kernel-exit observation on failure, with mocked
regressions. Keep the same menu command, kernel lifetime registration and timeout
bounds, with no retry/fallback/signal or acceptance promotion.

Fresh successful update evidence remains explicitly pinned to2aa2807 (FzBGWB,
success complete=true including both Quits/cold restart). Rollback fjEr26 remains
complete=false despite authentic rejection plus gen3. Cold rollback restart and
second Quit were not run. Metadata copy-boundary history and contradictory
live/poststop signature outcomes remain unresolved; no repair or weakening.
Final release, portable restore and independent signed metadata acceptance remain
pending. No app launch/rebuild/signing/staging or release is authorized here.
