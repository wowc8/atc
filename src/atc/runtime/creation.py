"""App-lifetime creation provenance, never evidence of process closure.

Only provider creation paths register handles. DB reconstruction and remembering a
handle confer no provenance. Provider identities remain opaque to shared code.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

    from atc.runtime.models import RuntimeSessionHandle


def _target(handle: RuntimeSessionHandle) -> tuple[object, ...]:
    return (
        handle.session_id,
        handle.provider_name,
        handle.role,
        handle.transport,
        handle.tmux_session,
        handle.tmux_pane,
    )


@dataclass(frozen=True)
class Creation:
    instance_id: str
    generation: str
    handle: RuntimeSessionHandle
    target: tuple[object, ...]
    provider_identity: object


class RuntimeCreations:
    """Retain actual creations across transient service/provider instances.

    This deliberately has no cleanup/finalization/success capability. Ending the
    scope invalidates provenance; it does not assert that any resource exited.
    """

    def __init__(self, instance_id: str, generation: str) -> None:
        self.instance_id = instance_id
        self.generation = generation
        self.closed = False
        self._records: dict[str, Creation] = {}

    def register(self, handle: RuntimeSessionHandle, identity: object) -> None:
        if self.closed:
            raise RuntimeError("runtime_creation_scope_closed")
        self._records[handle.session_id] = Creation(
            self.instance_id, self.generation, handle, _target(handle), identity
        )

    def retained(self, handle: RuntimeSessionHandle) -> Creation | None:
        record = self._records.get(handle.session_id)
        if record is None or record.handle is not handle:
            # A mutated session ID must not regain provenance when restored.
            # Unknown reconstructed handles never invalidate the real owner.
            previous = next((r for r in self._records.values() if r.handle is handle), None)
            if previous is not None:
                self.invalidate(previous)
            return None
        if self.closed:
            return None
        if record.target != _target(handle):
            self.invalidate(record)
            return None
        return record

    def invalidate(self, record: Creation) -> None:
        session_id = str(record.target[0])
        if self._records.get(session_id) is record:
            del self._records[session_id]

    def resolve_for_inspection(
        self, candidate: RuntimeSessionHandle
    ) -> RuntimeSessionHandle | None:
        """Resolve an existing original for observation only; never adopt a row.

        Equality selects a retained creation, but cannot register the candidate
        or confer input/cleanup authority. Provider inspection must still
        revalidate the original's opaque creation identity.
        """
        record = self._records.get(candidate.session_id)
        if record is None or self.retained(record.handle) is not record:
            return None
        if record.target != _target(candidate):
            return None
        return record.handle

    def close(self) -> None:
        self.closed = True
        self._records.clear()


active: RuntimeCreations | None = None


@contextmanager
def creation_scope(instance_id: str, generation: str) -> Iterator[RuntimeCreations]:
    """Normal app lifespan owns the single process-local creation scope."""
    global active
    if active is not None:
        raise RuntimeError("runtime_creation_scope_already_installed")
    owner = RuntimeCreations(instance_id, generation)
    active = owner
    try:
        yield owner
    finally:
        owner.close()
        active = None
