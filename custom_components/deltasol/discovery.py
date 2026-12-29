"""On-demand inventory using the existing VBus owner, never a second writer."""

import asyncio
import hashlib
import json
import logging
import re
import struct
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import cached_property
from math import ceil, isfinite

from .catalog import (
    BX_PLUS_CHANGESET,
    SOLAR_DEDICATED,
    configuration_evidence,
    decoded_value,
    explicit_options,
    is_sensitive,
    ordinal_options,
)
from .configuration import decode_native_day, encode_native_day, find_device
from .const import DEFAULT_SCAN_INTERVAL, MIN_SCAN_INTERVAL
from .parameters import device_inventory, find_profile
from .vbus import ERROR_CODES, ParameterObservation, VBusError, VBusTransientError

_LOGGER = logging.getLogger(__name__)

BATCH_SIZE = 16
CHECKPOINT_INTERVAL = 128
RETRY_DELAYS = (2, 5, 10, 20, 30, 60)
PERFORMANCE_PERIOD = timedelta(days=7)
PERFORMANCE_REPEATS = 3
PERFORMANCE_COUNTERS = (
    "sessions",
    "lookup_requests",
    "read_requests",
    "failed_sessions",
    "release_failures",
    "read_resync_attempts",
    "tcp_connections",
    "reused_connections",
)
PERFORMANCE_PHASES = (
    "session",
    "connect_and_auth",
    "cooldown_wait",
    "acquire",
    "grant_confirmation",
    "acquisition_recovery",
    "operation",
    "release",
    "release_recovery",
)
PERFORMANCE_STOP_REASONS = frozenset(
    {
        "transport_fault",
        "release_unconfirmed",
        "release_deadline_missed",
        "resync_required",
        "read_refused",
        "http_not_current",
        "manual_override",
        "context_changed",
        "parameter_access_error",
        "entry_unloaded",
        "communication_load_limit",
        "http_renewal_timeout",
        "http_calibration",
        "http_coverage_degraded",
    }
)


