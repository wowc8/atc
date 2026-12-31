# Ordinary rollback Quit investigation — bounded handoff to Astra

Base source **2aa28078029e78d9b72a3620dab8d377b672d80c**. Early separate report
commit **ba3772d**. Only controller diagnostics, their regressions and documentation
changed. No demonstrated product/lifecycle correction is justified by the retained
evidence. Sol source ownership is released for Astra review at completion.

## Exact failure and limits

Read the complete original report at
`../evidence/feedback407-native-2aa2807-sol-30267/report.md`, current completion
ledger, original rollback controller/result/receipts, success result/receipts,
cleanup/verification and backend shutdown logs, and metadata observer/collector
sources and outputs. Original artifacts remain untouched. The adjacent
`rollback-quit-diagnostic/preserved-comparison.json` pins SHA256 of all original
top-level files and records derived comparisons; the hash inventory was rechecked
after reading.

Rollback failed at the **menu command**, not the kernel-exit timeout. The command
was `/usr/bin/osascript -e` targeting `first application process whose unix id is
33372`, clicking `Quit ATC` in menu1 of menu-bar item `ATC`. It returned1; its
stdout/stderr were captured in memory and lost when CalledProcessError propagated.
Kernel registration had already succeeded; the 35-second exit wait never ran.

Both authentic baseline and separate gen3 status receipts identify33372, and the
controller selects `old.pid` on rollback. There is no observed receipt/PID mixup.
Success selects the new-shell receipt PID and passed the same menu command.
Neither path selects a window, sets frontmost state or inspects the AX tree.
Consequently the historical record cannot distinguish an unavailable AX process,
menu/window/menu-title issue, shell exit during the command, or a native lifecycle
problem. `old_exit=null` is a finally-time poll; later shell absence cannot date
its exit or identify its cause. The orphan backend33443/33444 proves incomplete
owned closure then, not whether the awaited Quit handler ran.

Source tracing confirms the menu item's `atc-awaited-quit` routes through
`handle.exit(0)` and preventable `ExitRequested`, then `graceful_quit` before
approved exit. Refusals retain ownership and set backend error state. The original
run has no menu-dispatch/ExitRequested/graceful-quit result record. Its native.log
is empty. Original gen3 shutdown finalizers are from later approved SIGTERM cleanup,
not evidence that ordinary Quit succeeded. No second cleanup, signals or launch
performed here; cleanup remains complete per the original combined verifier.

## Bounded diagnostic change

Each first/cold Quit appends `quit_attempts` to result.json and persists it in a
finally block. Records include target PID, phase, timestamps, complete=false until
successful kernel exit, command status/type and lossless hex stdout/stderr.
On command failure the already registered kernel event is sampled with timeout0;
event identity/filter/flags or observation errno are retained. The original
exception is re-raised even if shell exit is observed or observation is denied.
The ordinary exact-PID menu command, 15-second command timeout and 35-second exit
wait are unchanged. No alternate targeting, retry, signal or acceptance shortcut.
This retains evidence on a future separately authorized run; it cannot recover
the missing historical stderr or establish native GUI behavior from unit tests.

Regressions mock command/kernel boundaries and verify failure and command timeout
output retention, exact original exception preservation, nonblocking exit sampling,
observation denial, wait timeout, success, exact menu targeting and timeout bounds.

## Preserved metadata/signature reconciliation

| Comparison from saved JSON only | Result |
|---|---|
| success-metadata-5 installed graph vs poststop installed | All8 entries exactly equal |
| rollback-metadata-4 installed graph vs poststop installed | All8 entries exactly equal |
| rollback poststop installed vs saved baseline graph | All8 entries exactly equal |
| success installed candidate vs saved baseline graph | Different content/GID/mtime; different version roles, not a same-source copy comparison |
| Root MACL in all4 poststop trees |72bytes, SHA256834a709ba2534ebe3ee1397fd4f7bd288b2acc1d20a08d6c862dcd99b6f04400 |

