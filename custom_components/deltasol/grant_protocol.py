"""Pure grant-boundary rules owned by the existing VBus coordinator.

No task, queue, transport, wakeup, or semantic state belongs here. The
coordinator owns the cursor; the transport records physical dispositions.
"""

from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from hashlib import sha256
from math import isfinite

ORDINARY_KINDS = (
    ("operating", "promoted_measurement"),
    ("foreground",),
    ("measurement", "promoted_static"),
    ("static", "inventory", "capture", "calibration"),
)


def transport_requires_control_recovery(health):
    """Distinguish a proven ordinary no-entry fault from shared uncertainty."""
    if health.get("physical_recovery_pending") or health.get("post_write_recovery"):
        return True
    if not health.get("consecutive_transport_failures"):
        return False
    receipt = next(
        (
            row
            for row in reversed(health.get("recent_sessions", ()))
            if not row.get("deferred")
        ),
        None,
    )
    if receipt is None:
        return True
    failure = receipt.get("failure") or {}
    return not (
        health.get("physical_recovery_pending") is False
        and health.get("post_write_recovery") is False
        and receipt.get("request_kind") in set().union(*ORDINARY_KINDS)
        and receipt.get("operation") == "read"
        and receipt.get("physical_grants") == 0
        and receipt.get("entry_uncertain") is False
        and "acquisition_censored_interval" in receipt
        and receipt["acquisition_censored_interval"] is None
        and failure.get("phase") in ("connect", "handshake", "acquire")
    )


def plan_identity(*parts):
    """Opaque compatibility key for an exact bounded physical plan."""
    return sha256(repr(parts).encode()).hexdigest()


