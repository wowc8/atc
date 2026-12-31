//! Native maintenance protocol for signed updates and future restore activation.
//!
//! The transaction is implemented here, but **no production Backend adapter is
//! installed**. `Unavailable` denies at the first boundary. Neither health HTTP
//! responses nor webview arguments may implement this trusted ownership protocol.
//! A real adapter must hold an interprocess home lease, fence every admission
//! path, prove all work idle, wait for owned process/DB exit, and persist recovery
//! state across desktop crashes before this can enable installation.

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Purpose {
    SignedUpdate,
    RestoreActivation,
}

/// Monotonic within an owner, not a PID or a readiness assertion. A production
/// adapter must also bind this to a persistent home/instance identity.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Generation(pub u64);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Work {
    Idle,
    Active,
    Unknown,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Phase {
    Running,
    Fencing,
    Draining,
    Stopping,
    AcquiringLease,
    Checkpointing,
    Applying,
    Starting,
    Verifying,
    RollingBack,
    Complete,
    RolledBack,
    Blocked,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Readiness {
    pub generation: Generation,
    pub admission_fenced: bool,
    pub agents_paused: bool,
    pub recovery_review: bool,
}
impl Readiness {
    fn accepts(self, expected: Generation, purpose: Purpose) -> bool {
        self.generation == expected
            && self.admission_fenced
            && self.agents_paused
            && (purpose != Purpose::RestoreActivation || self.recovery_review)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Failure {
    pub reason: &'static str,
    /// True only after rollback, a fresh paused restart and exact readiness.
    pub rolled_back: bool,
}

/// Trusted native/backend adapter, never an IPC DTO. All methods are bounded by
/// adapter-owned deadlines. Errors retain admission fences and any home lease;
/// no Drop handler may automatically resume agents or release recovery blockers.
///
/// `stop_owned`/`stop_candidate` must wait for the entire owned process tree and
/// DB users to exit; a signal being sent is insufficient. `acquire_home_lease`
/// excludes *all* other supported starters, not just this coordinator. The lease
/// stays held through mutation, rollback and generation-aware readiness, with
/// controlled DB access handed only to the selected paused candidate.
/// `checkpoint` must preserve everything `operation` can change (including old
/// app payload and DB/schema compatibility), durably, before mutation. A failed
/// `start_paused` can have partially spawned a process: stop it before rollback.
/// `finish` must durably hand ownership to the verified generation, keep agents
/// paused (and restore REVIEW MODE persistent), and never auto-resume old work.
/// If finish fails, ownership is ambiguous: no further mutation is attempted.
pub trait Backend {
    /// Durable intent before any side effect. Legacy/synthetic adapters may keep
    /// the default; production NativeAdapter requires its startup-bound journal.
    fn begin(&mut self, _: Generation, _: Purpose) -> Result<(), &'static str> {
        Ok(())
    }
    fn fence(&mut self, current: Generation) -> Result<(), &'static str>;
    fn drain(&mut self, current: Generation) -> Result<Work, &'static str>;
    fn stop_owned(&mut self, current: Generation) -> Result<(), &'static str>;
    fn acquire_home_lease(&mut self) -> Result<(), &'static str>;
    fn checkpoint(&mut self, purpose: Purpose) -> Result<(), &'static str>;
    fn start_paused(&mut self, generation: Generation) -> Result<(), &'static str>;
    fn readiness(&mut self, expected: Generation) -> Result<Readiness, &'static str>;
    fn stop_candidate(&mut self, generation: Generation) -> Result<(), &'static str>;
    fn rollback(&mut self) -> Result<(), &'static str>;
    fn finish(&mut self, generation: Generation, purpose: Purpose) -> Result<(), &'static str>;
}

/// Single-use transaction. `&mut` serializes one owner; it is deliberately not a
/// substitute for Backend's mandatory cross-process lease. On failure the owner
/// must inspect/recover; retry cannot silently assume an old fence is reusable.
pub struct Lifecycle {
    current: Generation,
    phase: Phase,
}
impl Lifecycle {
    pub fn new(current: Generation) -> Self {
        Self {
            current,
            phase: Phase::Running,
        }
    }
    pub fn phase(&self) -> Phase {
        self.phase
    }
    pub fn generation(&self) -> Generation {
        self.current
    }

    pub fn execute(
        &mut self,
        backend: &mut impl Backend,
        purpose: Purpose,
        operation: impl FnOnce() -> Result<(), &'static str>,
    ) -> Result<Generation, Failure> {
        self.execute_with_continuation(backend, purpose, operation, |_, _| Ok(()))
    }

    /// Run a transaction-bound, still-reversible continuation after candidate
    /// readiness and BEFORE finish can transfer custody. The continuation must
    /// retain any spawned child in Backend's stop_candidate custody before a
    /// fallible step; it must not commit/activate or release the source owner.
    /// Failure stops that exact candidate before checkpoint rollback. A rollback
    /// restart never replays the new-image continuation.
    pub(crate) fn execute_with_continuation<B: Backend>(
        &mut self,
        backend: &mut B,
        purpose: Purpose,
        operation: impl FnOnce() -> Result<(), &'static str>,
        continuation: impl FnOnce(&mut B, Generation) -> Result<(), &'static str>,
    ) -> Result<Generation, Failure> {
        if self.phase != Phase::Running {
            return Err(Failure {
                reason: "maintenance_already_started",
                rolled_back: false,
            });
        }
        self.phase = Phase::Fencing;
        // Reserve BOTH identities before any side effect. Never wrap/reuse a
        // generation, even when the replacement fails before becoming ready.
        let next = self.current.0.checked_add(1).map(Generation);
        let rollback = self.current.0.checked_add(2).map(Generation);
        let (Some(next), Some(rollback)) = (next, rollback) else {
            return self.block("generation_exhausted");
        };
        if let Err(reason) = backend.begin(self.current, purpose) {
            return self.block(reason);
        }
        if let Err(reason) = self.prepare(backend, purpose) {
            return self.block(reason);
        }
        self.phase = Phase::Applying;
        let attempt = operation().and_then(|()| {
            self.phase = Phase::Starting;
            backend.start_paused(next)?;
            self.phase = Phase::Verifying;
            if !backend.readiness(next)?.accepts(next, purpose) {
                return Err("readiness_mismatch");
            }
            continuation(backend, next)
        });
        if let Err(reason) = attempt {
            return self.recover(backend, purpose, next, rollback, reason);
        }
        // Never roll back after a potentially partial ownership handoff.
        if let Err(reason) = backend.finish(next, purpose) {
            return self.block(reason);
        }
        self.current = next;
        self.phase = Phase::Complete;
        Ok(next)
    }

    fn prepare(
        &mut self,
        backend: &mut impl Backend,
        purpose: Purpose,
    ) -> Result<(), &'static str> {
        backend.fence(self.current)?;
        self.phase = Phase::Draining;
        match backend.drain(self.current)? {
            Work::Idle => (),
            Work::Active => return Err("active_work"),
            Work::Unknown => return Err("work_state_unknown"),
        }
        self.phase = Phase::Stopping;
        backend.stop_owned(self.current)?;
        self.phase = Phase::AcquiringLease;
        backend.acquire_home_lease()?;
        self.phase = Phase::Checkpointing;
        backend.checkpoint(purpose)
    }

    fn recover(
        &mut self,
        backend: &mut impl Backend,
        purpose: Purpose,
        candidate: Generation,
        rollback: Generation,
        original: &'static str,
    ) -> Result<Generation, Failure> {
        self.phase = Phase::RollingBack;
        let recovered = (|| {
            backend.stop_candidate(candidate)?;
            backend.rollback()?;
            backend.start_paused(rollback)?;
            if !backend.readiness(rollback)?.accepts(rollback, purpose) {
                return Err("rollback_readiness_mismatch");
            }
            backend.finish(rollback, purpose)
        })();
        match recovered {
            Ok(()) => {
                self.current = rollback;
                self.phase = Phase::RolledBack;
                Err(Failure {
                    reason: original,
                    rolled_back: true,
                })
            }
            Err(reason) => self.block(reason),
        }
    }

    fn block(&mut self, reason: &'static str) -> Result<Generation, Failure> {
        self.phase = Phase::Blocked;
        Err(Failure {
            reason,
            rolled_back: false,
        })
    }
}

/// Shipped default: it cannot reach drain, shutdown, mutation or restart.
pub struct Unavailable;
impl Backend for Unavailable {
    fn fence(&mut self, _: Generation) -> Result<(), &'static str> {
        Err("maintenance_coordinator_unavailable")
    }
    fn drain(&mut self, _: Generation) -> Result<Work, &'static str> {
        Err("maintenance_coordinator_unavailable")
    }
    fn stop_owned(&mut self, _: Generation) -> Result<(), &'static str> {
        Err("maintenance_coordinator_unavailable")
    }
    fn acquire_home_lease(&mut self) -> Result<(), &'static str> {
        Err("maintenance_coordinator_unavailable")
    }
    fn checkpoint(&mut self, _: Purpose) -> Result<(), &'static str> {
        Err("maintenance_coordinator_unavailable")
    }
    fn start_paused(&mut self, _: Generation) -> Result<(), &'static str> {
        Err("maintenance_coordinator_unavailable")
    }
    fn readiness(&mut self, _: Generation) -> Result<Readiness, &'static str> {
        Err("maintenance_coordinator_unavailable")
    }
    fn stop_candidate(&mut self, _: Generation) -> Result<(), &'static str> {
        Err("maintenance_coordinator_unavailable")
    }
    fn rollback(&mut self) -> Result<(), &'static str> {
        Err("maintenance_coordinator_unavailable")
    }
    fn finish(&mut self, _: Generation, _: Purpose) -> Result<(), &'static str> {
        Err("maintenance_coordinator_unavailable")
    }
}