The stable live installed observations report strict/deep signature exit0; later
poststop installed observations report exit1 `invalid signature` for both runs.
Thus a persistent change in the **observed** file hashes/metadata does not explain
those installed results. This does not prove context was the cause, eliminate
transient changes, or make the earlier/later checks atomic with their graphs.
Live observer retained only signature exit codes, without stdout/stderr/context;
poststop collectors retained errors and ran in a different execution context.
Saved-history signature failures have no corresponding independent live saved
signature success: the asynchronous observer watched native-checkpoint/payload,
which later moved into native-history. Concurrent mutation errors and missing
boundaries remain explicit limitations. There is no exact independent saved
source-before/source-after/staged history. Poststop equality cannot substitute.

No signature command was rerun here, through escalation or otherwise. No artifact
was copied, resigned, repaired or stripped of metadata. Only preserved results
were compared; no cryptanalysis or verification-policy changes. Discrepancy remains
unresolved, rather than relabeled corruption or independent signature acceptance.

## Tests and execution boundaries

Final focused command:
`../evidence/signed-updater/test-venv/bin/python -m pytest -q tests/packaging/test_signed_acceptance_boundary.py`
— **26 passed, 33 subtests passed**, normal approved execution for the existing
benign temporary Unix-listener case. Logs in `rollback-quit-diagnostic/tests.log`.
Scoped Ruff check/format, strict mypy on the controller, and git diff check pass.
No Rust/app build or backend/native application launch was needed or performed.
Initial system python lacked pytest; direct unittest ran the first3 diagnostic
tests successfully. Initial sandbox full suite was24pass/1socket-bind permission
failure; same suite then passed under normal approval before the final additional
menu invariant test. Ambient hermes_constants warning is retained, not a test
failure. Git index-lock sandbox denial was resolved by normal commit approval.
No automatic approval rejection was bypassed.

Approved read-only ownership inspection found no competing controller/build/signer.
Historical Python64132/64136/64138 reference this checkout and remain untouched;
they were never assumed task-owned. Existing untracked native target is preserved.
All coding was Sol's; no delegation, jobs, production operations or external writes.

## Exact remaining evidence and gates

1. Independently review this diagnostic source. For a separately authorized native
   rollback run, retain the first Quit's `quit_attempts` plus original osascript
   stderr, exact shell lifetime/exit status and contemporaneous read-only exact-PID
   AX process/menu/window inventory. Capture native menu dispatch, ExitRequested,
   graceful_quit result/refusal and gen3 ownership state if stderr/kernel evidence
   cannot distinguish targeting from lifecycle. This patch does not add native
   event logging or perform that run. Do not infer success from a kernel exit after
   a failed command. Only after cause is demonstrated should targeting or lifecycle
   be corrected and tested in its actual boundary.
2. Rollback requires authentic original rejection, validated separate gen3 status,
   first ordinary Quit with complete backend/lease closure, cold baseline restart,
   second ordinary Quit and full cleanup. **Gen3 alone is not rollback acceptance.**
   Original fjEr26 remains complete=false; cold restart/second Quit never executed.
3. For signature discrepancy, preserve exact command/exit/stdout/stderr, verifier
   identity/OS/execution authorization context, path resolved identity and full
   pre/post graph around the same strict verification on unchanged artifacts.
   Any denied read must use normal approval; no retry is authorized by this report.
   Independent signed restore needs exact source-before/source-after/staged
   boundaries and complete graph/signature checks with no metadata omissions.
4. Fresh successful update acceptance remains explicitly pinned **2aa2807**, root
   FzBGWB, complete=true, both ordinary Quits/cold candidate restart and cleanup.
   It is not evidence for a newly built diagnostic head. Portable populated restore,
   fault matrix, independent signed metadata acceptance, reviewed enablement and
   final signed/notarized release/downloaded acceptance remain pending.

No launch/rebuild/signing/public staging/key action, TLS/signature/OS-protection
change, timeout inflation, merge or release. Source ownership released to Astra;
no continuing worker or retest is claimed or scheduled.