@dataclass(frozen=True)
class GrantCompletion:
    """Functional-owner evidence for exact members of one physical plan."""

    plan_identity: str
    expected_members: frozenset[str]
    completed_members: frozenset[str]

    @property
    def complete(self):
        return bool(self.expected_members) and (
            self.expected_members == self.completed_members
        )

    def receipt(self):
        return {
            "plan_identity": self.plan_identity,
            "expected_members": tuple(sorted(self.expected_members)),
            "completed_members": tuple(sorted(self.completed_members)),
            "complete": self.complete,
        }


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
    entry_guard: Callable[[], None] | None = None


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
    disposition: dict | None = field(default=None, init=False)
    completion: GrantCompletion | None = field(default=None, init=False)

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
        self.check_entry()
        resync = self.authority.continuation
        if isinstance(resync, ReadResyncContinuation):
            resync.validate(self.authority)
        self.attempted = True

    def check_entry(self):
        if self.authority.entry_guard is not None:
            self.authority.entry_guard()

    def claim_entry(self):
        if not self.attempted:
            raise GrantPermitViolation("Grant entry was not attempted")
        self.check_entry()
        resync = self.authority.continuation
        if isinstance(resync, ReadResyncContinuation):
            resync.validate(self.authority)
            resync.attempted = True

    def finish(self, disposition):
        """Retain the transport's one terminal disposition on this permit."""
        if self.disposition is not None:
            raise GrantPermitViolation("Grant permit already has a disposition")
        self.disposition = disposition

    def confirm_completion(self, completion):
        """Attach exact owner evidence without changing the physical disposition."""
        if (
            self.authority.plan_identity is None
            or completion.plan_identity != self.authority.plan_identity
            or not completion.expected_members
            or not completion.completed_members <= completion.expected_members
        ):
            raise GrantPermitViolation(
                "Semantic completion does not match the exact grant plan"
            )
        if self.completion is not None:
            raise GrantPermitViolation("Grant completion was already confirmed")
        self.completion = completion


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
    positions: tuple[int, int, int, int] = (0, 0, 0, 0)
    consumed_attempt: int = 0
    # Bounded timing evidence for the same live owner; not a request queue.
    samples: dict = field(default_factory=dict)
    coordinator: object = None
    shared_wait: tuple[str, frozenset[str]] | None = None

    def choose(self, eligible, *, current_wait=None):
        """Select the oldest owed *kind* among currently runnable demands."""
        eligible = frozenset(eligible)
        if self.shared_wait is not None:
            if current_wait is None:
                return None
            kind, identities = self.shared_wait
            if kind in eligible and identities.intersection(current_wait(kind)):
                return kind
            self.shared_wait = None
        for offset in range(len(ORDINARY_KINDS)):
            phase = (self.phase + offset) % len(ORDINARY_KINDS)
            kinds = ORDINARY_KINDS[phase]
            for step in range(len(kinds)):
                kind = kinds[(self.positions[phase] + step) % len(kinds)]
                if kind in eligible:
                    return kind
        return None

    def defer_shared(self, kind, identities):
        """Retain one revalidated candidate across a shared physical wait."""
        if kind not in set().union(*ORDINARY_KINDS) or not identities:
            raise ValueError("A shared wait requires an exact ordinary candidate")
        if self.shared_wait is None:
            self.shared_wait = (kind, frozenset(identities))
        elif self.shared_wait[0] != kind:
            raise ValueError("Another ordinary candidate already owns the shared wait")

    def preview(self, eligible, *, current_wait=None):
        """Select with a copy of the live cursor and shared-wait evidence."""
        state = GrantCycle(self.phase, self.positions, shared_wait=self.shared_wait)
        return state.choose(eligible, current_wait=current_wait)

    def observe(
        self, kind, before, after, scope_identity=None, *, permit=None, members=()
    ):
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
            or permit.disposition is None
            or any(row is not permit.disposition for row in receipts)
            or any(
                row.get("permit_id") != permit.authority.attempt_id for row in receipts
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
            context = row.get("plan_identity")
            if scope_identity is not None and (
                not isinstance(context, tuple)
                or len(context) != 2
                or context[0] != scope_identity
                or (
                    permit is not None
                    and permit.authority.plan_identity != scope_identity
                )
            ):
                return False
            if (
                scope_identity is not None
                and isinstance(context, tuple)
                and len(context) == 2
                and context[0] == scope_identity
            ):
                occupied = row["occupied_seconds"]
                service = row["phase_seconds"]["session"]
                completion = row.get("semantic_completion")
                if (
                    completion is not None
                    and completion.get("complete") is True
                    and completion.get("plan_identity") == scope_identity
                    and all(
                        isfinite(value) and value > 0 for value in (occupied, service)
                    )
                    and occupied <= service
                ):
                    key = (kind, context)
                    evidence = self.samples.pop(key, ())
                    self.samples[key] = (*evidence[-1:], (occupied, service))
                    if len(self.samples) > 32:
                        self.samples.pop(next(iter(self.samples)))
            waiting = self.shared_wait
            self._advance(kind)
            if waiting is not None and (
                waiting[0] != kind
                or not waiting[1].intersection(members)
                or scope_identity is None
                or not isinstance(context, tuple)
                or len(context) != 2
                or context[0] != scope_identity
                or (
                    permit is not None
                    and permit.authority.plan_identity != scope_identity
                )
            ):
                self.shared_wait = waiting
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
        self.shared_wait = None

    def cost(self, kind, plan_context):
        evidence = self.samples.get((kind, plan_context), ())
        if len(evidence) != 2:
            return None
        return tuple(max(values) for values in zip(*evidence, strict=True))

    def projection(
        self,
        requests,
        target,
        gap,
        load,
        history,
        now,
        available,
        *,
        target_kind="operating",
        target_members=None,
        mandatory=(),
        gap_after=None,
        current_wait=None,
    ):
        """Finite projection of actual compatible bounded plans.

        Unknown cost stops the projection. No future arrival/event or
        projected interval can change actual transport admission. Mandatory
        grants precede ordinary selection without changing its cursor. The
        target may be any ordinary kind and must not also appear in requests.
        When exact target member sets are supplied, return each member's own
        slice finish and resource floor; members beyond an unknown plan remain
        unqualified.
        """
        if target_kind in requests:
            raise ValueError("Target work must not also appear in requests")
        hard = list(mandatory)
        if self.shared_wait is not None and (current_wait is None or hard):
            return None
        state = GrantCycle(self.phase, self.positions, shared_wait=self.shared_wait)
        pending = {kind: list(costs) for kind, costs in requests.items()}
        pending[target_kind] = list(target)
        intervals = list(history)
        members = None
        if target_members is not None:
            groups = tuple(frozenset(group) for group in target_members)
            if len(groups) != len(pending[target_kind]) or not any(groups):
                return None
            all_members = [member for group in groups for member in group]
            if len(set(all_members)) != len(all_members):
                return None
            members = dict.fromkeys(all_members)
        if (
            not pending[target_kind]
            or set(pending).difference(*ORDINARY_KINDS)
            or not all(isfinite(value) for value in (gap, now, available))
            or gap < 0
            or (load is not None and (not isfinite(load) or not 0 < load <= 1))
            or any(
                not all(isfinite(value) for value in (start, end))
                or start > end
                or end > now
                for start, end in intervals
            )
        ):
            return None
        elapsed = now
        occupied_total = 0
        target_index = 0
        while hard or pending.get(target_kind):
            kind = (
                None
                if hard
                else state.choose(
                    (k for k, costs in pending.items() if costs),
                    current_wait=current_wait,
                )
            )
            if kind is None and not hard:
                return members
            cost = hard.pop(0) if hard else pending[kind].pop(0)
            if cost is None:
                return members
            occupied, service = cost
            if (
                not all(isfinite(value) and value > 0 for value in cost)
                or occupied > service
            ):
                return members
            elapsed = max(elapsed, available)
            if kind is not None and load is not None:
                elapsed += rolling_wait(intervals, elapsed, load, occupied)
            end = elapsed + service
            if not isfinite(end):
                return members
            intervals.append((end - occupied, end))
            occupied_total += occupied
            period = max(end - now, occupied_total / load if load else 0)
            if not isfinite(period):
                return members
            if kind == target_kind and members is not None:
                for member in groups[target_index]:
                    members[member] = (end - now, period)
                target_index += 1
            if kind is not None:
                state._advance(kind)
            elapsed = end
            if hard or pending.get(target_kind):
                next_gap = gap_after(kind, occupied, service) if gap_after else gap
                if next_gap is None or not isfinite(next_gap) or next_gap < 0:
                    return members
                available = end + next_gap
                if not isfinite(available):
                    return members
        if members is not None:
            return members
        elapsed = elapsed - now
        period = max(elapsed, occupied_total / load if load else 0)
        return (elapsed, period) if isfinite(period) else None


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
    return max(0, high - now)


def compatible_cost(receipts, identity):
    """Estimate occupied and service seconds from two compatible actual grants."""
    samples = [
        row
        for row in receipts
        if row.get("plan_identity") == identity
        and row.get("healthy_grant")
        and isinstance(identity, tuple)
        and len(identity) == 2
        and (
            (completion := row.get("semantic_completion")) is not None
            and completion.get("complete") is True
            and completion.get("plan_identity") == identity[0]
        )
    ][-2:]
    if len(samples) != 2:
        return None
    costs = [
        (row["occupied_seconds"], row["phase_seconds"]["session"]) for row in samples
    ]
    if any(
        not all(isfinite(value) and value > 0 for value in cost) or cost[0] > cost[1]
        for cost in costs
    ):
        return None
    return tuple(max(values) for values in zip(*costs, strict=True))
