# 389 genuine Cmd-Q shutdown diagnosis

## Confirmed finding (12:33 PST)
Original failure preserved in verdict.json. Ordinary Settings stage/open/close/reopen twice was NOT repeated.

Live inherited topology: native 38349 → PyInstaller bootloader 38353 → worker/listener 38355; isolated tmux 38397 → shell 38398. Worker cwd/ATC_HOME matched exacthead-pass/home, TMUX_TMPDIR=/tmp/atc389-custom-cmdq; private Unix endpoint connected native to worker. There is no evidence that confusing worker with managed bootloader caused the refusal.

A fresh disposable backend and genuine System Events Cmd-Q reproduced the first native refusal: **Quit refused; ownership retained: quit_work_not_idle**. Read via existing backend_startup_error Tauri command in ordinary Web Inspector console; fresh-first-error-ax.txt retains raw readback. Inherited app's later retries returned maintenance_recovery_required, obscuring the first cause.

Root mismatch: managed_transfer_child.py fixture has no persistent dashboard WebSocket. Actual packaged dashboard opens /ws; AdmissionMiddleware counted its entire lifetime as inflight=1 even while waiting for input. Consequently fence succeeds but drain never becomes idle, even with empty sessions. The shutdown request, finalizer lease transfer and natural bootloader exit are never reached.

Correction: WebSocket admission counts connection setup and frame processing, releases accounting immediately before awaiting the next receive, and re-enters the sticky gate BEFORE delivering every received frame. Socket lifetime never grants logical-operation ownership. Post-fence input remains refused, live frame processing still blocks drain. Private channel, canonical flock transfer, intent ownership, exact managed-child wait and no-force success requirements are unchanged.

Important evidence correction: bare /api/readiness returns 503 without matching instance/generation even for a healthy backend. That response alone did NOT prove maintenance entry. New normal_quit intent and the native refusal are the meaningful evidence.

## Changes / validation in progress
- src/atc/core/maintenance.py: processing-only socket accounting.
- tests/unit/test_maintenance_idle_socket.py: idle connected socket drains; post-fence frame cannot reach application; live processing remains active.
- docs/ARCHITECTURE.md: describes accounting and actual frozen topology; prior dirty changes retained.
- Existing dirty src-tauri/src/lib.rs custom Quit route untouched.
- Focused Python tests and corrected frozen sidecar build launched; actual corrected menu/Cmd-Q result pending.

## Cleanup (separate from acceptance)
Revalidated exact inherited worker ancestry, cwd, environment and isolated tmux before SIGTERM only to worker 38355. Its graceful finalizers removed worker, tmux and shell; cleanup-after.txt retained native/bootloader state. Then explicitly terminated owned native 38349. These actions are cleanup, NOT Quit acceptance. No global tmux cleanup or unrelated process signals.

Fresh startup initially hit the existing prebind/TIME_WAIT port check; second attempt reused an exited-backend recovery state and did not restart. Fresh-home2 started successfully after bounded polling and reproduced quit_work_not_idle. No production, credentials, release or merge operations.