/// Owns only handles returned by this desktop's spawn. Reserving before spawn
/// excludes concurrent attempts; receiver events are generation checked so a late
/// event can never clear a replacement child's handle. This ledger is NOT a
/// cross-process lease, proof of DB exit, or proof of backend readiness.
pub struct OwnedBackend<C> {
    last: u64,
    reserved: Option<Generation>,
    child: Option<C>,
    process_group: Option<crate::process_group::OwnedProcessGroup>,
}
impl<C> Default for OwnedBackend<C> {
    fn default() -> Self {
        Self {
            last: 0,
            reserved: None,
            child: None,
            process_group: None,
        }
    }
}
impl<C> OwnedBackend<C> {
    /// Fresh recovery may relaunch only before this desktop has reserved any child.
    pub fn is_vacant(&self) -> bool {
        self.reserved.is_none() && self.child.is_none() && self.process_group.is_none()
    }

    pub fn replace_stopped(
        &mut self,
        old: Generation,
        next: Generation,
        child: C,
        group: crate::process_group::OwnedProcessGroup,
    ) -> Result<(), C> {
        if !self.owns(old)
            || next.0 <= self.last
            || self
                .verify_group_exit_prerequisite(old, std::time::Duration::ZERO)
                .is_err()
        {
            return Err(child);
        }
        self.last = next.0;
        self.reserved = Some(next);
        self.child = Some(child);
        self.process_group = Some(group);
        Ok(())
    }
    pub fn reserve(&mut self) -> Result<Generation, &'static str> {
        self.reserve_continuation(Generation(
            self.last.checked_add(1).ok_or("generation_exhausted")?,
        ))
    }

    /// Trusted live-channel startup only. Does not adopt a child or grant a lease.
    pub(crate) fn reserve_continuation(
        &mut self,
        generation: Generation,
    ) -> Result<Generation, &'static str> {
        if self.reserved.is_some() || self.child.is_some() {
            return Err("backend_already_owned");
        }
        if generation.0 <= self.last {
            return Err("generation_exhausted");
        }
        self.last = generation.0;
        self.reserved = Some(generation);
        Ok(generation)
    }
    /// On rejection the caller retains the new handle and must stop/reap it.
    pub fn attach(&mut self, generation: Generation, child: C) -> Result<(), C> {
        if self.reserved != Some(generation) || self.child.is_some() {
            return Err(child);
        }
        self.child = Some(child);
        Ok(())
    }
    pub fn cancel(&mut self, generation: Generation) -> Result<(), &'static str> {
        if self.reserved != Some(generation) || self.child.is_some() {
            return Err("ownership_mismatch");
        }
        self.reserved = None;
        Ok(())
    }
    /// Bind observation to the existing child owner, not a second lifecycle owner.
    pub fn attach_process_group(
        &mut self,
        generation: Generation,
        child: C,
        group: crate::process_group::OwnedProcessGroup,
    ) -> Result<(), C> {
        self.attach(generation, child)?;
        self.process_group = Some(group);
        Ok(())
    }

    /// Necessary, not sufficient, before universal DB-lease handoff. Run on a
    /// blocking worker. Success retains ownership; it neither proves escaped
    /// descendants/DB users exited nor grants mutation or lease authority.
    pub fn verify_group_exit_prerequisite(
        &self,
        generation: Generation,
        budget: std::time::Duration,
    ) -> Result<(), &'static str> {
        if !self.owns(generation) {
            return Err("ownership_mismatch");
        }
        self.process_group
            .as_ref()
            .ok_or("owned_process_group_missing")?
            .wait_absent(budget)
    }

    /// Read-only coherence check before any restore materialization or source stop.
    /// The caller supplies exact handle identity, not a PID inferred from transport.
    pub fn verify_child_identity(
        &self,
        generation: Generation,
        matches: impl FnOnce(&C) -> bool,
    ) -> Result<(), &'static str> {
        if !self.owns(generation) {
            return Err("ownership_mismatch");
        }
        if !self.child.as_ref().is_some_and(matches) {
            return Err("owned_child_mismatch");
        }
        if self.process_group.is_none() {
            return Err("owned_process_group_missing");
        }
        Ok(())
    }

    pub fn verify_child_group_leader(&self, pid: u32) -> Result<(), &'static str> {
        if !self
            .process_group
            .as_ref()
            .is_some_and(|group| group.matches_leader(pid))
        {
            return Err("owned_process_group_mismatch");
        }
        Ok(())
    }

    pub fn owns(&self, generation: Generation) -> bool {
        self.reserved == Some(generation)
    }
    /// Future lifecycle adapters may clear a handle only after proving that its
    /// entire owned process tree/DB users stopped. A shell Terminated event alone
    /// does NOT meet this precondition; the desktop receiver retains its handle.
    pub fn confirm_stopped(&mut self, generation: Generation) -> Option<C> {
        if !self.owns(generation) {
            return None;
        }
        self.take()
    }
    /// App-exit cleanup only. Taking a handle is NOT confirmation of process exit.
    pub fn take(&mut self) -> Option<C> {
        self.reserved = None;
        self.process_group = None;
        self.child.take()
    }
}

#[cfg(test)]
#[path = "maintenance_tests.rs"]
mod tests;
