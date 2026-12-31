# 056 — Ordinary Quit and approved release scope

The user explicitly approved separating ordinary Quit from restore/update custody
transfer, keeping unsupported populated lost-custody recovery disabled, and
finishing supported installed workflows with clear limitations. No runtime
isolation or provider/backend rewrite is part of this decision.

Automatic populated lost-custody recovery is **not a required success gate for
this release**. Its refusal tests, original data and startup blockers, and clear
limitation disclosure remain required. No existing recovery intent may be cleared
by Quit or by interpreting this approval as reconciliation authority. Supported
installed restore/update/rollback/Quit/cold restart and the original expanded
terminal UI acceptance remain required. Independent review and final release
acceptance belong to the parent; synthetic checks do not satisfy installed gates.

## Ordinary Quit contract

Quit closes app/backend resources; it does not prove provider stop or authorize
mutation/replacement of a home. Maintenance retains its existing empty-inventory,
checkpoint, durable-intent, exact-child wait and canonical lease-transfer path.
The internal maintenance replacement cleanup still uses that strict path.

No previously approved persistent-work behavior is established. The default for
any session/helper inventory or retained bootstrap shell, including completed history and orphan helpers, is
to keep ATC open and ask. Historical rows cannot prove provider exit, but never
permanently prohibit exit either. The user can choose **Keep ATC open**, stop work
separately and retry, or explicitly choose **Quit and leave work running**. The
latter closes ATC monitoring and terminal connections without stopping agents or
their commands. Provider work may continue consuming resources. Continued
execution and later reconnection are not guaranteed. No automatic stop/detach,
status rewrite, history deletion or adoption of old runtime identities occurs.
Consent authorizes only this disclosed ordinary resource shutdown.

Choice/cancellation do not fence admission, send shutdown, write an intent or
change DB history. The backend rechecks admitted app operations before fencing;
busy operations require retry. Memory synthesis and backup creation now hold the
same existing admission gate for their complete operation, preventing shutdown
from cancelling an active provider request or DB snapshot. Polling tasks use existing awaited resource finalizers. Ordinary terminal-reader
shutdown additionally propagates detach/FIFO cleanup failure after reader-task
cleanup, so suppressed terminal errors cannot produce an ordinary success byte;
maintenance keeps its existing default behavior. Ordinary Quit skips bootstrap shell termination entirely. Maintenance retains
its existing narrow bootstrap cleanup; neither path supplies provider closure proof.

The exact private channel has separate ordinary Quit operations and structured
choice/busy/refusal responses, so those responses leave the channel usable. After
an accepted request it fences app input and asks the supported server to exit.
Only after the original channel/services/DB finalizers succeed and the backend
lease is closed does the ownership wrapper send a distinct `Q` completion byte.
No SCM_RIGHTS descriptor or maintenance receipt accompanies it. Native then
awaits its exact retained backend child naturally. Both conditions are mandatory;
Uvicorn exit status alone cannot prove successful resource finalization.

A pending completion/child wait can retry without resending shutdown. An invalid
or missing completion, finalizer exception/cancellation, unclean child exit or
transport loss keeps app exit prevented and reports an error. A partly closed
backend may be unavailable; retry is a retained-owner check, not a promise of
repair. No force kill, automatic recovery, checkpoint, maintenance-success receipt
or lock-transfer authority is inferred from ordinary Quit. Existing unresolved
maintenance and cleanup markers refuse both the initial request and native retry.

## Verification and limitations

Focused synthetic Python lifecycle/SQLite, native private-peer and UI tests cover
history, helper work, explicit choice/default cancellation, admission busy,
finalizer failure/cancellation, completion receipt, retry and strict maintenance
regression. No real provider, installed GUI, production home, signing or release
execution is part of this slice. Supported installed workflows, original expanded
terminal UI and baseline smoke evidence remain pending acceptance, including the
existing Accessibility limitation. The populated lost-custody path stays disabled.