@dataclass
class HttpTiming:
    """Evidence-led HTTP cadence; the existing HTTP coordinator owns every poll."""

    minimum_interval: int
    periodic: bool = True
    requested: bool = False
    latest: dict | None = None
    previous: dict | None = None
    context: str | None = None
    route_count: int = 0
    candidate: int | None = None
    base: int = 0
    confirming: bool = False
    consecutive: int = 0
    samples: list = field(default_factory=list)
    started: datetime | None = None
    last_attempt: datetime | None = None
    recovery_at: datetime | None = None
    last_result: dict | None = None
    status: str = "not_started"
    degraded_windows: int = 0
    slow_windows: int = 0
    discarded_windows: int = 0
    next_lower_candidate: int | None = None
    lower_trial: bool = False
    healthy_windows: int = 0
    pending_context: str | None = None
    pending_context_windows: int = 0
    recurrence: timedelta = PERFORMANCE_PERIOD

    @property
    def active(self):
        return self.candidate is not None

    @property
    def fallback_interval(self):
        """Use a provisional native cadence until Automatic has evidence."""
        return self.minimum_interval or MIN_SCAN_INTERVAL

    @property
    def search_limit(self):
        """Bound optional probing independently of the user's minimum interval."""
        return max(DEFAULT_SCAN_INTERVAL, self.minimum_interval)

    def interval(self, context):
        if self.active and self.context == context:
            return self.candidate
        if self.latest and self.latest["context"] == context:
            return max(self.minimum_interval, self.latest["interval_seconds"])
        return self.fallback_interval

    @property
    def startup_pending(self):
        return bool(
            self.last_result
            and self.last_result["status"] == "startup_budget_exhausted"
        )

    @property
    def continuation_pending(self):
        return self.startup_pending or bool(
            self.last_result and self.last_result["status"] == "renewal_degraded"
        )

    def next_due(self):
        if self.active or self.requested or self.status == "deferred":
            return None
        if self.recovery_at is not None:
            return self.recovery_at
        if self.continuation_pending:
            return self.last_attempt
        if self.periodic and self.last_attempt:
            return self.last_attempt + self.recurrence
        return None

    def due(self, now):
        deadline = self.next_due()
        return (
            not self.active
            and not self.pending_context_windows
            and (
                self.requested
                or self.status == "deferred"
                or (
                    (
                        self.periodic
                        or self.continuation_pending
                        or self.recovery_at is not None
                    )
                    and (deadline is None or now >= deadline)
                )
            )
        )

    def request(self):
        """Queue manual recalibration independently of the recurring preference."""
        if not self.active:
            self.requested = True
            self.status = "queued"

    def start(self, context, count, now, *, duration=None, revalidate=False):
        """Start from actual response time or revalidate a matching warm profile."""
        manual_request = self.requested
        self.requested = False
        self.context, self.route_count = context, count
        # The healthy poll consumes the due attempt even if its source
        # cannot provide timestamps. A real outage never reaches start().
        self.recovery_at = None
        if not context or not count:
            self.samples = []
            self.finish(now, "insufficient_timestamp_evidence")
            return False
        # Whole-second HA cadence; no imposed operational five-second floor.
        initial = max(
            1,
            self.minimum_interval,
            min(self.fallback_interval, ceil(duration * 1.25))
            if duration is not None and isfinite(duration)
            else 1,
        )
        pending = (
            self.last_result.get("candidate")
            if self.continuation_pending and self.last_result["context"] == context
            else None
        )
        confirmation = (
            self.last_result
            if self.last_result and self.last_result["context"] == context
            else {}
        )
        # Continue a bounded search at the last attempted interval only
        # for the same cohort and preference. Every resumed interval still
        # needs fresh passing windows and the ordinary confirmation margin.
        if (
            not manual_request
            and confirmation.get("search_pending")
            and confirmation.get("route_count") == count
        ):
            pending = confirmation.get("candidate")
        pending_margin = False
        if confirmation.get("confirmation_pending"):
            base = confirmation.get("base")
            candidate = confirmation.get("candidate")
            if (
                type(base) is int
                and type(candidate) is int
                and 0 < base < candidate <= self.search_limit
                and candidate == min(self.search_limit, ceil(base * 1.15))
                and confirmation.get("route_count") == count
            ):
                try:
                    samples = [
                        sample
                        for sample in confirmation["samples"]
                        if sample["interval"] == base
                    ]
                    pending_margin = len(samples) >= 2 and all(
                        sample["passed"] is True and self.supported(sample, base, count)
                        for sample in samples[-2:]
                    )
                except (KeyError, TypeError, ValueError):
                    pass
        if (
            pending_margin
            and not manual_request
            and type(confirmation.get("candidate")) is int
            and initial <= confirmation["candidate"] <= self.search_limit
            and confirmation.get("route_count") == count
        ):
            pending = confirmation["candidate"]
        continuing = type(pending) is int and 0 < pending <= self.search_limit
        self.confirming = bool(
            (
                continuing
                and pending_margin
                and not manual_request
                and initial <= pending
                and confirmation.get("route_count") == count
            )
            or (
                not continuing
                and revalidate
                and self.latest
                and self.latest["context"] == context
            )
        )
        if continuing:
            initial = max(initial, pending)
        elif self.confirming:
            initial = max(initial, self.latest["interval_seconds"])
        lower = self.next_lower_candidate
        self.next_lower_candidate = None
        self.lower_trial = bool(
            lower is not None
            and self.latest
            and self.latest["context"] == context
            and lower < self.latest["interval_seconds"]
        )
        if self.lower_trial:
            initial = max(self.minimum_interval, lower)
            self.confirming = False
        self.base = self.candidate = min(initial, self.search_limit)
        self.consecutive = 0
        self.healthy_windows = 0
        self.pending_context = None
        self.pending_context_windows = 0
        self.slow_windows = self.discarded_windows = 0
        self.samples = []
        self.started = now
        self.status = "measuring"
        return True

    def finish(self, now, reason, *, startup=False):
        self.last_attempt = now
        # A trial may reach its measured margin just as the bounded window
        # budget expires. Keep that candidate, not an accepted timing profile.
        pending_margin = (
            reason in ("startup_budget_exhausted", "probe_budget_exhausted")
            and self.confirming
            and not self.lower_trial
            and self.candidate is not None
            and self.base < self.candidate
        )
        self.last_result = {
            "finished_at": now.isoformat(),
            "status": reason,
            "context": self.context,
            "candidate": self.candidate,
            "samples": list(self.samples),
            "discarded_windows": self.discarded_windows,
            **(
                {"search_pending": True, "route_count": self.route_count}
                if reason == "probe_budget_exhausted"
                and not self.lower_trial
                and not self.confirming
                and self.samples
                else {}
            ),
            **(
                {
                    "confirmation_pending": True,
                    "route_count": self.route_count,
                    "base": self.base,
                }
                if pending_margin
                else {}
            ),
        }
        if reason in (
            "probe_budget_exhausted",
            "no_supported_interval",
            "context_changed",
        ) or (not startup and reason in ("http_failure", "source_recovery")):
            # An exhausted or interrupted calibration has not completed.
            # Retry on the existing poller, even with periodic opt-out.
            # Startup interruption keeps its existing immediate deferral.
            self.recovery_at = now + timedelta(minutes=5)
        self.candidate = None
        self.started = None
        self.status = reason
        self.consecutive = 0
        self.lower_trial = False
        self.healthy_windows = 0

    def budget_available(self, now, *, include_next=False, startup=False):
        if not self.active or self.started is None:
            return False
        elapsed = (now - self.started).total_seconds()
        budget = 45 if startup else max(45, 8 * self.search_limit)
        return (
            len(self.samples) < 8
            and elapsed + (self.candidate if include_next else 0) <= budget
        )

    @staticmethod
    def supported(sample, interval, count):
        """Require complete source renewal, measured spacing and response headroom."""
        return (
            count > 0
            and sample["compared"] == count
            and sample["renewed"] == count
            and 0.8 * interval <= sample["spacing"] <= 1.5 * interval
            and 0 <= sample["duration"] < 0.8 * interval
            and 0 <= sample["maximum_age"] <= interval
        )

    def _context_confirmed(self, context):
        """A transient missing route is not a new measured source cohort."""
        if context == self.pending_context:
            self.pending_context_windows += 1
        else:
            self.pending_context = context
            self.pending_context_windows = 1
        return self.pending_context_windows >= 2

    def observe(self, context, count, evidence, spacing, duration, age, now):
        """Use completed real poll windows; early foreground reads are not samples."""
        if not self.active:
            return
        if not self.budget_available(now):
            self.finish(now, "probe_budget_exhausted")
            return
        if context != self.context or count != self.route_count:
            self.discarded_windows += 1
            self.consecutive = self.slow_windows = 0
            if self._context_confirmed(context):
                self.finish(now, "context_changed")
                if context is not None:
                    self.request()
            return
        self.pending_context = None
        self.pending_context_windows = 0
        interval = self.candidate
        if spacing is not None and spacing < 0.8 * interval:
            return
        if (
            spacing is None
            or duration is None
            or age is None
            or not evidence
            or not all(isfinite(x) for x in (spacing, duration, age))
        ):
            self.finish(now, "insufficient_timestamp_evidence")
            return
        sample = {
            "interval": interval,
            "spacing": spacing,
            "duration": duration,
            "maximum_age": age,
            "compared": evidence["compared_packets"],
            "renewed": evidence["renewed_packets"],
        }
        # A late scheduler wakeup or a single slow response cannot establish
        # a minimum source renewal interval. Keep separate latency evidence.
        if duration >= 0.8 * interval:
            self.slow_windows += 1
            if self.slow_windows < 2:
                self.discarded_windows += 1
                self.consecutive = 0
                return
            sample["reason"] = "sustained_response_latency"
        else:
            self.slow_windows = 0
            if spacing > 1.5 * interval:
                self.discarded_windows += 1
                self.consecutive = 0
                return
        passed = self.supported(sample, interval, count)
        sample["passed"] = passed
        routes = evidence.get("routes", ())
        if (
            not passed
            and not self.slow_windows
            and sample["compared"] == count
            and 0 < sample["renewed"] < count
            and 0 <= age <= interval
            and len(routes) == count
            and all(route["status"] in ("renewed", "not_renewed") for route in routes)
            and sum(route["status"] == "renewed" for route in routes)
            == sample["renewed"]
            and not any(
                prior["interval"] == interval
                and prior.get("reason") == "partial_renewal_pending"
                for prior in self.samples
            )
        ):
            # One partially renewed, bounded-age route cohort is not proof
            # that HTTP must slow down. Allow one further comparable window.
            # Do not count this window as a pass or change packet freshness.
            sample["reason"] = "partial_renewal_pending"
            self.samples.append(sample)
            self.consecutive = 0
            return
        self.samples.append(sample)
        if passed:
            self.consecutive += 1
            if self.consecutive < 2:
                return
            margin = min(self.search_limit, ceil(self.base * 1.15))
            if (
                self.lower_trial
                and self.latest
                and margin >= self.latest["interval_seconds"]
            ):
                self.finish(now, "lower_trial_no_improvement")
                return
            if not self.confirming and margin > interval:
                self.candidate = margin
                self.confirming = True
                self.consecutive = 0
                return
            if (
                self.latest
                and self.latest["context"] == context
                and self.latest["interval_seconds"] != interval
            ):
                self.previous = self.latest
            self.latest = {
                "context": context,
                "route_count": count,
                "interval_seconds": interval,
                "finished_at": now.isoformat(),
                "samples": list(self.samples),
            }
            self.degraded_windows = 0
            self.finish(now, "measured")
            return
        # A non-renewed window is not a transport fault. Increase spacing
        # within the independent probe budget, never below the user's minimum.
        if self.lower_trial:
            # Keep the already verified working profile, not a speculative
            # doubled interval. A later healthy window can try again.
            self.finish(now, "lower_trial_rejected")
            return
        next_interval = min(self.search_limit, interval * 2)
        if next_interval <= interval:
            self.finish(now, "no_supported_interval")
            return
        self.base = self.candidate = next_interval
        self.confirming = False
        self.consecutive = self.slow_windows = 0

    def lower_trial_candidate(self, context, count, interval):
        """Refine a rejected half-interval using existing comparable evidence."""
        lower = max(1, self.minimum_interval, ceil(interval / 2))
        report = self.last_result or {}
        samples = report.get("samples") or ()
        failed = report.get("candidate")
        # A complete, non-renewed cohort is different from partial renewal,
        # missing evidence or sustained latency. Leave room for the same
        # 15% confirmation margin before the working interval.
        upper = 100 * (interval - 1) // 115
        if (
            report.get("status") == "lower_trial_rejected"
            and report.get("context") == context
            and type(failed) is int
            and lower <= failed < upper
            and samples
        ):
            sample = samples[-1]
            if (
                sample.get("interval") == failed
                and sample.get("compared") == count
                and sample.get("renewed") == 0
                and sample.get("passed") is False
                and sample.get("reason") is None
            ):
                return (failed + upper + 1) // 2
        return lower

    def check_health(self, context, count, evidence, spacing, duration, age, now):
        """Rollback after repeated comparable degraded windows, not one cached packet."""
        if self.active:
            return False
        # A new positively identified source needs commissioning even when
        # the user opted out of recurring recalibration. Temporary absence
        # merely suspends the effective profile; it does not erase evidence.
        previous_context = self.latest["context"] if self.latest else self.context
        if context is not None and context != previous_context:
            self.healthy_windows = 0
            if previous_context is not None and not self._context_confirmed(context):
                return True
            self.pending_context = None
            self.pending_context_windows = 0
            self.latest = self.previous = None
            self.last_attempt = self.recovery_at = None
            self.degraded_windows = 0
            self.context = context
            self.request()
            return True
        self.pending_context = None
        self.pending_context_windows = 0
        if context is not None and self.status == "insufficient_timestamp_evidence":
            # A matching historical profile is retained, but a newly
            # timed source can now complete the previously impossible trial.
            self.request()
            return True
        if not self.latest:
            return False
        if context is None:
            if self.status != "insufficient_timestamp_evidence":
                self.status = "context_changed"
            return True
        interval = self.latest["interval_seconds"]
        if (
            not evidence
            or spacing is None
            or duration is None
            or age is None
            or not 0.8 * interval <= spacing <= 1.5 * interval
        ):
            return False
        sample = {
            "spacing": spacing,
            "duration": duration,
            "maximum_age": age,
            "compared": evidence["compared_packets"],
            "renewed": evidence["renewed_packets"],
        }
        if self.supported(sample, interval, count):
            self.degraded_windows = 0
            if self.recovery_at is not None:
                # A healthy window is not a completed interrupted trial. Let
                # the existing recovery deadline own its fresh verification.
                self.healthy_windows = 0
                return False
            # A latency-driven widening is provisional when the source has
            # recovered. Re-probe from the current response, not the old peak.
            if (
                interval > self.fallback_interval
                and self.status
                not in ("lower_trial_rejected", "lower_trial_no_improvement")
                and duration < 0.4 * interval
                and any(
                    s.get("reason") == "sustained_response_latency"
                    and duration < 0.5 * s["duration"]
                    for s in self.latest.get("samples", ())
                )
            ):
                self.next_lower_candidate = max(
                    1, self.minimum_interval, ceil(duration * 1.25)
                )
                self.request()
                return True
            if self.status == "context_changed":
                self.status = "restored"
                return True
            self.healthy_windows += 1
            lower = self.lower_trial_candidate(context, count, interval)
            if (
                self.healthy_windows >= 2
                and lower < interval
                and ceil(lower * 1.15) < interval
                and duration < 0.8 * lower
                and age <= lower
                and self.last_attempt is not None
                and (
                    self.status == "measured"
                    or now >= self.last_attempt + timedelta(minutes=5)
                )
            ):
                self.next_lower_candidate = lower
                self.request()
                return True
            return False
        self.healthy_windows = 0
        return self._degraded(context, now, sample=sample)

    def observe_failure(self, now, *, startup=False):
        """Keep isolated request failures distinct from sustained degradation."""
        stopped = self.active
        self.healthy_windows = 0
        if stopped:
            self.finish(now, "http_failure", startup=startup)
        # A failed request does not prove a specific cadence caused it.
        # Sustained failures nevertheless require conservative communication.
        if self.latest and self.latest["context"] == self.context:
            return self._degraded(self.context, now) or stopped
        return stopped

    def _degraded(self, context, now, *, sample=None):
        self.degraded_windows += 1
        if self.degraded_windows < 3:
            return False
        interval = self.latest["interval_seconds"]
        prior = self.previous
        self.latest = prior if prior and prior["context"] == context else None
        self.previous = None
        self.degraded_windows = 0
        if sample is not None and self.recovery_at is None:
            # A completed healthy request with inadequate renewal calls for
            # a wider trial, not transport recovery or another fast search.
            following = min(self.search_limit, interval * 2)
            reason = (
                "renewal_degraded" if following > interval else "no_supported_interval"
            )
            self.last_result = {
                "finished_at": now.isoformat(),
                "status": reason,
                "context": context,
                "candidate": following,
                "samples": [{**sample, "interval": interval, "passed": False}],
            }
            self.status = reason
            if reason == "no_supported_interval":
                self.recovery_at = now + timedelta(minutes=5)
            return True
        # Actual request failure retains the existing conservative backoff.
        # Keep the actual last-attempt timestamp rather than inventing one.
        self.recovery_at = now + timedelta(minutes=5)
        self.status = "rolled_back"
        return True

    def checkpoint(self):
        return {
            "minimum_interval": self.minimum_interval,
            "timing_policy": 2,
            "latest": self.latest,
            "previous": self.previous,
            "last_result": self.last_result,
            "recovery_at": self.recovery_at.isoformat() if self.recovery_at else None,
            "recovery_status": self.status if self.recovery_at else None,
            "last_attempt": (
                self.last_attempt.isoformat() if self.last_attempt else None
            ),
        }

    def restore(self, row, context):
        """Accept only a bounded, matching profile with actual passing windows."""
        if not context or not isinstance(row, dict):
            return

        def validate(profile):
            if not isinstance(profile, dict) or profile.get("context") != context:
                return None
            try:
                interval = profile["interval_seconds"]
                count = profile["route_count"]
                samples = profile["samples"]
                finished = datetime.fromisoformat(profile["finished_at"])
                if (
                    type(interval) is not int
                    or not max(1, self.minimum_interval)
                    <= interval
                    <= self.search_limit
                    or type(count) is not int
                    or count <= 0
                    or finished.tzinfo is None
                    or not 2 <= len(samples) <= 8
                    or not all(
                        sample["interval"] == interval
                        and sample["passed"] is True
                        and self.supported(sample, interval, count)
                        for sample in samples[-2:]
                    )
                ):
                    return None
            except (KeyError, TypeError, ValueError, OverflowError):
                return None
            return profile

        stored_minimum = row.get("minimum_interval")
        same_preference = (
            type(stored_minimum) is int and stored_minimum == self.minimum_interval
        )
        self.context = context
        self.recovery_at = None
        self.latest = validate(row.get("latest"))
        self.previous = validate(row.get("previous"))
        if self.latest:
            self.status = "restored"
            self.last_attempt = datetime.fromisoformat(self.latest["finished_at"])
        else:
            # Missing or incompatible evidence requires a fresh measurement.
            self.last_attempt = None
        self.last_result = None
        last_result = row.get("last_result")
        if isinstance(last_result, dict) and last_result.get("context") == context:
            try:
                finished = datetime.fromisoformat(last_result["finished_at"])
                if finished.tzinfo is not None and isinstance(
                    last_result["status"], str
                ):
                    # An unfinished trial is policy-specific, not a measured profile.
                    # Legacy checkpoints lack the minimum that produced the candidate.
                    if (
                        last_result["status"]
                        not in (
                            "startup_budget_exhausted",
                            "probe_budget_exhausted",
                            "no_supported_interval",
                            "renewal_degraded",
                        )
                        and not last_result.get("confirmation_pending")
                    ) or (same_preference and row.get("timing_policy") == 2):
                        self.last_result = last_result
                        scheduled_from = datetime.fromisoformat(row["last_attempt"])
                        if (
                            scheduled_from.tzinfo is not None
                            and scheduled_from <= finished
                        ):
                            self.last_attempt = scheduled_from
                    if isinstance(row.get("recovery_at"), str) and (
                        (
                            last_result["status"]
                            not in ("probe_budget_exhausted", "no_supported_interval")
                            and not last_result.get("confirmation_pending")
                        )
                        or self.last_result is last_result
                    ):
                        recovery_at = datetime.fromisoformat(row["recovery_at"])
                        if recovery_at.tzinfo is not None and recovery_at >= finished:
                            self.recovery_at = recovery_at
                            self.status = (
                                last_result["status"]
                                if row.get("recovery_status") == last_result["status"]
                                and last_result["status"]
                                in (
                                    "probe_budget_exhausted",
                                    "no_supported_interval",
                                    "http_failure",
                                    "source_recovery",
                                    "context_changed",
                                )
                                else "rolled_back"
                            )
                    if (
                        self.last_result is last_result
                        and last_result["status"]
                        in ("probe_budget_exhausted", "no_supported_interval")
                        and self.recovery_at is None
                    ):
                        # Older checkpoints may have scheduled this incomplete
                        # search a week later (or never with periodic opt-out).
                        self.recovery_at = finished + timedelta(minutes=5)
                        self.status = last_result["status"]
            except (KeyError, TypeError, ValueError):
                pass
        elif self.latest:
            self.last_result = {
                "finished_at": self.latest["finished_at"],
                "status": "measured",
                "context": context,
            }
        if self.recovery_at is None and (
            (type(stored_minimum) is int and not same_preference)
            or (self.latest and row.get("timing_policy") != 2)
        ):
            # Keep compatible verified evidence as fallback, but remeasure
            # legacy timing policies or a changed preference from fresh data.
            self.request()


