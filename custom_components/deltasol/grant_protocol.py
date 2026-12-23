"""Pure grant-boundary rules owned by the existing VBus coordinator.

No task, queue, transport, wakeup, or semantic state belongs here. The
coordinator owns the cursor; the transport records physical dispositions.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from math import isfinite

ORDINARY_KINDS = (
    ("operating", "foreground", "promoted_measurement"),
    ("measurement", "promoted_static"),
    ("static", "inventory", "capture", "calibration"),
)


class GrantPermitViolation(RuntimeError):
    """An execution tried to exceed its one-use physical grant authority."""


class GrantNotReady(RuntimeError):
    """The legal transport opportunity changed before any physical attempt."""


@dataclass(frozen=True)
class GrantAuthority:
    """Immutable live owner and exact intent supplied by the coordinator."""

    attempt_id: str
    coordinator: object
    transport: object
    controller: object
    changeset: int | None
    scope: object
    kind: str | None
    base_priority: str
    effective_priority: str
    generation: object
    hard_reason: str | None = None
    continuation: object = None
    plan_identity: str | None = None


@dataclass
class ReadResyncContinuation:
    """One exact read-only retry, created only after confirmed release."""

    previous: GrantAuthority
    attempted: bool = field(default=False, init=False)

    def validate(self, authority):
        previous = self.previous
        if (
            self.attempted
            or authority.attempt_id == previous.attempt_id
            or authority.coordinator is not previous.coordinator
            or authority.transport is not previous.transport
            or authority.controller != previous.controller
            or authority.changeset != previous.changeset
            or authority.scope != previous.scope
            or authority.generation != previous.generation
            or authority.kind != previous.kind
            or authority.base_priority != previous.base_priority
            or authority.plan_identity != previous.plan_identity
        ):
            raise GrantPermitViolation("Read-resync authority is no longer applicable")


@dataclass
class GrantPermit:
    """One-use execution authority, local to the existing owner and worker."""

    authority: GrantAuthority
    bound: bool = field(default=False, init=False)
    session_claimed: bool = field(default=False, init=False)
    attempted: bool = field(default=False, init=False)

    def claim_session(self, transport, *, mutation=False):
        if self.session_claimed or self.authority.transport is not transport:
            raise GrantPermitViolation("Grant permit does not authorize this session")
        resync = self.authority.continuation
        if isinstance(resync, ReadResyncContinuation):
            if mutation:
                raise GrantPermitViolation("Read resync cannot authorize a mutation")
            resync.validate(self.authority)
        self.session_claimed = True

    def claim_attempt(self):
        if not self.session_claimed or self.attempted:
            raise GrantPermitViolation(
                "Grant permit does not authorize another attempt"
            )
        resync = self.authority.continuation
        if isinstance(resync, ReadResyncContinuation):
            resync.validate(self.authority)
            resync.attempted = True
        self.attempted = True


_active_permit = ContextVar("active_vbus_grant_permit", default=None)


def active_permit():
    """Only the currently dispatched worker carries physical grant authority."""
    return _active_permit.get()


@contextmanager
def permit_execution(permit):
    """Bind exactly once; a nested execution cannot replace the authority."""
    if permit.bound or active_permit() is not None:
        raise GrantPermitViolation("Grant permit already bound")
    permit.bound = True
    token = _active_permit.set(permit)
    try:
        yield
    finally:
        _active_permit.reset(token)


@dataclass
class GrantCycle:
    """One ephemeral fair cursor for the live coordinator instance."""

    phase: int = 0
    positions: tuple[int, int, int] = (0, 0, 0)
    consumed_attempt: int = 0
    # Bounded timing evidence for the same live owner; not a request queue.
    samples: dict = field(default_factory=dict)
    coordinator: object = None

    def choose(self, eligible):
        """Select the oldest owed *kind* among currently runnable demands."""
        eligible = frozenset(eligible)
        for offset in range(len(ORDINARY_KINDS)):
            phase = (self.phase + offset) % len(ORDINARY_KINDS)
            kinds = ORDINARY_KINDS[phase]
            for step in range(len(kinds)):
                kind = kinds[(self.positions[phase] + step) % len(kinds)]
                if kind in eligible:
                    return kind
        return None

    def observe(self, kind, before, after, scope_identity=None, *, permit=None):
        """Consume exactly one correlated, timely physical release once.

        No service credit for a deferred or planning-only operation, a
        transport fault, or an opaque operation issuing multiple grants.
        """
        boundary = max(before.get("sessions", 0), self.consumed_attempt)
        receipts = tuple(
            row
            for row in after.get("recent_sessions", ())
            if row.get("attempt_id", 0) > boundary
        )
        if not receipts or (self.coordinator is not None and permit is None):
            return False
        if permit is not None and (
            not permit.attempted
            or permit.authority.coordinator is not self.coordinator
            or permit.authority.kind != kind
            or any(
                row.get("permit_id") != permit.authority.attempt_id
                for row in receipts
            )
        ):
            return False
        self.consumed_attempt = receipts[-1]["attempt_id"]
        physical = [row for row in receipts if row.get("physical_grants")]
        if (
            len(physical) != 1
            or sum(row["physical_grants"] for row in physical) != 1
            or not physical[0]["healthy_grant"]
        ):
            return False
        if kind is not None:
            row = physical[0]
            key = (kind, scope_identity)
            if scope_identity is not None and row["occupied_seconds"] > 0:
                evidence = self.samples.pop(key, ())
                self.samples[key] = (
                    *evidence[-1:],
                    (row["occupied_seconds"], row["phase_seconds"]["session"]),
                )
                if len(self.samples) > 32:
                    self.samples.pop(next(iter(self.samples)))
            self._advance(kind)
        return True

    def _advance(self, kind):
        phase = next(
            index for index, kinds in enumerate(ORDINARY_KINDS) if kind in kinds
        )
        kinds = ORDINARY_KINDS[phase]
        positions = list(self.positions)
        positions[phase] = (kinds.index(kind) + 1) % len(kinds)
        self.positions = tuple(positions)
        self.phase = (phase + 1) % len(ORDINARY_KINDS)

    def cost(self, kind, scope_identity):
        evidence = self.samples.get((kind, scope_identity), ())
        if len(evidence) != 2:
            return None
        return tuple(max(values) for values in zip(*evidence, strict=True))

    def projection(self, requests, operating, gap, load, history, now, available):
        """Finite projection of actual compatible bounded plans.

        Unknown cost stops the projection. No future arrival/event or
        projected interval can change actual transport admission.
        """
        state = GrantCycle(self.phase, self.positions)
        pending = {kind: list(costs) for kind, costs in requests.items()}
        pending["operating"] = list(operating)
        if not operating or any(
            cost is None for costs in pending.values() for cost in costs
        ):
            return None
        elapsed = now
        occupied_total = 0
        intervals = list(history)
        while pending.get("operating"):
            kind = state.choose(k for k, costs in pending.items() if costs)
            occupied, service = pending[kind].pop(0)
            elapsed = max(elapsed, available)
            if load is not None:
                elapsed += rolling_wait(intervals, elapsed, load, occupied)
            end = elapsed + service
            intervals.append((end - occupied, end))
            occupied_total += occupied
            state._advance(kind)
            elapsed = end
            available = end + gap
        elapsed = elapsed - now
        return elapsed, max(elapsed, occupied_total / load if load else 0)


def rolling_wait(intervals, now, load, cost, window=60):
    budget = window * load
    allowed = budget - min(cost, budget)

    def occupied(at):
        return sum(
            max(0, min(end, at) - max(start, at - window)) for start, end in intervals
        )

    if occupied(now) <= allowed:
        return 0
    low, high = now, now + window
    for _ in range(24):
        middle = (low + high) / 2
        if occupied(middle) > allowed:
            low = middle
        else:
            high = middle
    return max(0.01, high - now)


def compatible_cost(receipts, identity):
    """Estimate occupied and service seconds from two compatible actual grants."""
    samples = [
        row
        for row in receipts
        if row.get("plan_identity") == identity and row.get("healthy_grant")
    ][-2:]
    if len(samples) != 2:
        return None
    occupied = max(row["occupied_seconds"] for row in samples)
    elapsed = max(row["phase_seconds"]["session"] for row in samples)
    if not all(isfinite(value) and value > 0 for value in (occupied, elapsed)):
        return None
    return occupied, elapsed
