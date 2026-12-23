"""Grant-boundary contract tests using the actual transport receipt producer."""

import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

PACKAGE = "_deltasol_grant_tests"
pkg = types.ModuleType(PACKAGE)
pkg.__path__ = [
    str(Path(__file__).resolve().parents[1] / "custom_components/deltasol")
]
sys.modules[PACKAGE] = pkg
parameters = importlib.import_module(f"{PACKAGE}.parameters")
vbus = importlib.import_module(f"{PACKAGE}.vbus")
protocol = importlib.import_module(f"{PACKAGE}.grant_protocol")
const = importlib.import_module(f"{PACKAGE}.const")


class GrantProtocolTests(unittest.TestCase):
    def setUp(self):
        self.transport = parameters.RelayParameters(
            "gateway", "local-test", maximum_load=20
        )
        self.cycle = protocol.GrantCycle()
        self.addCleanup(self.transport.close)

    def receipt(
        self,
        kind,
        *,
        intervals=((98, 99),),
        error=None,
        confirmation="controller_offer",
        misses=0,
        identity=None,
    ):
        before = self.transport.transport_health()
        session = vbus.VBusSession(Mock())
        session.grant_intervals = list(intervals)
        session.release_confirmation = confirmation
        session.release_failed = confirmation is None
        session.release_deadline_misses = misses
        with patch.object(parameters, "monotonic", return_value=100):
            self.transport._record_session(
                session,
                error,
                2,
                0.1,
                0,
                plan_identity=(identity, self.transport._cost_context()),
            )
        after = self.transport.transport_health()
        served = self.cycle.observe(kind, before, after, identity)
        return served, before, after

    def test_receipt_not_session_count_advances_cursor(self):
        for intervals, error, confirmation, misses in (
            ((), None, None, 0),
            (
                ((98, 99),),
                vbus.VBusTransientError("lost reply", "response"),
                "controller_offer",
                0,
            ),
            (((98, 99),), None, None, 0),
            (((98, 99),), None, "controller_offer", 1),
            (((97, 98), (98, 99)), None, "controller_offer", 0),
            (((98, 98),), None, "controller_offer", 0),
        ):
            served, _, _ = self.receipt(
                "operating",
                intervals=intervals,
                error=error,
                confirmation=confirmation,
                misses=misses,
            )
            self.assertFalse(served)
            self.assertEqual(
                self.cycle.choose({"operating", "measurement"}), "operating"
            )
        served, before, after = self.receipt("operating")
        self.assertTrue(served)
        self.assertEqual(self.cycle.choose({"operating", "measurement"}), "measurement")
        self.assertFalse(self.cycle.observe("measurement", before, after))
        self.assertEqual(after["healthy_physical_grants"], 1)

    def test_all_runnable_kinds_have_bounded_service_despite_hard_traffic(self):
        kinds = set().union(*protocol.ORDINARY_KINDS)
        services = []
        for _ in range(12):
            selected = self.cycle.choose(kinds)
            services.append(selected)
            self.assertTrue(self.receipt(selected)[0])
            cursor = self.cycle.phase, self.cycle.positions
            self.assertTrue(self.receipt(None)[0])  # hard operation
            self.assertEqual(cursor, (self.cycle.phase, self.cycle.positions))
        self.assertEqual(set(services), kinds)
        self.assertEqual(services[:3], ["operating", "measurement", "static"])

    def test_event_removes_only_eligible_demand_without_spending_turn(self):
        self.receipt("operating")
        self.assertEqual(self.cycle.choose({"measurement", "static"}), "measurement")
        # A current exact event removes that measurement before entry.
        self.assertEqual(self.cycle.choose({"static"}), "static")
        self.assertEqual(self.cycle.choose({"measurement", "static"}), "measurement")
        self.assertTrue(self.receipt("static")[0])
        self.assertEqual(self.cycle.choose({"operating", "measurement"}), "operating")

    def test_cost_requires_two_compatible_timely_actual_grants(self):
        self.assertEqual(self.transport.candidate_cost("A"), 60)
        self.receipt("operating", identity="A")
        self.receipt("operating", identity="B")
        self.assertEqual(self.transport.candidate_cost("A"), 60)
        self.receipt("operating", identity="A", intervals=((97, 99),))
        self.assertEqual(self.transport.candidate_cost("A"), 2)
        self.assertEqual(self.cycle.cost("operating", "A"), (2, 2))
        self.assertEqual(self.transport.candidate_cost("B"), 60)
        self.transport.configure_timing(
            {"report": "changed", "gap": 1.5, "idle": 2, "load_fraction": 0.5}
        )
        self.assertEqual(self.transport.candidate_cost("A"), 60)

    def test_large_candidate_does_not_borrow_preceding_small_cost(self):
        self.transport._load_observation = (((90, 99),), 0.1)
        with patch.object(parameters, "monotonic", return_value=100):
            self.assertEqual(self.transport.load_wait(), 0)
            self.assertGreater(self.transport.load_wait(candidate_cost=5), 0)
            self.assertAlmostEqual(
                self.transport.load_wait(candidate_cost=60), 59, places=3
            )

    def test_capacity_projection_cannot_certify_unknown_work(self):
        self.assertIsNone(
            self.cycle.projection(
                {"measurement": [None]}, [(1, 2)], 1, None, (), 100, 100
            )
        )
        self.receipt("operating")
        service, period = self.cycle.projection(
            {"measurement": [(2, 3)], "static": [(2, 3)]},
            [(2, 3), (2, 3)],
            1,
            0.2,
            (),
            100,
            100,
        )
        self.assertGreaterEqual(service, 15)
        self.assertGreaterEqual(period, 40)

    def test_default_preference_is_15_and_explicit_auto_survives(self):
        key = const.CONF_VBUS_OPERATIONAL_MINIMUM
        self.assertEqual(const.timing_option({}, key), 15)
        self.assertEqual(const.timing_option({key: 0}, key), 0)
        self.assertEqual(const.timing_option({key: 5}, key), 5)
        self.assertEqual(const.timing_option({key: 2}, key), 15)