def performance_parameters(snapshot, inventory):
    """Return all positively observed, conflict-free scalar parameter contracts."""
    candidates = sorted(
        (cap.name, cap.index)
        for uid, cap in snapshot.capabilities.items()
        if snapshot.current_read_binding(uid, cap) and cap.matches(inventory)
    )
    candidates.extend(
        sorted(
            (cap.setting.name, cap.setting.index)
            for uid, cap in snapshot.configuration.items()
            if snapshot.current_read_binding(uid, cap)
            and cap.setting.weekly_slot is None
            and cap.setting.kind in ("number", "select", "switch")
            and find_device(inventory, cap.device.address) == cap.device
        )
    )
    names = {}
    conflicts = set()
    for name, index in candidates:
        if name in names and names[name] != index:
            conflicts.add(name)
        names[name] = index
    return tuple(
        (name, index) for name, index in names.items() if name not in conflicts
    )


def verified_performance_sample(sample):
    """One evidence contract for a complete, fault-free measured read grant."""
    return (
        sample["status"] == "passed"
        and sample["verified"] == sample["requested"]
        and sample["sessions"] == 1
        and not sample["failed_sessions"]
        and not sample["release_failures"]
        and not sample["read_resync_attempts"]
        and sample["elapsed_seconds"] > 0
        and sample["http_current_after"] >= sample["http_current_before"]
        and sample["http_stale_after"] <= sample["http_stale_before"]
    )


def performance_report(
    started,
    finished,
    address,
    changeset,
    keep_connected,
    samples,
    reason,
    version=None,
    workload_digest=None,
    profile_context=None,
):
    """A stage is verified only after every requested repeat passed."""
    passed = Counter(
        sample["requested"] for sample in samples if verified_performance_sample(sample)
    )
    return {
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "controller_address": address,
        "changeset": changeset,
        "keep_connected": keep_connected,
        "status": "stopped" if reason else "complete",
        "reason": reason,
        "maximum_verified_batch": max(
            (size for size, count in passed.items() if count == PERFORMANCE_REPEATS),
            default=0,
        ),
        "samples": list(samples),
        **({"release_version": version} if version else {}),
        **({"workload_digest": workload_digest} if workload_digest else {}),
        **({"profile_context": profile_context} if profile_context else {}),
    }


def restore_performance_report(row):
    """Restore only the bounded, non-identifying measurement schema."""
    if not isinstance(row, dict):
        return None

    def number(value):
        if type(value) not in (int, float) or not isfinite(value) or value < 0:
            raise ValueError("Invalid performance measurement")
        return value

    try:
        started = datetime.fromisoformat(row["started_at"])
        finished = datetime.fromisoformat(row["finished_at"])
        address = row["controller_address"]
        changeset = row["changeset"]
        keep_connected = row["keep_connected"]
        reason = row["reason"]
        if (
            started.tzinfo is None
            or finished.tzinfo is None
            or finished < started
            or type(address) is not int
            or not 0 <= address <= 0xFFFF
            or type(changeset) is not int
            or type(keep_connected) is not bool
            or (reason is not None and reason not in PERFORMANCE_STOP_REASONS)
            or not isinstance(row["samples"], list)
            or len(row["samples"]) > 4 * PERFORMANCE_REPEATS
        ):
            return None
        samples = []
        for sample in row["samples"]:
            status = sample["status"]
            requested = number(sample["requested"])
            verified = number(sample["verified"])
            if (
                (status != "passed" and status not in PERFORMANCE_STOP_REASONS)
                or type(requested) is not int
                or type(verified) is not int
                or not 1 <= requested <= BATCH_SIZE
                or verified > requested
                or (status == "passed" and verified != requested)
            ):
                return None
            timing = sample.get("timing")
            if timing is not None:
                if (
                    not isinstance(timing, dict)
                    or (
                        "http_context" in timing
                        and (
                            not isinstance(timing["http_context"], str)
                            or not re.fullmatch(r"[0-9a-f]{64}", timing["http_context"])
                        )
                    )
                    or not 0 <= number(timing["candidate"]) <= 5
                    or number(timing["actual_gap"]) < timing["candidate"]
                    or type(timing.get("probe_gap_applied", True)) is not bool
                    or type(timing.get("margin_confirmed", False)) is not bool
                    or (
                        "renewal_basis" in timing
                        and (
                            timing["renewal_basis"]
                            not in ("adjacent_grants", "quiet_after_probe")
                            or timing.get("renewal_revision") is None
                        )
                    )
                    or (
                        timing.get("renewal_revision") is not None
                        and (
                            type(timing["renewal_revision"]) is not int
                            or timing["renewal_revision"] <= 0
                        )
                    )
                ):
                    return None
                timing = {
                    "candidate": timing["candidate"],
                    "actual_gap": timing["actual_gap"],
                    **(
                        {"probe_gap_applied": timing["probe_gap_applied"]}
                        if "probe_gap_applied" in timing
                        else {}
                    ),
                    **(
                        {
                            "http_context": timing["http_context"],
                            "renewal_revision": timing.get("renewal_revision"),
                        }
                        if "http_context" in timing
                        else {}
                    ),
                    "margin_confirmed": timing.get("margin_confirmed", False),
                    **(
                        {"renewal_basis": timing["renewal_basis"]}
                        if "renewal_basis" in timing
                        else {}
                    ),
                }
            samples.append(
                {
                    **({"timing": timing} if timing else {}),
                    "requested": requested,
                    "verified": verified,
                    "status": status,
                    "elapsed_seconds": number(sample["elapsed_seconds"]),
                    **(
                        {"occupied_seconds": number(sample["occupied_seconds"])}
                        if "occupied_seconds" in sample
                        else {}
                    ),
                    "http_current_before": number(sample["http_current_before"]),
                    "http_current_after": number(sample["http_current_after"]),
                    "http_stale_before": number(sample["http_stale_before"]),
                    "http_stale_after": number(sample["http_stale_after"]),
                    **{key: number(sample[key]) for key in PERFORMANCE_COUNTERS},
                    "phase_seconds": {
                        phase: number(sample["phase_seconds"][phase])
                        for phase in PERFORMANCE_PHASES
                        if phase in sample["phase_seconds"]
                    },
                }
            )
        version = row.get("release_version")
        if not isinstance(version, str) or not re.fullmatch(
            r"[0-9]{1,5}(\.[0-9]{1,5}){0,4}", version
        ):
            version = None
        workload_digest = row.get("workload_digest")
        if not isinstance(workload_digest, str) or not re.fullmatch(
            r"[0-9a-f]{64}", workload_digest
        ):
            workload_digest = None
        profile_context = row.get("profile_context")
        if not isinstance(profile_context, str) or not re.fullmatch(
            r"[0-9a-f]{64}", profile_context
        ):
            profile_context = None
        return performance_report(
            started,
            finished,
            address,
            changeset,
            keep_connected,
            samples,
            reason,
            version,
            workload_digest,
            profile_context,
        )
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


