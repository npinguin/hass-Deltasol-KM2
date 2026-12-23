"""Pure grant-boundary rules owned by the existing VBus coordinator.

No task, queue, transport, wakeup, or semantic state belongs here. The
coordinator owns the cursor; the transport records physical dispositions.
"""

from dataclasses import dataclass, field
from math import isfinite

ORDINARY_KINDS = (
    ("operating", "foreground", "promoted_measurement"),
    ("measurement", "promoted_static"),
    ("static", "inventory", "capture", "calibration"),
)


@dataclass
class GrantCycle:
    """One ephemeral fair cursor for the live coordinator instance."""

    phase: int = 0
    positions: tuple[int, int, int] = (0, 0, 0)
    consumed_attempt: int = 0
    # Bounded timing evidence for the same live owner; not a request queue.
    samples: dict = field(default_factory=dict)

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

    def observe(self, kind, before, after, scope_identity=None):
        """Consume exactly one correlated, timely physical release once.

        No service credit for a deferred or planning-only operation, a
        transport fault, or an opaque operation issuing multiple grants.
        """
        receipts = tuple(
            row
            for row in after.get("recent_sessions", ())
            if row.get("attempt_id", 0) > max(
                before.get("sessions", 0), self.consumed_attempt
            )
        )
        if not receipts:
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
            phase = next(
                index for index, kinds in enumerate(ORDINARY_KINDS) if kind in kinds
            )
            kinds = ORDINARY_KINDS[phase]
            positions = list(self.positions)
            positions[phase] = (kinds.index(kind) + 1) % len(kinds)
            self.positions = tuple(positions)
            self.phase = (phase + 1) % len(ORDINARY_KINDS)
        return True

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
            phase = next(i for i, kinds in enumerate(ORDINARY_KINDS) if kind in kinds)
            pos = list(state.positions)
            pos[phase] = (ORDINARY_KINDS[phase].index(kind) + 1) % len(ORDINARY_KINDS[phase])
            state.positions = tuple(pos)
            state.phase = (phase + 1) % len(ORDINARY_KINDS)
            elapsed = end
            available = end + gap
        elapsed = elapsed - now
        return elapsed, max(elapsed, occupied_total / load if load else 0)


def rolling_wait(intervals, now, load, cost, window=60):
    budget = window * load
    allowed = budget - min(cost, budget)

    def occupied(at):
        return sum(
            max(0, min(end, at) - max(start, at - window))
            for start, end in intervals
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
