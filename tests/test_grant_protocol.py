"""Grant-boundary contract tests using the actual transport receipt producer."""

import importlib
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from threading import Thread
from time import sleep
from unittest.mock import Mock, patch

PACKAGE = "_deltasol_grant_tests"
pkg = types.ModuleType(PACKAGE)
pkg.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/deltasol")]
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
        self.coordinator = object()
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

    def permit(self, owner, attempt, *, continuation=None, generation=1):
        return protocol.GrantPermit(
            protocol.GrantAuthority(
                attempt_id=attempt,
                coordinator=self.coordinator,
                transport=owner,
                controller="test-controller",
                changeset=123,
                scope=("relay",),
                kind="operating",
                base_priority="P1",
                effective_priority="P1",
                generation=generation,
                continuation=continuation,
            )
        )

    def test_wrong_owner_and_rebound_permit_cannot_execute(self):
        permit = self.permit(self.transport, "one")
        other = parameters.RelayParameters("other", "local-test")
        self.addCleanup(other.close)
        callback = Mock()
        with self.assertRaises(protocol.GrantPermitViolation):
            other.execute_permitted(permit, callback)
        callback.assert_not_called()
        self.transport.execute_permitted(permit, callback)
        self.assertFalse(permit.attempted)
        with self.assertRaises(protocol.GrantPermitViolation):
            self.transport.execute_permitted(permit, callback)
        callback.assert_called_once()

    def test_actual_wire_has_one_permit_and_separate_fresh_resync(self):
        self.cycle = protocol.GrantCycle(coordinator=self.coordinator)
        spec = importlib.util.spec_from_file_location(
            "_grant_protocol_peer", Path(__file__).with_name("qualify_ha.py")
        )
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        with fixture.VBusServer(("127.0.0.1", 0), fixture.VBusHandler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            owner = parameters.RelayParameters("127.0.0.1", "local-test")
            owner.bind_grant_owner(self.coordinator)
            peer = fixture.Peer
            try:
                with (
                    patch.object(vbus, "VBUS_PORT", server.server_address[1]),
                    patch.object(peer, "keep_connected", True),
                ):

                    def read():
                        return owner._read_only_session(
                            0x7112,
                            lambda session: session.read(0x7112, fixture.RELAY),
                            probe_gap=0,
                        )

                    with self.assertRaises(protocol.GrantPermitViolation):
                        read()

                    def twice():
                        read()
                        return read()

                    permit = self.permit(owner, "double")
                    before = peer.grants
                    with self.assertRaises(protocol.GrantPermitViolation):
                        owner.execute_permitted(permit, twice)
                    self.assertEqual(peer.grants, before + 1)
                    health = owner.transport_health()
                    self.assertEqual(
                        health["recent_sessions"][-1]["permit_id"], "double"
                    )
                    self.assertEqual(health["physical_grants"], 1)
                    self.assertTrue(permit.attempted)
                    self.assertFalse(
                        self.cycle.observe(
                            "operating", {}, health, permit=self.permit(owner, "stale")
                        )
                    )

                    sleep(owner.cooldown_remaining(probe_gap=0))

                    def two_bus_entries():
                        with owner._session(
                            0x7112, acquire=False, reuse=True, probe_gap=0
                        ) as session:
                            with session.bus(0x7112):
                                session.read(0x7112, fixture.RELAY)
                            with session.bus(0x7112):
                                self.fail("Forbidden second physical acquisition")

                    permit = self.permit(owner, "two-bus-entries")
                    grants = peer.grants
                    with self.assertRaises(protocol.GrantPermitViolation):
                        owner.execute_permitted(permit, two_bus_entries)
                    self.assertEqual(peer.grants, grants + 1)
                    self.assertTrue(
                        owner.transport_health()["recent_sessions"][-1][
                            "acquisition_attempted"
                        ]
                    )
                    sleep(owner.cooldown_remaining(probe_gap=0))
                    first = self.permit(owner, "response-lost")
                    before = peer.grants
                    with (
                        patch.object(peer, "silence_relay_response", True),
                        self.assertRaises(vbus.VBusTransientError) as fault,
                    ):
                        owner.execute_permitted(first, read)
                    continuation = fault.exception.read_resync
                    self.assertIsInstance(continuation, protocol.ReadResyncContinuation)
                    self.assertEqual(peer.grants, before + 1)
                    lost = owner.transport_health()
                    self.assertEqual(
                        lost["recent_sessions"][-1]["permit_id"], "response-lost"
                    )
                    self.assertFalse(lost["recent_sessions"][-1]["healthy_grant"])
                    self.assertFalse(continuation.attempted)

                    with patch.object(owner, "cooldown_remaining", return_value=1):
                        deferred = self.permit(
                            owner, "deferred", continuation=continuation
                        )
                        with self.assertRaises(protocol.GrantNotReady):
                            owner.execute_permitted(deferred, read)
                    self.assertFalse(deferred.attempted)
                    self.assertFalse(continuation.attempted)
                    self.assertEqual(peer.grants, before + 1)

                    wrong = self.permit(
                        owner, "stale", continuation=continuation, generation=2
                    )
                    with self.assertRaises(protocol.GrantPermitViolation):
                        owner.execute_permitted(wrong, read)
                    self.assertFalse(continuation.attempted)

                    sleep(owner.cooldown_remaining(probe_gap=0))
                    permit = self.permit(
                        owner, "fresh-retry", continuation=continuation
                    )
                    sessions = peer.sessions
                    self.assertEqual(owner.execute_permitted(permit, read), peer.mode)
                    self.assertGreater(peer.sessions, sessions)
                    self.assertEqual(peer.grants, before + 2)
                    after = owner.transport_health()
                    self.assertEqual(after["read_resync_successes"], 1)
                    self.assertTrue(continuation.attempted)
                    self.assertTrue(
                        self.cycle.observe("operating", lost, after, permit=permit)
                    )
                    self.assertFalse(
                        self.cycle.observe("operating", lost, after, permit=permit)
                    )
                    used = self.permit(owner, "repeat", continuation=continuation)
                    with self.assertRaises(protocol.GrantPermitViolation):
                        owner.execute_permitted(used, read)
                    self.assertEqual(peer.grants, before + 2)
            finally:
                owner.close()
                server.shutdown()
                thread.join(2)

    def test_default_preference_is_15_and_explicit_auto_survives(self):
        key = const.CONF_VBUS_OPERATIONAL_MINIMUM
        self.assertEqual(const.timing_option({}, key), 15)
        self.assertEqual(const.timing_option({key: 0}, key), 0)
        self.assertEqual(const.timing_option({key: 5}, key), 5)
        self.assertEqual(const.timing_option({key: 2}, key), 15)