@dataclass
class VBusPerformanceTest:
    """Bounded test state; the existing coordinator owns all grant scheduling."""

    periodic: bool = False
    keep_connected: bool = True
    maximum_load: int = 0
    release_version: str | None = None
    gateway_revision: tuple = ()
    requested: bool = False
    request_generation: int = field(default=0, init=False, repr=False)
    started_at: datetime | None = None
    identity: tuple | None = None
    active_profile_context: str | None = None
    parameters: tuple = ()
    samples: list = field(default_factory=list)
    latest: dict | None = None
    previous: dict | None = None
    wait_reason: str | None = None
    commissioning_status: str = "not_started"
    commissioning_retry_used: bool = False
    live_timing_context: str | None = None
    reconciled_rejection: str | None = None
    rejected_reports: set = field(default_factory=set)
    verified_reports: list = field(default_factory=list)
    retry_probe_gap: float | None = None
    retry_probe_context: str | None = None
    confirming_probe_gap: float | None = None
    recovery_at: datetime | None = None
    recurrence: timedelta = PERFORMANCE_PERIOD

    def reconcile_live_context(self, snapshot, rejected, now):
        """Recommission a positively changed VBus owner/layout or rejected profile."""
        context = self.profile_context(snapshot.controller, snapshot.changeset)
        if not context:
            return
        changed = self.live_timing_context != context and (
            self.live_timing_context is not None
            or self.commissioning_status == "insufficient_timing_evidence"
        )
        self.live_timing_context = context
        new_rejection = rejected is not None and rejected != self.reconciled_rejection
        if new_rejection:
            self.reconciled_rejection = rejected
        if changed or new_rejection:
            if self.active:
                self.finish("context_changed" if changed else "transport_fault", now)
            if changed:
                self.recovery_at = None
            elif self.recovery_at is not None:
                # A rejection from the failed attempt must not bypass backoff.
                return
            if changed or self.retry_probe_context != context:
                self.clear_probe_retry()
            self.commissioning_retry_used = False
            if self.commissioning_status != "not_started":
                self.commissioning_status = "deferred"
            self.request()

    def prepare_warm_verification(self, snapshot, timing):
        """Recheck the retained measured gap on the same live VBus owner."""
        gap = timing.get("background_gap_seconds")
        context = self.profile_context(snapshot.controller, snapshot.changeset)
        if not timing.get("report") or gap is None or not context:
            return False
        self.retry_probe_context = context
        self.retry_probe_gap = self.confirming_probe_gap = gap
        return True

    def resolve_commissioning(self, timing, now=None):
        """Separate a completed workload from a verified applied VBus profile."""
        if self.commissioning_status not in ("running", "deferred"):
            return
        if not self.latest or self.latest["status"] != "complete":
            self.commissioning_status = "deferred"
            return
        if timing.get("report") == self.latest["finished_at"]:
            self.commissioning_status = "profile_verified"
        elif self.requested:
            # A measured nonzero margin still needs its own confirmation.
            self.commissioning_status = "deferred"
        elif not self.commissioning_retry_used:
            # An interrupted workload may have too few adjacent grants.
            # One further workload can use ordinary VBus scheduling.
            self.commissioning_retry_used = True
            self.request()
            self.commissioning_status = "deferred"
        else:
            self.commissioning_status = (
                "retained_profile"
                if timing.get("report")
                else "insufficient_timing_evidence"
            )
            self.defer_recovery(now or datetime.now(UTC))

    def defer_recovery(self, now):
        """Retry an unfinished calibration after the existing recovery backoff."""
        self.requested = False
        self.recovery_at = now + timedelta(minutes=5)

    def _timing_sample(self, sample):
        timing = sample.get("timing")
        if (
            verified_performance_sample(sample)
            and timing
            and isinstance(timing, dict)
            and sample.get("occupied_seconds", 0) > 0
            and timing.get("probe_gap_applied", True) is True
            and (
                sample["reused_connections"] == 1
                if self.keep_connected
                else sample["tcp_connections"] == 1
            )
            and (
                timing["candidate"]
                <= timing["actual_gap"]
                <= timing["candidate"] + max(0.25, timing["candidate"] * 0.15)
            )
        ):
            return timing
        return None

    def peek_probe_candidate(self, snapshot, minimum, idle_limit):
        """Describe the current trial without changing retry evidence."""
        context = self.profile_context(snapshot.controller, snapshot.changeset)
        if not context:
            return None
        retry = self.retry_probe_gap if context == self.retry_probe_context else None
        candidate = max(minimum, retry or 0)
        return candidate if candidate < min(5, idle_limit) else None

    def probe_candidate(self, snapshot, minimum, idle_limit):
        """Begin at zero; only a measured timing fault widens the trial."""
        context = self.profile_context(snapshot.controller, snapshot.changeset)
        if context and context != self.retry_probe_context:
            self.clear_probe_retry()
        return self.peek_probe_candidate(snapshot, minimum, idle_limit)

    def retry_after_timing_fault(self, snapshot, candidate, now=None):
        """Queue one larger trial after ordinary fault recovery, never a write retry."""
        following = next(
            (gap for gap in (0.05, 0.1, 0.25, 0.5, 1, 1.5, 2, 3) if gap > candidate),
            None,
        )
        self.confirming_probe_gap = None
        self.retry_probe_gap = following
        self.retry_probe_context = self.profile_context(
            snapshot.controller, snapshot.changeset
        )
        if following is not None:
            self.request()
        else:
            # No immediate generic retry or restart at zero. Recheck the
            # last tested spacing only after the recovery deadline and
            # ordinary transport/control admission.
            self.retry_probe_gap = candidate
            self.commissioning_status = "insufficient_timing_evidence"
            self.defer_recovery(now or datetime.now(UTC))

    def clear_probe_retry(self):
        self.retry_probe_gap = self.retry_probe_context = None
        self.confirming_probe_gap = None

    def margin_confirmed(self, candidate):
        return candidate == 0 or candidate == self.confirming_probe_gap

    def prepare_margin_confirmation(self, snapshot, candidate, idle_limit):
        """A nonzero candidate is evidence only until the margin is tested."""
        if candidate is None or self.margin_confirmed(candidate):
            return False
        report = self.latest
        if not self._compatible_report(snapshot.controller, snapshot.changeset, report):
            return False
        profile = self._verified_transport_profile(
            report, 0, idle_limit, require_margin=False
        )
        if not profile or profile["gap"] != candidate:
            return False
        margin = ceil(candidate * 1150) / 1000
        if not candidate < margin < min(5, idle_limit):
            return False
        self.retry_probe_context = self.profile_context(
            snapshot.controller, snapshot.changeset
        )
        self.retry_probe_gap = self.confirming_probe_gap = margin
        self.request()
        return True

    def profile_context(self, controller, changeset):
        """Bind measured settings to the exact installation and transport."""
        if (
            controller is None
            or changeset is None
            or not getattr(controller, "serial", None)
            or not getattr(controller, "source", None)
        ):
            return None
        encoded = json.dumps(
            (
                controller.serial,
                controller.channel,
                controller.address,
                controller.source,
                changeset,
                self.keep_connected,
                self.maximum_load,
                self.gateway_revision,
            ),
            separators=(",", ":"),
        )
        return hashlib.sha256(encoded.encode()).hexdigest()

    def _timing_reports(self):
        """Retain at most two previously accepted timing reports across failed probes."""
        seen = set()
        for row in (self.latest, *self.verified_reports, self.previous):
            if (
                row
                and row["finished_at"] not in seen
                and row["finished_at"] not in self.rejected_reports
            ):
                seen.add(row["finished_at"])
                yield row

    def _prune_rejections(self):
        self.verified_reports = [
            row
            for row in self.verified_reports
            if row["finished_at"] not in self.rejected_reports
        ]
        retained = {
            row["finished_at"]
            for row in (self.latest, self.previous, *self.verified_reports)
            if row
        }
        self.rejected_reports.intersection_update(retained)

    def reject_timing(self, report):
        """Reject a failed measured profile without losing its working predecessor."""
        if not isinstance(report, str):
            return
        self.rejected_reports.add(report)
        self._prune_rejections()

    def compatible_measurement(self, snapshot):
        """A completed measurement is reusable evidence, never authority."""
        return self._compatible_report(
            snapshot.controller, snapshot.changeset, self.latest
        )

    def _compatible_report(self, controller, changeset, row):
        context = self.profile_context(controller, changeset)
        return bool(
            row
            and row["finished_at"] not in self.rejected_reports
            and row["status"] == "complete"
            and row["maximum_verified_batch"] > 0
            and all(verified_performance_sample(sample) for sample in row["samples"])
            and row.get("workload_digest")
            and context
            and row.get("profile_context") == context
            and row["controller_address"] == controller.address
            and row["changeset"] == changeset
            and row["keep_connected"] == self.keep_connected
        )

    def measured_capture_batch(self, controller, changeset):
        """Report the scalar workload's shortest grant near its measured peak rate."""
        report = next(
            (
                row
                for row in self._timing_reports()
                if self._compatible_report(controller, changeset, row)
            ),
            None,
        )
        if report is None:
            return None
        rates = {}
        for size in {sample["requested"] for sample in report["samples"]}:
            samples = [
                sample for sample in report["samples"] if sample["requested"] == size
            ]
            if len(samples) != PERFORMANCE_REPEATS or not all(
                verified_performance_sample(sample) for sample in samples
            ):
                continue
            if 1 <= size <= BATCH_SIZE:
                rates[size] = (
                    size
                    * len(samples)
                    / sum(sample["elapsed_seconds"] for sample in samples)
                )
        if not rates:
            return None
        threshold = max(rates.values()) * 0.9
        return min(size for size, rate in rates.items() if rate >= threshold)

    def measured_transport_profile(self, snapshot, minimum, idle_limit):
        """Use repeated verified VBus grant spacing and positive occupancy."""
        for report in self._timing_reports():
            if not self._compatible_report(
                snapshot.controller, snapshot.changeset, report
            ):
                continue
            profile = self._verified_transport_profile(report, minimum, idle_limit)
            if profile:
                if not any(
                    row["finished_at"] == report["finished_at"]
                    for row in self.verified_reports
                ):
                    self.verified_reports = [report, *self.verified_reports][:2]
                    self._prune_rejections()
                return profile
        return None

    def _verified_transport_profile(
        self, report, minimum, idle_limit, *, require_margin=True
    ):
        for gap in sorted(
            {
                sample["timing"]["candidate"]
                for sample in report["samples"]
                if "timing" in sample
            }
        ):
            if not minimum <= gap < min(5, idle_limit):
                continue
            verified = [
                sample
                for sample in report["samples"]
                if (timing := self._timing_sample(sample))
                and timing["candidate"] == gap
                and (not require_margin or gap == 0 or timing.get("margin_confirmed"))
            ]
            if len(verified) < PERFORMANCE_REPEATS:
                continue
            idle = min(idle_limit, 10)
            reused = [sample for sample in verified if sample["reused_connections"]]
            if self.keep_connected and len(reused) >= PERFORMANCE_REPEATS:
                idle = min(
                    idle_limit,
                    max(2, ceil(1.15 * max(s["timing"]["actual_gap"] for s in reused))),
                )
            if gap < idle <= 10:
                # Retain this workload's observed occupancy as diagnostic
                # evidence, not a capacity ceiling for other workloads.
                occupied = sum(sample.get("occupied_seconds", 0) for sample in verified)
                observation = sum(
                    sample["elapsed_seconds"] + sample["timing"]["actual_gap"]
                    for sample in verified
                )
                load_fraction = (
                    min(1.0, occupied / observation)
                    if occupied > 0
                    and observation > 0
                    and all("occupied_seconds" in sample for sample in verified)
                    else None
                )
                return {
                    "load_fraction": load_fraction,
                    "report": report["finished_at"],
                    "gap": gap,
                    "idle": idle,
                    "verified_grants": len(verified),
                }
        return None

    @property
    def active(self):
        return self.started_at is not None

    @property
    def status(self):
        if self.active:
            return "running"
        if self.due(datetime.now(UTC)):
            return "queued"
        return "idle"

    def next_due(self):
        if self.active or self.requested:
            return None
        if self.recovery_at is not None:
            return self.recovery_at
        if self.periodic and self.latest:
            return datetime.fromisoformat(self.latest["finished_at"]) + self.recurrence
        return None

    def due(self, now):
        deadline = self.next_due()
        return (
            self.active
            or self.requested
            or (
                (self.periodic or self.recovery_at is not None)
                and (deadline is None or now >= deadline)
            )
        )

    def request(self):
        if not self.active:
            if not self.requested:
                self.request_generation += 1
            self.recovery_at = None
            self.requested = True

    def request_recalibration(self):
        """Start a fresh manual calibration, not another concurrent workload."""
        if self.active or self.requested:
            return
        self.commissioning_retry_used = False
        self.clear_probe_retry()
        self.commissioning_status = "deferred"
        self.request()

    @staticmethod
    def workload_digest(controller, parameters):
        workload = json.dumps([controller.channel, parameters], separators=(",", ":"))
        return hashlib.sha256(workload.encode()).hexdigest()

    def recovery_workload(self, controller, context, current):
        """Remeasure a smaller passed stage, never apply a stopped report."""
        workload = current[:BATCH_SIZE]
        report = self.latest
        if (
            self.recovery_at is None
            or self.requested
            or not report
            or not context
            or report.get("profile_context") != context
            or report["reason"] != "http_coverage_degraded"
            or not report["samples"]
        ):
            return workload
        verified = report["maximum_verified_batch"]
        failed = report["samples"][-1]
        if (
            0 < verified < failed["requested"] <= len(workload)
            and failed["status"] == "http_coverage_degraded"
            and any(
                self.workload_digest(controller, workload[:size])
                == report.get("workload_digest")
                for size in range(failed["requested"], len(workload) + 1)
            )
        ):
            return workload[:verified]
        return workload

    def stages(self):
        return sorted(
            {min(size, len(self.parameters)) for size in (1, 4, 8, BATCH_SIZE)}
        )

    @property
    def workload_complete(self):
        return self.active and len(self.samples) == (
            len(self.stages()) * PERFORMANCE_REPEATS
        )

    def peek_plan(self, snapshot, inventory, now):
        """Describe the exact next probe without consuming calibration state."""
        current = performance_parameters(snapshot, inventory)
        identity = (snapshot.controller, snapshot.changeset)
        context = self.profile_context(*identity)
        if self.active:
            if (
                self.identity != identity
                or self.active_profile_context != context
                or not set(self.parameters) <= set(current)
                or self.workload_complete
            ):
                return {}
            size = self.stages()[len(self.samples) // PERFORMANCE_REPEATS]
            return dict(self.parameters[:size])
        if not self.due(now) or not current:
            return {}
        workload = self.recovery_workload(snapshot.controller, context, current)
        return dict(workload[:1])

    def plan(self, snapshot, inventory, now):
        """One cumulative, repeatable batch, never an unverified parameter scan."""
        current = performance_parameters(snapshot, inventory)
        identity = (snapshot.controller, snapshot.changeset)
        context = self.profile_context(*identity)
        if self.active:
            if (
                self.identity != identity
                or self.active_profile_context != context
                or not set(self.parameters) <= set(current)
            ):
                _LOGGER.debug(
                    "VBus benchmark context changed: owner=%s transport=%s "
                    "missing_parameters=%d",
                    self.identity != identity,
                    self.active_profile_context != context,
                    len(set(self.parameters) - set(current)),
                )
                self.finish("context_changed", now)
                self.clear_probe_retry()
                self.request()
                return {}
        else:
            if not self.due(now):
                return {}
            if not current:
                self.wait_reason = "no_verified_parameters"
                return {}
            if not self.requested:
                # A new attempt has its own bounded retry budget. Retain
                # spacing evidence only for delayed recovery on this owner.
                self.commissioning_retry_used = False
                if self.recovery_at is None or self.retry_probe_context != context:
                    self.clear_probe_retry()
                self.commissioning_status = "running"
            # Select before consuming the existing recovery deadline.
            # Growing inventory must not invalidate still-current members.
            self.parameters = self.recovery_workload(
                snapshot.controller, context, current
            )
            self.recovery_at = None
            self.started_at = now
            self.identity = identity
            self.active_profile_context = context
            self.samples = []
            self.requested = False
        self.wait_reason = None
        if self.workload_complete:
            return {}
        size = self.stages()[len(self.samples) // PERFORMANCE_REPEATS]
        return dict(self.parameters[:size])

    def record(
        self,
        names,
        observations,
        before,
        after,
        elapsed,
        http_before,
        http_after,
        reason=None,
        *,
        timing=None,
    ):
        """Attribute only the grant performed under the shared transport lock."""
        verified = sum(
            row.status == "read" and row.index == index and type(row.value) is int
            for name, index in names.items()
            if (row := observations.get(name)) is not None
        )
        counters = {
            key: after.get(key, 0) - before.get(key, 0) for key in PERFORMANCE_COUNTERS
        }
        if counters["release_failures"]:
            # The existing strict gate rejects both missed deadlines and
            # unconfirmed releases; report their distinct observed outcomes.
            reason = (
                "release_deadline_missed"
                if "release_unconfirmed_sessions" in after
                and after["release_unconfirmed_sessions"]
                == before.get("release_unconfirmed_sessions", 0)
                and after.get("release_deadline_misses", 0)
                > before.get("release_deadline_misses", 0)
                else "release_unconfirmed"
            )
        elif counters["failed_sessions"] or counters["sessions"] != 1:
            reason = reason or "transport_fault"
        elif counters["read_resync_attempts"]:
            reason = reason or "resync_required"
        elif verified != len(names):
            reason = reason or "read_refused"
        elif http_after[0] < http_before[0] or http_after[1] > http_before[1]:
            reason = reason or "http_coverage_degraded"
        phase_seconds = {}
        for phase in PERFORMANCE_PHASES:
            old = before.get("phase_timings", {}).get(phase, {})
            new = after.get("phase_timings", {}).get(phase, {})
            if new.get("count", 0) > old.get("count", 0):
                phase_seconds[phase] = round(
                    new["total_seconds"] - old.get("total_seconds", 0), 3
                )
        occupied = None
        if (
            "occupied_grant_seconds" in before
            and "occupied_grant_seconds" in after
            and after["occupied_grant_seconds"] >= before["occupied_grant_seconds"]
        ):
            occupied = round(
                after["occupied_grant_seconds"] - before["occupied_grant_seconds"], 6
            )
        self.samples.append(
            {
                "requested": len(names),
                "verified": verified,
                "status": reason or "passed",
                "elapsed_seconds": round(elapsed, 3),
                **({"occupied_seconds": occupied} if occupied is not None else {}),
                "http_current_before": http_before[0],
                "http_current_after": http_after[0],
                "http_stale_before": http_before[1],
                "http_stale_after": http_after[1],
                **counters,
                "phase_seconds": phase_seconds,
                **({"timing": timing} if timing else {}),
            }
        )
        if reason or self.workload_complete:
            self.finish(reason, datetime.now(UTC))

    def finish(self, reason, now):
        self.wait_reason = reason
        if not self.active:
            return
        controller, changeset = self.identity
        workload_digest = self.workload_digest(controller, self.parameters)
        self.previous = self.latest
        self.latest = performance_report(
            self.started_at,
            now,
            controller.address,
            changeset,
            self.keep_connected,
            self.samples,
            reason,
            self.release_version,
            workload_digest,
            self.active_profile_context,
        )
        self.started_at = self.identity = self.active_profile_context = None
        self.parameters = ()
        self.samples = []
        if reason and self.commissioning_status == "running":
            self.commissioning_status = "deferred"
        if reason == "manual_override":
            # Manual control keeps priority; the coordinator admits another
            # fresh workload only after all known relays return to Auto.
            self.commissioning_status = "deferred"
            self.request()
        elif reason in ("http_coverage_degraded", "parameter_access_error"):
            # Protect independent HTTP renewal and let parameter access
            # recover before another optional read-only workload.
            self.commissioning_status = "deferred"
            self.defer_recovery(now)
        elif (self.periodic or self.commissioning_status == "deferred") and reason in (
            "transport_fault",
            "release_unconfirmed",
            "release_deadline_missed",
            "resync_required",
            "http_not_current",
            "http_renewal_timeout",
        ):
            # One immediate generic retry; further generic attempts use
            # delayed recovery, even when recurring calibration is disabled.
            # The separately bounded spacing ladder may still widen.
            if not self.commissioning_retry_used:
                self.commissioning_retry_used = True
                self.request()
            else:
                self.defer_recovery(now)
        self._prune_rejections()

    def checkpoint(self, serial):
        context = (
            self.latest.get("profile_context")
            if self.recovery_at and self.latest
            else None
        )
        return {
            "serial": serial,
            "latest": self.latest,
            "previous": self.previous,
            "rejected_reports": sorted(self.rejected_reports),
            "verified_reports": list(self.verified_reports),
            "recovery_at": self.recovery_at.isoformat() if self.recovery_at else None,
            "recovery_gap": (
                self.retry_probe_gap
                if context and self.retry_probe_context == context
                else None
            ),
            "recovery_context": context,
            "recovery_status": self.commissioning_status if self.recovery_at else None,
        }

    def restore(self, stored, serial):
        if isinstance(stored, dict) and stored.get("serial") == serial:
            self.latest = restore_performance_report(stored.get("latest"))
            self.previous = restore_performance_report(stored.get("previous"))
            verified = stored.get("verified_reports")
            if isinstance(verified, list):
                self.verified_reports = [
                    row
                    for raw in verified[:2]
                    if (row := restore_performance_report(raw)) is not None
                ]
            rejected = stored.get("rejected_reports")
            if isinstance(rejected, list):
                self.rejected_reports = {
                    value for value in rejected[:4] if isinstance(value, str)
                }
            # Read the earlier draft checkpoint without retaining two owners.
            legacy_rejection = stored.get("rejected_timing")
            if isinstance(legacy_rejection, str):
                self.rejected_reports.add(legacy_rejection)
            self._prune_rejections()
            # This is pending read-only work, never verified timing authority.
            # Restore only a deadline tied to the exact measured owner.
            context = stored.get("recovery_context")
            gap = stored.get("recovery_gap")
            if (
                self.latest
                and context
                and context == self.latest.get("profile_context")
                and (
                    gap is None
                    or (type(gap) in (int, float) and isfinite(gap) and 0 <= gap < 5)
                )
            ):
                try:
                    deadline = datetime.fromisoformat(stored["recovery_at"])
                    finished = datetime.fromisoformat(self.latest["finished_at"])
                    if deadline.tzinfo is not None and deadline >= finished:
                        self.recovery_at = deadline
                        self.live_timing_context = self.retry_probe_context = context
                        self.retry_probe_gap = gap
                        status = stored.get("recovery_status")
                        self.commissioning_status = (
                            status
                            if status
                            in (
                                "deferred",
                                "retained_profile",
                                "insufficient_timing_evidence",
                            )
                            else "deferred"
                        )
                except (KeyError, TypeError, ValueError):
                    pass

    def report(self):
        due = self.next_due()
        context_keys = (
            "controller_address",
            "changeset",
            "keep_connected",
            "workload_digest",
        )
        if not self.latest or not self.previous:
            comparison_status = "no_previous_report"
        elif not all(
            row.get("workload_digest") for row in (self.latest, self.previous)
        ):
            comparison_status = "workload_not_recorded"
        elif all(self.latest[key] == self.previous[key] for key in context_keys):
            comparison_status = "comparable"
        else:
            comparison_status = "context_changed"
        return {
            "periodic": self.periodic,
            "commissioning_status": self.commissioning_status,
            "status": self.status,
            "wait_reason": self.wait_reason,
            "next_due": due.isoformat() if due else None,
            "active_samples": list(self.samples),
            "latest": self.latest,
            "previous": self.previous,
            "retained_verified_timing": [
                row["finished_at"] for row in self.verified_reports
            ],
            "rejected_timing": sorted(self.rejected_reports),
            "comparable": comparison_status == "comparable",
            "comparison_status": comparison_status,
        }


class CheckpointError(ValueError):
    """A fixed, safe checkpoint rejection category."""

    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


@dataclass
class ConfigurationCapture:
    """One bounded, resumable capture and its comparison baseline."""

    catalog: object
    controller: object
    changeset: int = BX_PLUS_CHANGESET
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    status: str = "running"
    finished_at: str | None = None
    base_finished_at: str | None = None
    error: str | None = None
    results: dict = field(default_factory=dict)
    offset: int = 0
    retry_count: int = 0
    consecutive_failures: int = 0
    retry_in_seconds: int | None = None
    last_failure: dict | None = None
    # Ephemeral result of actual admission, not checkpoint state or a retry.
    grant_wait_reason: str | None = None
    # Derived during restore only; not a second persisted lifecycle flag.
    extension_pending: bool = False

    @property
    def authentication_blocked(self):
        """Await independently recovered access, never retry rejected credentials."""
        return (
            self.status == "incomplete"
            and ERROR_CODES.get(self.error) == "authentication"
        )

    @property
    def sensitive_indices(self):
        return self.catalog.sensitive_indices

    @cached_property
    def base_candidates(self):
        """Retain the exact pre-existing candidate order for checkpoint parity."""

        def priority(definition):
            name = definition.name
            if name == "Schema":
                return 0
            if name.startswith(("Modul1_", "Modul2_")):
                return 1
            if name.startswith("Relais_") and name.endswith(
                ("_Handbetrieb", "_ODrehzahl")
            ):
                return 2
            if name.startswith("Error_Modul"):
                return 3
            if definition.storage == "persistent":
                return 4
            if definition.storage == "unspecified":
                return 5
            return 6

        return tuple(
            sorted(
                (
                    d
                    for d in self.catalog.definitions
                    if d.excluded is None
                    and not is_sensitive(d)
                    and d.index not in self.sensitive_indices
                ),
                key=priority,
            )
        )

    @cached_property
    def candidates(self):
        """Append verified read-only compound parents after legacy coverage."""
        safe_children = {d.metadata.get("compound_ref") for d in self.base_candidates}
        parents = tuple(
            d
            for d in self.catalog.definitions
            if d.excluded == "non_value_definition"
            and d.metadata.get("compound_parent_read_candidate") is True
            and d.name in safe_children
            and not is_sensitive(d)
            and d.index not in self.sensitive_indices
        )
        return self.base_candidates + parents

    @property
    def progress_percent(self):
        """Committed coverage, not the percentage of readable values."""
        if self.status == "complete":
            return 100
        total = len(self.candidates)
        return min(99.99, round(100 * self.offset / total, 2)) if total else 0

    def summary(self):
        """Shared cached progress projection, without full metadata serialization."""
        total = len(self.candidates)
        counts = {}
        for result in self.results.values():
            counts[result.status] = counts.get(result.status, 0) + 1
        return {
            "scanned_count": self.offset,
            "candidate_count": total,
            "progress_percent": self.progress_percent,
            "read_count": counts.get("read", 0),
            "not_resolved_count": counts.get("not_resolved", 0),
            "other_unread_count": self.offset
            - counts.get("read", 0)
            - counts.get("not_resolved", 0),
            "remaining_count": total - self.offset,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "retry_count": self.retry_count,
            "consecutive_failures": self.consecutive_failures,
            "retry_in_seconds": self.retry_in_seconds,
            "last_failure": self.last_failure,
            "grant_wait_reason": self.grant_wait_reason,
        }

    def identity_digest(self):
        identity = self.controller
        data = (identity.channel, identity.address, identity.source, identity.serial)
        return hashlib.sha256(json.dumps(data).encode()).hexdigest()

    def checkpoint(self):
        """Keep observations only; reconstruct trusted metadata from the catalogue."""
        error = self.error
        if error and error not in ERROR_CODES:
            error = "parameter_error"
        return {
            "identity": self.identity_digest(),
            "catalog_digest": self.catalog.digest,
            "changeset": self.changeset,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "base_finished_at": self.base_finished_at,
            "offset": self.offset,
            "retry_count": self.retry_count,
            "consecutive_failures": self.consecutive_failures,
            "error": error,
            "last_failure": self.last_failure,
            "packed_words": {
                name: list(observation.packed_words)
                for name, observation in self.results.items()
                if observation.packed_words
            },
            "observations": [
                [
                    d.name,
                    self.results[d.name].index,
                    self.results[d.name].value,
                    self.results[d.name].status,
                ]
                for d in self.candidates[: self.offset]
            ],
        }

    def storage_checkpoint(self):
        """Keep the legacy prefix readable by 1.2.15 after rollback."""
        full = self.checkpoint()
        base_count = len(self.base_candidates)
        if (
            len(self.candidates) == base_count
            or self.offset < base_count
            or not self.base_finished_at
        ):
            return full
        extension = {**full, "observations": full["observations"][base_count:]}
        return {
            **full,
            "status": "complete",
            "finished_at": self.base_finished_at,
            "offset": base_count,
            "observations": full["observations"][:base_count],
            "error": None,
            "consecutive_failures": 0,
            "last_failure": None,
            "extension": extension,
        }

    @classmethod
    def restore(cls, data, catalog, controller, changeset):
        """Reject stale, corrupt or incompatible checkpoints, never use for writes."""
        capture = cls(catalog, controller, changeset)
        if data["changeset"] != changeset:
            raise CheckpointError("changeset")
        if data["catalog_digest"] != catalog.digest:
            raise CheckpointError("catalogue_digest")
        if data["identity"] != capture.identity_digest():
            raise CheckpointError("controller_identity")
        if "extension" in data:
            extension = data["extension"]
            base_count = len(capture.base_candidates)
            if (
                not isinstance(extension, dict)
                or data["status"] != "complete"
                or data["offset"] != base_count
                or len(data["observations"]) != base_count
                or any(
                    extension.get(key) != data[key]
                    for key in ("identity", "catalog_digest", "changeset", "started_at")
                )
                or extension.get("base_finished_at") != data["finished_at"]
            ):
                raise CheckpointError("extension")
            data = {
                **extension,
                "observations": data["observations"] + extension["observations"],
            }
        offset = data["offset"]
        rows = data["observations"]
        # Previous releases never attempted abstract compound parents.
        # A previously complete legacy prefix is now a paused, extendable
        # capture, not corrupt data or falsely complete expanded coverage.
        legacy_complete = (
            data["status"] == "complete"
            and offset == len(capture.base_candidates)
            and len(capture.candidates) > offset
        )
        if (
            type(offset) is not int
            or not 0 <= offset <= len(capture.candidates)
            or len(rows) != offset
            or data["status"]
            not in ("running", "recovering", "paused", "incomplete", "complete")
            or (
                not legacy_complete
                and (data["status"] == "complete")
                != (offset == len(capture.candidates))
            )
            or type(data["retry_count"]) is not int
            or data["retry_count"] < 0
        ):
            raise CheckpointError("coverage")
        for definition, row in zip(capture.candidates[:offset], rows, strict=True):
            name, index, value, status = row
            if name != definition.name or status not in (
                "read",
                "not_resolved",
                "read_refused",
                "layout_mismatch",
            ):
                raise CheckpointError("observation")
            if status == "read":
                if (
                    index != definition.index
                    or type(value) is not int
                    or not -(2**31) <= value < 2**31
                    or index in capture.sensitive_indices
                ):
                    raise CheckpointError("value")
            elif value is not None:
                raise CheckpointError("unread_value")
            if index is not None and (type(index) is not int or not 0 < index <= 65535):
                raise CheckpointError("index")
            if status == "not_resolved" and index is not None:
                raise CheckpointError("unresolved_index")
            capture.results[name] = ParameterObservation(index, value, status)
        packed_words = data.get("packed_words", {})
        if not isinstance(packed_words, dict):
            raise CheckpointError("packed_format")
        for name, words in packed_words.items():
            observation = capture.results.get(name)
            if (
                name not in capture.packed_days
                or observation is None
                or observation.status != "read"
                or not isinstance(words, list)
                or not 2 <= len(words) <= 3
                or words[0] != observation.value
                or type(words[0]) is not int
                or any(
                    word is not None
                    and (type(word) is not int or not -(2**31) <= word < 2**31)
                    for word in words
                )
                or (len(words) == 2 and words[-1] is not None)
            ):
                raise CheckpointError("packed_value")
            capture.results[name] = ParameterObservation(
                observation.index, observation.value, observation.status, tuple(words)
            )
        for key in ("started_at", "finished_at"):
            value = data[key]
            if value is not None and datetime.fromisoformat(value).tzinfo is None:
                raise CheckpointError("timestamp")
            setattr(capture, key, value)
        if not capture.started_at or (
            data["status"] == "complete" and not capture.finished_at
        ):
            raise CheckpointError("timestamp_missing")
        base_finished_at = data.get("base_finished_at")
        if legacy_complete:
            base_finished_at = capture.finished_at
        if base_finished_at is not None and (
            offset < len(capture.base_candidates)
            or datetime.fromisoformat(base_finished_at).tzinfo is None
        ):
            raise CheckpointError("prefix_timestamp")
        capture.base_finished_at = base_finished_at
        capture.offset = offset
        capture.retry_count = data["retry_count"]
        consecutive = data.get("consecutive_failures", 0)
        error = data.get("error")
        if (
            type(consecutive) is not int
            or not 0 <= consecutive <= capture.retry_count + 1
            or (error is not None and error not in ERROR_CODES)
        ):
            raise CheckpointError("error_metadata")
        capture.consecutive_failures = consecutive
        capture.error = error
        failure = data.get("last_failure")
        if failure is not None:
            # Never restore arbitrary message/payload data into HA state.
            phase = failure["phase"]
            command = failure["command"]
            index = failure["reference_index"]
            batch_offset = failure["batch_offset"]
            timestamp = failure["observed_at"]
            if (
                phase
                not in (
                    "connect",
                    "handshake",
                    "acquire",
                    "send",
                    "response",
                    "receive",
                    "release",
                    "telemetry",
                    "availability",
                )
                or (
                    command is not None
                    and (
                        not isinstance(command, str)
                        or len(command) != 6
                        or not command.startswith("0x")
                        or not 0 <= int(command, 16) <= 65535
                    )
                )
                or (
                    index is not None
                    and (type(index) is not int or not 0 <= index <= 65535)
                )
                or index in capture.sensitive_indices
                or type(batch_offset) is not int
                or not 0 <= batch_offset <= offset
                or datetime.fromisoformat(timestamp).tzinfo is None
            ):
                raise CheckpointError("failure_metadata")
            capture.last_failure = {
                "phase": phase,
                "command": command,
                "reference_index": index,
                "batch_offset": batch_offset,
                "observed_at": timestamp,
            }
        capture.status = (
            data["status"]
            if not legacy_complete and data["status"] in ("complete", "incomplete")
            else "paused"
        )
        if legacy_complete:
            capture.finished_at = None
            capture.extension_pending = True
        return capture

    def weekly_day_shape(self, definition):
        """Use the inherited native declaration, never an inferred Blob size."""
        metadata = definition.metadata
        if metadata.get("size_unverified") or metadata.get("unresolved_base"):
            return None, None
        size = metadata.get("size_bytes")
        return (size, "rpt_declared") if type(size) is int else (None, None)

    @cached_property
    def packed_days(self):
        candidates = {definition.name for definition in self.base_candidates}
        return {
            name: flags
            for name, flags in self.catalog.packed_weekly_fields.items()
            if name in candidates and flags.keys() <= candidates
        }

    def next_batch(self):
        # The archive has a different workload from the scalar benchmark.
        # Keep its existing fixed grant bounds, independently of probe size.
        return next(self.planned_batches(), ())

    def planned_batches(self):
        """Yield the exact remaining archive batches without advancing capture."""
        offset = self.offset
        while offset < len(self.candidates):
            batch = self.candidates[offset : offset + BATCH_SIZE]
            # Extra subindex and allocation reads stay inside the existing
            # bounded bus scheduling windows, not one long secondary scan.
            for position, definition in enumerate(batch):
                if definition.name in self.packed_days:
                    batch = batch[:position] if position else batch[:4]
                    break
            yield tuple(batch)
            offset += len(batch)

    def apply(self, batch, observations):
        # Commit a batch only after every non-sensitive result is validated.
        updates = {}
        for definition in batch:
            if is_sensitive(definition) or definition.index in self.sensitive_indices:
                continue
            result = observations[definition.name]
            if result.index is not None and (
                result.index in self.sensitive_indices
                or result.index != definition.index
            ):
                result = ParameterObservation(result.index, None, "layout_mismatch")
            updates[definition.name] = result
        self.results.update(updates)
        self.offset += len(batch)
        if self.offset >= len(self.base_candidates) and not self.base_finished_at:
            self.base_finished_at = datetime.now(UTC).isoformat()
        if self.offset == len(self.candidates):
            self.status = "complete"
            self.finished_at = datetime.now(UTC).isoformat()

    def _observed_raw(self, definition):
        """Only exact, nonsensitive observations may feed derived views."""
        if definition is None:
            return None
        observed = self.results.get(definition.name)
        if (
            is_sensitive(definition)
            or definition.index in self.sensitive_indices
            or observed is None
            or observed.status != "read"
            or observed.index != definition.index
            or type(observed.value) is not int
        ):
            return None
        return observed.value

    def compound_parameters(self):
        """Consolidate temperature variants without guessing the write target."""
        definitions = self.catalog.by_name
        groups = {}
        for definition in self.base_candidates:
            parent = definition.metadata.get("compound_ref")
            if parent:
                groups.setdefault(parent, []).append(definition)
        selector = definitions.get("TemperatureHysteresisSelector")
        selected = self._observed_raw(selector)
        result = {}
        for name, children in groups.items():
            parent = definitions.get(name)
            if (
                parent is None
                or is_sensitive(parent)
                or parent.index in self.sensitive_indices
                or parent.metadata.get("compound_parent_read_candidate") is not True
            ):
                continue
            variants = {}
            for child in children:
                chain = child.metadata.get("type_chain", ())
                unit = next(
                    (
                        symbol
                        for type_id, symbol in (
                            ("TemperatureCelsius", "°C"),
                            ("TemperatureFahrenheit", "°F"),
                            ("HysteresisKelvin", "K"),
                            ("HysteresisRankine", "°R"),
                        )
                        if type_id in chain
                    ),
                    None,
                )
                if unit is None:
                    continue
                variants.setdefault(unit, []).append(child)
            if set(variants) not in ({"°C", "°F"}, {"K", "°R"}) or any(
                len(items) != 1 for items in variants.values()
            ):
                continue
            units = ("K", "°R") if "K" in variants else ("°C", "°F")
            active = variants[units[selected]][0] if selected in (0, 1) else None
            raw = self._observed_raw(active)
            parent_raw = self._observed_raw(parent)
            value = decoded_value(active, raw) if active else None
            evidence = (
                "selector_unknown"
                if active is None
                else "child_not_decoded"
                if value is None
                else "parent_not_observed"
                if parent_raw is None
                else "parent_matches_selected_child"
                if parent_raw == raw
                else "parent_encoding_unverified"
            )
            result[name] = {
                "selected_parameter": active.name if active else None,
                "unit": units[selected] if selected in (0, 1) else None,
                "value": value,
                "parent_reference_index": parent.index,
                "parent_raw_value": parent_raw,
                "selected_raw_value": raw,
                "selector_raw": selected,
                "evidence": evidence,
                "write_access": "not_verified",
            }
        return result

    def non_value_compound_parent_observations(self, definitions):
        """Avoid a second read when exact captured children cover an abstract parent."""
        parents = tuple(
            definition
            for definition in definitions
            if (
                definition.excluded == "non_value_definition"
                and definition.metadata.get("compound_parent_read_candidate") is True
                and self.catalog.by_name.get(definition.name) is definition
                and definition.name not in self.results
            )
        )
        if not parents:
            return {}
        compounds = self.compound_parameters()
        return {
            definition.name: ParameterObservation(None, None, "not_resolved")
            for definition in parents
            if (
                (row := compounds.get(definition.name)) is not None
                and row["evidence"] == "parent_not_observed"
            )
        }

    def weekly_program_evidence(self):
        """Inventory packed weekly programs without interpreting a scalar as a day.

        Native SET and both DLL builds establish the serialized day codec.
        Exact captured words establish decoded content, not current ownership
        or permission to write.
        """
        weeks = {}
        references = {}
        for definition in self.catalog.definitions:
            if is_sensitive(definition) or definition.index in self.sensitive_indices:
                continue
            chain = definition.metadata.get("type_chain", ())
            match = re.fullmatch(
                r"(Wsu[0-9]+)_Schaltuhr_Woche_Tag(Mo|Di|Mi|Do|Fr|Sa|So)_Daten",
                definition.name,
            )
            if match and "Blob" in chain:
                week = weeks.setdefault(match[1], {"days": {}})
                observed = self.results.get(definition.name)
                size, size_evidence = self.weekly_day_shape(definition)
                week["days"][match[2]] = {
                    "parameter": definition.name,
                    "reference_index": definition.index,
                    "size_bytes": size,
                    "size_evidence": size_evidence,
                    "observation": observed.status if observed else "not_scanned",
                    "scalar_observed": self._observed_raw(definition) is not None,
                    "observed_words": (
                        list(observed.packed_words)
                        if observed and self._observed_raw(definition) is not None
                        else []
                    ),
                    "payload_verified": False,
                }
            elif "WochenschaltuhrNr" in chain:
                value = self._observed_raw(definition)
                references[definition.name] = {
                    "reference_index": definition.index,
                    "reference": value,
                    "status": "observed" if value is not None else "unknown",
                }
        definitions = self.catalog.by_name
        native_codec = (
            self.controller.address == 0x7112
            and self.changeset == BX_PLUS_CHANGESET
            and self.catalog.matches(self.controller.address, self.changeset)
        )
        for name, week in weeks.items():
            allocated = self._observed_raw(definitions.get(f"{name}_Belegt"))
            initialized = self._observed_raw(
                definitions.get(f"{name}_Schaltuhr_Woche_Initialisiert")
            )
            week["allocated"] = bool(allocated) if allocated in (0, 1) else None
            week["initialized"] = bool(initialized) if initialized in (0, 1) else None
            week["catalogue_days"] = len(week["days"])
            slot = int(name[3:])
            base = 18401 + 13 * slot
            flags = (
                definitions.get(f"{name}_Belegt"),
                definitions.get(f"{name}_Schaltuhr_Woche_Initialisiert"),
            )
            if (
                native_codec
                and 1 <= slot <= 50
                and allocated == 1
                and initialized == 1
                and all(
                    flag is not None and flag.index == index
                    for flag, index in zip(flags, (base, base + 4), strict=True)
                )
            ):
                for label, day in week["days"].items():
                    words = day["observed_words"]
                    if (
                        day["size_bytes"] != 12
                        or day["reference_index"]
                        != base
                        + 5
                        + ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So").index(label)
                        or len(words) != 3
                        or any(type(word) is not int for word in words)
                    ):
                        continue
                    if not all(-(2**31) <= word < 2**31 for word in words):
                        continue
                    candidate = decode_native_day(struct.pack("<iii", *words))
                    if candidate is not None and encode_native_day(
                        candidate
                    ) == struct.pack("<iii", *words):
                        day["candidate_windows"] = candidate
                        day["candidate_encoding"] = "native_set_quarter_hour_pairs"
                        day["candidate_status"] = "wire_word_mapping_verified"
                        day["payload_verified"] = True
            verified_days = sum(
                day["payload_verified"] for day in week["days"].values()
            )
            week["schedule_status"] = (
                "reserved"
                if native_codec and slot == 0
                else "decoded_capture"
                if verified_days == 7
                else "partial_payload"
                if verified_days
                else "unallocated"
                if allocated == 0
                else "uninitialized"
                if allocated == 1 and initialized == 0
                else "payload_unverified"
                if allocated == 1 and initialized == 1
                else "unknown"
            )
        # A positive reference is a potential link, not an allocation or
        # exclusive owner authorization. Zero is never treated as a live link.
        for reference in references.values():
            raw = reference["reference"]
            if native_codec and type(raw) is int and 1 <= raw <= 50:
                program = f"Wsu{raw}"
                if program in weeks and weeks[program]["allocated"] is True:
                    reference["candidate_program"] = program
                    reference["reference_evidence"] = "native_set_slot_number"
        return {
            "value_semantics": "catalogue_and_capture_evidence_not_verified_live_schedule",
            "write_access": "not_verified",
            "programs": weeks,
            "references": references,
        }

    @cached_property
    def function_slots(self):
        """Index catalogue-defined slots and their members once per capture."""
        slots = dict(self.catalog.function_selectors)
        system = self.catalog.by_name.get("Solar_SystemId")
        if (
            self.catalog.matches(self.controller.address, self.changeset)
            and system
            and system.index == 3416
        ):
            for definition in self.catalog.definitions:
                match = SOLAR_DEDICATED.match(definition.name)
                if match and not is_sensitive(definition):
                    slots[match[1]] = (int(match[2]), "solar_dedicated", system)
        members = {name: [] for name in slots}
        for definition in self.catalog.definitions:
            # Prefer the most specific native slot, including its root.
            parts = definition.name.split("_")
            for end in range(len(parts), 0, -1):
                name = "_".join(parts[:end])
                if name in slots:
                    members[name].append(definition)
                    break
        return slots, members

    def function_context(self):
        """One catalogue-derived projection used by inventory and parameter rows.

        Menu membership and captured selectors establish context, not live
        writability. A mask or extraRef is retained as an unresolved condition
        until its vendor semantics are independently established.
        """
        definitions = self.catalog.by_name
        slots, members = self.function_slots
        functions = {}
        contexts = {}
        for name, (slot, family, selector) in slots.items():
            raw = self._observed_raw(selector)
            dedicated = family == "solar_dedicated"
            options = ordinal_options(selector)
            kind = name.split("_", 2)[2] if dedicated else options.get(raw)
            activity = self._observed_raw(definitions.get(f"{name}_Aktiviert_Modus"))
            status = (
                "topology_unverified"
                if dedicated
                else "unknown"
                if kind is None
                else "unused"
                if kind == "Frei"
                else "configured"
            )
            item = {
                "family": family,
                "slot": slot,
                "type_parameter": selector.name,
                "type_raw": raw,
                "type": kind,
                "status": status,
                "activity_raw": activity,
                "activity_mode": {
                    0: "disabled",
                    1: "enabled",
                    2: "switch_controlled",
                }.get(activity),
                "assignments": {},
            }
            if dedicated:
                # The system ID is transfer relevance evidence, not a type
                # ordinal or proof of installed hydraulic topology.
                item.pop("type_parameter")
                item.pop("type_raw")
                item["system_parameter"] = selector.name
                item["system_id_raw"] = raw
            typed_menus = {
                f"{name}_{option}" for option in options.values() if option != "Frei"
            }
            for definition in members[name]:
                if (
                    is_sensitive(definition)
                    or definition.index in self.sensitive_indices
                ):
                    continue
                parent = definitions.get(definition.metadata.get("compound_ref"))
                refs = definition.metadata.get("menu_refs", ())
                if not refs and parent and not is_sensitive(parent):
                    refs = parent.metadata.get("menu_refs", ())
                selected = []
                other = []
                common = []
                for ref in refs:
                    menu = ref.get("menu")
                    if menu in typed_menus:
                        (selected if menu == f"{name}_{kind}" else other).append(ref)
                    elif menu and (menu == name or menu.startswith(name + "_")):
                        common.append(ref)
                if dedicated:
                    applicability = "solar_topology_unverified"
                elif definition.name == selector.name:
                    applicability = "function_selector"
                elif status == "unknown":
                    applicability = "function_unknown"
                elif status == "unused":
                    applicability = "function_unused"
                elif activity == 0:
                    applicability = "function_disabled"
                elif selected:
                    applicability = (
                        "conditional_unverified"
                        if any(
                            ref.get("mask") or ref.get("maskVal") or ref.get("extraRef")
                            for ref in selected
                        )
                        else "selected_function_reference"
                    )
                elif other and not common:
                    applicability = "other_function_type"
                elif common:
                    applicability = "slot_menu_unverified"
                else:
                    applicability = "not_assessed"
                contexts[definition.name] = {
                    "function_slot": name,
                    "function_type": kind,
                    "applicability": applicability,
                }
                chain = definition.metadata.get("type_chain", ())
                reference_types = {
                    "AktorNr",
                    "RelaisNr",
                    "AusgangNr",
                    "SensorNr",
                    "SensorSchalterNr",
                    "SensorSchalterExtNr",
                    "SensorVolumenstromNr",
                    "SensorVolumenstromImpulsNr",
                    "RelaisOderAusgangAlleNr",
                }
                if (
                    (not dedicated and status != "configured")
                    or applicability
                    not in (
                        "selected_function_reference",
                        "conditional_unverified",
                        "slot_menu_unverified",
                        "solar_topology_unverified",
                    )
                    or not reference_types.intersection(chain)
                ):
                    continue
                value = self._observed_raw(definition)
                if value is None or value == 0:
                    continue
                item["assignments"][definition.name] = {
                    "reference": value,
                    "reference_type": chain[-1],
                    "applicability": applicability,
                }
            functions[name] = item
        return functions, contexts

    def native_functions(self):
        functions, _ = self.function_context()
        return {
            "value_semantics": "observations_during_capture_not_live_poll",
            "functions": functions,
        }

    def export(self, current):
        parameters = {}
        counts = {}
        definitions = self.catalog.by_name
        parent_names = {d.name for d in self.candidates[len(self.base_candidates) :]}
        functions, contexts = self.function_context()
        for definition in self.catalog.definitions:
            if is_sensitive(definition) or definition.index in self.sensitive_indices:
                counts["sensitive_redacted"] = counts.get("sensitive_redacted", 0) + 1
                continue
            observed = self.results.get(definition.name)
            status = (
                (observed.status if observed else "not_scanned")
                if definition.name in parent_names
                else (
                    definition.excluded
                    or (observed.status if observed else "not_scanned")
                )
            )
            if observed and not current:
                status = "stale"
            counts[status] = counts.get(status, 0) + 1
            item = {
                "status": status,
                "reference_index": definition.index,
                "storage": definition.storage,
                "type": definition.type_id,
            }
            item.update(configuration_evidence(definition, definitions))
            if definition.name in self.catalog.zero_hash_names:
                item["native_hash_addressability"] = "absent"
                if observed and observed.status == "not_resolved":
                    item["read_evidence"] = "native_hash_absent_no_live_value"
            if context := contexts.get(definition.name):
                item.update(context)
                if not current:
                    item["applicability"] = "stale"
            if definition.name in parent_names:
                item["write_access_reason"] = "compound_parent_write_unverified"
                item["read_evidence"] = "exact_proxy_parent"
            parameters[definition.name] = item
            if observed is None:
                continue
            if not current:
                item["last_observation"] = {"status": observed.status}
                if observed.index not in self.sensitive_indices:
                    item["last_observation"]["resolved_index"] = observed.index
                    if observed.status == "read":
                        item["last_observation"]["raw_value"] = observed.value
                continue
            if observed.index not in self.sensitive_indices:
                item["resolved_index"] = observed.index
            if observed.status != "read" or observed.index in self.sensitive_indices:
                continue
            raw = observed.value
            decoded = decoded_value(definition, raw)
            item.update(
                {
                    "raw_value": raw,
                    "decoded_value": decoded,
                    "decode_status": (
                        "decoded"
                        if decoded is not None
                        else "raw_only"
                        if raw is not None
                        else "not_available"
                    ),
                    "metadata": definition.metadata,
                    "explicit_options": explicit_options(definition),
                    "ordinal_options": ordinal_options(definition),
                    "access": "read_observed",
                }
            )
        counts.setdefault("sensitive_redacted", 0)
        return {
            "status": self.status if current else "stale",
            "capture_status": self.status,
            "export_format": 3,
            "metadata_scope": "read_values_only",
            "unread_access": "unknown",
            "unread_write_access": "not_verified",
            "value_semantics": "observations_during_capture_not_live_poll",
            "catalog_digest": self.catalog.digest,
            "catalogue_source": (
                {
                    "format": "rpt_xml",
                    "artifact": self.catalog.source.filename,
                    "sha256": self.catalog.source.digest,
                    "compatibility": "verified",
                }
                if self.catalog.matches(self.controller.address, self.changeset)
                else {"compatibility": "not_verified"}
            ),
            "controller_address": f"0x{self.controller.address:04X}",
            "changeset": f"{self.changeset:08X}",
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
            "retry_count": self.retry_count,
            "consecutive_failures": self.consecutive_failures,
            "retry_in_seconds": self.retry_in_seconds,
            "last_failure": self.last_failure,
            "catalog_count": len(self.catalog.definitions),
            "summary": self.summary(),
            "scanned_count": self.offset,
            "coverage": "all_catalogue_candidates_attempted"
            if self.status == "complete"
            else "partial",
            "candidate_count": len(self.candidates),
            "compound_parent_candidate_count": len(parent_names),
            "counts": counts,
            "native_function_inventory": {
                "functions": functions,
                "value_semantics": "observations_during_capture_not_live_poll",
                "status": "capture_observation" if current else "stale",
            },
            "weekly_programs": {
                **self.weekly_program_evidence(),
                "status": "capture_observation" if current else "stale",
            },
            "compound_parameters": {
                "status": "capture_observation" if current else "stale",
                "value_semantics": "observations_during_capture_not_live_poll",
                "parameters": self.compound_parameters(),
            },
            "parameters": parameters,
        }


def compare_captures(previous, current):
    """Compare captured values and changes in availability separately."""
    if (
        previous is None
        or previous.status != "complete"
        or current.status != "complete"
        or previous.controller != current.controller
        or previous.changeset != current.changeset
        or previous.catalog.digest != current.catalog.digest
    ):
        return {"status": "not_comparable", "changes": {}}
    changes = {}
    for definition in current.candidates:
        name = definition.name
        observation = current.results.get(name)
        old = previous.results.get(name)
        if observation is None or observation.index in current.sensitive_indices:
            continue
        if old and old.index in previous.sensitive_indices:
            continue
        if old != observation:
            changes[name] = {
                "before_status": old.status if old else "not_scanned",
                "after_status": observation.status,
                "before_raw": old.value if old else None,
                "after_raw": observation.value,
                "before_index": old.index if old else None,
                "after_index": observation.index,
            }
            if observation.packed_words or (old and old.packed_words):
                before = (
                    old.packed_words or (old.value,)
                    if old and old.status == "read"
                    else ()
                )
                after = (
                    observation.packed_words or (observation.value,)
                    if observation.status == "read"
                    else ()
                )
                changes[name]["packed_word_evidence"] = {
                    "before": list(before),
                    "after": list(after),
                    "status": (
                        "observed_words_changed"
                        if before
                        and after
                        and any(
                            left is not None and right is not None and left != right
                            for left, right in zip(before, after, strict=False)
                        )
                        else "coverage_changed"
                    ),
                }
    return {"status": "compared", "changes": changes}


def capture_identity(telemetry):
    """Only the exact known controller family; do not match on changeset alone."""
    profile, controller = find_profile(device_inventory(telemetry))
    if profile is None:
        raise VBusError("Unsupported or ambiguous discovery controller")
    return controller


async def capture_batches(runtime, checkpoint=None):
    """Retry only uncommitted read batches through the existing session owner."""
    capture = runtime.capture
    relay = runtime.vbus_coordinator
    try:
        while not runtime.stop_capture:
            batch = capture.next_batch()
            if not batch:
                capture.apply((), {})
                return
            observations = capture.non_value_compound_parent_observations(batch)
            physical_batch = tuple(
                definition
                for definition in batch
                if definition.name not in observations
            )
            try:
                if physical_batch:
                    result = await relay.async_read_configuration_batch(
                        capture,
                        {
                            definition.name: definition.index
                            for definition in physical_batch
                        },
                    )
                    if result is None:
                        # Stop requested before acquiring the next grant. No
                        # result was observed and the checkpoint must not advance.
                        break
                    observations.update(result)
            except VBusTransientError as error:
                capture.consecutive_failures += 1
                capture.error = str(error)
                capture.last_failure = {
                    **error.evidence(),
                    "batch_offset": capture.offset,
                    "observed_at": datetime.now(UTC).isoformat(),
                }
                if runtime.stop_capture:
                    break
                # A temporary outage is not a terminal capture failure. Keep
                # the same read-only batch pending at the capped retry interval.
                delay = RETRY_DELAYS[
                    min(capture.consecutive_failures, len(RETRY_DELAYS)) - 1
                ]
                capture.retry_count += 1
                capture.retry_in_seconds = delay
                capture.status = "recovering"
                runtime.notify_capture()
                # Persist the committed prefix and resume intent before a long
                # outage; do not rewrite the checkpoint on every capped retry.
                if checkpoint and capture.consecutive_failures in (
                    1,
                    len(RETRY_DELAYS),
                ):
                    await checkpoint()
                try:
                    await asyncio.wait_for(runtime.capture_wakeup.wait(), timeout=delay)
                except TimeoutError:
                    pass
                capture.retry_in_seconds = None
                continue
            capture.apply(batch, observations)
            capture.consecutive_failures = 0
            capture.error = None
            capture.retry_in_seconds = None
            if capture.status != "complete":
                capture.status = "running"
            runtime.notify_capture()
            if capture.status == "complete":
                return
            if (
                checkpoint
                and (capture.offset - len(batch)) // CHECKPOINT_INTERVAL
                < capture.offset // CHECKPOINT_INTERVAL
            ):
                await checkpoint()
            await asyncio.sleep(0)
        capture.status = "paused"
    except VBusError as error:
        # Hard errors stop the read loop. Only authentication can resume
        # after the ordinary coordinator independently verifies access.
        capture.status = "incomplete"
        capture.error = str(error)
        runtime.resume_on_load = (
            capture.authentication_blocked and not runtime.stop_capture
        )
    except asyncio.CancelledError:
        if capture.status in ("running", "recovering"):
            # HA can cancel background tasks before config-entry unload.
            # Only committed batches survive; preserve automatic resume intent.
            runtime.resume_on_load = runtime.resume_on_load or not runtime.stop_capture
            capture.status = "paused"
            capture.error = "capture_cancelled"
        raise
    except Exception:
        # A failed task must not leave the capture looking active forever.
        _LOGGER.exception("Unexpected RESOL Discovery failure")
        capture.status = "incomplete"
        capture.error = "parameter_error"
        runtime.resume_on_load = False
    finally:
        capture.retry_in_seconds = None
        if checkpoint:
            await checkpoint()
        runtime.notify_capture()
