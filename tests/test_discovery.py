"""Tests for catalogue parsing, read coverage and snapshot comparison."""

import ast
import asyncio
import base64
import gzip
import hashlib
import importlib
import io
import json
import logging
import os
import re
import struct
import sys
import types
import unittest
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

PACKAGE = "_deltasol_discovery_tests"
package = types.ModuleType(PACKAGE)
package.__path__ = [
    str(Path(__file__).resolve().parents[1] / "custom_components/deltasol")
]
sys.modules[PACKAGE] = package
bx_plus = importlib.import_module(f"{PACKAGE}.bx_plus")
catalog = importlib.import_module(f"{PACKAGE}.catalog")
discovery = importlib.import_module(f"{PACKAGE}.discovery")
diagnostics = importlib.import_module(f"{PACKAGE}.diagnostics")
vbus = importlib.import_module(f"{PACKAGE}.vbus")


def menu():
    name = "TemperatureLimit"
    return f"""
    <root>
      <type id="Number" isBuiltIn="true"/>
      <type id="Temperature" base="Number" unit="°C">
        <storeFactor>0.1</storeFactor><minimum>0</minimum>
      </type>
      <value id="{name}" index="17" idHash="{vbus.parameter_hash(name)}"
             storage="persistent">
        <type id="Limit" base="Temperature"><maximum>100</maximum></type>
      </value>
      <value id="Password" index="18" idHash="{vbus.parameter_hash("Password")}"/>
      <value id="Struct" storage="struct"/>
      <value id="UnknownType" index="19"
             idHash="{vbus.parameter_hash("UnknownType")}"/>
    </root>""".encode()


class PacketCatalogTests(unittest.TestCase):
    def test_signed_scaled_and_truncated_field(self):
        field = catalog.PacketField(
            "000_2_0",
            "DegreesCelsius",
            1,
            1,
            ((0, 0, 255, 0, 1), (1, 0, 255, 1, 256)),
        )
        self.assertEqual(field.decode(bytes.fromhex("85ff")), -12.3)
        self.assertEqual(field.decode(bytes.fromhex("0000")), 0)
        self.assertIsNone(field.decode(bytes.fromhex("85")))
        with self.assertRaisesRegex(catalog.CatalogError, "digest"):
            catalog.parse_packet_catalog(b"invalid")

    @unittest.skipUnless(
        os.environ.get("VBUS_SPECIFICATION"), "real VBus specification not provided"
    )
    def test_packet_catalog_acquires_verified_bytes_and_reuses_cache(self):
        raw = Path(os.environ["VBUS_SPECIFICATION"]).read_bytes()
        response = MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = catalog.VBUS_SPECIFICATION_URL
        response.read.return_value = raw
        with TemporaryDirectory() as directory:
            path = Path(directory) / "vbus_specification.vsf"
            with patch.object(catalog, "urlopen", return_value=response) as request:
                with self.assertRaises(catalog.CatalogMissing):
                    catalog.load_packet_catalog(path)
                request.assert_not_called()
                parsed = catalog.load_packet_catalog(path, acquire=True)
                request.assert_called_once_with(
                    catalog.VBUS_SPECIFICATION_URL, timeout=15
                )
                self.assertEqual(path.read_bytes(), raw)
                self.assertEqual(
                    catalog.load_packet_catalog(path, acquire=True), parsed
                )
                self.assertEqual(request.call_count, 1)
                response.read.return_value = b"invalid specification"
                with self.assertRaisesRegex(catalog.CatalogError, "digest"):
                    catalog.download_packet_catalog(path)
                self.assertEqual(path.read_bytes(), raw)
                response.geturl.return_value = "https://example.invalid/spec.vsf"
                with self.assertRaisesRegex(catalog.CatalogError, "redirect"):
                    catalog.download_packet_catalog(path)
                self.assertEqual(path.read_bytes(), raw)

    @unittest.skipUnless(
        os.environ.get("VBUS_SPECIFICATION"), "real VBus specification not provided"
    )
    def test_pinned_vbus_packet_catalog(self):
        parsed = catalog.load_packet_catalog(os.environ["VBUS_SPECIFICATION"])
        self.assertEqual(len(parsed.templates), 360)
        self.assertEqual(sum(len(row.fields) for row in parsed.templates), 6157)
        routes = (
            (0x0010, 0x7112, 0x0100, 41),
            (0x0010, 0x7113, 0x0100, 12),
            (0x0010, 0x7131, 0x0100, 5),
            (0x0010, 0x7E61, 0x0100, 11),
            (0x6651, 0x7112, 0x0200, 26),
            (0x7112, 0x6651, 0x0100, 6),
            (0x6654, 0x7112, 0x0200, 26),
        )
        for destination, source, command, count in routes:
            with self.subTest(route=(destination, source, command)):
                packet = vbus.Packet(destination, source, command, b"")
                self.assertEqual(len(parsed.fields_for(packet)), count)
                self.assertEqual(parsed.decode(packet), {})
        payload = bytearray(72)
        payload[:4] = bytes.fromhex("85ffd700")
        payload[36:38] = bytes.fromhex("7b00")
        payload[40] = 80
        payload[52] = 0x82
        packet = vbus.Packet(0x0010, 0x7112, 0x0100, bytes(payload))
        values = parsed.decode(packet)
        decoded = {
            field.field_id: (field, value)
            for field, value in parsed.decode_fields(packet)
        }
        temperature, value = decoded["000_2_0"]
        self.assertEqual(temperature.unit_code, "DegreesCelsius")
        self.assertEqual(temperature.unit_text.strip(), "°C")
        self.assertEqual(temperature.type_id, 1)
        self.assertEqual(value, -12.3)
        self.assertEqual(len(values), 41)
        self.assertEqual(values["000_2_0"], -12.3)
        self.assertEqual(values["002_2_0"], 21.5)
        self.assertEqual(values["036_2_0"], 1.23)
        self.assertEqual(values["040_1_0"], 80)
        self.assertEqual(values["052_4_0"], 130)
        self.assertEqual(values["052_1_1"], 0)
        self.assertEqual(values["052_1_2"], 1)
        self.assertEqual(values["052_1_128"], 1)
        self.assertEqual(
            parsed.decode(replace(packet, payload=bytes(payload[:3]))),
            {"000_2_0": -12.3},
        )
        self.assertEqual(parsed.decode(replace(packet, source=0x0001)), {})
        self.assertEqual(parsed.decode(vbus.Datagram(0x10, 0x7112, 0x0100)), {})


class CommunicationDiagnosticsTests(unittest.TestCase):
    def test_budget_deferred_session_is_not_reported_as_previous_failure(self):
        health = {
            "sessions": 2,
            "failed_sessions": 1,
            "recent_outcomes": (("2026-12-24T10:00:00+00:00", True),),
            "recent_sessions": ({"success": False, "deferred": True},),
            "last_session_finished_at": "2026-12-24T10:00:10+00:00",
        }
        runtime = SimpleNamespace(
            vbus_coordinator=None,
            coordinator=SimpleNamespace(
                api=SimpleNamespace(
                    parameter_transport_health=lambda: health,
                    parameter_timing=dict,
                )
            ),
        )
        summary = diagnostics.vbus_communication_summary(runtime)
        self.assertEqual(summary["last_session_outcome"], "deferred")
        self.assertEqual(
            summary["last_session_finished_at"], health["last_session_finished_at"]
        )
        self.assertEqual(summary["failed_sessions"], 1)

    def test_error_rates_require_completed_evidence(self):
        empty = diagnostics.communication_error_rates(0, 0, ())
        self.assertIsNone(empty["error_rate_percent"])
        self.assertIsNone(empty["recent_error_rate_percent"])
        self.assertIsNone(empty["recent_error_rate_from"])

    def test_recent_window_is_distinct_from_runtime_rate(self):
        recent = (
            ("2026-12-04T10:00:00+00:00", False),
            ("2026-12-04T10:00:10+00:00", True),
        )
        result = diagnostics.communication_error_rates(97, 3, recent)
        self.assertEqual(result["error_rate_percent"], 3)
        self.assertEqual(result["error_rate_attempts"], 100)
        self.assertEqual(result["recent_error_rate_percent"], 50)
        self.assertEqual(result["recent_error_rate_failures"], 1)
        self.assertEqual(result["recent_error_rate_attempts"], 2)
        self.assertEqual(result["recent_error_rate_from"], recent[0][0])
        self.assertEqual(result["recent_error_rate_to"], recent[-1][0])


class HttpTimingTests(unittest.TestCase):
    def test_wire_http_timing_exhaustion_and_refined_recovery(self):
        """Use actual HTTP packets and parser with a controlled acquisition clock."""
        from http.client import HTTPConnection
        from threading import Thread

        from qualify_ha import HttpHandler, Peer, ThreadingHTTPServer
        from test_api_regression import load_api_parser
        from test_sensor_regression import load_sensor_properties

        _, reconcile = load_sensor_properties()
        namespace = reconcile.__globals__
        parser = load_api_parser()
        now = datetime(2026, 12, 20, 12, tzinfo=UTC)
        stamp = int(now.timestamp())
        with (
            patch.object(Peer, "all_packet_timestamps", True),
            patch.object(Peer, "packet_timestamp", stamp),
            patch.object(Peer, "snapshot_timestamp", stamp),
            ThreadingHTTPServer(("127.0.0.1", 0), HttpHandler) as server,
        ):
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)

            def fetch():
                connection.request(
                    "POST",
                    "/cgi-bin/resol-webservice",
                    json.dumps(
                        [
                            {
                                "method": "dataGetCurrentData",
                                "params": {"authId": "test-auth"},
                            }
                        ]
                    ),
                    {"Content-Type": "application/json"},
                )
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                current = parser._DeltasolApi__parse_data(
                    json.loads(response.read())[0]["result"]
                )
                return current, {
                    key: (row.packet_at, row.snapshot_at)
                    for key, row in current.items()
                }

            try:
                _, previous = fetch()

                def poll(spacing, renew):
                    nonlocal now, previous
                    now += timedelta(seconds=spacing)
                    Peer.snapshot_timestamp = int(now.timestamp())
                    if renew:
                        Peer.packet_timestamp = Peer.snapshot_timestamp
                    started = perf_counter()
                    current, packet_times = fetch()
                    duration = perf_counter() - started
                    evidence = namespace["http_renewal_evidence"](
                        previous,
                        current,
                        packet_times,
                        namespace["unobserved_module_routes"](current),
                    )
                    previous = packet_times
                    age = max(row["packet_age_seconds"] for row in evidence["routes"])
                    return evidence, duration, age

                evidence, _, _ = poll(1, True)
                count = evidence["compared_packets"]
                self.assertEqual(count, 3)
                self.assertEqual(evidence["renewed_packets"], count)
                timing = discovery.HttpTiming(minimum_interval=0, periodic=False)

                def sample(owner, spacing, renew=True, *, health=False):
                    evidence, duration, age = poll(spacing, renew)
                    self.assertEqual(evidence["compared_packets"], count)
                    self.assertEqual(evidence["renewed_packets"], count if renew else 0)
                    (owner.check_health if health else owner.observe)(
                        "gateway", count, evidence, spacing, duration, age, now
                    )

                self.assertTrue(timing.start("gateway", count, now, duration=0.1))
                for spacing in (1, 2, 4, 8, 16, 32, 64, 128, 256):
                    sample(timing, spacing, False)
                self.assertEqual(timing.status, "probe_budget_exhausted")
                self.assertIsNone(timing.latest)
                self.assertEqual(timing.next_due(), now + timedelta(minutes=5))
                restored = discovery.HttpTiming(minimum_interval=0, periodic=False)
                restored.restore(timing.checkpoint(), "gateway")
                self.assertFalse(restored.due(now))
                poll(300, True)
                self.assertTrue(restored.due(now))
                self.assertTrue(restored.start("gateway", count, now, duration=0.1))
                for spacing in (256, 256, 295, 295):
                    sample(restored, spacing)
                self.assertEqual(restored.interval("gateway"), 295)
                self.assertTrue(
                    all(row["passed"] for row in restored.latest["samples"])
                )

                # A rejected lower trial must keep its exact verified fallback
                # and the retry must narrow the bounded search rather than loop.
                working = discovery.HttpTiming(minimum_interval=0, periodic=False)
                working.start("gateway", count, now, duration=4)
                for spacing in (5, 10):
                    sample(working, spacing, False)
                for spacing in (20, 20, 23, 23):
                    sample(working, spacing)
                verified = working.latest
                for _ in range(2):
                    sample(working, 23, health=True)
                working.start("gateway", count, now, duration=0.1)
                self.assertEqual(working.candidate, 12)
                sample(working, 12, False)
                self.assertEqual(working.status, "lower_trial_rejected")
                self.assertEqual(working.latest, verified)
                resumed = discovery.HttpTiming(minimum_interval=0, periodic=False)
                resumed.restore(working.checkpoint(), "gateway")
                poll(300, True)
                for _ in range(2):
                    sample(resumed, 23, health=True)
                self.assertTrue(resumed.start("gateway", count, now, duration=0.1))
                self.assertEqual(resumed.candidate, 16)
                for spacing in (16, 16, 19, 19):
                    sample(resumed, spacing)
                self.assertEqual(resumed.interval("gateway"), 19)
                self.assertEqual(resumed.previous, verified)
                self.assertIsNone(resumed.next_due())
            finally:
                connection.close()
                server.shutdown()
                thread.join(timeout=3)

    def test_priority_recovery_accepts_only_independent_http_policy(self):
        from qualify_ha import verify_healthy_http_policy

        now = datetime(2026, 12, 9, tzinfo=UTC)
        timing = discovery.HttpTiming(minimum_interval=60, periodic=False)
        owner = SimpleNamespace(
            http_timing=timing,
            data={"source": True},
            last_update_success=True,
            http_recovery_reason=None,
            http_timing_evidence=lambda data: ("gateway", 3, 0),
            update_interval=timedelta(seconds=60),
        )

        def native():
            return SimpleNamespace(
                state="connected",
                attributes={
                    "desired_poll_interval_seconds": 60,
                    "effective_poll_interval_seconds": (
                        owner.update_interval.total_seconds()
                    ),
                    "recovery_reason": owner.http_recovery_reason,
                    "timing_status": timing.status,
                    "last_verified_at": (
                        timing.latest["finished_at"] if timing.latest else None
                    ),
                },
            )

        def verify(basis, interval):
            evidence = verify_healthy_http_policy(owner, native(), 60)
            self.assertEqual(evidence["basis"], basis)
            self.assertEqual(evidence["effective"], interval)

        def poll(spacing, renewed, age=0):
            nonlocal now
            now += timedelta(seconds=spacing)
            timing.observe(
                "gateway",
                3,
                {"compared_packets": 3, "renewed_packets": renewed},
                spacing,
                0.1,
                age,
                now,
            )
            owner.update_interval = timedelta(seconds=timing.interval("gateway"))

        verify("provisional", 60)
        self.assertTrue(timing.start("gateway", 3, now, duration=0.1))
        verify("trial", 60)
        poll(60, 0, 55)
        verify("trial", 120)
        # One early post-write renewal is not a comparable 120-second sample.
        poll(1, 3)
        verify("trial", 120)
        for spacing in (120, 120, 138, 138):
            poll(spacing, 3)
        verify("verified", 138)
        for interval in (5, 60, 137, 301):
            with (
                self.subTest(interval=interval),
                patch.object(owner, "update_interval", timedelta(seconds=interval)),
                self.assertRaises(AssertionError),
            ):
                verify_healthy_http_policy(owner, native(), 60)
        with (
            patch.object(
                owner, "http_recovery_reason", "controller_identity_unconfirmed"
            ),
            self.assertRaises(AssertionError),
        ):
            verify_healthy_http_policy(owner, native(), 60)
        with (
            patch.dict(timing.latest["samples"][-1], {"passed": False}),
            self.assertRaises(AssertionError),
        ):
            verify_healthy_http_policy(owner, native(), 60)
        wrong = native()
        wrong.attributes["effective_poll_interval_seconds"] = 60
        with self.assertRaises(AssertionError):
            verify_healthy_http_policy(owner, wrong, 60)

    def test_http_calibration_admission_has_no_vbus_dependency(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef) and node.name == "_http_timing_allowed"
        )
        namespace = {}
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        allowed = namespace["_http_timing_allowed"]
        # A runtime without any VBus attributes must be sufficient.
        runtime = SimpleNamespace(closing=False)
        owner = SimpleNamespace(_http_runtime=runtime)
        self.assertTrue(allowed(owner))
        runtime.vbus_coordinator = SimpleNamespace(
            last_update_success=False,
            initial_refresh=True,
            data=SimpleNamespace(
                known_relays={"R1": SimpleNamespace(current_option="Min")}
            ),
            _control_recovery=True,
            _pending_names={"setting"},
            _pending_weekly_owners={"schedule"},
        )
        runtime.capture_task = MagicMock()
        runtime.performance_test = SimpleNamespace(active=True)
        self.assertTrue(allowed(owner))
        runtime.closing = True
        self.assertFalse(allowed(owner))
        owner._http_runtime = None
        self.assertFalse(allowed(owner))

    def test_vbus_priority_is_independent_of_http_calibration(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name == "has_priority_control_work"
        )
        namespace = {}
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        owner = SimpleNamespace(
            _post_write=None,
            _control_recovery=False,
            _local_refusal_scope=None,
            _pending_relay_recovery=set(),
            _pending_names=set(),
            _pending_weekly_owners=set(),
            data=None,
        )
        priority = namespace["has_priority_control_work"]
        self.assertFalse(priority(owner))
        # Pending HTTP renewal is diagnostic evidence, not bus demand.
        owner._post_write = object()
        self.assertFalse(priority(owner))
        for demand in (
            owner._pending_relay_recovery,
            owner._pending_names,
            owner._pending_weekly_owners,
        ):
            demand.add("pending")
            self.assertTrue(priority(owner))
            demand.clear()
        owner._control_recovery = True
        self.assertTrue(priority(owner))

    def test_startup_calibration_uses_native_poll_windows(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "prepare_http_timing",
                "_http_timing_allowed",
                "_bound_http_startup",
                "_observe_http_timing",
                "_stop_http_timing_on_failure",
                "_apply_http_timing",
            )
        ]
        clock = MagicMock(wraps=datetime)
        clock.now.return_value = self.now
        namespace = {"datetime": clock, "UTC": UTC, "timedelta": timedelta}
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )

        class HttpOwner(SimpleNamespace):
            prepare_http_timing = namespace["prepare_http_timing"]
            _http_timing_allowed = namespace["_http_timing_allowed"]
            _bound_http_startup = namespace["_bound_http_startup"]
            _observe_http_timing = namespace["_observe_http_timing"]
            _stop_http_timing_on_failure = namespace["_stop_http_timing_on_failure"]
            _apply_http_timing = namespace["_apply_http_timing"]

        runtime = SimpleNamespace(closing=False, vbus_coordinator=None)

        def owner(minimum=0):
            return HttpOwner(
                http_timing=discovery.HttpTiming(
                    minimum_interval=minimum, periodic=False
                ),
                http_startup_trial=False,
                http_recovery_reason=None,
                last_update_success=True,
                data={},
                http_timing_evidence=MagicMock(return_value=("gateway", 2, 1)),
                http_poll_evidence={"sessions_before": 4, "sessions_after": 5},
                update_interval=timedelta(seconds=5),
                _normal_http_interval=None,
                http_statistics={
                    "last_duration_seconds": 4,
                    "last_spacing_seconds": None,
                    "renewal_evidence": None,
                },
                async_refresh=AsyncMock(),
            )

        cold = owner()
        cold.prepare_http_timing(runtime)
        self.assertTrue(cold.http_startup_trial)
        self.assertEqual(cold.update_interval, timedelta(seconds=5))
        cold.async_refresh.assert_not_awaited()
        for spacing in (5, 5, 6, 6):
            clock.now.return_value += timedelta(seconds=spacing)
            cold.http_statistics.update(
                last_spacing_seconds=spacing,
                last_duration_seconds=0.1,
                renewal_evidence={"compared_packets": 2, "renewed_packets": 2},
            )
            cold._observe_http_timing({})
        self.assertFalse(cold.http_startup_trial)
        self.assertEqual(cold.http_timing.latest["interval_seconds"], 6)
        self.assertEqual(cold.update_interval, timedelta(seconds=6))
        self.assertIsNone(cold.http_timing.next_due())
        cold.async_refresh.assert_not_awaited()

        # Actual coordinator continuation uses the same native poll and keeps
        # the rejected evidence visible even after the wider trial starts.
        converging = owner()
        converging.http_timing.restore(cold.http_timing.checkpoint(), "gateway")
        converging.update_interval = timedelta(seconds=6)
        converging._http_runtime = runtime
        for _ in range(3):
            clock.now.return_value += timedelta(seconds=6)
            converging.http_statistics.update(
                last_spacing_seconds=6,
                last_duration_seconds=0.1,
                renewal_evidence={"compared_packets": 2, "renewed_packets": 0},
            )
            converging._observe_http_timing({})
        self.assertTrue(converging.http_timing.active)
        self.assertFalse(converging.http_startup_trial)
        self.assertEqual(converging.update_interval, timedelta(seconds=12))
        rejection = converging.http_statistics["last_timing_rejection"]
        self.assertEqual(rejection["samples"][0]["renewed"], 0)
        self.assertEqual(rejection["samples"][0]["interval"], 6)
        self.assertEqual(rejection["poll"], converging.http_poll_evidence)
        converging.async_refresh.assert_not_awaited()

        slow = owner(60)
        slow.prepare_http_timing(runtime)
        self.assertFalse(slow.http_startup_trial)
        self.assertEqual(slow.update_interval, timedelta(seconds=60))
        self.assertTrue(slow.http_timing.startup_pending)
        slow.async_refresh.assert_not_awaited()

        # The same-policy deferred trial resumes on an ordinary poll, not
        # under the already exhausted startup budget or a second poller.
        clock.now.return_value += timedelta(seconds=60)
        slow._observe_http_timing({})
        self.assertTrue(slow.http_timing.active)
        self.assertFalse(slow.http_startup_trial)
        self.assertEqual(slow.http_timing.candidate, 60)
        slow.async_refresh.assert_not_awaited()

        interrupted = owner()
        interrupted.prepare_http_timing(runtime)
        interrupted.http_recovery_reason = "http_error"
        interrupted._observe_http_timing({})
        self.assertFalse(interrupted.http_startup_trial)
        self.assertTrue(interrupted.http_timing.requested)
        self.assertEqual(
            interrupted.http_timing.last_result["status"], "source_recovery"
        )

        # A retained profile still needs verification after HTTP recovery,
        # even when the user opted out of periodic recalibration.
        warm = owner()
        warm.http_timing.restore(cold.http_timing.checkpoint(), "gateway")
        warm.http_recovery_reason = "http_error"
        warm.prepare_http_timing(runtime)
        self.assertEqual(warm.http_timing.status, "deferred")
        self.assertIsNotNone(warm.http_timing.last_attempt)
        self.assertEqual(warm._normal_http_interval, timedelta(seconds=6))
        warm._observe_http_timing({})
        self.assertFalse(warm.http_timing.active)
        warm.http_recovery_reason = None
        warm._observe_http_timing({})
        self.assertTrue(warm.http_timing.active)
        self.assertTrue(warm.http_timing.confirming)
        self.assertEqual(warm.http_timing.candidate, 6)
        self.assertTrue(warm.http_startup_trial)
        self.assertEqual(warm.http_timing.samples, [])
        for _ in range(2):
            clock.now.return_value += timedelta(seconds=6)
            warm.http_statistics.update(
                last_spacing_seconds=6,
                last_duration_seconds=0.1,
                renewal_evidence={"compared_packets": 2, "renewed_packets": 2},
            )
            warm._observe_http_timing({})
        self.assertFalse(warm.http_timing.active)
        self.assertEqual(warm.http_timing.status, "measured")
        self.assertIsNone(warm.http_timing.next_due())
        warm.async_refresh.assert_not_awaited()

        deferred = owner()
        deferred.last_update_success = False
        deferred.http_recovery_reason = "http_error"
        deferred.prepare_http_timing(runtime)
        self.assertEqual(deferred.http_timing.status, "deferred")
        self.assertFalse(deferred.http_startup_trial)
        deferred._observe_http_timing({})
        self.assertFalse(deferred.http_timing.active)
        # The HTTP owner's first healthy poll resumes startup independently.
        deferred.last_update_success = True
        deferred.http_recovery_reason = None
        deferred._observe_http_timing({})
        self.assertTrue(deferred.http_timing.active)
        self.assertTrue(deferred.http_startup_trial)
        self.assertEqual(deferred.http_timing.samples, [])
        deferred._stop_http_timing_on_failure()
        self.assertFalse(deferred.http_startup_trial)
        self.assertEqual(deferred.http_timing.status, "deferred")
        deferred._observe_http_timing({})
        self.assertTrue(deferred.http_timing.active)
        self.assertTrue(deferred.http_startup_trial)
        self.assertEqual(deferred.http_timing.samples, [])

        untimed = owner()
        untimed.http_timing_evidence.return_value = (None, 0, None)
        untimed.prepare_http_timing(runtime)
        untimed.http_timing.request()
        untimed._observe_http_timing({})
        self.assertFalse(untimed.http_timing.requested)
        self.assertFalse(untimed.http_timing.active)
        self.assertEqual(untimed.http_timing.status, "insufficient_timestamp_evidence")
        self.assertEqual(untimed.update_interval, timedelta(seconds=5))
        untimed.http_timing_evidence.return_value = ("gateway", 2, 0)
        untimed._observe_http_timing({})
        self.assertTrue(untimed.http_timing.active)

        # A non-startup interruption queues a bounded retry without another
        # poller or the startup-only immediate deferral.
        routine = owner()
        routine._http_runtime = runtime
        routine.http_timing.request()
        routine._observe_http_timing({})
        self.assertFalse(routine.http_startup_trial)
        self.assertTrue(routine.http_timing.active)
        routine._stop_http_timing_on_failure()
        due = routine.http_timing.next_due()
        self.assertEqual(due, clock.now.return_value + timedelta(minutes=5))
        self.assertFalse(routine.http_timing.requested)
        routine._observe_http_timing({})
        self.assertFalse(routine.http_timing.active)
        clock.now.return_value = due
        routine._observe_http_timing({})
        self.assertTrue(routine.http_timing.active)
        self.assertFalse(routine.http_startup_trial)
        routine.async_refresh.assert_not_awaited()

        failed = owner()
        failed.prepare_http_timing(runtime)
        failed._stop_http_timing_on_failure()
        self.assertFalse(failed.http_startup_trial)
        self.assertTrue(failed.http_timing.requested)
        self.assertEqual(failed.http_timing.last_result["status"], "http_failure")

    def setUp(self):
        self.now = datetime.now(UTC)
        self.timing = discovery.HttpTiming(minimum_interval=0)

    def sample(self, timing, spacing, *, renewed=2, context="gateway"):
        self.now += timedelta(seconds=spacing)
        timing.observe(
            context,
            2,
            {"compared_packets": 2, "renewed_packets": renewed},
            spacing,
            0.1,
            0.5,
            self.now,
        )

    def measured(self):
        timing = self.timing
        self.assertTrue(timing.start("gateway", 2, self.now, duration=4))
        self.sample(timing, 5)
        self.sample(timing, 5)
        self.assertEqual(timing.candidate, 6)
        self.assertIsNone(timing.latest)
        self.sample(timing, 6)
        self.sample(timing, 6)
        self.assertFalse(timing.active)
        self.assertEqual(timing.interval("gateway"), 6)
        return timing

    def test_field_startup_delay_and_late_poll_do_not_inflate_automatic(self):
        timing = self.timing
        timing.periodic = False
        timing.start("gateway", 2, self.now, duration=45.29)
        self.assertEqual(timing.candidate, 5)
        self.sample(timing, 104.537)
        self.assertEqual(timing.candidate, 5)
        self.assertFalse(timing.samples)
        self.assertEqual(timing.discarded_windows, 1)
        for spacing in (5, 5, 6, 6):
            self.sample(timing, spacing)
        self.assertEqual(timing.interval("gateway"), 6)
        self.assertEqual(timing.status, "measured")

    def test_upgrade_remeasures_legacy_inflated_profile_without_losing_evidence(self):
        timing = self.measured()
        legacy = timing.checkpoint()
        legacy.pop("timing_policy")
        legacy["latest"] = {
            **legacy["latest"],
            "interval_seconds": 132,
            "samples": [
                {
                    "interval": 132,
                    "spacing": 132,
                    "duration": 0.3,
                    "maximum_age": 5,
                    "compared": 2,
                    "renewed": 2,
                    "passed": True,
                }
                for _ in range(2)
            ],
        }
        auto = discovery.HttpTiming(minimum_interval=0, periodic=False)
        auto.restore(legacy, "gateway")
        self.assertEqual(auto.interval("gateway"), 132)
        self.assertTrue(auto.requested)
        auto.start("gateway", 2, self.now, duration=0.3, revalidate=False)
        self.assertEqual(auto.candidate, 1)
        self.assertEqual(auto.latest["interval_seconds"], 132)
        for spacing in (1, 1, 2, 2):
            self.sample(auto, spacing)
        self.assertEqual(auto.interval("gateway"), 2)
        self.assertEqual(auto.previous["interval_seconds"], 132)

    def test_latency_widening_requires_repeated_slow_responses_and_can_recover(self):
        timing = self.timing
        timing.periodic = False
        timing.start("gateway", 2, self.now, duration=4)
        for index in range(2):
            self.now += timedelta(seconds=12)
            timing.observe(
                "gateway",
                2,
                {"compared_packets": 2, "renewed_packets": 2},
                12,
                8,
                1,
                self.now,
            )
            self.assertEqual(timing.candidate, 5 if index == 0 else 10)
        for spacing in (10, 10, 12, 12):
            self.sample(timing, spacing)
        self.assertEqual(timing.interval("gateway"), 12)
        self.assertTrue(
            timing.check_health(
                "gateway",
                2,
                {"compared_packets": 2, "renewed_packets": 2},
                12,
                0.3,
                1,
                self.now,
            )
        )
        self.assertTrue(timing.requested)
        timing.start("gateway", 2, self.now, duration=0.3)
        self.assertEqual(timing.candidate, 1)

    def test_partial_route_renewal_gets_one_nonqualifying_window(self):
        for repeated in (False, True):
            with self.subTest(repeated=repeated):
                timing = discovery.HttpTiming(minimum_interval=0, periodic=False)
                timing.start("gateway", 2, self.now, duration=4)
                evidence = {
                    "compared_packets": 2,
                    "renewed_packets": 1,
                    "routes": [
                        {"status": "renewed"},
                        {"status": "not_renewed"},
                    ],
                }
                self.now += timedelta(seconds=5)
                timing.observe("gateway", 2, evidence, 5, 0.1, 2, self.now)
                self.assertEqual(timing.candidate, 5)
                self.assertFalse(timing.samples[-1]["passed"])
                self.assertEqual(timing.consecutive, 0)
                self.assertEqual(
                    timing.samples[-1]["reason"], "partial_renewal_pending"
                )
                if repeated:
                    self.now += timedelta(seconds=5)
                    timing.observe("gateway", 2, evidence, 5, 0.1, 2, self.now)
                    self.assertEqual(timing.candidate, 10)
                    self.assertIsNone(timing.latest)
                else:
                    for spacing in (5, 5, 6, 6):
                        self.sample(timing, spacing)
                    self.assertEqual(timing.interval("gateway"), 6)
                    self.assertTrue(
                        all(
                            sample["passed"] for sample in timing.latest["samples"][-2:]
                        )
                    )

    def test_renewal_only_widening_can_reprobe_lower_and_restore_on_failure(self):
        timing = self.timing
        timing.periodic = False
        timing.start("gateway", 2, self.now, duration=4)
        self.sample(timing, 5, renewed=0)
        self.sample(timing, 10, renewed=0)
        for spacing in (20, 20, 23, 23):
            self.sample(timing, spacing)
        self.assertEqual(timing.interval("gateway"), 23)
        # Newly verified healthy cadence can converge without waiting five minutes.
        for _ in range(2):
            self.now += timedelta(seconds=23)
            timing.check_health(
                "gateway",
                2,
                {"compared_packets": 2, "renewed_packets": 2},
                23,
                0.2,
                1,
                self.now,
            )
        self.assertTrue(timing.requested)
        timing.start("gateway", 2, self.now, duration=0.2)
        self.assertEqual(timing.candidate, 12)
        self.sample(timing, 12, renewed=1)
        self.assertEqual(timing.status, "lower_trial_rejected")
        self.assertEqual(timing.interval("gateway"), 23)
        self.assertFalse(timing.due(self.now))
        for _ in range(2):
            self.now += timedelta(seconds=23)
            timing.check_health(
                "gateway",
                2,
                {"compared_packets": 2, "renewed_packets": 2},
                23,
                0.2,
                1,
                self.now,
            )
        self.assertFalse(timing.requested)
        self.now += timedelta(minutes=5)
        for _ in range(2):
            self.now += timedelta(seconds=23)
            timing.check_health(
                "gateway",
                2,
                {"compared_packets": 2, "renewed_packets": 2},
                23,
                0.2,
                1,
                self.now,
            )
        timing.start("gateway", 2, self.now, duration=0.2)
        for spacing in (12, 12, 14, 14):
            self.sample(timing, spacing)
        self.assertEqual(timing.interval("gateway"), 14)
        self.assertEqual(timing.previous["interval_seconds"], 23)

    def test_complete_rejected_lower_trial_refines_after_restart(self):
        timing = self.timing
        timing.periodic = False
        timing.start("gateway", 2, self.now, duration=4)
        self.sample(timing, 5, renewed=0)
        self.sample(timing, 10, renewed=0)
        for spacing in (20, 20, 23, 23):
            self.sample(timing, spacing)
        working = timing.latest

        def healthy(owner):
            self.now += timedelta(seconds=23)
            owner.check_health(
                "gateway",
                2,
                {"compared_packets": 2, "renewed_packets": 2},
                23,
                0.2,
                1,
                self.now,
            )

        healthy(timing)
        healthy(timing)
        self.assertTrue(timing.requested)
        timing.start("gateway", 2, self.now, duration=0.2)
        self.assertEqual(timing.candidate, 12)
        self.sample(timing, 12, renewed=0)
        self.assertEqual(timing.status, "lower_trial_rejected")
        self.assertEqual(timing.latest, working)
        self.assertEqual(timing.lower_trial_candidate("gateway", 2, 23), 16)
        self.assertEqual(timing.lower_trial_candidate("other", 2, 23), 12)
        self.assertEqual(timing.lower_trial_candidate("gateway", 3, 23), 12)

        restored = discovery.HttpTiming(minimum_interval=0, periodic=False)
        restored.restore(timing.checkpoint(), "gateway")
        healthy(restored)
        healthy(restored)
        self.assertFalse(restored.requested)
        self.assertEqual(restored.latest, working)
        self.now += timedelta(minutes=5)
        healthy(restored)
        self.assertTrue(restored.requested)
        restored.start("gateway", 2, self.now, duration=0.2)
        self.assertEqual(restored.candidate, 16)
        for spacing in (16, 16, 19):
            self.sample(restored, spacing)
            self.assertEqual(restored.latest, working)
        self.sample(restored, 19)
        self.assertEqual(restored.interval("gateway"), 19)
        self.assertEqual(restored.previous, working)
        self.assertEqual(restored.status, "measured")

    def test_transient_route_loss_does_not_replace_verified_profile(self):
        timing = self.measured()
        original = timing.latest
        self.assertTrue(
            timing.check_health("missing-route", 1, None, None, None, None, self.now)
        )
        self.assertIs(timing.latest, original)
        self.assertFalse(timing.due(self.now))
        self.assertEqual(timing.interval("missing-route"), 5)
        timing.check_health(
            "gateway",
            2,
            {"compared_packets": 2, "renewed_packets": 2},
            6,
            0.1,
            0.5,
            self.now,
        )
        self.assertIs(timing.latest, original)
        self.assertEqual(timing.interval("gateway"), 6)

    def test_commission_measures_and_confirms_margin(self):
        timing = self.measured()
        self.assertEqual(timing.status, "measured")
        self.assertEqual(len(timing.latest["samples"]), 4)
        self.assertEqual(timing.interval("different"), discovery.MIN_SCAN_INTERVAL)

    def test_recalibration_result_is_distinct_from_verified_profile(self):
        timing = self.measured()
        verified_at = timing.latest["finished_at"]
        self.assertEqual(timing.last_result["status"], "measured")
        self.now += timedelta(days=7)
        self.assertTrue(timing.due(self.now))
        timing.start("gateway", 2, self.now)
        timing.finish(self.now, "http_failure")
        self.assertEqual(timing.last_result["status"], "http_failure")
        self.assertEqual(timing.latest["finished_at"], verified_at)
        self.assertEqual(timing.next_due(), self.now + timedelta(minutes=5))
        restored = discovery.HttpTiming(minimum_interval=0)
        restored.restore(timing.checkpoint(), "gateway")
        self.assertEqual(restored.last_result, timing.last_result)
        self.assertEqual(restored.latest["finished_at"], verified_at)
        self.assertEqual(restored.next_due(), timing.next_due())
        changed = discovery.HttpTiming(
            minimum_interval=0, recurrence=timedelta(days=14)
        )
        changed.restore(timing.checkpoint(), "gateway")
        self.assertEqual(changed.next_due(), self.now + timedelta(minutes=5))
        self.assertEqual(changed.latest["finished_at"], verified_at)

    def test_interrupted_calibration_retries_without_periodic_preference(self):
        for verified in (False, True):
            for reason in (
                "http_failure",
                "source_recovery",
                "probe_budget_exhausted",
                "no_supported_interval",
            ):
                with self.subTest(verified=verified, reason=reason):
                    timing = (
                        self.measured()
                        if verified
                        else discovery.HttpTiming(minimum_interval=0)
                    )
                    timing.periodic = False
                    profile = timing.latest
                    timing.request()
                    timing.start("gateway", 2, self.now, duration=0.1)
                    if reason == "http_failure":
                        self.assertTrue(timing.observe_failure(self.now))
                    else:
                        timing.finish(self.now, reason)
                    due = self.now + timedelta(minutes=5)
                    self.assertEqual(timing.next_due(), due)
                    self.assertFalse(timing.due(self.now))
                    self.assertEqual(timing.latest, profile)
                    restored = discovery.HttpTiming(minimum_interval=0, periodic=False)
                    restored.restore(timing.checkpoint(), "gateway")
                    self.assertEqual(restored.status, reason)
                    self.assertEqual(restored.latest, profile)
                    self.assertEqual(restored.next_due(), due)
                    self.assertTrue(restored.due(due))
                    self.assertTrue(restored.start("gateway", 2, due, duration=0.1))
                    self.assertFalse(restored.samples)
                    self.assertIsNone(restored.recovery_at)
                    self.timing = discovery.HttpTiming(minimum_interval=0)

    def test_cache_widens_without_fabricating_success(self):
        timing = self.timing
        timing.start("gateway", 2, self.now, duration=4)
        self.sample(timing, 5, renewed=0)
        self.assertEqual(timing.candidate, 10)
        self.sample(timing, 10, renewed=1)
        self.assertEqual(timing.candidate, 20)
        self.sample(timing, 20, renewed=0)
        self.assertFalse(
            timing.budget_available(self.now, include_next=True, startup=True)
        )
        timing.finish(self.now, "probe_budget_exhausted")
        self.assertIsNone(timing.latest)
        self.assertEqual(timing.interval("gateway"), discovery.MIN_SCAN_INTERVAL)

    def test_exhausted_initial_search_resumes_on_same_cohort(self):
        timing = discovery.HttpTiming(minimum_interval=0, periodic=False)
        timing.start("gateway", 2, self.now, duration=0.1)
        for interval in (1, 2, 4):
            self.sample(timing, interval, renewed=0)
        self.assertEqual(timing.candidate, 8)
        timing.finish(self.now, "probe_budget_exhausted")
        self.assertIsNone(timing.latest)
        self.assertEqual(timing.interval("gateway"), discovery.MIN_SCAN_INTERVAL)
        due = self.now + timedelta(minutes=5)
        self.assertEqual(timing.next_due(), due)
        self.assertFalse(timing.due(self.now))

        checkpoint = timing.checkpoint()
        restored = discovery.HttpTiming(minimum_interval=0, periodic=False)
        restored.restore(checkpoint, "gateway")
        self.assertEqual(restored.next_due(), due)
        self.assertTrue(restored.due(due))
        self.assertTrue(restored.start("gateway", 2, due, duration=0.1))
        self.assertEqual(restored.candidate, 8)
        self.assertFalse(restored.confirming)
        self.now = due
        self.sample(restored, 8)
        self.sample(restored, 8)
        self.assertEqual(restored.candidate, 10)
        self.assertIsNone(restored.latest)
        self.sample(restored, 10)
        self.assertIsNone(restored.latest)
        self.sample(restored, 10)
        self.assertEqual(restored.interval("gateway"), 10)
        self.assertEqual(restored.status, "measured")
        self.assertIsNone(restored.next_due())

        for count, minimum, manual in ((3, 0, False), (2, 3, False), (2, 0, True)):
            fresh = discovery.HttpTiming(minimum_interval=minimum, periodic=False)
            fresh.restore(checkpoint, "gateway")
            if manual:
                fresh.request()
            fresh.start("gateway", count, self.now, duration=0.1)
            self.assertEqual(fresh.candidate, max(1, minimum))
            self.assertIsNone(fresh.latest)

    def test_warm_exhausted_search_retains_profile_and_resumes_candidate(self):
        timing = self.measured()
        verified = timing.latest
        timing.periodic = False
        timing.request()
        timing.start("gateway", 2, self.now, duration=0.1)
        for interval in (1, 2, 4):
            self.sample(timing, interval, renewed=0)
        self.assertEqual(timing.candidate, 8)
        timing.finish(self.now, "probe_budget_exhausted")
        self.assertEqual(timing.latest, verified)
        self.assertEqual(timing.interval("gateway"), 6)
        due = timing.next_due()
        restored = discovery.HttpTiming(minimum_interval=0, periodic=False)
        restored.restore(timing.checkpoint(), "gateway")
        self.assertEqual(restored.latest, verified)
        self.assertTrue(restored.start("gateway", 2, due, duration=0.1))
        self.assertEqual(restored.candidate, 8)
        self.assertFalse(restored.samples)
        self.assertFalse(restored.confirming)
        self.now = due
        for interval in (8, 8, 10, 10):
            self.sample(restored, interval)
        self.assertEqual(restored.interval("gateway"), 10)
        self.assertEqual(restored.previous, verified)

    def test_legacy_exhausted_search_without_deadline_retries(self):
        timing = discovery.HttpTiming(minimum_interval=0, periodic=False)
        timing.start("gateway", 2, self.now, duration=0.1)
        timing.finish(self.now, "probe_budget_exhausted")
        checkpoint = timing.checkpoint()
        checkpoint["recovery_at"] = None
        restored = discovery.HttpTiming(minimum_interval=0, periodic=False)
        restored.restore(checkpoint, "gateway")
        due = self.now + timedelta(minutes=5)
        self.assertEqual(restored.next_due(), due)
        self.assertFalse(restored.due(self.now))
        self.assertTrue(restored.due(due))
        self.assertIsNone(restored.latest)

    def test_changed_minimum_discards_only_unfinished_trial(self):
        slow = discovery.HttpTiming(minimum_interval=60, periodic=False)
        self.assertTrue(slow.start("gateway", 2, self.now, duration=0.1))
        slow.finish(self.now, "startup_budget_exhausted")
        checkpoint = slow.checkpoint()

        same = discovery.HttpTiming(minimum_interval=60, periodic=False)
        same.restore(checkpoint, "gateway")
        self.assertTrue(same.startup_pending)
        self.assertTrue(same.due(self.now))
        same.start("gateway", 2, self.now, duration=0.1)
        self.assertEqual(same.candidate, 60)

        for stored in (
            checkpoint,
            {k: v for k, v in checkpoint.items() if k != "minimum_interval"},
        ):
            auto = discovery.HttpTiming(minimum_interval=0, periodic=False)
            auto.restore(stored, "gateway")
            self.assertFalse(auto.startup_pending)
            self.assertEqual(auto.interval("gateway"), 5)
            auto.start("gateway", 2, self.now, duration=0.1, revalidate=True)
            self.assertEqual(auto.candidate, 1)
            self.assertTrue(
                auto.budget_available(self.now, include_next=True, startup=True)
            )
            self.sample(auto, 1, renewed=0)
            self.assertEqual(auto.candidate, 2)
            self.sample(auto, 2, renewed=0)
            self.assertEqual(auto.candidate, 4)
            self.sample(auto, 4)
            self.sample(auto, 4)
            self.assertEqual(auto.candidate, 5)
            self.sample(auto, 5)
            self.sample(auto, 5)
            self.assertEqual(auto.interval("gateway"), 5)
            self.assertEqual(auto.status, "measured")
            self.assertIsNone(auto.next_due())

    def test_changed_minimum_preserves_compatible_verified_fallback(self):
        slow = discovery.HttpTiming(minimum_interval=60, periodic=False)
        slow.start("gateway", 2, self.now, duration=0.1)
        self.sample(slow, 60)
        self.sample(slow, 60)
        self.sample(slow, 69)
        self.sample(slow, 69)
        self.assertEqual(slow.latest["interval_seconds"], 69)
        auto = discovery.HttpTiming(minimum_interval=0, periodic=False)
        auto.restore(slow.checkpoint(), "gateway")
        self.assertEqual(auto.interval("gateway"), 69)
        self.assertTrue(auto.requested)
        auto.start("gateway", 2, self.now, duration=0.1)
        self.assertEqual(auto.candidate, 1)
        self.assertEqual(auto.latest, slow.latest)

    def test_early_foreground_reads_are_not_probe_windows(self):
        timing = self.timing
        timing.start("gateway", 2, self.now, duration=4)
        self.sample(timing, 1)
        self.assertEqual(timing.samples, [])
        self.sample(timing, 5, context="changed")
        self.assertTrue(timing.active)
        self.assertEqual(timing.samples, [])
        self.sample(timing, 5, context="changed")
        self.assertFalse(timing.active)
        self.assertEqual(timing.last_result["status"], "context_changed")
        self.assertTrue(timing.requested)

    def test_interrupted_timed_cohort_retries_after_timestamp_loss(self):
        for verified in (False, True):
            with self.subTest(verified=verified):
                self.timing = discovery.HttpTiming(minimum_interval=0, periodic=False)
                timing = self.measured() if verified else self.timing
                profile = timing.latest
                timing.request()
                timing.start("gateway", 2, self.now, duration=4)
                for attempt in range(2):
                    self.now += timedelta(seconds=5)
                    timing.observe(None, 0, None, 5, 0.1, None, self.now)
                    self.assertEqual(timing.active, attempt == 0)
                due = self.now + timedelta(minutes=5)
                self.assertEqual(timing.last_result["status"], "context_changed")
                self.assertEqual(timing.latest, profile)
                self.assertEqual(timing.next_due(), due)
                self.assertFalse(timing.requested)
                self.assertFalse(timing.due(self.now))
                # The ordinary poller can recover without a restart as well.
                timing.check_health("gateway", 2, None, None, None, None, self.now)
                self.assertFalse(timing.requested)
                self.assertTrue(timing.due(due))
                self.assertEqual(timing.next_due(), due)
                # Restart on the original timed cohort; a transient absence
                # must not silently cancel the unfinished calibration.
                restored = discovery.HttpTiming(minimum_interval=0, periodic=False)
                restored.restore(timing.checkpoint(), "gateway")
                self.assertEqual(restored.latest, profile)
                self.assertEqual(restored.status, "context_changed")
                self.assertEqual(restored.next_due(), due)
                if profile:
                    self.assertEqual(restored.interval("gateway"), 6)
                self.assertFalse(restored.due(due - timedelta(seconds=1)))
                self.assertTrue(restored.due(due))
                self.now = due
                restored.start("gateway", 2, self.now, duration=4)
                self.assertEqual(restored.samples, [])
                for spacing in (5, 5, 6, 6):
                    self.sample(restored, spacing)
                self.assertEqual(restored.status, "measured")
                self.assertEqual(restored.latest["interval_seconds"], 6)
                self.assertIsNone(restored.next_due())

    def test_restore_requires_same_verified_context(self):
        timing = self.measured()
        restored = discovery.HttpTiming(minimum_interval=0)
        restored.restore(timing.checkpoint(), "gateway")
        self.assertEqual(restored.interval("gateway"), 6)
        self.assertEqual(restored.status, "restored")
        restored.restore(timing.checkpoint(), "different")
        self.assertIsNone(restored.latest)
        self.assertEqual(restored.interval("different"), discovery.MIN_SCAN_INTERVAL)

    def test_user_minimum_and_missing_evidence_preserve_safe_interval(self):
        timing = discovery.HttpTiming(minimum_interval=60, periodic=False)
        self.assertTrue(timing.start("gateway", 2, self.now))
        self.assertEqual(timing.candidate, 60)
        self.assertEqual(timing.interval("gateway"), 60)
        self.assertFalse(self.timing.start(None, 0, self.now))
        self.assertEqual(self.timing.interval(None), discovery.MIN_SCAN_INTERVAL)

    def test_context_change_recommissions_with_periodic_opt_out(self):
        timing = self.measured()
        timing.periodic = False
        self.assertTrue(timing.check_health(None, 0, None, None, None, None, self.now))
        self.assertIsNotNone(timing.latest)
        self.assertFalse(timing.requested)
        self.assertTrue(
            timing.check_health("replacement", 2, None, None, None, None, self.now)
        )
        self.assertIsNotNone(timing.latest)
        self.assertFalse(timing.due(self.now))
        self.assertTrue(
            timing.check_health("replacement", 2, None, None, None, None, self.now)
        )
        self.assertIsNone(timing.latest)
        self.assertTrue(timing.due(self.now))
        self.assertEqual(timing.interval("replacement"), discovery.MIN_SCAN_INTERVAL)

    def test_untimed_recovery_consumes_deadline_and_retains_history(self):
        timing = self.measured()
        timing.periodic = False
        previous = timing.latest
        timing.recovery_at = self.now
        self.assertTrue(timing.due(self.now))
        self.assertFalse(timing.start(None, 0, self.now))
        self.assertIsNone(timing.recovery_at)
        self.assertFalse(timing.due(self.now))
        for _ in range(2):
            timing.check_health(None, 0, None, None, None, None, self.now)
            self.assertEqual(timing.status, "insufficient_timestamp_evidence")
            self.assertIs(timing.latest, previous)
            self.assertEqual(timing.interval(None), discovery.MIN_SCAN_INTERVAL)
            self.assertFalse(timing.due(self.now))
        self.assertTrue(
            timing.check_health("gateway", 2, None, None, None, None, self.now)
        )
        self.assertTrue(timing.requested)
        self.assertTrue(timing.start("gateway", 2, self.now, duration=0.1))
        self.assertEqual(timing.candidate, 1)
        self.assertIs(timing.latest, previous)

    def test_sustained_request_failure_retains_previous_working_interval(self):
        timing = self.measured()
        prior = {**timing.latest, "interval_seconds": 10}
        timing.previous = prior
        self.assertFalse(timing.observe_failure(self.now))
        self.assertEqual(timing.interval("gateway"), 6)
        self.assertFalse(timing.observe_failure(self.now))
        self.assertTrue(timing.observe_failure(self.now))
        self.assertEqual(timing.interval("gateway"), 10)
        self.assertEqual(timing.status, "rolled_back")
        self.assertIsNone(timing.previous)
        self.assertEqual(timing.last_result["status"], "measured")

    def test_required_rollback_recalibration_survives_opt_out_and_restart(self):
        timing = self.measured()
        timing.periodic = False
        actual_attempt = timing.last_attempt
        for _ in range(3):
            timing.observe_failure(self.now)
        due = self.now + timedelta(minutes=5)
        self.assertEqual(timing.last_attempt, actual_attempt)
        self.assertEqual(timing.next_due(), due)
        self.assertFalse(timing.due(self.now))
        restored = discovery.HttpTiming(minimum_interval=0, periodic=False)
        restored.restore(timing.checkpoint(), "gateway")
        self.assertEqual(restored.status, "rolled_back")
        self.assertEqual(restored.last_attempt, actual_attempt)
        self.assertEqual(restored.next_due(), due)
        self.assertTrue(restored.due(due))
        self.assertTrue(restored.start("gateway", 2, due))
        self.assertIsNone(restored.recovery_at)
        self.assertIsNone(restored.next_due())
        restored.finish(due, "http_failure")
        self.assertFalse(restored.due(due))

    def test_repeated_degradation_rolls_back_not_one_cached_poll(self):
        timing = self.measured()
        for index in range(3):
            changed = timing.check_health(
                "gateway",
                2,
                {"compared_packets": 2, "renewed_packets": 0},
                6,
                0.1,
                6,
                self.now,
            )
            self.assertEqual(changed, index == 2)
        self.assertIsNone(timing.latest)
        self.assertEqual(timing.interval("gateway"), discovery.MIN_SCAN_INTERVAL)
        self.assertEqual(timing.status, "renewal_degraded")
        self.assertIsNone(timing.recovery_at)
        self.assertTrue(timing.due(self.now))

    def test_healthy_renewal_continues_wider_with_periodic_opt_out(self):
        timing = self.timing
        timing.periodic = False
        timing.start("gateway", 2, self.now, duration=0.1)
        for spacing in (1, 1, 2, 2):
            self.sample(timing, spacing)
        self.assertEqual(timing.latest["interval_seconds"], 2)

        for _ in range(3):
            self.now += timedelta(seconds=2)
            timing.check_health(
                "gateway",
                2,
                {"compared_packets": 2, "renewed_packets": 0},
                2,
                0.1,
                2,
                self.now,
            )
        self.assertIsNone(timing.latest)
        self.assertTrue(timing.continuation_pending)
        self.assertTrue(timing.due(self.now))
        self.assertEqual(timing.last_result["candidate"], 4)
        self.assertEqual(timing.last_result["samples"][0]["interval"], 2)

        restored = discovery.HttpTiming(minimum_interval=0, periodic=False)
        restored.restore(timing.checkpoint(), "gateway")
        self.assertTrue(restored.due(self.now))
        self.assertTrue(restored.start("gateway", 2, self.now, revalidate=True))
        self.assertEqual(restored.candidate, 4)
        self.assertFalse(restored.confirming)
        for spacing in (4, 4, 5, 5):
            self.sample(restored, spacing)
        self.assertEqual(restored.latest["interval_seconds"], 5)
        self.assertEqual(restored.status, "measured")
        self.assertFalse(restored.due(self.now))

        changed = discovery.HttpTiming(minimum_interval=3, periodic=False)
        changed.restore(timing.checkpoint(), "gateway")
        self.assertFalse(changed.continuation_pending)
        changed.start("gateway", 2, self.now, duration=0.1)
        self.assertEqual(changed.candidate, 3)

    def test_field_probe_window_limit_retains_only_pending_confirmation(self):
        timing = discovery.HttpTiming(minimum_interval=0, periodic=False)
        timing.start("gateway", 2, self.now, duration=0.1)
        for spacing, renewed in (
            (1, 0),
            (2, 0),
            (4, 0),
            (8, 2),
            (8, 2),
            (10, 0),
            (20, 2),
            (20, 2),
        ):
            self.sample(timing, spacing, renewed=renewed)
        self.assertEqual(len(timing.samples), 8)
        self.assertEqual(timing.candidate, 23)
        self.assertFalse(timing.budget_available(self.now))
        self.sample(timing, 23)
        self.assertIsNone(timing.latest)
        self.assertEqual(timing.last_result["status"], "probe_budget_exhausted")
        self.assertTrue(timing.last_result["confirmation_pending"])
        self.assertEqual(timing.next_due(), self.now + timedelta(minutes=5))

        checkpoint = timing.checkpoint()
        invalid = {
            **checkpoint,
            "last_result": {
                **checkpoint["last_result"],
                "samples": checkpoint["last_result"]["samples"][:-1],
            },
        }
        for stored, context in ((invalid, "gateway"), (checkpoint, "replacement")):
            restored = discovery.HttpTiming(minimum_interval=0, periodic=False)
            restored.restore(stored, context)
            restored.start(context, 2, self.now, duration=0.1)
            self.assertFalse(restored.confirming)
            self.assertEqual(restored.candidate, 1)

        self.now = timing.next_due()
        timing.start("gateway", 2, self.now, duration=0.1)
        self.assertTrue(timing.confirming)
        self.sample(timing, 23)
        self.assertIsNone(timing.latest)
        self.sample(timing, 23)
        self.assertEqual(timing.interval("gateway"), 23)

    def test_budget_exhaustion_resumes_measured_margin_without_publishing_it(self):
        for reason in ("probe_budget_exhausted", "startup_budget_exhausted"):
            with self.subTest(reason=reason):
                timing = discovery.HttpTiming(minimum_interval=0, periodic=False)
                timing.start("gateway", 2, self.now, duration=4)
                self.sample(timing, 5)
                self.sample(timing, 5)
                self.assertEqual(timing.candidate, 6)
                timing.finish(self.now, reason)
                self.assertIsNone(timing.latest)
                self.assertEqual(timing.interval("gateway"), 5)
                self.assertTrue(timing.last_result["confirmation_pending"])
                due = timing.next_due()
                restored = discovery.HttpTiming(minimum_interval=0, periodic=False)
                restored.restore(timing.checkpoint(), "gateway")
                self.assertEqual(restored.next_due(), due)
                self.assertTrue(restored.due(due))
                self.assertTrue(restored.start("gateway", 2, due, duration=0.1))
                self.assertEqual(restored.candidate, 6)
                self.assertTrue(restored.confirming)
                self.now = due
                self.sample(restored, 6)
                self.assertIsNone(restored.latest)
                self.sample(restored, 6)
                self.assertEqual(restored.interval("gateway"), 6)
                self.assertFalse(restored.due(self.now))

                changed = discovery.HttpTiming(minimum_interval=3, periodic=False)
                changed.restore(timing.checkpoint(), "gateway")
                self.assertIsNone(changed.recovery_at)
                self.assertTrue(changed.start("gateway", 2, self.now, duration=0.1))
                self.assertFalse(changed.confirming)
                self.assertEqual(changed.candidate, 3)

                failed = discovery.HttpTiming(minimum_interval=0, periodic=False)
                failed.restore(timing.checkpoint(), "gateway")
                failed.start("gateway", 2, self.now, duration=0.1)
                self.assertTrue(failed.confirming)
                failed.finish(self.now, "probe_budget_exhausted")
                self.assertFalse(failed.last_result.get("confirmation_pending"))
                self.assertFalse(failed.due(self.now))
                self.assertIsNone(failed.latest)

    def test_renewal_continuation_is_bounded_and_failed_margin_widens(self):
        timing = self.timing
        timing.periodic = False
        timing.start("gateway", 2, self.now, duration=0.1)
        self.sample(timing, 1)
        self.sample(timing, 1)
        self.assertEqual(timing.candidate, 2)
        self.sample(timing, 2, renewed=0)
        self.assertEqual(timing.candidate, 4)
        self.sample(timing, 4, renewed=0)
        self.assertEqual(timing.candidate, 8)
        timing.finish(self.now, "probe_budget_exhausted")
        self.assertIsNone(timing.latest)
        self.assertFalse(timing.due(self.now))

        timing.minimum_interval = timing.search_limit
        timing.start("gateway", 2, self.now, duration=timing.search_limit)
        for _ in range(2):
            self.sample(timing, timing.search_limit)
        self.assertEqual(timing.latest["interval_seconds"], timing.search_limit)
        for _ in range(3):
            self.now += timedelta(seconds=timing.search_limit)
            timing.check_health(
                "gateway",
                2,
                {"compared_packets": 2, "renewed_packets": 0},
                timing.search_limit,
                0.1,
                timing.search_limit,
                self.now,
            )
        self.assertIsNone(timing.latest)
        self.assertEqual(timing.status, "no_supported_interval")
        self.assertFalse(timing.due(self.now))
        due = self.now + timedelta(minutes=5)
        self.assertEqual(timing.next_due(), due)
        for legacy in (False, True):
            checkpoint = timing.checkpoint()
            if legacy:
                checkpoint["recovery_at"] = None
            restored = discovery.HttpTiming(
                minimum_interval=timing.minimum_interval, periodic=False
            )
            restored.restore(checkpoint, "gateway")
            self.assertEqual(restored.status, "no_supported_interval")
            self.assertIsNone(restored.latest)
            self.assertEqual(restored.next_due(), due)
            self.assertFalse(restored.due(self.now))
            self.assertTrue(restored.due(due))
            self.assertTrue(restored.start("gateway", 2, due))
            self.now = due
            self.sample(restored, restored.search_limit)
            self.sample(restored, restored.search_limit)
            self.assertEqual(restored.status, "measured")
            self.assertIsNone(restored.next_due())
            self.now = due - timedelta(minutes=5)

    def test_failed_maximum_probe_retries_after_recovery(self):
        timing = discovery.HttpTiming(
            minimum_interval=discovery.DEFAULT_SCAN_INTERVAL, periodic=False
        )
        timing.request()
        timing.start("gateway", 2, self.now, duration=0.1)
        self.assertEqual(timing.candidate, timing.search_limit)
        self.sample(timing, timing.search_limit, renewed=0)
        self.assertEqual(timing.status, "no_supported_interval")
        self.assertIsNone(timing.latest)
        due = self.now + timedelta(minutes=5)
        self.assertEqual(timing.next_due(), due)
        self.assertFalse(timing.due(self.now))
        self.assertTrue(timing.due(due))
        changed = discovery.HttpTiming(minimum_interval=0, periodic=False)
        changed.restore(timing.checkpoint(), "gateway")
        self.assertIsNone(changed.recovery_at)
        self.assertTrue(changed.requested)
        self.assertTrue(timing.start("gateway", 2, due))
        self.now = due
        self.sample(timing, timing.search_limit)
        self.assertIsNone(timing.latest)
        self.sample(timing, timing.search_limit)
        self.assertEqual(timing.status, "measured")
        self.assertIsNone(timing.next_due())


class VBusPerformanceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(UTC)
        self.snapshot = SimpleNamespace(
            controller=SimpleNamespace(
                address=0x7112, channel=0, serial="gateway", source="BX Plus"
            ),
            changeset=123,
            capabilities={
                str(index): SimpleNamespace(
                    name=f"verified_{index}",
                    index=index,
                    matches=lambda inventory: bool(inventory),
                )
                for index in range(16)
            },
            configuration={},
            current_read_binding=lambda uid, cap: True,
        )
        self.inventory = {"verified": True}

    def test_benchmark_excludes_unverified_or_withdrawn_live_bindings(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        config = importlib.import_module(f"{PACKAGE}.configuration")
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        relay = parameters.RelayCapability(
            parameters.RelayGroup("controller", 0x7112, "Relais_Regler", (1982,)),
            1,
            1982,
            123,
            controller,
            controller,
            False,
            2,
        )
        setting = config.Setting("NativeOption", 41000, "Option", "switch", True)
        cap = config.ConfigurationCapability(setting, controller, controller, 123, 1)
        state = parameters.RelayDiscovery(
            None,
            {relay.unique_id: relay},
            {},
            controller=controller,
            changeset=123,
            configuration={cap.unique_id: cap},
        )
        inventory = (controller,)
        expected = ((relay.name, relay.index), (setting.name, setting.index))
        self.assertEqual(discovery.performance_parameters(state, inventory), expected)
        for blocked in (
            replace(state, unverified_bindings=frozenset({relay.unique_id})),
            replace(state, group_status={"controller": "not_registered_or_present"}),
        ):
            self.assertEqual(
                discovery.performance_parameters(blocked, inventory), expected[1:]
            )
        self.assertEqual(
            discovery.performance_parameters(
                replace(state, property_reasons={setting.name: "read_refused"}),
                inventory,
            ),
            expected[:1],
        )
        self.assertFalse(
            discovery.performance_parameters(replace(state, changeset=124), inventory)
        )

    def observe(self, test, names, *, refuse=False):
        rows = {
            name: vbus.ParameterObservation(index, 1, "read")
            for name, index in names.items()
        }
        if refuse:
            name = next(iter(names))
            rows[name] = vbus.ParameterObservation(names[name], None, "read_refused")
        test.record(
            names,
            rows,
            {"occupied_grant_seconds": 0.0},
            {
                "sessions": 1,
                "read_requests": len(names),
                "occupied_grant_seconds": 0.8,
                "phase_timings": {"acquire": {"count": 1, "total_seconds": 2.0}},
            },
            2.5,
            (20, 0),
            (20, 0),
        )

    def test_manual_stages_and_periodic_checkpoint(self):
        test = discovery.VBusPerformanceTest(release_version="1.3.2")
        self.assertFalse(test.plan(self.snapshot, self.inventory, self.now))
        test.request()
        sizes = []
        while test.due(self.now):
            names = test.plan(self.snapshot, self.inventory, self.now)
            sizes.append(len(names))
            self.observe(test, names)
        self.assertEqual(sizes, [1] * 3 + [4] * 3 + [8] * 3 + [16] * 3)
        report = test.latest
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["release_version"], "1.3.2")
        legacy = {
            key: value for key, value in report.items() if key != "release_version"
        }
        self.assertEqual(discovery.restore_performance_report(legacy), legacy)
        self.assertEqual(report["maximum_verified_batch"], 16)
        self.assertEqual(report["samples"][0]["phase_seconds"], {"acquire": 2.0})
        self.assertNotIn("verified_0", json.dumps(report))
        restored = discovery.VBusPerformanceTest(periodic=True)
        restored.restore(test.checkpoint("gateway"), "gateway")
        self.assertEqual(restored.latest, report)
        deadline = restored.next_due()
        self.assertFalse(restored.due(self.now))
        self.assertTrue(restored.due(deadline))
        self.assertEqual(len(restored.plan(self.snapshot, self.inventory, deadline)), 1)
        restored.finish("entry_unloaded", deadline)
        self.assertEqual(restored.previous, report)
        self.assertTrue(restored.report()["comparable"])
        self.assertEqual(restored.report()["comparison_status"], "comparable")
        self.assertEqual(len(report["workload_digest"]), 64)

    def test_periodic_transient_stop_queues_only_one_eligible_retry(self):
        for reason in ("release_unconfirmed", "transport_fault", "http_not_current"):
            with self.subTest(reason=reason):
                test = discovery.VBusPerformanceTest(periodic=True)
                self.assertTrue(test.plan(self.snapshot, self.inventory, self.now))
                test.finish(reason, self.now)
                self.assertTrue(test.requested)
                self.assertIsNone(test.next_due())
                self.assertTrue(test.plan(self.snapshot, self.inventory, self.now))
                self.assertTrue(test.commissioning_retry_used)
                test.finish(reason, self.now)
                self.assertFalse(test.requested)
                due = self.now + timedelta(minutes=5)
                self.assertEqual(test.next_due(), due)
                self.assertFalse(test.due(self.now))
                test.recurrence = timedelta(days=14)
                self.assertEqual(test.next_due(), due)
                self.assertTrue(test.due(due))

    def test_manual_transient_stop_queues_only_one_eligible_retry(self):
        for reason in ("transport_fault", "release_unconfirmed", "http_not_current"):
            with self.subTest(reason=reason):
                test = discovery.VBusPerformanceTest(periodic=False)
                test.request_recalibration()
                self.assertTrue(test.plan(self.snapshot, self.inventory, self.now))
                test.finish(reason, self.now)
                self.assertTrue(test.requested)
                self.assertTrue(test.plan(self.snapshot, self.inventory, self.now))
                self.assertTrue(test.commissioning_retry_used)
                test.finish(reason, self.now)
                self.assertFalse(test.requested)
                due = self.now + timedelta(minutes=5)
                self.assertEqual(test.next_due(), due)
                self.assertFalse(test.due(self.now))
                restored = discovery.VBusPerformanceTest(periodic=False)
                restored.restore(test.checkpoint("gateway"), "gateway")
                restored.reconcile_live_context(self.snapshot, None, self.now)
                self.assertEqual(restored.next_due(), due)
                self.assertTrue(restored.due(due))
                self.assertTrue(restored.plan(self.snapshot, self.inventory, due))
                self.assertIsNone(restored.recovery_at)
                self.assertFalse(restored.commissioning_retry_used)

    def test_parameter_access_error_retries_only_after_backoff(self):
        test = discovery.VBusPerformanceTest(periodic=False)
        test.request_recalibration()
        self.assertTrue(test.plan(self.snapshot, self.inventory, self.now))
        test.finish("parameter_access_error", self.now)
        self.assertEqual(test.latest["status"], "stopped")
        self.assertEqual(test.commissioning_status, "deferred")
        self.assertFalse(test.requested)
        due = self.now + timedelta(minutes=5)
        self.assertEqual(test.next_due(), due)
        self.assertFalse(test.due(self.now))
        restored = discovery.VBusPerformanceTest(periodic=False)
        restored.restore(test.checkpoint("gateway"), "gateway")
        restored.reconcile_live_context(self.snapshot, None, self.now)
        self.assertEqual(restored.next_due(), due)
        self.assertFalse(restored.plan(self.snapshot, self.inventory, self.now))
        self.assertTrue(restored.plan(self.snapshot, self.inventory, due))
        restored.finish("parameter_access_error", due)
        self.assertEqual(restored.next_due(), due + timedelta(minutes=5))

    def test_recovered_release_is_not_verified_calibration_evidence(self):
        test = discovery.VBusPerformanceTest(periodic=False)
        test.request_recalibration()
        names = test.plan(self.snapshot, self.inventory, self.now)
        observations = {
            name: vbus.ParameterObservation(index, 2, "read")
            for name, index in names.items()
        }
        test.record(
            names,
            observations,
            {},
            {
                "sessions": 1,
                "release_failures": 1,
                "release_deadline_misses": 1,
                "release_unconfirmed_sessions": 0,
            },
            2.5,
            (20, 0),
            (20, 0),
        )
        self.assertEqual(test.latest["reason"], "release_deadline_missed")
        self.assertEqual(test.latest["maximum_verified_batch"], 0)
        self.assertFalse(
            discovery.verified_performance_sample(test.latest["samples"][0])
        )
        self.assertTrue(test.requested)
        self.assertEqual(discovery.restore_performance_report(test.latest), test.latest)
        # Exhausting the explicit spacing ladder must cancel its generic retry.
        test.retry_after_timing_fault(self.snapshot, 3)
        self.assertFalse(test.requested)

    def test_active_workload_survives_growth_beyond_batch_limit(self):
        test = discovery.VBusPerformanceTest(periodic=False)
        test.request()
        names = test.plan(self.snapshot, self.inventory, self.now)
        frozen = test.parameters
        self.assertEqual(len(frozen), discovery.BATCH_SIZE)
        self.observe(test, names)

        # A newly verified earlier-sorting relay displaces a still-valid
        # member of the initial top 16, not the underlying live mapping.
        self.snapshot.capabilities["new"] = SimpleNamespace(
            name="additional", index=99, matches=lambda inventory: bool(inventory)
        )
        eligible = discovery.performance_parameters(self.snapshot, self.inventory)
        self.assertEqual(len(eligible), discovery.BATCH_SIZE + 1)
        self.assertNotEqual(eligible[: discovery.BATCH_SIZE], frozen)
        self.assertTrue(set(frozen) <= set(eligible))
        while test.active:
            names = test.plan(self.snapshot, self.inventory, self.now)
            self.assertTrue(names)
            self.assertEqual(test.parameters, frozen)
            self.observe(test, names)
        self.assertEqual(test.latest["status"], "complete")
        self.assertEqual(test.latest["maximum_verified_batch"], discovery.BATCH_SIZE)

    def test_active_workload_rejects_removed_remapped_or_conflicting_parameter(self):
        for change in ("removed", "remapped", "conflict"):
            with self.subTest(change=change):
                self.setUp()
                test = discovery.VBusPerformanceTest(periodic=False)
                test.request()
                self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
                capability = self.snapshot.capabilities["0"]
                if change == "removed":
                    del self.snapshot.capabilities["0"]
                elif change == "remapped":
                    capability.index = 99
                else:
                    self.snapshot.capabilities["conflict"] = SimpleNamespace(
                        name=capability.name,
                        index=99,
                        matches=lambda inventory: bool(inventory),
                    )
                self.assertFalse(test.plan(self.snapshot, self.inventory, self.now))
                self.assertEqual(test.latest["reason"], "context_changed")
                self.assertFalse(test.active)
                self.assertTrue(test.requested)

    def test_commissioning_reuses_only_complete_matching_measurement(self):
        test = discovery.VBusPerformanceTest()
        self.assertFalse(test.compatible_measurement(self.snapshot))
        test.request()
        while test.due(self.now):
            self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
        self.assertTrue(test.compatible_measurement(self.snapshot))
        restored = discovery.VBusPerformanceTest()
        restored.restore(test.checkpoint("gateway"), "gateway")
        self.assertTrue(restored.compatible_measurement(self.snapshot))
        restored.keep_connected = False
        self.assertFalse(restored.compatible_measurement(self.snapshot))
        restored.keep_connected = True
        self.snapshot.changeset += 1
        self.assertFalse(restored.compatible_measurement(self.snapshot))
        self.snapshot.changeset -= 1
        restored.latest = {**restored.latest, "status": "stopped"}
        self.assertFalse(restored.compatible_measurement(self.snapshot))

    def test_scalar_batch_evidence_uses_verified_throughput_and_exact_context(self):
        test = discovery.VBusPerformanceTest(gateway_revision=("km2", "1", "2"))
        test.request()
        while test.due(self.now):
            self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
        controller = self.snapshot.controller
        changeset = self.snapshot.changeset
        self.assertEqual(test.measured_capture_batch(controller, changeset), 16)
        # Three genuine repeated measurements per size: a smaller grant
        # can outperform the largest verified batch without losing coverage.
        for sample in test.latest["samples"]:
            if sample["requested"] == 16:
                sample["elapsed_seconds"] = 6.0
        self.assertEqual(test.measured_capture_batch(controller, changeset), 8)
        restored = discovery.VBusPerformanceTest(gateway_revision=("km2", "1", "2"))
        restored.restore(test.checkpoint("gateway"), "gateway")
        self.assertEqual(restored.measured_capture_batch(controller, changeset), 8)
        self.assertIsNone(restored.measured_capture_batch(controller, changeset + 1))
        controller.source = "Replacement"
        self.assertIsNone(restored.measured_capture_batch(controller, changeset))
        controller.source = "BX Plus"
        restored.keep_connected = False
        self.assertIsNone(restored.measured_capture_batch(controller, changeset))
        restored.keep_connected = True
        restored.gateway_revision = ("km2", "1", "3")
        self.assertIsNone(restored.measured_capture_batch(controller, changeset))
        restored.gateway_revision = ("km2", "1", "2")
        # A matching hash is not sufficient when the report metadata disagrees.
        for key, invalid in (
            ("controller_address", controller.address ^ 1),
            ("changeset", changeset + 1),
            ("keep_connected", False),
            ("workload_digest", None),
            ("maximum_verified_batch", 0),
        ):
            original = restored.latest[key]
            restored.latest[key] = invalid
            self.assertFalse(restored.compatible_measurement(self.snapshot))
            self.assertIsNone(restored.measured_capture_batch(controller, changeset))
            restored.latest[key] = original
        self.assertEqual(restored.measured_capture_batch(controller, changeset), 8)
        restored.latest["status"] = "stopped"
        self.assertIsNone(restored.measured_capture_batch(controller, changeset))

    def test_transport_timing_requires_repeated_independent_grants(self):
        test = discovery.VBusPerformanceTest()
        test.request()
        while test.due(self.now):
            self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
        self.assertIsNone(test.measured_transport_profile(self.snapshot, 1.5, 10))
        for sample in test.latest["samples"][:3]:
            sample["timing"] = {
                "candidate": 1.8,
                "actual_gap": 1.85,
                "margin_confirmed": True,
            }
            sample["reused_connections"] = 1
        profile = test.measured_transport_profile(self.snapshot, 1.5, 10)
        self.assertEqual(profile["gap"], 1.8)
        self.assertEqual(profile["idle"], 3)
        self.assertEqual(profile["verified_grants"], 3)
        self.assertAlmostEqual(profile["load_fraction"], 0.8 / (2.5 + 1.85))
        restored = discovery.VBusPerformanceTest()
        restored.restore(test.checkpoint("gateway"), "gateway")
        self.assertEqual(
            restored.measured_transport_profile(self.snapshot, 1.5, 10), profile
        )
        replacement = SimpleNamespace(**vars(self.snapshot))
        replacement.changeset += 1
        self.assertIsNone(restored.measured_transport_profile(replacement, 1.5, 10))
        # Historical HTTP attribution remains readable, but does not gate
        # otherwise valid VBus evidence or the new checkpoint format.
        sample = test.latest["samples"][0]
        sample["timing"].update(
            http_context="a" * 64,
            renewal_revision=1,
            renewal_basis="quiet_after_probe",
        )
        restored.restore(test.checkpoint("gateway"), "gateway")
        self.assertEqual(
            restored.latest["samples"][0]["timing"]["renewal_basis"],
            "quiet_after_probe",
        )
        self.assertEqual(
            restored.measured_transport_profile(self.snapshot, 1.5, 10), profile
        )
        legacy = test.checkpoint("gateway")
        legacy["rejected_timing"] = profile["report"]
        restored.restore(legacy, "gateway")
        self.assertIsNone(restored.measured_transport_profile(self.snapshot, 1.5, 10))
        checkpoint = restored.checkpoint("gateway")
        self.assertNotIn("rejected_timing", checkpoint)
        self.assertIn(profile["report"], checkpoint["rejected_reports"])
        restored.restore(checkpoint, "gateway")
        self.assertIsNone(restored.measured_transport_profile(self.snapshot, 1.5, 10))

    def test_successful_parameter_reads_cannot_qualify_degraded_coverage(self):
        for before, after in (((95, 0), (89, 0)), ((95, 0), (95, 41))):
            with self.subTest(before=before, after=after):
                test = discovery.VBusPerformanceTest(periodic=False)
                test.request()
                names = test.plan(self.snapshot, self.inventory, self.now)
                test.record(
                    names,
                    {
                        name: vbus.ParameterObservation(index, 1, "read")
                        for name, index in names.items()
                    },
                    {},
                    {"sessions": 1, "read_requests": len(names)},
                    2.5,
                    before,
                    after,
                )
                report = test.latest
                self.assertEqual(report["reason"], "http_coverage_degraded")
                self.assertEqual(report["maximum_verified_batch"], 0)
                self.assertEqual(report["samples"][0]["verified"], len(names))
                self.assertFalse(test.active)
                self.assertFalse(test.requested)
                self.assertFalse(test.due(self.now))
                finished = datetime.fromisoformat(report["finished_at"])
                due = finished + timedelta(minutes=5)
                self.assertEqual(test.next_due(), due)
                self.assertEqual(test.commissioning_status, "deferred")
                self.assertIsNone(
                    test.measured_capture_batch(
                        self.snapshot.controller, self.snapshot.changeset
                    )
                )
                self.assertEqual(discovery.restore_performance_report(report), report)
                restored = discovery.VBusPerformanceTest(periodic=False)
                restored.restore(test.checkpoint("gateway"), "gateway")
                restored.reconcile_live_context(self.snapshot, None, finished)
                self.assertEqual(restored.next_due(), due)
                self.assertFalse(restored.due(due - timedelta(seconds=1)))
                self.assertTrue(restored.due(due))
                self.assertTrue(restored.plan(self.snapshot, self.inventory, due))
                self.assertIsNone(restored.recovery_at)

    def test_degraded_large_batch_remeasures_smaller_exact_workload(self):
        test = discovery.VBusPerformanceTest(periodic=False)
        test.request()
        for size in (1, 4, 8):
            for _ in range(discovery.PERFORMANCE_REPEATS):
                names = test.plan(self.snapshot, self.inventory, self.now)
                self.assertEqual(len(names), size)
                self.observe(test, names)
        names = test.plan(self.snapshot, self.inventory, self.now)
        self.assertEqual(len(names), 16)
        test.record(
            names,
            {
                name: vbus.ParameterObservation(index, 1, "read")
                for name, index in names.items()
            },
            {},
            {"sessions": 1, "read_requests": len(names)},
            2.5,
            (95, 0),
            (95, 1),
        )
        report = test.latest
        self.assertEqual(report["status"], "stopped")
        self.assertEqual(report["maximum_verified_batch"], 8)
        self.assertIsNone(
            test.measured_capture_batch(
                self.snapshot.controller, self.snapshot.changeset
            )
        )
        due = test.next_due()
        checkpoint = test.checkpoint("gateway")
        for changed in ("context", "workload", "manual"):
            with self.subTest(changed=changed):
                restored = discovery.VBusPerformanceTest(periodic=False)
                restored.restore(checkpoint, "gateway")
                snapshot = SimpleNamespace(**vars(self.snapshot))
                if changed == "context":
                    snapshot.changeset += 1
                elif changed == "workload":
                    snapshot.capabilities = dict(snapshot.capabilities)
                    snapshot.capabilities["0"] = SimpleNamespace(
                        name="changed",
                        index=42,
                        matches=lambda inventory: bool(inventory),
                    )
                else:
                    restored.request_recalibration()
                restored.plan(snapshot, self.inventory, due)
                self.assertEqual(len(restored.parameters), 16)
        restored = discovery.VBusPerformanceTest(periodic=False)
        restored.restore(checkpoint, "gateway")
        self.assertFalse(
            restored.plan(self.snapshot, self.inventory, due - timedelta(seconds=1))
        )
        with patch.object(discovery, "datetime", wraps=datetime) as clock:
            clock.now.return_value = due
            for size in (1, 4, 8):
                for _ in range(discovery.PERFORMANCE_REPEATS):
                    names = restored.plan(self.snapshot, self.inventory, due)
                    self.assertEqual(len(names), size)
                    self.observe(restored, names)
        self.assertFalse(restored.active)
        self.assertEqual(restored.latest["status"], "complete")
        self.assertEqual(restored.latest["maximum_verified_batch"], 8)
        self.assertEqual(restored.previous, report)
        self.assertNotEqual(
            restored.latest["workload_digest"], report["workload_digest"]
        )
        self.assertEqual(restored.report()["comparison_status"], "context_changed")
        self.assertEqual(
            restored.measured_capture_batch(
                self.snapshot.controller, self.snapshot.changeset
            ),
            8,
        )
        restored.request_recalibration()
        self.assertTrue(restored.plan(self.snapshot, self.inventory, due))
        self.assertEqual(len(restored.parameters), 16)

    def test_invalid_grants_cannot_support_batch_or_timing_evidence(self):
        test = discovery.VBusPerformanceTest()
        test.request()
        while test.due(self.now):
            self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
        samples = test.latest["samples"][:3]
        for sample in samples:
            sample["timing"] = {"candidate": 0, "actual_gap": 0.1}
            sample["reused_connections"] = 1
        self.assertIsNotNone(test.measured_transport_profile(self.snapshot, 0, 10))
        for key, invalid in (
            ("verified", 0),
            ("sessions", 2),
            ("failed_sessions", 1),
            ("release_failures", 1),
            ("read_resync_attempts", 1),
            ("elapsed_seconds", 0),
            ("http_current_after", 19),
            ("http_stale_after", 1),
        ):
            with self.subTest(key=key):
                sample = samples[0]
                original = sample[key]
                sample[key] = invalid
                self.assertFalse(discovery.verified_performance_sample(sample))
                self.assertIsNone(test.measured_transport_profile(self.snapshot, 0, 10))
                report = discovery.performance_report(
                    self.now, self.now, 0x7112, 123, True, samples, None
                )
                self.assertEqual(report["maximum_verified_batch"], 0)
                sample[key] = original
        # Timing evidence additionally requires measured occupancy, correct
        # TCP mode and a gap in the tested range.
        for key, invalid in (
            ("occupied_seconds", 0),
            ("reused_connections", 0),
            ("timing", {"candidate": 0, "actual_gap": 0.5}),
        ):
            with self.subTest(key=key):
                sample = samples[0]
                original = sample[key]
                sample[key] = invalid
                self.assertIsNone(test.measured_transport_profile(self.snapshot, 0, 10))
                sample[key] = original

    def test_timing_rollback_retains_working_report_after_failed_retunes(self):
        test = discovery.VBusPerformanceTest()
        test.request()
        while test.due(self.now):
            self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
        for sample in test.latest["samples"][:3]:
            sample["timing"] = {
                "candidate": 1.8,
                "actual_gap": 1.85,
                "margin_confirmed": True,
            }
            sample["reused_connections"] = 1
        working = test.measured_transport_profile(self.snapshot, 1.5, 10)
        self.assertIsNotNone(working)
        # Later incomplete retunes must not discard the accepted evidence.
        for _ in range(2):
            test.request()
            test.plan(self.snapshot, self.inventory, self.now)
            test.finish("transport_fault", self.now + timedelta(seconds=1))
        restored = discovery.VBusPerformanceTest()
        restored.restore(test.checkpoint("gateway"), "gateway")
        self.assertEqual(
            restored.measured_transport_profile(self.snapshot, 1.5, 10), working
        )
        restored.reject_timing(working["report"])
        self.assertIsNone(restored.measured_transport_profile(self.snapshot, 1.5, 10))

    def test_timing_sample_requires_the_candidate_gap_to_be_applied(self):
        test = discovery.VBusPerformanceTest(keep_connected=False)
        test.request()
        self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
        sample = test.samples[0]
        sample["tcp_connections"] = 1
        sample["timing"] = {
            "candidate": 0,
            "actual_gap": 0.05,
            "probe_gap_applied": False,
            "margin_confirmed": True,
        }
        self.assertIsNone(test._timing_sample(sample))
        sample["timing"]["probe_gap_applied"] = True
        self.assertEqual(test._timing_sample(sample), sample["timing"])
        while test.active:
            self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
        restored = discovery.restore_performance_report(test.latest)
        self.assertEqual(restored["samples"][0]["timing"]["probe_gap_applied"], True)
        test.latest["samples"][0]["timing"]["probe_gap_applied"] = "yes"
        self.assertIsNone(discovery.restore_performance_report(test.latest))

    def test_warm_verification_and_bounded_grant_retry(self):
        test = discovery.VBusPerformanceTest()
        test.request()
        while test.due(self.now):
            self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
        for sample in test.latest["samples"][:3]:
            sample["timing"] = {
                "candidate": 0,
                "actual_gap": 0.05,
                "margin_confirmed": True,
            }
            sample["reused_connections"] = 1
        profile = test.measured_transport_profile(self.snapshot, 0, 10)
        self.assertIsNotNone(profile)
        timing = {
            "report": profile["report"],
            "background_gap_seconds": profile["gap"],
        }
        self.assertTrue(test.prepare_warm_verification(self.snapshot, timing))
        self.assertEqual(test.probe_candidate(self.snapshot, 0, 10), 0)
        self.assertTrue(test.margin_confirmed(0))
        test.commissioning_status = "running"
        # A retained profile is not evidence that the new attempt passed.
        test.latest = {**test.latest, "finished_at": "new attempt"}
        test.resolve_commissioning(timing)
        self.assertTrue(test.requested)
        self.assertEqual(test.commissioning_status, "deferred")
        test.requested = False
        test.resolve_commissioning(timing, self.now)
        self.assertFalse(test.requested)
        self.assertEqual(test.commissioning_status, "retained_profile")
        self.assertEqual(test.next_due(), self.now + timedelta(minutes=5))
        self.assertFalse(test.due(self.now))

    def test_nonzero_gap_requires_measured_margin(self):
        test = discovery.VBusPerformanceTest(periodic=False)
        test.request()
        while test.due(self.now):
            self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
        for sample in test.latest["samples"][:3]:
            sample["timing"] = {
                "candidate": 0.5,
                "actual_gap": 0.51,
                "margin_confirmed": False,
            }
            sample["reused_connections"] = 1
        self.assertIsNone(test.measured_transport_profile(self.snapshot, 0, 10))
        self.assertTrue(test.prepare_margin_confirmation(self.snapshot, 0.5, 10))
        gap = test.probe_candidate(self.snapshot, 0, 10)
        self.assertEqual(gap, 0.575)
        self.assertTrue(test.margin_confirmed(gap))
        self.assertTrue(test.requested)

    def test_later_manual_and_periodic_calibrations_reset_attempt_budget(self):
        for periodic in (False, True):
            with self.subTest(periodic=periodic):
                test = discovery.VBusPerformanceTest(periodic=periodic)
                test.commissioning_status = "profile_verified"
                test.commissioning_retry_used = True
                test.retry_probe_gap = 1.0
                if not periodic:
                    test.request_recalibration()
                    self.assertTrue(test.requested)
                    self.assertEqual(test.commissioning_status, "deferred")
                test.plan(self.snapshot, self.inventory, self.now)
                self.assertTrue(test.active)
                self.assertFalse(test.commissioning_retry_used)
                self.assertIsNone(test.retry_probe_gap)
                test.request_recalibration()
                self.assertFalse(test.requested)
                self.assertTrue(test.active)

    def test_transport_rejection_preserves_the_measured_wider_retry(self):
        test = discovery.VBusPerformanceTest(periodic=False)
        test.reconcile_live_context(self.snapshot, None, self.now)
        test.retry_after_timing_fault(self.snapshot, 0)
        self.assertEqual(test.probe_candidate(self.snapshot, 0, 10), 0.05)
        test.reconcile_live_context(self.snapshot, "prior", self.now)
        self.assertEqual(test.probe_candidate(self.snapshot, 0, 10), 0.05)
        replacement = SimpleNamespace(**vars(self.snapshot))
        replacement.changeset += 1
        test.reconcile_live_context(replacement, "prior", self.now)
        self.assertEqual(test.probe_candidate(replacement, 0, 10), 0)

    def test_probe_preview_preserves_retry_evidence_across_context_changes(self):
        test = discovery.VBusPerformanceTest()
        test.retry_after_timing_fault(self.snapshot, 0)
        test.confirming_probe_gap = 0.1
        evidence = (
            test.retry_probe_context,
            test.retry_probe_gap,
            test.confirming_probe_gap,
        )
        self.assertEqual(test.peek_probe_candidate(self.snapshot, 0, 10), 0.05)
        replacement = SimpleNamespace(**vars(self.snapshot))
        replacement.changeset += 1
        self.assertEqual(test.peek_probe_candidate(replacement, 0, 10), 0)
        self.assertIsNone(test.peek_probe_candidate(replacement, 5, 10))
        self.assertEqual(
            (test.retry_probe_context, test.retry_probe_gap, test.confirming_probe_gap),
            evidence,
        )
        self.assertEqual(test.probe_candidate(replacement, 0, 10), 0)
        self.assertEqual(
            (test.retry_probe_context, test.retry_probe_gap, test.confirming_probe_gap),
            (None, None, None),
        )

    def test_calibration_request_generation_changes_only_for_new_requests(self):
        test = discovery.VBusPerformanceTest()
        test.request()
        generation = test.request_generation
        test.request()
        self.assertEqual(test.request_generation, generation)
        test.defer_recovery(self.now)
        test.request()
        self.assertEqual(test.request_generation, generation + 1)

    def test_failed_timed_grant_without_sample_widens_after_recovery(self):
        # Exercise the actual coordinator's fault branch, not only the gap
        # ladder in isolation. No completed adjacent grant is available.
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name
            in (
                "_async_performance_step",
                "_calibration_block_reason",
            )
        ]
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        for phase, current, widen, no_entry in (
            ("acquire", True, True, False),
            ("response", True, True, False),
            ("release", True, True, False),
            ("connect", True, False, False),
            ("response", False, False, False),
            ("acquire", True, True, True),
        ):
            with self.subTest(phase=phase, current=current):
                test = discovery.VBusPerformanceTest(periodic=False)
                test.request_recalibration()
                snapshot = self.snapshot
                snapshot.incomplete = False
                snapshot.failed_objects = ()
                snapshot.known_relays = {}
                snapshot.operational_deadline = MagicMock(return_value=30)
                transport = {
                    "minimum_cooldown_seconds": 0,
                    "default_idle_seconds": 10,
                }
                read = AsyncMock(side_effect=vbus.VBusTransientError("fault", phase))
                api = SimpleNamespace(
                    parameter_timing=MagicMock(return_value=transport),
                    parameter_cooldown_remaining=MagicMock(return_value=0),
                    parameter_candidate_cost=MagicMock(return_value=1),
                    parameter_load_wait=MagicMock(return_value=0),
                    parameter_transport_health=MagicMock(
                        side_effect=[
                            {},  # eligibility before admission
                            {},  # eligibility under the owner
                            {},  # pre-grant snapshot
                            {
                                "sessions": 1,
                                "failed_sessions": 1,
                                "consecutive_transport_failures": 1,
                                **(
                                    {
                                        "physical_recovery_pending": False,
                                        "post_write_recovery": False,
                                        "recent_sessions": [
                                            {
                                                "request_kind": "calibration",
                                                "operation": "read",
                                                "physical_grants": 0,
                                                "entry_uncertain": False,
                                                "acquisition_censored_interval": None,
                                                "failure": {"phase": "acquire"},
                                            }
                                        ],
                                    }
                                    if no_entry
                                    else {}
                                ),
                            },
                        ]
                    ),
                    read_configuration_batch=MagicMock(),
                )
                owner = SimpleNamespace(
                    runtime=SimpleNamespace(
                        closing=False, capture_task=None, performance_test=test
                    ),
                    telemetry=SimpleNamespace(
                        data={},
                        last_update_success=True,
                        fallback_keys=set(),
                        stale_http_keys=set(),
                        unobserved_module_keys=set(),
                        http_timing=SimpleNamespace(active=False),
                    ),
                    _post_write=None,
                    api=api,
                    hass=object(),
                    data=snapshot,
                    _lock=asyncio.Lock(),
                    _control_recovery=False,
                    _pending_relay_recovery=set(),
                    _pending_names=set(),
                    _pending_weekly_owners=set(),
                    has_priority_control_work=MagicMock(return_value=False),
                    _background_read_gap=MagicMock(return_value=5),
                    _operational_refresh_interval=MagicMock(
                        return_value=timedelta(seconds=30)
                    ),
                    _configuration_catalog=MagicMock(return_value=None),
                    _due_measurement_plans=MagicMock(return_value=({}, {}, None)),
                    _prioritize_control_recovery=MagicMock(),
                )
                namespace = {
                    "datetime": datetime,
                    "UTC": UTC,
                    "monotonic": perf_counter,
                    "partial": partial,
                    "parameter_read_slot": parameters.parameter_read_slot,
                    "plan_identity": importlib.import_module(
                        f"{PACKAGE}.grant_protocol"
                    ).plan_identity,
                    "GrantNotReady": importlib.import_module(
                        f"{PACKAGE}.grant_protocol"
                    ).GrantNotReady,
                    "device_inventory": lambda data: self.inventory,
                    "find_profile": MagicMock(
                        side_effect=[
                            (None, snapshot.controller),
                            (None, snapshot.controller if current else object()),
                            (None, snapshot.controller if current else object()),
                        ]
                    ),
                    "performance_parameters": discovery.performance_parameters,
                    "run_parameter_job": read,
                    "VBusTransientError": vbus.VBusTransientError,
                    "VBusError": vbus.VBusError,
                    "_parameter_grant_failed": lambda error: True,
                    "transport_requires_control_recovery": importlib.import_module(
                        f"{PACKAGE}.grant_protocol"
                    ).transport_requires_control_recovery,
                    "_LOGGER": logging.getLogger(__name__),
                }
                exec(  # noqa: S102
                    compile(
                        ast.Module(body=methods, type_ignores=[]), str(path), "exec"
                    ),
                    namespace,
                )
                owner._calibration_block_reason = types.MethodType(
                    namespace["_calibration_block_reason"], owner
                )
                owner._ordinary_kind = MagicMock(return_value="calibration")

                async def physical(
                    _kind, operation, *args, read=read, owner=owner, **_authority
                ):
                    return await read(owner.hass, operation, *args)

                owner._async_physical_grant = physical
                owner._capture_waiting = False
                asyncio.run(
                    namespace["_async_performance_step"](owner, snapshot, snapshot)
                )
                self.assertFalse(test.active)
                self.assertNotIn("timing", test.latest["samples"][0])
                self.assertTrue(test.requested)
                self.assertEqual(test.retry_probe_gap, 0.05 if widen else None)
                if no_entry:
                    owner._prioritize_control_recovery.assert_not_called()
                else:
                    owner._prioritize_control_recovery.assert_called_once()
                read.assert_awaited_once()

    def test_vbus_workload_defers_optional_http_trial_and_seals_once(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name
            in (
                "_async_performance_step",
                "_calibration_block_reason",
                "_complete_performance",
                "_sync_transport_timing",
                "_operating_timing_key",
            )
        ]
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        snapshot = self.snapshot
        snapshot.incomplete = False
        snapshot.failed_objects = ()
        snapshot.known_relays = {}
        snapshot.operational_deadline = MagicMock(return_value=30)
        test = discovery.VBusPerformanceTest(periodic=False, keep_connected=False)
        test.request_recalibration()
        transport = {
            "minimum_cooldown_seconds": 0,
            "default_idle_seconds": 10,
            "cooldown_seconds": 1.5,
        }
        health = {
            "sessions": 0,
            "tcp_connections": 0,
            "occupied_grant_seconds": 0,
            "recent_sessions": (),
        }
        clock = iter(range(1000))
        published = []
        make_plan_identity = importlib.import_module(
            f"{PACKAGE}.grant_protocol"
        ).plan_identity

        async def read(_hass, _method, _live, _controller, names, _layout, *_args):
            candidate = _args[-1] if _args else None
            health["sessions"] += 1
            health["tcp_connections"] += 1
            health["occupied_grant_seconds"] += 0.8
            health["last_inter_grant_seconds"] = 0.01
            health["recent_sessions"] = (
                *health["recent_sessions"][-31:],
                {
                    "attempt_id": health["sessions"],
                    "request_kind": "calibration",
                    "operation": "read",
                    "physical_grants": 1,
                    "healthy_grant": True,
                    "plan_identity": (
                        make_plan_identity(
                            "calibration",
                            snapshot.controller,
                            snapshot.changeset,
                            tuple(sorted(names.items())),
                            candidate,
                        ),
                        "transport-context",
                    ),
                    "timing_probe_gap": (candidate if health["sessions"] > 1 else None),
                },
            )
            return {
                name: vbus.ParameterObservation(index, 1, "read")
                for name, index in names.items()
            }

        def configure(profile):
            transport["report"] = profile["report"] if profile else None
            transport["background_gap_seconds"] = profile["gap"] if profile else None

        api = SimpleNamespace(
            product_details={},
            parameter_timing=lambda: dict(transport),
            parameter_cooldown_remaining=MagicMock(return_value=0),
            parameter_candidate_cost=MagicMock(return_value=1),
            parameter_load_wait=MagicMock(return_value=0),
            parameter_transport_health=lambda: dict(health),
            configure_parameter_timing=MagicMock(side_effect=configure),
            read_configuration_batch=MagicMock(),
        )
        namespace = {
            "datetime": datetime,
            "UTC": UTC,
            "monotonic": lambda: next(clock),
            "partial": partial,
            "parameter_read_slot": parameters.parameter_read_slot,
            "plan_identity": importlib.import_module(
                f"{PACKAGE}.grant_protocol"
            ).plan_identity,
            "GrantNotReady": importlib.import_module(
                f"{PACKAGE}.grant_protocol"
            ).GrantNotReady,
            "device_inventory": lambda data: self.inventory,
            "find_profile": MagicMock(return_value=(None, snapshot.controller)),
            "performance_parameters": discovery.performance_parameters,
            "run_parameter_job": AsyncMock(side_effect=read),
            "VBusTransientError": vbus.VBusTransientError,
            "VBusError": vbus.VBusError,
            "_parameter_grant_failed": lambda error: False,
            "transport_requires_control_recovery": importlib.import_module(
                f"{PACKAGE}.grant_protocol"
            ).transport_requires_control_recovery,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )

        class Owner(SimpleNamespace):
            _sync_transport_timing = namespace["_sync_transport_timing"]
            _operating_timing_key = namespace["_operating_timing_key"]
            _complete_performance = namespace["_complete_performance"]
            _calibration_block_reason = namespace["_calibration_block_reason"]
            _calibration_wait_identity = MagicMock(return_value=None)
            _ordinary_kind = MagicMock(return_value="calibration")
            _capture_waiting = False

        owner = Owner(
            runtime=SimpleNamespace(
                closing=False,
                capture_task=None,
                performance_test=test,
                notify_capture=lambda: published.append(
                    (transport["report"], test.commissioning_status)
                ),
            ),
            # No verified HTTP timing profile is required.
            telemetry=SimpleNamespace(
                data={},
                fallback_keys=set(),
                stale_http_keys=set(),
                unobserved_module_keys=set(),
                http_timing=SimpleNamespace(active=False),
                last_update_success=True,
                observed_inventory=self.inventory,
                http_timing_evidence=MagicMock(return_value=("timed", 1, 0)),
            ),
            _post_write=None,
            api=api,
            hass=object(),
            data=snapshot,
            _lock=asyncio.Lock(),
            _control_recovery=False,
            _pending_relay_recovery=set(),
            _pending_names=set(),
            _pending_weekly_owners=set(),
            has_priority_control_work=MagicMock(return_value=False),
            _background_read_gap=MagicMock(return_value=5),
            _operational_refresh_interval=MagicMock(return_value=timedelta(seconds=30)),
            _configuration_catalog=MagicMock(return_value=None),
            _due_measurement_plans=MagicMock(return_value=({}, {}, None)),
            _operating_ids=MagicMock(return_value=set(snapshot.capabilities)),
            _operating_timing_context=None,
            _reset_operating_timing=MagicMock(),
        )

        async def physical(_kind, operation, *args, **_authority):
            return await namespace["run_parameter_job"](owner.hass, operation, *args)

        owner._async_physical_grant = physical
        owner._sync_transport_timing(snapshot)
        owner._operating_timing_context = owner._operating_timing_key(
            snapshot, transport
        )
        owner._sync_transport_timing(snapshot)
        owner._reset_operating_timing.assert_not_called()
        namespace["find_profile"].return_value = (None, object())
        owner._sync_transport_timing(snapshot)
        owner._reset_operating_timing.assert_called_once()
        owner._operating_timing_context = None
        namespace["find_profile"].return_value = (None, snapshot.controller)
        owner.telemetry.fallback_keys.add("verified_alternative")
        self.assertIsNone(owner._calibration_block_reason(snapshot))
        # Optional failed selectors must not indefinitely defer a read-only
        # benchmark once the installed control cohort has recovered.
        optional = parameters.RelayDiscovery(
            profile=None,
            capabilities={},
            group_status={},
            controller=snapshot.controller,
            changeset=snapshot.changeset,
            incomplete=True,
            failed_objects=(("optional", 1),),
        )
        self.assertIsNone(owner._calibration_block_reason(optional))
        self.assertEqual(
            owner._calibration_block_reason(replace(optional, failed_objects=())),
            "unresolved_controls",
        )
        static = SimpleNamespace(
            setting=parameters.Setting("Preference", 100, "Preference", "switch", True)
        )
        self.assertIsNone(
            owner._calibration_block_reason(
                replace(optional, retained_settings={"static": (static, self.now)})
            )
        )
        missing_control = SimpleNamespace(
            setting=parameters.Setting(
                "Heating_Betriebsart", 101, "Mode", "select", True
            )
        )
        self.assertEqual(
            owner._calibration_block_reason(
                replace(
                    optional,
                    retained_settings={"known": (missing_control, self.now)},
                )
            ),
            "unresolved_controls",
        )
        self.assertEqual(
            owner._calibration_block_reason(
                replace(
                    optional,
                    retained_relays={
                        "relay": (SimpleNamespace(current_option="Auto"), self.now)
                    },
                )
            ),
            "unresolved_controls",
        )
        owner.telemetry.last_update_success = False
        self.assertEqual(owner._calibration_block_reason(snapshot), "http_not_current")
        owner.telemetry.last_update_success = True
        step = namespace["_async_performance_step"]
        owner.telemetry.http_timing.active = True
        self.assertEqual(owner._calibration_block_reason(snapshot), "http_calibration")
        asyncio.run(step(owner, snapshot, snapshot))
        self.assertFalse(test.active)
        owner.telemetry.http_timing.active = False
        owner._post_write = object()
        self.assertEqual(
            owner._calibration_block_reason(snapshot), "control_work_pending"
        )
        asyncio.run(step(owner, snapshot, snapshot))
        self.assertFalse(test.active)
        owner._post_write = None
        for index in range(12):
            if index:
                health["sessions"] += 1
                health["tcp_connections"] += 1
                health["last_inter_grant_seconds"] = 0.01
                health["recent_sessions"] = (
                    *health["recent_sessions"][-31:],
                    {
                        "attempt_id": health["sessions"],
                        "request_kind": "inventory",
                        "operation": "read",
                        "physical_grants": 1,
                        "healthy_grant": True,
                        "timing_probe_gap": None,
                    },
                )
            asyncio.run(step(owner, snapshot, snapshot))
        self.assertEqual(test.commissioning_status, "profile_verified")
        self.assertEqual(test.latest["maximum_verified_batch"], 16)
        self.assertEqual(transport["report"], test.latest["finished_at"])
        self.assertEqual(transport["background_gap_seconds"], 0)
        self.assertEqual(published, [(test.latest["finished_at"], "profile_verified")])
        self.assertFalse(test.due(self.now))
        asyncio.run(step(owner, snapshot, snapshot))
        self.assertEqual(health["sessions"], 23)
        self.assertEqual(namespace["run_parameter_job"].await_count, 12)
        # User load cap remains a hard gate, not a bypass for read-only trials.
        test.request_recalibration()
        api.parameter_load_wait.return_value = 10
        asyncio.run(step(owner, snapshot, snapshot))
        self.assertEqual(health["sessions"], 23)
        self.assertEqual(test.wait_reason, "communication_load_limit")
        self.assertEqual(len(published), 1)

        # Interrupt an admitted recalibration after its first real workload
        # step. Manual override keeps absolute priority; Auto resumes a
        # fresh read-only workload even with recurring calibration disabled.
        api.parameter_load_wait.return_value = 0
        asyncio.run(step(owner, snapshot, snapshot))
        self.assertTrue(test.active)
        self.assertEqual(health["sessions"], 24)
        snapshot.known_relays = {"relay": SimpleNamespace(current_option="On")}
        asyncio.run(step(owner, snapshot, snapshot))
        self.assertFalse(test.active)
        self.assertEqual(test.latest["reason"], "manual_override")
        self.assertEqual(health["sessions"], 24)
        self.assertTrue(test.requested)
        asyncio.run(step(owner, snapshot, snapshot))
        self.assertEqual(health["sessions"], 24)
        self.assertEqual(len(published), 1)
        snapshot.known_relays["relay"].current_option = "Auto"
        for _ in range(12):
            asyncio.run(step(owner, snapshot, snapshot))
        self.assertEqual(health["sessions"], 36)
        self.assertEqual(test.latest["status"], "complete")
        self.assertEqual(test.commissioning_status, "profile_verified")
        self.assertEqual(len(published), 2)
        self.assertFalse(test.due(self.now))

    def test_timing_fault_ladder_is_bounded(self):
        test = discovery.VBusPerformanceTest(periodic=False)
        for gap, expected in zip(
            (0, 0.05, 0.1, 0.25, 0.5, 1, 1.5, 2, 3),
            (0.05, 0.1, 0.25, 0.5, 1, 1.5, 2, 3, None),
            strict=True,
        ):
            test.requested = False
            test.retry_after_timing_fault(self.snapshot, gap, self.now)
            self.assertEqual(
                test.retry_probe_gap, expected if expected is not None else gap
            )
            self.assertEqual(test.requested, expected is not None)
        self.assertEqual(test.commissioning_status, "insufficient_timing_evidence")
        self.assertFalse(test.due(self.now))
        self.assertEqual(test.next_due(), self.now + timedelta(minutes=5))

    def test_exhausted_spacing_recovery_preserves_owner_and_gap_after_restart(self):
        test = discovery.VBusPerformanceTest(periodic=False)
        test.reconcile_live_context(self.snapshot, None, self.now)
        test.request_recalibration()
        self.assertTrue(test.plan(self.snapshot, self.inventory, self.now))
        test.finish("transport_fault", self.now)
        test.retry_after_timing_fault(self.snapshot, 3, self.now)
        due = self.now + timedelta(minutes=5)
        checkpoint = test.checkpoint("gateway")
        for changed in (False, True):
            restored = discovery.VBusPerformanceTest(periodic=False)
            restored.restore(checkpoint, "gateway")
            self.assertEqual(
                restored.commissioning_status, "insufficient_timing_evidence"
            )
            snapshot = SimpleNamespace(**vars(self.snapshot))
            if changed:
                snapshot.changeset += 1
            restored.reconcile_live_context(snapshot, None, self.now)
            if changed:
                self.assertTrue(restored.requested)
                self.assertIsNone(restored.recovery_at)
                self.assertEqual(restored.probe_candidate(snapshot, 0, 10), 0)
                continue
            restored.reconcile_live_context(snapshot, "rejected", self.now)
            self.assertEqual(restored.next_due(), due)
            self.assertFalse(restored.plan(snapshot, self.inventory, self.now))
            self.assertEqual(restored.probe_candidate(snapshot, 0, 10), 3)
            self.assertTrue(restored.plan(snapshot, self.inventory, due))
            self.assertEqual(restored.probe_candidate(snapshot, 0, 10), 3)
            self.assertIsNone(restored.recovery_at)
            self.assertFalse(restored.commissioning_retry_used)

    def test_live_context_change_recommissions_without_periodic_schedule(self):
        test = discovery.VBusPerformanceTest(periodic=False)
        test.reconcile_live_context(self.snapshot, None, self.now)
        self.assertFalse(test.due(self.now))
        test.request()
        names = test.plan(self.snapshot, self.inventory, self.now)
        self.observe(test, names)
        missing = SimpleNamespace(controller=None, changeset=None)
        test.reconcile_live_context(missing, None, self.now)
        self.assertTrue(test.active)
        replacement = SimpleNamespace(**vars(self.snapshot))
        replacement.changeset += 1
        test.reconcile_live_context(replacement, None, self.now)
        self.assertEqual(test.latest["reason"], "context_changed")
        self.assertTrue(test.requested)
        self.assertFalse(test.active)
        test.plan(replacement, self.inventory, self.now)
        self.assertFalse(test.plan(self.snapshot, self.inventory, self.now))
        self.assertEqual(test.latest["reason"], "context_changed")
        self.assertTrue(test.requested)

    def test_diagnostics_distinguish_attempt_and_applied_profile(self):
        diagnostics = importlib.import_module(f"{PACKAGE}.diagnostics")
        test = discovery.VBusPerformanceTest()
        test.request()
        while test.due(self.now):
            self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
        first = test.latest["finished_at"]
        test.request()
        self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
        test.finish("transport_fault", self.now + timedelta(seconds=1))
        summary = diagnostics.performance_summary(test, {"report": first})
        self.assertEqual(summary["last_verified_at"], first)
        self.assertEqual(summary["last_recalibration_result"], "stopped")
        self.assertFalse(summary["last_recalibration_applied"])
        summary = diagnostics.performance_summary(test, {"rejected_report": first})
        self.assertIsNone(summary["last_verified_at"])
        self.assertEqual(summary["rejected_timing_at"], first)

    def test_stage_summary_uses_verified_grants_and_separates_http_staleness(self):
        diagnostics = importlib.import_module(f"{PACKAGE}.diagnostics")
        test = discovery.VBusPerformanceTest()
        test.request()
        while test.due(self.now):
            self.observe(test, test.plan(self.snapshot, self.inventory, self.now))
        samples = test.latest["samples"]
        samples[0]["http_current_before"] = 95
        samples[0]["http_current_after"] = 95
        samples[0]["http_stale_before"] = 95
        samples[0]["http_stale_after"] = 95
        self.assertTrue(discovery.verified_performance_sample(samples[0]))
        samples[1]["release_failures"] = 1
        self.assertEqual(samples[1]["status"], "passed")
        self.assertFalse(discovery.verified_performance_sample(samples[1]))
        stage = diagnostics.performance_summary(test)["latest"]["stages"]["1"]
        self.assertEqual(stage["passed"], 2)
        self.assertEqual(stage["samples"], 3)
        self.assertEqual(stage["max_http_stale_before"], 95)
        self.assertEqual(stage["max_http_stale_after"], 95)

    def test_comparison_requires_exact_workload_and_keeps_legacy_reports(self):
        test = discovery.VBusPerformanceTest(release_version="1.3.2")

        def run():
            test.request()
            names = test.plan(self.snapshot, self.inventory, self.now)
            self.observe(test, names)
            test.finish("entry_unloaded", self.now)

        run()
        first = test.latest
        test.release_version = "1.3.3"
        run()
        self.assertTrue(test.report()["comparable"])
        self.assertNotEqual(first["release_version"], test.latest["release_version"])
        self.snapshot.capabilities["0"].index = 99
        run()
        self.assertFalse(test.report()["comparable"])
        self.assertEqual(test.report()["comparison_status"], "context_changed")
        run()
        self.assertTrue(test.report()["comparable"])
        self.snapshot.controller = SimpleNamespace(
            address=0x7112, channel=1, serial="gateway", source="BX Plus"
        )
        run()
        self.assertFalse(test.report()["comparable"])
        legacy = {
            key: value for key, value in test.latest.items() if key != "workload_digest"
        }
        restored = discovery.VBusPerformanceTest()
        restored.restore(
            {"serial": "gateway", "latest": test.latest, "previous": legacy},
            "gateway",
        )
        self.assertEqual(restored.previous, legacy)
        self.assertFalse(restored.report()["comparable"])
        self.assertEqual(
            restored.report()["comparison_status"], "workload_not_recorded"
        )

    def test_active_measurement_cannot_mix_gateway_revisions(self):
        test = discovery.VBusPerformanceTest(gateway_revision=("km2", "1", "2"))
        test.request()
        names = test.plan(self.snapshot, self.inventory, self.now)
        context = test.profile_context(
            self.snapshot.controller, self.snapshot.changeset
        )
        self.observe(test, names)
        test.gateway_revision = ("km2", "1", "3")
        self.assertFalse(test.plan(self.snapshot, self.inventory, self.now))
        self.assertEqual(test.latest["reason"], "context_changed")
        self.assertEqual(test.latest["profile_context"], context)
        self.assertFalse(test.compatible_measurement(self.snapshot))

    def test_refusal_stops_without_promoting_partial_stage(self):
        test = discovery.VBusPerformanceTest(periodic=True)
        for _ in range(3):
            names = test.plan(self.snapshot, self.inventory, self.now)
            self.observe(test, names)
        names = test.plan(self.snapshot, self.inventory, self.now)
        self.assertEqual(len(names), 4)
        self.observe(test, names, refuse=True)
        self.assertEqual(test.latest["reason"], "read_refused")
        self.assertEqual(test.latest["maximum_verified_batch"], 1)
        self.assertEqual(test.latest["samples"][-1]["verified"], 3)
        self.assertFalse(test.due(self.now))

    def test_layout_change_and_foreign_checkpoint_are_not_reused(self):
        test = discovery.VBusPerformanceTest(periodic=True)
        names = test.plan(self.snapshot, self.inventory, self.now)
        self.observe(test, names)
        self.snapshot.changeset += 1
        self.assertFalse(test.plan(self.snapshot, self.inventory, self.now))
        self.assertEqual(test.latest["reason"], "context_changed")
        self.assertEqual(test.latest["maximum_verified_batch"], 0)
        restored = discovery.VBusPerformanceTest()
        restored.restore(test.checkpoint("foreign"), "gateway")
        self.assertIsNone(restored.latest)


class StartupCommissioningTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_vbus_start_does_not_wait_for_http_trial(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "_async_start_parameters"
        )
        restore = AsyncMock()
        unsubscribe = MagicMock()
        namespace = {
            "callback": lambda fn: fn,
            "monotonic": lambda: 100,
            "_async_restore_and_resume": restore,
            "_async_restore_capture": AsyncMock(),
            "_listen_for_observation_saves": MagicMock(),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        relay = SimpleNamespace(
            async_refresh=AsyncMock(),
            last_update_success=True,
            data=SimpleNamespace(controller=object()),
            _control_recovery=False,
            _pending_relay_recovery=set(),
            async_add_listener=MagicMock(return_value=unsubscribe),
        )
        runtime = SimpleNamespace(
            closing=False,
            vbus_coordinator=relay,
            coordinator=SimpleNamespace(
                http_startup_trial=True,
            ),
            checkpoint_error="checkpoint_waiting_for_controller",
            capture=None,
            discovery_retry_after=None,
            parameter_start_task=None,
        )

        def schedule(hass, coroutine, name):
            return asyncio.create_task(coroutine)

        entry = SimpleNamespace(
            async_on_unload=MagicMock(),
            async_create_background_task=MagicMock(side_effect=schedule),
        )
        await namespace["_async_start_parameters"](None, entry, runtime)
        relay.async_refresh.assert_awaited_once()
        restore.assert_awaited_once_with(None, entry, runtime)
        entry.async_create_background_task.assert_not_called()
        listener = relay.async_add_listener.call_args.args[0]
        listener()
        runtime.coordinator.http_startup_trial = False
        listener()
        restore.assert_awaited_once_with(None, entry, runtime)
        entry.async_create_background_task.assert_not_called()
        remove = entry.async_on_unload.call_args.args[0]
        remove()
        remove()
        unsubscribe.assert_called_once()

    async def test_manual_recalibration_keeps_protocol_refreshes_independent(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "async_request_communication_recalibration"
        )
        namespace = {"asyncio": asyncio, "HomeAssistantError": RuntimeError}
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        request = namespace["async_request_communication_recalibration"]
        http_release = asyncio.Event()
        vbus_requested = asyncio.Event()
        vbus_release = asyncio.Event()
        scheduled = []

        async def vbus_refresh():
            vbus_requested.set()
            await vbus_release.wait()

        def create_task(coro):
            task = asyncio.create_task(coro)
            scheduled.append(task)
            return task

        owner = SimpleNamespace(
            hass=SimpleNamespace(async_create_task=create_task),
            http_timing=SimpleNamespace(request=MagicMock()),
            async_request_refresh=AsyncMock(side_effect=http_release.wait),
            _http_runtime=SimpleNamespace(
                closing=False,
                performance_test=SimpleNamespace(request_recalibration=MagicMock()),
                vbus_coordinator=SimpleNamespace(
                    async_request_refresh=AsyncMock(side_effect=vbus_refresh)
                ),
            ),
        )
        task = asyncio.create_task(request(owner))
        try:
            await asyncio.wait_for(vbus_requested.wait(), timeout=1)
            self.assertFalse(task.done())
            owner.http_timing.request.assert_called_once_with()
            performance_test = owner._http_runtime.performance_test
            performance_test.request_recalibration.assert_called_once_with()
            http_release.set()
            await asyncio.wait_for(task, timeout=1)
            self.assertEqual(len(scheduled), 1)
            self.assertFalse(scheduled[0].done())
        finally:
            http_release.set()
            vbus_release.set()
            await asyncio.gather(task, *scheduled, return_exceptions=True)
        self.assertIsNone(scheduled[0].exception())
        # Cancellation of the HTTP service caller must not cancel an
        # independent VBus refresh already restoring native inventory.
        http_release.clear()
        vbus_release.clear()
        vbus_requested.clear()
        task = asyncio.create_task(request(owner))
        try:
            await asyncio.wait_for(vbus_requested.wait(), timeout=1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(len(scheduled), 2)
            self.assertFalse(scheduled[1].done())
        finally:
            http_release.set()
            vbus_release.set()
            await asyncio.gather(task, *scheduled, return_exceptions=True)
        self.assertIsNone(scheduled[1].exception())

        owner._http_runtime.command_only = True
        await request(owner)
        self.assertEqual(len(scheduled), 2)
        self.assertEqual(
            owner._http_runtime.performance_test.request_recalibration.call_count, 2
        )
        owner._http_runtime.command_only = False
        owner._http_runtime.vbus_coordinator = None
        await request(owner)
        self.assertEqual(owner.async_request_refresh.await_count, 4)
        self.assertEqual(len(scheduled), 2)
        owner._http_runtime.closing = True
        with self.assertRaises(RuntimeError):
            await request(owner)
        self.assertEqual(len(scheduled), 2)

    def test_vbus_inventory_deadline_is_independent_of_http_cadence(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        tree = ast.parse(path.read_text(encoding="utf-8"))
        nodes = [
            node
            for node in ast.walk(tree)
            if (
                isinstance(node, ast.FunctionDef)
                and node.name == "_next_refresh_interval"
            )
            or (
                isinstance(node, ast.Assign)
                and any(
                    isinstance(target, ast.Name)
                    and target.id == "INVENTORY_REFRESH_INTERVAL"
                    for target in node.targets
                )
            )
        ]
        namespace = {
            "datetime": datetime,
            "UTC": UTC,
            "timedelta": timedelta,
            "monotonic": lambda: 100,
            "MIN_SCAN_INTERVAL": 5,
            "STATIC_PROPERTY_REFRESH_INTERVAL": timedelta(seconds=60),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        owner = SimpleNamespace(
            runtime=SimpleNamespace(
                performance_test=discovery.VBusPerformanceTest(periodic=False)
            ),
            telemetry=SimpleNamespace(
                update_interval=timedelta(seconds=5), observed_inventory=()
            ),
            _configuration_catalog=MagicMock(return_value=None),
            _ordinary_requests=MagicMock(return_value={}),
            _project_next_operating_grant=MagicMock(return_value=None),
            _operating_targets={},
            _anchor_operating_targets=MagicMock(return_value={}),
            api=SimpleNamespace(
                parameter_cooldown_remaining=MagicMock(return_value=2),
                parameter_load_wait=MagicMock(return_value=0),
            ),
            _background_read_gap=MagicMock(return_value=2),
            _last_full_attempt=50,
            _operating_timing_cycles=[],
            _operational_refresh_interval=MagicMock(return_value=timedelta(seconds=30)),
            _operational_refresh_lead=MagicMock(return_value=timedelta(0)),
        )

        class RefreshSnapshot(SimpleNamespace):
            inventory_rotation_pending = (
                diagnostics.RelayDiscovery.inventory_rotation_pending
            )
            structural_renewal_pending = (
                diagnostics.RelayDiscovery.structural_renewal_pending
            )
            selector_plan = None
            incomplete = False
            failed_objects = ()

        result = RefreshSnapshot(
            controller=object(),
            selector_coverage={"pending": 0},
            inventory_cursor=None,
            inventory_pending=None,
            hardware_pending=False,
            operational_deadline=MagicMock(return_value=30),
            static_deadline=MagicMock(return_value=60),
            restoration_read_names=MagicMock(return_value=set()),
        )
        interval = namespace["_next_refresh_interval"]
        self.assertEqual(interval(owner, result), timedelta(seconds=30))
        owner.structural_refresh_interval = timedelta(seconds=60)
        for seconds in (1, 5, 60, 120):
            owner.telemetry.update_interval = timedelta(seconds=seconds)
            self.assertEqual(interval(owner, result), timedelta(seconds=10))
        owner.structural_refresh_interval = timedelta(seconds=900)
        self.assertEqual(interval(owner, result), timedelta(seconds=30))
        result.restoration_read_names.return_value = {"Preference"}
        # Outstanding work follows the legal transport opportunity, not the
        # HTTP polling rate or the internal classification of the request.
        for seconds in (1, 5, 60, 120):
            owner.telemetry.update_interval = timedelta(seconds=seconds)
            self.assertEqual(interval(owner, result), timedelta(seconds=2))
        owner.api.parameter_load_wait.return_value = 8
        self.assertEqual(interval(owner, result), timedelta(seconds=8))
        owner.api.parameter_load_wait.return_value = 0
        owner.api.parameter_cooldown_remaining.return_value = 0
        self.assertEqual(interval(owner, result), timedelta(seconds=1))
        result.restoration_read_names.return_value = set()
        owner.static_refresh_interval = timedelta(seconds=30)
        result.operational_deadline.return_value = 120
        result.static_deadline.return_value = 30
        self.assertEqual(interval(owner, result), timedelta(seconds=30))
        result.static_deadline.return_value = 7
        self.assertEqual(interval(owner, result), timedelta(seconds=7))
        result.static_deadline.return_value = 0
        self.assertEqual(interval(owner, result), timedelta(seconds=5))
        result.static_deadline.return_value = 30
        result.operational_deadline.return_value = 30
        owner.structural_refresh_interval = timedelta(seconds=60)
        result.inventory_cursor = "remaining"
        self.assertEqual(interval(owner, result), timedelta(seconds=5))
        result.inventory_cursor = None
        result.inventory_pending = (frozenset({"pending"}), None)
        self.assertEqual(interval(owner, result), timedelta(seconds=5))
        result.inventory_pending = None
        self.assertEqual(interval(owner, result), timedelta(seconds=10))
        result.incomplete = True
        self.assertEqual(interval(owner, result), timedelta(seconds=5))
        result.incomplete = False
        result.operational_deadline.return_value = 0
        self.assertEqual(interval(owner, result), timedelta(seconds=1))
        result.inventory_pending = (frozenset({"pending"}), None)
        self.assertEqual(interval(owner, result), timedelta(seconds=1))
        result.inventory_pending = None
        result.operational_deadline.return_value = 120
        result.static_deadline.return_value = 120
        owner.structural_refresh_interval = timedelta(seconds=900)
        test = owner.runtime.performance_test
        test.live_timing_context = "verified"
        test.commissioning_status = "deferred"
        test.recovery_at = datetime.now(UTC) + timedelta(seconds=10)
        self.assertLessEqual(interval(owner, result), timedelta(seconds=10))
        self.assertGreater(interval(owner, result), timedelta(seconds=5))

    def test_provisional_operating_cadence_uses_legal_transport_gap(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = {
            "_operational_refresh_interval",
            "_operational_refresh_lead",
            "_background_read_gap",
        }
        constants = {
            "OPERATIONAL_REFRESH_INTERVAL",
            "OPERATIONAL_REFRESH_LEAD",
            "DISCOVERY_BATCH_GAP_SECONDS",
        }
        nodes = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if (isinstance(node, ast.FunctionDef) and node.name in methods)
            or (
                isinstance(node, ast.Assign)
                and any(
                    isinstance(target, ast.Name) and target.id in constants
                    for target in node.targets
                )
            )
        ]
        namespace = {"timedelta": timedelta, "MIN_SCAN_INTERVAL": 5}
        exec(  # noqa: S102
            compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        timing = MagicMock(
            return_value={"background_gap_seconds": None, "cooldown_seconds": 1.5}
        )
        owner = SimpleNamespace(
            _operating_timing_cycles=[],
            api=SimpleNamespace(
                parameter_timing=timing,
                parameter_transport_health=MagicMock(return_value={}),
            ),
        )
        interval = namespace["_operational_refresh_interval"]
        lead = namespace["_operational_refresh_lead"]
        gap = namespace["_background_read_gap"]
        self.assertEqual(interval(owner), timedelta(seconds=15))
        self.assertEqual(lead(owner), timedelta(seconds=3.5))
        self.assertEqual(gap(owner), 1.5)
        timing.return_value["cooldown_seconds"] = 10
        self.assertEqual(gap(owner), 10)
        timing.return_value["background_gap_seconds"] = 0
        self.assertEqual(gap(owner), 0)
        owner.api.parameter_transport_health.return_value = {
            "phase_timings": {"session": {"last_seconds": 9}},
            "last_release_confirmation": "controller_live_packet",
            "consecutive_transport_failures": 0,
        }
        # A long successful grant reserves the same measured service time
        # for ordinary broadcasts, without changing failure recovery.
        self.assertEqual(gap(owner), 9)
        owner.api.parameter_transport_health.return_value[
            "consecutive_transport_failures"
        ] = 1
        self.assertEqual(gap(owner), 0)
        owner._operational_refresh_interval = types.MethodType(interval, owner)
        owner._operating_timing_cycles = [(8, 2), (12, 3)]
        self.assertEqual(interval(owner), timedelta(seconds=12))
        self.assertEqual(lead(owner), timedelta(seconds=3))
        owner.operational_minimum_seconds = 30
        self.assertEqual(interval(owner), timedelta(seconds=30))
        owner.operational_minimum_seconds = 5
        self.assertEqual(interval(owner), timedelta(seconds=12))
        owner.operational_minimum_seconds = 0
        owner._operating_timing_cycles = [(3, 5), (3, 5)]
        self.assertEqual(lead(owner), timedelta(seconds=2))

    def test_operating_cadence_uses_actual_grants_spacing_and_explicit_limit(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name in ("_observe_operating_timing", "_operating_timing_key")
        ]
        namespace = {"ceil": ceil}
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        observe = namespace["_observe_operating_timing"]
        controller = object()
        previous = SimpleNamespace(
            controller=controller,
            changeset=1,
            observation_times={"control": 1},
            configuration={},
            capabilities={"control": object()},
        )
        result = SimpleNamespace(
            controller=controller,
            changeset=1,
            observation_times={"control": 2},
            incomplete=False,
            failed_objects=(),
        )
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        scope = parameters.RefreshScope(routine=True, relays=True)
        metrics = {
            "sessions": 2,
            "elapsed_seconds": 2.0,
            "occupied_seconds": 1.0,
            "faulted": False,
            "deferred": False,
        }
        for report, load, gap, expected in (
            ("verified", None, 0, (3, 2)),
            ("verified", None, 1.5, (6, 5)),
            ("verified", 10, 1.5, (12, 5)),
            (None, None, 1.5, (6, 5)),
        ):
            with self.subTest(report=report, load=load, gap=gap):
                owner = SimpleNamespace(
                    api=SimpleNamespace(
                        parameter_timing=lambda load=load, gap=gap, report=report: {
                            "report": report,
                            "background_gap_seconds": gap if report else None,
                            "cooldown_seconds": gap,
                            "communication_load": {
                                "target_percent": load,
                                "benchmark_percent": 2.26,
                            },
                        }
                    ),
                    _operating_ids=MagicMock(return_value={"control"}),
                    _operating_timing_context=(
                        controller,
                        1,
                        report,
                        gap,
                        load,
                        frozenset({"control"}),
                    ),
                    _operating_timing_pending={"control"},
                    _operating_timing_elapsed=0.0,
                    _operating_timing_occupied=0.0,
                    _operating_timing_cycles=[],
                    _reset_operating_timing=MagicMock(),
                )
                owner._operating_timing_key = types.MethodType(
                    namespace["_operating_timing_key"], owner
                )
                observe(owner, previous, result, scope, metrics)
                self.assertEqual(owner._operating_timing_cycles, [expected])
                owner._reset_operating_timing.assert_not_called()

    def test_operating_cadence_keeps_verified_slices_across_budget_deferral(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name in ("_observe_operating_timing", "_operating_timing_key")
        ]
        namespace = {"ceil": ceil}
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        observe = namespace["_observe_operating_timing"]
        controller = object()
        ids = {"R1", "R2"}
        owner = SimpleNamespace(
            api=SimpleNamespace(
                parameter_timing=lambda: {
                    "report": "verified",
                    "background_gap_seconds": 1,
                    "communication_load": {"target_percent": 20},
                }
            ),
            _operating_ids=lambda _: ids,
            _operating_timing_context=(
                controller,
                1,
                "verified",
                1,
                20,
                frozenset(ids),
            ),
            _operating_timing_pending=set(ids),
            _operating_timing_elapsed=0.0,
            _operating_timing_occupied=0.0,
            _operating_timing_cycles=[],
            _reset_operating_timing=MagicMock(),
        )
        owner._operating_timing_key = types.MethodType(
            namespace["_operating_timing_key"], owner
        )
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        scope = parameters.RefreshScope(routine=True, relays=True)
        stamps = dict.fromkeys(ids, 1)

        def renew(names=(), *, deferred=False, faulted=False):
            previous = SimpleNamespace(
                controller=controller,
                changeset=1,
                observation_times=stamps.copy(),
                configuration={},
                capabilities=dict.fromkeys(ids),
            )
            for name in names:
                stamps[name] += 1
            result = SimpleNamespace(
                controller=controller,
                changeset=1,
                observation_times=stamps.copy(),
            )
            observe(
                owner,
                previous,
                result,
                scope,
                {
                    "sessions": int(bool(names)),
                    "elapsed_seconds": 2.0 if names else 0,
                    "occupied_seconds": 1.0 if names else 0,
                    "faulted": faulted,
                    "deferred": deferred,
                },
            )

        for cycle in range(2):
            renew(("R1",), deferred=True)
            self.assertEqual(owner._operating_timing_pending, {"R2"})
            self.assertEqual(owner._operating_timing_cycles, [(12, 6)] * cycle)
            renew(deferred=True)
            self.assertEqual(owner._operating_timing_pending, {"R2"})
            self.assertEqual(owner._operating_timing_elapsed, 3)
            renew(("R2",), deferred=True)
            self.assertEqual(owner._operating_timing_pending, {"R2"})
            self.assertEqual(owner._operating_timing_cycles, [(12, 6)] * cycle)
            renew(("R1", "R2"))
            self.assertEqual(owner._operating_timing_pending, ids)
            self.assertEqual(owner._operating_timing_cycles, [(12, 6)] * (cycle + 1))

        renew(("R1",), deferred=True)
        renew(("R2",), faulted=True, deferred=True)
        self.assertEqual(owner._operating_timing_pending, ids)
        self.assertEqual(owner._operating_timing_elapsed, 0)
        renew(("R1",), deferred=True)
        renew(("R2",), deferred=False)
        self.assertEqual(owner._operating_timing_pending, ids)
        self.assertEqual(owner._operating_timing_elapsed, 0)
        self.assertEqual(owner._operating_timing_cycles, [(12, 6)] * 2)
        owner._reset_operating_timing.assert_not_called()

        owner.data = SimpleNamespace(controller=controller, changeset=1)
        owner.last_update_success = True
        owner.telemetry = SimpleNamespace(
            last_update_success=True, observed_inventory={}
        )
        with patch.object(diagnostics, "find_profile", return_value=(None, controller)):
            report = diagnostics.operating_cycle_evidence(owner)
            self.assertEqual(report["status"], "measured")
            self.assertEqual(report["expected_properties"], 2)
            self.assertEqual(
                report["completed_samples"],
                [
                    {"target_seconds": 12, "service_seconds": 6},
                    {"target_seconds": 12, "service_seconds": 6},
                ],
            )
            renew(("R1",), deferred=True)
            partial = diagnostics.operating_cycle_evidence(owner)
            self.assertEqual(partial["pending_properties"], 1)
            self.assertEqual(partial["renewed_properties"], 1)
            self.assertEqual(partial["partial_service_seconds"], 3)
            self.assertEqual(partial["partial_occupied_seconds"], 1)
            owner.telemetry.last_update_success = False
            self.assertEqual(
                diagnostics.operating_cycle_evidence(owner)["status"], "historical"
            )
        owner.data.changeset = 2
        self.assertEqual(
            diagnostics.operating_cycle_evidence(owner)["status"], "not_measured"
        )

    async def test_optional_probe_offer_needs_new_selection_per_grant(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "_async_performance_cycle"
        )
        from datetime import timedelta

        namespace = {
            "datetime": datetime,
            "UTC": UTC,
            "asyncio": asyncio,
            "PERFORMANCE_REPEATS": discovery.PERFORMANCE_REPEATS,
            "OPERATIONAL_REFRESH_INTERVAL": timedelta(seconds=30),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        for remaining, expected in ((30, 1), (2, 1)):
            with self.subTest(remaining=remaining):
                fixture = VBusPerformanceTests()
                fixture.setUp()
                snapshot = fixture.snapshot
                snapshot.operational_deadline = MagicMock(return_value=remaining)
                test = discovery.VBusPerformanceTest()
                test.request()

                async def step(
                    observed, expected_snapshot, test=test, fixture=fixture, **kwargs
                ):
                    names = test.plan(observed, fixture.inventory, fixture.now)
                    fixture.observe(test, names)

                owner = SimpleNamespace(
                    runtime=SimpleNamespace(performance_test=test),
                    _background_read_gap=MagicMock(return_value=5),
                    _operational_refresh_interval=MagicMock(
                        return_value=timedelta(seconds=30)
                    ),
                    _async_performance_step=AsyncMock(side_effect=step),
                )
                await namespace["_async_performance_cycle"](owner, snapshot, snapshot)
                self.assertEqual(owner._async_performance_step.await_count, expected)

    async def test_probe_admission_rechecks_live_priority_at_grant_boundary(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
            and node.name in ("_async_performance_step",)
        ]
        from datetime import timedelta

        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        namespace = {
            "datetime": datetime,
            "UTC": UTC,
            "partial": partial,
            "parameter_read_slot": parameters.parameter_read_slot,
            "plan_identity": importlib.import_module(
                f"{PACKAGE}.grant_protocol"
            ).plan_identity,
            "GrantNotReady": importlib.import_module(
                f"{PACKAGE}.grant_protocol"
            ).GrantNotReady,
            "device_inventory": lambda data: data,
            "find_profile": lambda inventory: (None, inventory["controller"]),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        for condition, expected in (
            ("eligible", None),
            ("due_control", "ordinary_grant_owed"),
            ("wait_exceeds_deadline", None),
            ("due_measurement", "ordinary_grant_owed"),
            ("changed_snapshot", "context_changed"),
            ("load_limit", "communication_load_limit"),
            ("eligible_after_wait", None),
            ("deadline_during_wait", "ordinary_grant_owed"),
            ("measurement_during_wait", "ordinary_grant_owed"),
            ("context_during_wait", "context_changed"),
            ("startup_wait_exceeds_deadline", None),
            ("startup_deadline_during_wait", "ordinary_grant_owed"),
            ("startup_eligible_after_wait", None),
        ):
            with self.subTest(condition=condition):
                identity = object()
                commissioning = condition.startswith("startup_")
                condition = condition.removeprefix("startup_")
                waiting = condition in (
                    "eligible_after_wait",
                    "deadline_during_wait",
                    "measurement_during_wait",
                    "context_during_wait",
                    "wait_exceeds_deadline",
                )
                snapshot = SimpleNamespace(
                    controller=identity,
                    changeset=1,
                    operational_deadline=MagicMock(
                        return_value=0 if condition == "due_control" else 3
                    ),
                )
                test = SimpleNamespace(
                    due=MagicMock(return_value=True),
                    wait_reason=None,
                    plan=MagicMock(return_value={}),
                    peek_plan=MagicMock(return_value={}),
                )
                owner = SimpleNamespace(
                    _lock=asyncio.Lock(),
                    runtime=SimpleNamespace(closing=False, performance_test=test),
                    data=object() if condition == "changed_snapshot" else snapshot,
                    telemetry=SimpleNamespace(
                        last_update_success=True, data={"controller": identity}
                    ),
                    api=SimpleNamespace(
                        parameter_timing=MagicMock(return_value={}),
                        parameter_candidate_cost=MagicMock(return_value=1),
                        parameter_load_wait=MagicMock(
                            return_value=1 if condition == "load_limit" else 0
                        ),
                        parameter_cooldown_remaining=MagicMock(
                            side_effect=[1, 0] if waiting else None,
                            return_value=5
                            if condition == "wait_exceeds_deadline"
                            else 0,
                        ),
                    ),
                    _calibration_block_reason=MagicMock(return_value=None),
                    _calibration_wait_identity=MagicMock(return_value=None),
                    _background_read_gap=MagicMock(return_value=1),
                    _operational_refresh_interval=MagicMock(
                        return_value=timedelta(seconds=30)
                    ),
                    _configuration_catalog=MagicMock(return_value=None),
                    _due_measurement_plans=MagicMock(
                        return_value=(
                            {},
                            {"T": 1} if condition == "due_measurement" else {},
                            None,
                        )
                    ),
                )

                owner._ordinary_kind = MagicMock(
                    return_value="operating"
                    if condition == "due_control"
                    else "measurement"
                    if condition == "due_measurement"
                    else "calibration"
                )
                owner._capture_waiting = False
                owner.has_priority_control_work = MagicMock(return_value=False)
                owner.api.parameter_transport_health = MagicMock(return_value={})

                async def wait_for_bus(
                    _delay, owner=owner, snapshot=snapshot, condition=condition
                ):
                    # The slot must release the owner while waiting, then
                    # recheck new demand before opening a benchmark grant.
                    self.assertFalse(owner._lock.locked())
                    if condition == "deadline_during_wait":
                        owner._ordinary_kind.return_value = "operating"
                    elif condition == "measurement_during_wait":
                        owner._ordinary_kind.return_value = "measurement"
                    elif condition == "context_during_wait":
                        owner.data = object()

                with patch.object(asyncio, "sleep", side_effect=wait_for_bus) as sleep:
                    await namespace["_async_performance_step"](
                        owner, snapshot, snapshot, commissioning=commissioning
                    )
                if commissioning:
                    owner.api.parameter_cooldown_remaining.assert_called()
                    calls = owner.api.parameter_cooldown_remaining.call_args_list
                    self.assertTrue(
                        all(not call.args and not call.kwargs for call in calls)
                    )
                if waiting:
                    sleep.assert_awaited_once_with(1)
                else:
                    sleep.assert_not_awaited()
                self.assertEqual(test.wait_reason, expected)
                if expected is None:
                    test.plan.assert_called_once()
                else:
                    test.plan.assert_not_called()
                self.assertFalse(owner._lock.locked())

    async def test_real_startup_path_prioritizes_existing_probe(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
            and node.name
            in (
                "async_commission",
                "has_priority_control_work",
                "_calibration_block_reason",
            )
        ]
        namespace = {
            "datetime": datetime,
            "UTC": UTC,
            "PERFORMANCE_REPEATS": discovery.PERFORMANCE_REPEATS,
            "UpdateFailed": RuntimeError,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        run = namespace["async_commission"]

        class RelayOwner(SimpleNamespace):
            has_priority_control_work = namespace["has_priority_control_work"]
            _calibration_block_reason = namespace["_calibration_block_reason"]

        for condition in (
            "clean",
            "warm",
            "limited",
            "manual",
            "pending",
            "recovery",
            "returning",
            "offline",
        ):
            with self.subTest(condition=condition):
                fixture = VBusPerformanceTests()
                fixture.setUp()
                snapshot = fixture.snapshot
                snapshot.incomplete = False
                snapshot.failed_objects = ()
                snapshot.restoration_read_names = MagicMock(return_value=set())
                snapshot.returning_relay_recovery = MagicMock(
                    return_value={"relay"} if condition == "returning" else set()
                )
                snapshot.known_relays = {
                    "relay": SimpleNamespace(
                        current_option="Min" if condition == "manual" else "Auto"
                    )
                }
                test = discovery.VBusPerformanceTest(periodic=False)
                owner = RelayOwner(
                    _lock=asyncio.Lock(),
                    _commissioning=False,
                    runtime=SimpleNamespace(
                        closing=False, performance_test=test, capture_task=None
                    ),
                    closing=False,
                    data=snapshot,
                    last_update_success=condition != "offline",
                    telemetry=SimpleNamespace(
                        last_update_success=True,
                        fallback_keys=set(),
                        data={},
                        observed_inventory=(),
                        http_timing=SimpleNamespace(active=False),
                    ),
                    _configuration_catalog=MagicMock(return_value=None),
                    api=SimpleNamespace(
                        parameter_transport_health=MagicMock(
                            return_value={
                                "post_write_recovery": condition == "recovery"
                            }
                        ),
                        parameter_timing=MagicMock(
                            return_value=(
                                {"report": "retained", "background_gap_seconds": 0}
                                if condition == "warm"
                                else {}
                            )
                        ),
                        parameter_load_wait=MagicMock(
                            return_value=1 if condition == "limited" else 0
                        ),
                    ),
                    _sync_transport_timing=MagicMock(),
                    _post_write=None,
                    _control_recovery=False,
                    _observations_restored=True,
                    _local_refusal_scope=None,
                    _pending_relay_recovery=set(),
                    _pending_names={"pending"} if condition == "pending" else set(),
                    _pending_weekly_owners=set(),
                )

                async def step(
                    observed,
                    expected,
                    *,
                    commissioning,
                    owner=owner,
                    test=test,
                    snapshot=snapshot,
                    fixture=fixture,
                    condition=condition,
                ):
                    self.assertTrue(commissioning and owner._commissioning)
                    self.assertFalse(owner._lock.locked())
                    self.assertIs(observed, expected)
                    names = test.plan(snapshot, fixture.inventory, fixture.now)
                    fixture.observe(test, names)
                    if not test.active:
                        test.resolve_commissioning({})

                owner._async_performance_step = AsyncMock(side_effect=step)
                await run(owner)
                self.assertFalse(owner._commissioning)
                if condition == "clean":
                    self.assertEqual(test.commissioning_status, "deferred")
                    self.assertEqual(owner._async_performance_step.await_count, 12)
                    self.assertEqual(test.latest["maximum_verified_batch"], 16)
                    self.assertTrue(test.requested)
                elif condition == "warm":
                    self.assertEqual(test.commissioning_status, "deferred")
                    self.assertEqual(owner._async_performance_step.await_count, 3)
                    self.assertTrue(test.active)
                    self.assertEqual(len(test.samples), 3)
                else:
                    self.assertEqual(test.commissioning_status, "deferred")
                    self.assertTrue(test.requested)
                    owner._async_performance_step.assert_not_awaited()


class DiscoveryTests(unittest.TestCase):
    def test_function_completion_requires_full_current_native_scope(self):
        slot = "Anlage_Wf1"
        now = datetime.now(UTC)
        fields = {
            name: SimpleNamespace(index=index)
            for index, name in enumerate(("setpoint", "limit", "inactive"), 1)
        }
        capability = SimpleNamespace(
            setting=SimpleNamespace(name="setpoint", index=1), value=42
        )
        snapshot = SimpleNamespace(
            native_function_preference_fields=lambda *_: fields,
            native_function_reference_fields=lambda *_: {"input": None},
            native_observed_setting_names=lambda _: {"setpoint"},
            current_read_binding=lambda *_: True,
            configuration={"control": capability},
            observation_times={"control": now},
        )
        function = {
            "status": "configured",
            "family": "arrangement",
            "type": "Funktionsblock",
            "number": 1,
            "activity_mode": "enabled",
        }
        functions = {slot: function}
        dated = {slot: dict(function)}
        snapshot.native_functions = lambda _, *, require_dated: dated
        relation = {
            "parameter": "input",
            "resolution": "native_reference_only",
            "reference_quality": "read",
            "function_applicable": True,
        }
        limit = {
            "quality": "read",
            "value": 20,
            "observed_at": now.isoformat(),
            "applicability": "applicable",
        }
        readable = {
            slot: {"limit": limit, "inactive": {"applicability": "inactive"}},
        }

        def summary():
            return diagnostics.function_evidence_summary(
                snapshot, None, functions, {slot: [relation]}, readable
            )

        report = summary()
        self.assertEqual(report["fully_understood"], 1)
        evidence = report["by_slot"][slot]["completion_evidence"]
        self.assertEqual(evidence["verified_controls"], ["setpoint"])
        self.assertEqual(evidence["verified_read_only"], ["limit"])
        self.assertFalse(evidence["unresolved_properties"])
        self.assertFalse(evidence["unresolved_references"])
        for field in ("number", "type", "activity_mode"):
            dated[slot][field] = None
            self.assertEqual(summary()["fully_understood"], 0)
            dated[slot][field] = function[field]
        relation["reference_quality"] = "cached"
        cached = summary()
        self.assertEqual(cached["fully_understood"], 0)
        self.assertEqual(cached["reference_evidence"], {"unresolved": 1})
        self.assertEqual(cached["mapping_evidence"], {})
        relation.pop("reference_quality")
        self.assertEqual(summary()["reference_evidence"], {"unresolved": 1})
        relation["reference_quality"] = "read"
        relation["resolution"] = "unassigned"
        self.assertEqual(summary()["fully_understood"], 0)
        relation["function_applicable"] = False
        self.assertEqual(summary()["fully_understood"], 1)
        relation["resolution"] = "native_reference_only"
        relation["function_applicable"] = None
        report = summary()
        self.assertEqual(report["fully_understood"], 0)
        self.assertEqual(
            report["by_slot"][slot]["completion_evidence"]["unresolved_references"],
            {"input": "applicability_not_confirmed"},
        )
        relation["function_applicable"] = True
        limit["control_review"] = {
            "contract": "bound",
            "reason": "requirements_not_confirmed",
        }
        report = summary()
        self.assertEqual(report["fully_understood"], 0)
        self.assertEqual(
            report["by_slot"][slot]["completion_evidence"]["unresolved_properties"],
            {"limit": "requirements_not_confirmed"},
        )
        del limit["control_review"]
        snapshot.observation_times.clear()
        report = summary()
        self.assertEqual(report["fully_understood"], 0)
        self.assertEqual(
            report["by_slot"][slot]["completion_evidence"]["unresolved_properties"],
            {"setpoint": "unverified_control"},
        )
        snapshot.observation_times["control"] = now
        function["activity_mode"] = None
        self.assertEqual(summary()["fully_understood"], 0)
        function["activity_mode"] = "enabled"
        function["number"] = None
        self.assertEqual(summary()["fully_understood"], 0)
        function["number"] = 1
        readable[slot].pop("limit")
        self.assertEqual(summary()["fully_understood"], 0)
        readable[slot]["limit"] = limit
        self.assertEqual(summary()["fully_understood"], 1)

    def test_native_global_preferences_follow_exact_menu_and_solar_transfer_gate(self):
        source = catalog.CATALOG_SOURCES[0]

        def preference(name, index, root, menu):
            return catalog.Definition(
                name,
                index,
                "unspecified",
                "Number",
                {
                    "type_chain": ["Number"],
                    "rpt_storage": "preferences",
                    "struct_ref": root,
                    "menu_refs": [{"menu": menu}],
                },
            )

        exercise = preference(
            "Blockierschutz_dtLaufzeit",
            18397,
            "Blockierschutz",
            "Grundeinstellungen_Blockierschutz",
        )
        solar = preference(
            "Solar_Pendelpause",
            3418,
            "Solar",
            "Solar_Grundeinstellungen_Ladelogik",
        )
        holiday = preference(
            "Solar_Urlaubsfunktion_Kuehlung",
            6329,
            "Solar_Urlaubsfunktion",
            "Solar_Urlaubsfunktion",
        )
        expert = preference("Solar_Losreissimpuls", 3438, "Solar", "Solar_Experte")
        diagnosis = preference(
            "Solar_Funktionskontrolle_dTZuHoch_Basis_Aktiviert",
            6405,
            "Solar_Funktionskontrolle_dTZuHoch_Basis",
            "Solar_Funktionskontrolle",
        )
        hidden = preference(
            "Solar_Funktionskontrolle_Unterbrechung_Basis_Aktiviert",
            6383,
            "Solar_Funktionskontrolle_Unterbrechung_Basis",
            "Solar_Funktionskontrolle",
        )
        store_mask = preference(
            "Solar_Funktionskontrolle_SpeicherMaximal_SpeicherMaske",
            6471,
            "Solar_Funktionskontrolle_SpeicherMaximal",
            "Solar_Funktionskontrolle",
        )
        wrong = preference("Solar_Fake", 40000, "Solar", "OtherMenu")
        assignment = preference(
            "Solar_VorlaufSensor_Nr", 3430, "Solar", "Solar_Experte"
        )
        vendor = catalog.Catalog(
            source.digest,
            (
                exercise,
                solar,
                holiday,
                expert,
                diagnosis,
                hidden,
                store_mask,
                wrong,
                assignment,
            ),
            source,
        )
        self.assertEqual(
            set(vendor.controller_preference_fields),
            {exercise.name, solar.name, holiday.name, expert.name, diagnosis.name},
        )
        for absent in (None, 0, False):
            self.assertEqual(
                set(vendor.controller_preference_candidates(absent)), {exercise.name}
            )
        self.assertEqual(
            vendor.controller_preference_candidates(1),
            vendor.controller_preference_fields,
        )

    def test_native_persistent_preferences_are_read_candidates_not_write_contracts(
        self,
    ):
        source = catalog.CATALOG_SOURCES[0]

        def preference(name, index, storage):
            return catalog.Definition(
                name,
                index,
                storage,
                "Boolean",
                {
                    "type_chain": ["Boolean"],
                    "rpt_storage": storage,
                    "menu_refs": [{"menu": "Grundeinstellungen"}],
                },
            )

        saved = preference("SavedOption", 41000, "persistent")
        ordinary = preference("OrdinaryOption", 41001, "preferences")
        volatile = preference("RuntimeOption", 41002, "volatile")
        sensitive = preference("Password", 41003, "persistent")
        duplicate = preference("DuplicateOption", 41000, "persistent")
        vendor = catalog.Catalog(
            source.digest, (saved, ordinary, volatile, sensitive), source
        )
        self.assertEqual(
            vendor.controller_preference_fields,
            {saved.name: saved, ordinary.name: ordinary},
        )
        ambiguous = replace(vendor, definitions=(*vendor.definitions, duplicate))
        self.assertEqual(
            ambiguous.controller_preference_fields, {ordinary.name: ordinary}
        )

    def test_native_output_preferences_use_existing_physical_registry(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        profile = parameters.PROFILES[0]
        source = catalog.CATALOG_SOURCES[0]

        def preference(root, suffix, index, **metadata):
            return catalog.Definition(
                f"{root}_{suffix}",
                index,
                "persistent",
                "Number",
                {
                    "type_chain": ["Number"],
                    "rpt_storage": "preferences",
                    "struct_ref": root,
                    "menu_refs": [{"menu": "Output"}],
                    **metadata,
                },
            )

        analog = "Ausgang_Regler_A1"
        relay = "Relais_Modul1_R1"
        unmapped = "Ausgang_Regler_A3"
        role = preference(analog, "AktorFunktion", 2602)
        minimum = preference(analog, "MinDrehzahl", 2607)
        maximum = preference(analog, "MaxDrehzahl", 2608)
        relay_role = preference(relay, "AktorFunktion", 2167)
        relay_speed = preference(relay, "ODrehzahl", 2169)
        relay_min = preference(relay, "MinDrehzahl", 2170)
        unmapped_role = preference(unmapped, "AktorFunktion", 2632)
        unmapped_min = preference(unmapped, "MinDrehzahl", 2637)
        foreign = preference(analog, "Foreign", 41000, struct_ref=relay)
        sensitive = preference(analog, "Password", 41001)
        duplicate = preference(analog, "Duplicate", 2608)
        verified = catalog.Catalog(
            source.digest,
            (
                role,
                minimum,
                maximum,
                relay_role,
                relay_speed,
                relay_min,
                unmapped_role,
                unmapped_min,
                foreign,
                sensitive,
                duplicate,
            ),
            source,
        )
        layout = parameters.native_hardware_preference_layout(
            profile, verified, {"controller", "M1"}
        )
        self.assertEqual(
            layout,
            {
                "controller": {minimum.name: (minimum, "output/A", False)},
                "M1": {relay_min.name: (relay_min, "output/R1", False)},
            },
        )
        self.assertEqual(
            parameters.native_hardware_preference_layout(
                profile, verified, {"controller"}
            ),
            {"controller": layout["controller"]},
        )
        plan = dict(
            parameters.reference_selector_layout(
                (), verified, {}, profile=profile, hardware_groups={"controller", "M1"}
            )
        )
        self.assertEqual(plan, {minimum.name: 2607, relay_min.name: 2170})
        wrong_role = replace(role, index=41002)
        wrong_layout = replace(
            verified,
            definitions=tuple(
                wrong_role if item is role else item for item in verified.definitions
            ),
        )
        self.assertNotIn(
            "controller",
            parameters.native_hardware_preference_layout(profile, wrong_layout),
        )
        self.assertEqual(
            parameters.native_hardware_preference_layout(
                profile, replace(verified, source=None)
            ),
            {},
        )

    def test_http_route_renewal_is_distinct_from_packet_age(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.parse(path.read_text(encoding="utf-8")).body
            if isinstance(node, ast.FunctionDef)
            and node.name == "http_renewal_evidence"
        )
        namespace = {"http_field_identity": diagnostics.http_field_identity}
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        keys = (
            "00_0010_7112_0100__000_2_0",
            "00_0010_7112_0100__002_2_0",
            "00_0010_7E61_0100__000_2_0",
            "00_0010_7131_0100__000_4_0",
            "00_0010_7131_0100__004_4_0",
        )
        endpoint = SimpleNamespace(
            product_details={"serial": "private-serial"}, bus_src="private-name"
        )
        start = datetime.now(UTC)
        previous = dict.fromkeys(keys, (start, start + timedelta(seconds=2)))
        snapshot = start + timedelta(seconds=24)
        current = dict.fromkeys(keys, endpoint)
        times = {
            key: (start + timedelta(seconds=advance), snapshot)
            for key, advance in zip(keys, (12, 12, 0, 20, 21), strict=True)
        }
        evidence = namespace["http_renewal_evidence"](previous, current, times, set())
        self.assertEqual(evidence["compared_packets"], 2)
        self.assertEqual(evidence["renewed_packets"], 1)
        routes = {route["source_address"]: route for route in evidence["routes"]}
        self.assertEqual(routes["7112"]["advance_seconds"], 12)
        self.assertEqual(routes["7112"]["packet_age_seconds"], 12)
        self.assertEqual(routes["7112"]["status"], "renewed")
        self.assertEqual(routes["7E61"]["status"], "not_renewed")
        self.assertEqual(routes["7131"]["status"], "conflicting_timestamps")
        self.assertNotIn("private-", json.dumps(evidence))

    def test_checkpoint_attention_distinguishes_expected_reconciliation(self):
        runtime = SimpleNamespace(
            checkpoint_error="checkpoint_incompatible",
            checkpoint_rejection_reason="catalogue_digest",
        )
        self.assertFalse(diagnostics.checkpoint_attention(runtime))
        runtime.checkpoint_rejection_reason = "invalid_format"
        self.assertTrue(diagnostics.checkpoint_attention(runtime))
        runtime.checkpoint_error = "checkpoint_save_failed"
        self.assertTrue(diagnostics.checkpoint_attention(runtime))
        runtime.checkpoint_error = "checkpoint_waiting_for_controller"
        self.assertFalse(diagnostics.checkpoint_attention(runtime))

    def test_refresh_evidence_separates_pending_failure_and_observation_age(self):
        now = datetime(2026, 12, 16, tzinfo=UTC)
        snapshot = diagnostics.RelayDiscovery(
            None,
            {"relay": object()},
            {},
            controller=object(),
            configuration={
                "setting": SimpleNamespace(
                    setting=SimpleNamespace(
                        name="Display_Invertiert", save=True, kind="switch"
                    )
                ),
                "operating": SimpleNamespace(
                    setting=SimpleNamespace(
                        name="Solar_Sp1_Tsoll", save=True, kind="number"
                    )
                ),
            },
            selector_total=5,
            selector_hints={
                "live": vbus.ParameterObservation(1, 7, "read"),
                "undated": vbus.ParameterObservation(2, 8, "read"),
                "cached": vbus.ParameterObservation(3, 9, "read"),
                "refused": vbus.ParameterObservation(4, None, "read_refused"),
            },
            cached_selectors=frozenset({"cached"}),
            selector_observation_times={
                "live": now - timedelta(seconds=42),
                "cached": now - timedelta(hours=8),
                "refused": now - timedelta(seconds=1),
            },
            observation_times={
                "relay": now - timedelta(seconds=4),
                "operating": now - timedelta(seconds=8),
            },
            observed_at=now,
            incomplete=True,
            inventory_pending=(frozenset({"pending"}), None),
        )
        report = diagnostics.discovery_refresh_evidence(snapshot, current=True, now=now)
        self.assertTrue(report["incomplete_flag"])
        self.assertEqual(report["failed_object_count"], 0)
        self.assertEqual(report["pending_rotation_setting_names"], ["pending"])
        self.assertEqual(report["selector_pending"], 1)
        self.assertEqual(report["selector_cached"], 1)
        self.assertEqual(report["refresh_state"], "rotation_pending")
        self.assertEqual(
            report["nonpositive_selectors"],
            {
                "refused": {
                    "status": "read_refused",
                    "expected_index": None,
                    "resolved_index": 4,
                    "last_attempted_at": (now - timedelta(seconds=1)).isoformat(),
                }
            },
        )
        self.assertEqual(
            report["observation_age"]["live_positive_selectors"],
            {
                "count": 2,
                "dated": 1,
                "undated_or_invalid": 1,
                "newest_seconds": 42,
                "median_seconds": 42,
                "oldest_seconds": 42,
            },
        )
        self.assertEqual(report["observation_age"]["live_settings"]["dated"], 1)
        self.assertEqual(
            report["observation_age"]["live_operating_settings"]["oldest_seconds"], 8
        )
        self.assertEqual(report["observation_age"]["live_static_settings"]["dated"], 0)
        historical = diagnostics.discovery_refresh_evidence(
            replace(
                snapshot,
                retained_settings={
                    "old_setting": (
                        SimpleNamespace(setting=SimpleNamespace(name="old_setting")),
                        now - timedelta(minutes=10),
                    )
                },
                property_reasons={"old_setting": "inactive"},
                retained_relays={"old_relay": (object(), now - timedelta(minutes=20))},
            ),
            current=True,
            now=now,
        )
        self.assertEqual(
            historical["observation_age"]["retained_settings"]["oldest_seconds"], 600
        )
        self.assertEqual(
            historical["observation_age"]["retained_relays"]["oldest_seconds"], 1200
        )
        self.assertEqual(report["observation_age"]["live_relays"]["oldest_seconds"], 4)
        stale = diagnostics.discovery_refresh_evidence(
            replace(snapshot, failed_objects=(("device", 1),)),
            current=False,
            now=now,
        )
        self.assertFalse(stale["snapshot_current"])
        self.assertEqual(stale["refresh_state"], "not_current")
        self.assertEqual(stale["failed_object_count"], 1)
        deferred = diagnostics.discovery_refresh_evidence(
            replace(snapshot, incomplete=False),
            current=True,
            now=now,
        )
        self.assertFalse(deferred["incomplete_flag"])
        self.assertEqual(deferred["pending_rotation_setting_names"], ["pending"])
        self.assertIsNone(
            diagnostics.discovery_refresh_evidence(None, current=False, now=now)
        )

    def test_historical_selector_cohort_preserves_exact_owner_and_quality(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        profile = parameters.PROFILES[0]
        source = catalog.CATALOG_SOURCES[0]
        now = datetime.now(UTC)
        analog = {
            name: index
            for slot, (name, index, _, _) in profile.native_output_registry().items()
            if slot.startswith("analog/")
        }
        selectors = bx_plus.BX_PLUS_ZERO_HASH_SELECTOR_INDICES
        expected = analog | selectors
        self.assertEqual(len(expected), 16)
        parsed = catalog.Catalog(
            source.digest,
            tuple(
                catalog.Definition(
                    name,
                    index,
                    "unspecified",
                    "Number",
                    {"rpt_storage": "volatile", "type_chain": ["Number"]},
                )
                for name, index in expected.items()
            ),
            source,
        )
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=parameters.DeviceIdentity(0, profile.address, "BX Plus", "test"),
            changeset=profile.configuration_changeset,
            selector_hints={
                "Solar_Kol1_Sensor1_Nr": vbus.ParameterObservation(3536, 1, "read"),
                "Solar_Kol2_Sensor1_Nr": vbus.ParameterObservation(3550, 2, "read"),
                "Solar_Kol3_Sensor1_Nr": vbus.ParameterObservation(
                    3564, None, "read_refused"
                ),
                "Solar_Sp1_Sensor1_Nr": vbus.ParameterObservation(3577, 3, "read"),
                "Solar_Sp2_Sensor1_Nr": vbus.ParameterObservation(3612, 4, "read"),
            },
            selector_observation_times={
                name: now
                for name in (
                    "Solar_Kol1_Sensor1_Nr",
                    "Solar_Kol2_Sensor1_Nr",
                    "Solar_Kol3_Sensor1_Nr",
                    "Solar_Sp1_Sensor1_Nr",
                )
            },
            cached_selectors=frozenset({"Solar_Kol2_Sensor1_Nr"}),
            output_roles={
                "analog/A1": (vbus.ParameterObservation(2602, 7, "read"), now),
                "analog/A2": (vbus.ParameterObservation(2617, 9, "read"), now),
            },
            cached_hardware=frozenset({("output", "analog/A2")}),
            selector_plan=SimpleNamespace(
                catalog=parsed,
                selectors=tuple(selectors.items()),
            ),
        )
        rows = diagnostics.historical_selector_cohort(snapshot, current=True, now=now)
        self.assertEqual(set(rows), set(expected))
        self.assertEqual(
            rows["Ausgang_Regler_A1_AktorFunktion"]["owner"], "output_registry"
        )
        self.assertEqual(rows["Solar_Kol1_Sensor1_Nr"]["owner"], "selector")
        self.assertEqual(
            {
                name: row["status"]
                for name, row in rows.items()
                if row["status"] != "pending"
            },
            {
                "Ausgang_Regler_A1_AktorFunktion": "read",
                "Ausgang_Regler_A2_AktorFunktion": "historical",
                "Solar_Kol1_Sensor1_Nr": "read",
                "Solar_Kol2_Sensor1_Nr": "historical",
                "Solar_Kol3_Sensor1_Nr": "read_refused",
                "Solar_Sp1_Sensor1_Nr": "layout_mismatch",
                "Solar_Sp2_Sensor1_Nr": "undated_or_invalid",
            },
        )
        self.assertEqual(rows["Solar_Kol1_Sensor1_Nr"]["observed_value"], 1)
        self.assertEqual(rows["Solar_Sp1_Sensor1_Nr"]["resolved_index"], 3577)
        self.assertEqual(
            rows["Solar_Kol3_Sensor1_Nr"]["last_attempted_at"], now.isoformat()
        )
        self.assertIsNone(rows["Solar_Kol2_Sensor1_Nr"]["observed_value"])
        historical = diagnostics.historical_selector_cohort(
            snapshot, current=False, now=now
        )
        self.assertFalse(
            any(row["observed_value"] is not None for row in historical.values())
        )
        plan = SimpleNamespace(
            catalog=parsed,
            selectors=tuple(
                (name, index)
                for name, index in selectors.items()
                if name != "Solar_Kol1_Sensor1_Nr"
            ),
        )
        withdrawn = diagnostics.historical_selector_cohort(
            replace(snapshot, selector_plan=plan), current=True, now=now
        )
        self.assertEqual(
            withdrawn["Solar_Kol1_Sensor1_Nr"]["status"], "not_in_current_read_plan"
        )
        self.assertIsNone(withdrawn["Solar_Kol1_Sensor1_Nr"]["observed_value"])
        # Conflicting same-index evidence must not complete the cohort.
        conflicted = replace(
            snapshot,
            selector_hints={
                **snapshot.selector_hints,
                "Ausgang_Regler_A1_AktorFunktion": vbus.ParameterObservation(
                    2602, 8, "read"
                ),
            },
            selector_observation_times={
                **snapshot.selector_observation_times,
                "Ausgang_Regler_A1_AktorFunktion": now,
            },
        )
        conflicting = diagnostics.historical_selector_cohort(
            conflicted, current=True, now=now
        )
        self.assertEqual(
            conflicting["Ausgang_Regler_A1_AktorFunktion"]["status"],
            "conflicting_observations",
        )
        self.assertIsNone(
            conflicting["Ausgang_Regler_A1_AktorFunktion"]["observed_value"]
        )
        unverified = diagnostics.historical_selector_cohort(
            replace(snapshot, selector_plan=None), current=True, now=now
        )
        self.assertTrue(
            all(row["status"] == "catalogue_unverified" for row in unverified.values())
        )

    def test_unresolved_selector_attempts_do_not_prove_live_values(self):
        now = datetime(2026, 12, 16, tzinfo=UTC)
        selectors = (
            ("Ausgang_Regler_A1_AktorFunktion", 2602),
            ("Ausgang_Regler_A2_AktorFunktion", 2617),
            ("Ausgang_Regler_A3_AktorFunktion", 2632),
            ("Ausgang_Regler_A4_AktorFunktion", 2647),
            ("Solar_Kol1_Sensor1_Nr", 3536),
            ("Solar_Kol2_Sensor1_Nr", 3550),
            ("Solar_Kol3_Sensor1_Nr", 3564),
            ("Solar_Sp1_Sensor1_Nr", 3576),
            ("Solar_Sp2_Sensor1_Nr", 3612),
            ("Solar_Sp3_Sensor1_Nr", 3648),
            ("Solar_Sp4_Sensor1_Nr", 3684),
            ("Solar_Sp5_Sensor1_Nr", 3720),
            ("Solar_ParallelbeladungMoeglich", 3439),
            ("Heizung_Estrichtrocknung_TVorlaufSoll_C", 17207),
            ("SDKarte_Status_KarteVorhanden", 18227),
            ("SDKarte_Status_KarteVoll", 18231),
        )
        snapshot = diagnostics.RelayDiscovery(
            None,
            {},
            {},
            controller=object(),
            selector_total=len(selectors),
            selector_hints={
                name: vbus.ParameterObservation(None, None, "not_resolved")
                for name, _ in selectors
            },
            selector_observation_times=dict.fromkeys(
                (name for name, _ in selectors), now
            ),
            selector_plan=SimpleNamespace(selectors=selectors),
            incomplete=True,
        )
        report = diagnostics.discovery_refresh_evidence(snapshot, current=True, now=now)
        self.assertEqual(report["refresh_state"], "incomplete_without_identified_work")
        self.assertTrue(report["incomplete_flag"])
        self.assertEqual(
            report["observation_age"]["live_positive_selectors"]["count"], 0
        )
        self.assertEqual(len(report["nonpositive_selectors"]), 16)
        for name, index in selectors:
            self.assertEqual(
                report["nonpositive_selectors"][name],
                {
                    "status": "not_resolved",
                    "expected_index": index,
                    "resolved_index": None,
                    "last_attempted_at": now.isoformat(),
                },
            )
        attempted = diagnostics.discovery_refresh_evidence(
            replace(snapshot, incomplete=False), current=True, now=now
        )
        self.assertEqual(attempted["refresh_state"], "attempted_with_nonpositive")
        recovery = diagnostics.discovery_refresh_evidence(
            replace(snapshot, failed_objects=(("device", 1),)), current=True, now=now
        )
        self.assertEqual(recovery["refresh_state"], "recovery_pending")

    def test_selector_wait_reason_uses_actual_pending_work(self):
        relay = SimpleNamespace(
            data=SimpleNamespace(selector_coverage={"pending": 153}),
            last_update_success=True,
            has_priority_control_work=MagicMock(return_value=False),
            _capture_waiting=False,
            _commissioning=False,
        )
        api = SimpleNamespace(
            parameter_transport_health=MagicMock(return_value={}),
            parameter_load_wait=MagicMock(return_value=0),
        )
        runtime = SimpleNamespace(
            vbus_coordinator=relay,
            coordinator=SimpleNamespace(last_update_success=True, api=api),
            performance_test=SimpleNamespace(active=False),
        )
        reason = diagnostics.selector_wait_reason
        self.assertIsNone(reason(runtime))
        runtime.coordinator.last_update_success = False
        self.assertEqual(reason(runtime), "telemetry_unavailable")
        runtime.coordinator.last_update_success = True
        api.parameter_transport_health.return_value = {
            "consecutive_transport_failures": 1
        }
        self.assertEqual(reason(runtime), "parameter_unavailable")
        api.parameter_transport_health.return_value = {}
        relay.has_priority_control_work.return_value = True
        self.assertEqual(reason(runtime), "selectors_wait_controls")
        relay.has_priority_control_work.return_value = False
        relay._capture_waiting = True
        self.assertEqual(reason(runtime), "selectors_wait_capture")
        relay._capture_waiting = False
        # Calibration is optional, not an admission blocker for unfinished
        # discovery. Real load/control restrictions still take precedence.
        for commissioning in (False, True):
            relay._commissioning = commissioning
            runtime.performance_test.active = True
            self.assertIsNone(reason(runtime))
            relay.has_priority_control_work.return_value = True
            self.assertEqual(reason(runtime), "selectors_wait_controls")
            relay.has_priority_control_work.return_value = False
            api.parameter_load_wait.return_value = 10
            self.assertEqual(reason(runtime), "selectors_wait_budget")
            api.parameter_load_wait.return_value = 0
        relay._commissioning = False
        runtime.performance_test.active = False
        api.parameter_load_wait.return_value = 10
        self.assertEqual(reason(runtime), "selectors_wait_budget")
        relay.data.selector_coverage["pending"] = 0
        self.assertIsNone(reason(runtime))
        relay.data.selector_coverage["cached"] = 1
        runtime.performance_test.active = True
        self.assertEqual(reason(runtime), "selectors_wait_budget")
        api.parameter_load_wait.return_value = 0
        self.assertIsNone(reason(runtime))
        runtime.command_only = True
        relay._command_only_bootstrapped = True
        self.assertEqual(reason(runtime), "monitoring_disabled")
        relay.last_update_success = False
        self.assertEqual(reason(runtime), "parameter_unavailable")

    def test_telemetry_inventory_retains_routes_without_private_labels(self):
        diagnostics = importlib.import_module(f"{PACKAGE}.diagnostics")
        key = "00_0010_7112_0100__000_2_0"
        historical = "00_6651_7112_0200__004_1_0"
        endpoint = SimpleNamespace(
            product_details={"serial": "private-serial"},
            bus_src="private-name",
            unit="°C",
            value=20,
        )
        stamp = datetime.now(UTC)
        telemetry = SimpleNamespace(
            data={key: endpoint},
            last_update_success=True,
            telemetry_observations={
                key: (endpoint, stamp),
                historical: (endpoint, stamp),
            },
            fallback_keys=set(),
            stale_http_keys=set(),
            http_packet_times={key: (stamp, stamp)},
            equivalent_sensor_routes={},
        )
        snapshot = diagnostics.snapshot_telemetry(telemetry)
        fields = diagnostics.telemetry_field_inventory(snapshot, None, None, None)
        # Later coordinator updates cannot alter the exported field evidence.
        telemetry.data.clear()
        telemetry.telemetry_observations.clear()
        telemetry.stale_http_keys.add(key)
        telemetry.http_packet_times.clear()
        self.assertEqual(
            diagnostics.telemetry_field_inventory(snapshot, None, None, None),
            fields,
        )
        self.assertEqual(len(fields), 2)
        self.assertEqual(fields[0]["quality"], "http_present")
        self.assertEqual(fields[1]["quality"], "historical")
        self.assertEqual(fields[0]["http_packet_at"], stamp.isoformat())
        self.assertEqual(fields[0]["http_snapshot_at"], stamp.isoformat())
        self.assertEqual(fields[0]["http_packet_age_seconds"], 0)
        self.assertIsNone(fields[1]["http_packet_age_seconds"])
        self.assertEqual(fields[1]["destination"], "6651")
        self.assertEqual(fields[0]["mapping_status"], "packet_semantics_verified")
        self.assertEqual(fields[0]["capability"], "input/S1/temperature")
        self.assertEqual(
            fields[0]["reconciliation_status"], "no_verified_parameter_candidate"
        )
        self.assertEqual(fields[0]["vbus_candidates"], [])
        self.assertNotIn("private-", json.dumps(fields))

    def test_stale_identity_preserves_mapping_evidence_without_runtime_eligibility(
        self,
    ):
        diagnostics = importlib.import_module(f"{PACKAGE}.diagnostics")
        key = "00_0010_7112_0100__000_2_0"
        endpoint = SimpleNamespace(
            product_details={"serial": "gateway"},
            bus_src="Controller",
            unit="°C",
            value=20,
        )
        stamp = datetime.now(UTC)
        identity = diagnostics.find_profile(
            diagnostics.device_inventory({key: endpoint})
        )[1]
        profile = diagnostics.find_profile(
            diagnostics.device_inventory({key: endpoint})
        )[0]
        changeset = profile.configuration_changeset
        source = catalog.source_for(identity.address, changeset)
        catalogue = catalog.Catalog(
            source.digest,
            (
                catalog.Definition(
                    "Sensor_Regler_S1_Wert_C",
                    225,
                    "volatile",
                    "TemperatureCelsiusSensor",
                    {
                        "rpt_storage": "volatile",
                        "compound_ref": "Sensor_Regler_S1_Wert",
                        "storeFactor": "0.1",
                        "type_chain": ("TemperatureCelsiusSensor",),
                    },
                ),
            ),
            source,
        )
        capture = SimpleNamespace(
            controller=identity,
            changeset=changeset,
            catalog=catalogue,
            results={
                "Sensor_Regler_S1_Wert_C": vbus.ParameterObservation(225, 200, "read")
            },
        )
        snapshot = SimpleNamespace(
            controller=identity, profile=profile, changeset=changeset
        )
        telemetry = SimpleNamespace(
            data={key: endpoint},
            last_update_success=True,
            telemetry_observations={key: (endpoint, stamp)},
            fallback_keys=set(),
            stale_http_keys=set(),
            http_packet_times={key: (stamp, stamp)},
            equivalent_sensor_routes={},
        )
        for stale in (False, True):
            with self.subTest(stale=stale):
                telemetry.stale_http_keys = {key} if stale else set()
                row = diagnostics.telemetry_field_inventory(
                    telemetry, snapshot, capture, (identity, changeset, catalogue)
                )[0]
                candidate = row["vbus_candidates"][0]
                self.assertEqual(candidate["status"], "capture_readable")
                self.assertEqual(
                    candidate["identity_context"], "historical" if stale else "fresh"
                )
                self.assertEqual(candidate["runtime_eligible"], not stale)
                self.assertEqual("parameter_binding" in row, not stale)
                self.assertEqual(row["last_observed_at"], stamp.isoformat())
                self.assertNotIn("live_read", candidate)
        telemetry.telemetry_observations.clear()
        row = diagnostics.telemetry_field_inventory(
            telemetry, snapshot, capture, (identity, changeset, catalogue)
        )[0]
        self.assertFalse(row["vbus_candidates"])

    def test_candidate_read_evidence_requires_every_exact_component(self):
        diagnostics = importlib.import_module(f"{PACKAGE}.diagnostics")
        candidate = (
            (
                "energy_counter",
                (("Wmz1_Type", 17260), ("Wh", 17279), ("GWh", 17280)),
            ),
        )
        capture = SimpleNamespace(
            results={
                "Wmz1_Type": vbus.ParameterObservation(17260, 1, "read"),
                "Wh": vbus.ParameterObservation(17279, 250, "read"),
                "GWh": vbus.ParameterObservation(None, None, "not_resolved"),
            }
        )
        evidence = diagnostics.candidate_read_evidence(candidate, capture)[0]
        self.assertEqual(evidence["status"], "capture_unresolved")
        self.assertEqual(evidence["equivalence"], "live_verification_required")
        self.assertNotIn("raw_value", evidence["components"][-1])
        capture.results["GWh"] = vbus.ParameterObservation(17281, 0, "read")
        self.assertEqual(
            diagnostics.candidate_read_evidence(candidate, capture)[0]["status"],
            "layout_mismatch",
        )
        capture.results["GWh"] = vbus.ParameterObservation(17280, 0, "read")
        evidence = diagnostics.candidate_read_evidence(candidate, capture)[0]
        self.assertEqual(evidence["status"], "capture_readable")
        self.assertEqual(evidence["value_semantics"], "capture_only_not_live")
        self.assertNotIn("value", evidence)
        self.assertEqual(
            diagnostics.candidate_read_evidence(candidate, None)[0]["status"],
            "not_attempted",
        )

    def test_registry_inventory_preserves_duplicate_and_registry_only_routes(self):
        diagnostics = importlib.import_module(f"{PACKAGE}.diagnostics")
        key = "00_0010_7112_0100__000_2_0"
        missing = "00_6654_7112_0200__004_1_0"
        endpoint = SimpleNamespace(
            product_details={"serial": "private-serial"},
            bus_src="private-controller",
        )
        telemetry = SimpleNamespace(
            api=SimpleNamespace(product_details=endpoint.product_details),
            data={key: endpoint},
            last_update_success=True,
            historical_data={key: endpoint},
            capability_identities={key: "private-serial/00/7112/input/S1/temperature"},
        )

        def row(entity_id, uid, device_id, **kwargs):
            fields = {
                "config_entry_id": "private-entry",
                "platform": "deltasol",
                "entity_id": entity_id,
                "unique_id": uid,
                "device_id": device_id,
                "name": None,
                "disabled_by": None,
                "hidden_by": None,
            }
            return SimpleNamespace(**{**fields, **kwargs})

        rows = [
            row("sensor.private_name", key, "private-old", name="custom"),
            row(
                "sensor.private_scoped",
                f"private-serial_{key}",
                "private-native",
                disabled_by="user",
                options={"deltasol": {"canonical_alias_of": key}},
            ),
            row("sensor.private_missing", missing, "private-old", hidden_by="user"),
            row(
                "sensor.other_entry",
                key,
                "private-old",
                config_entry_id="other",
            ),
        ]
        devices = SimpleNamespace(
            async_get={
                "private-old": SimpleNamespace(
                    identifiers={("deltasol", "private-serial_private-controller")}
                ),
                "private-native": SimpleNamespace(
                    identifiers={("deltasol", "vbus:private-serial/00/7112")}
                ),
            }.get
        )
        records = diagnostics.telemetry_registry_inventory(
            telemetry, rows, devices, "private-entry"
        )
        self.assertEqual(len(records), 3)
        same = [item for item in records if item["registered_route"] == key]
        self.assertEqual(len({item["entity_ref"] for item in same}), 2)
        legacy = next(item for item in same if item["identity_form"] == "legacy")
        scoped = next(item for item in same if item["identity_form"] == "scoped")
        self.assertEqual(scoped["compatibility_primary_ref"], legacy["entity_ref"])
        self.assertIsNone(legacy["compatibility_primary_ref"])
        self.assertEqual(
            {item["device_binding"] for item in same},
            {"native_logical", "legacy_source"},
        )
        self.assertEqual(
            {item["capability"] for item in same}, {"00/7112/input/S1/temperature"}
        )
        registry_only = next(
            item for item in records if item["registered_route"] == missing
        )
        self.assertFalse(registry_only["retained_observation"])
        self.assertFalse(registry_only["raw_http_present"])
        self.assertTrue(registry_only["hidden"])
        self.assertEqual(registry_only["device_binding"], "unverified")
        self.assertTrue(any(item["disabled"] for item in same))
        self.assertTrue(any(item["renamed"] for item in same))
        self.assertNotIn("private", json.dumps(records))
        states = {
            "sensor.private_name": SimpleNamespace(state="47.7"),
            "sensor.private_scoped": SimpleNamespace(state="unavailable"),
        }
        sampled = diagnostics.telemetry_registry_inventory(
            telemetry, rows, devices, "private-entry", states.get
        )
        self.assertEqual(
            {row["native_state"] for row in sampled},
            {"value", "unavailable", "not_loaded"},
        )
        self.assertNotIn("47.7", json.dumps(sampled))
        self.assertNotIn("private", json.dumps(sampled))
        self.assertEqual(
            diagnostics.telemetry_registry_inventory(
                telemetry, rows, devices, "private-entry"
            ),
            records,
        )

    def test_native_state_status_is_privacy_safe(self):
        diagnostics = importlib.import_module(f"{PACKAGE}.diagnostics")
        self.assertEqual(diagnostics.native_state_status(None), "not_loaded")
        for state, expected in (
            ("47.7", "value"),
            ("unknown", "unknown"),
            ("unavailable", "unavailable"),
            ("private-text", "value"),
        ):
            self.assertEqual(
                diagnostics.native_state_status(SimpleNamespace(state=state)), expected
            )

    def test_metadata_inheritance_and_redaction(self):
        parsed = catalog.parse_menu(menu(), "test")
        definitions = {d.name: d for d in parsed.definitions}
        limit = definitions["TemperatureLimit"]
        self.assertEqual(limit.metadata["maximum"], "100")
        self.assertEqual(limit.metadata["minimum"], "0")
        self.assertEqual(limit.metadata["rpt_storage"], "persistent")
        unknown = definitions["UnknownType"]
        self.assertEqual(unknown.storage, "unspecified")
        self.assertEqual(unknown.metadata["rpt_storage"], "preferences")
        evidence = catalog.configuration_evidence(unknown, definitions)
        self.assertEqual(evidence["rpt_storage"], "preferences")
        self.assertEqual(evidence["write_access"], "not_verified")
        self.assertEqual(catalog.decoded_value(limit, 215), 21.5)
        self.assertEqual(definitions["Password"].excluded, "sensitive")
        self.assertEqual(definitions["Struct"].excluded, "non_value_definition")
        self.assertIsNone(catalog.decoded_value(definitions["UnknownType"], 5))

    def test_capture_and_diff(self):
        parsed = catalog.parse_menu(menu(), "test")
        controller = SimpleNamespace(address=0x7112)
        capture = discovery.ConfigurationCapture(parsed, controller)
        self.assertEqual(len(capture.next_batch()), 2)
        capture.apply(
            capture.next_batch(),
            {
                "TemperatureLimit": vbus.ParameterObservation(17, 215, "read"),
                "UnknownType": vbus.ParameterObservation(None, None, "not_resolved"),
            },
        )
        self.assertEqual(capture.status, "complete")
        exported = capture.export(True)
        self.assertEqual(exported["scanned_count"], 2)
        summary = exported["summary"]
        self.assertEqual(summary["progress_percent"], 100)
        self.assertEqual(summary["read_count"], 1)
        self.assertEqual(summary["not_resolved_count"], 1)
        self.assertEqual(summary["other_unread_count"], 0)
        self.assertEqual(summary["remaining_count"], 0)
        self.assertTrue(summary["started_at"])
        self.assertTrue(summary["finished_at"])
        self.assertNotIn("Password", exported["parameters"])
        self.assertNotIn(
            "raw_value", capture.export(False)["parameters"]["TemperatureLimit"]
        )
        self.assertIn(
            "last_observation", capture.export(False)["parameters"]["TemperatureLimit"]
        )
        self.assertNotIn("metadata", exported["parameters"]["UnknownType"])
        new = discovery.ConfigurationCapture(parsed, controller)
        new.apply(
            new.next_batch(),
            {
                "TemperatureLimit": vbus.ParameterObservation(17, 225, "read"),
                "UnknownType": vbus.ParameterObservation(None, None, "not_resolved"),
            },
        )
        diff = discovery.compare_captures(capture, new)
        self.assertEqual(diff["changes"]["TemperatureLimit"]["after_raw"], 225)
        self.assertNotIn("UnknownType", diff["changes"])

    def test_bounded_batches_and_layout_mismatch(self):
        definitions = tuple(
            catalog.Definition(f"Test{n}", n + 1, "unspecified", None, {})
            for n in range(35)
        )
        parsed = catalog.Catalog("test", definitions)
        capture = discovery.ConfigurationCapture(
            parsed, SimpleNamespace(address=0x7112)
        )
        planned = tuple(tuple(batch) for batch in capture.planned_batches())
        self.assertEqual(tuple(map(len, planned)), (16, 16, 3))
        self.assertEqual(capture.offset, 0)
        batch = capture.next_batch()
        self.assertEqual(len(batch), discovery.BATCH_SIZE)
        self.assertEqual(capture.progress_percent, 0)
        capture.apply(
            batch,
            {
                d.name: vbus.ParameterObservation(d.index + 1, 123, "read")
                for d in batch
            },
        )
        self.assertEqual(capture.offset, discovery.BATCH_SIZE)
        self.assertEqual(capture.progress_percent, 45.71)
        self.assertEqual(tuple(map(len, capture.planned_batches())), (16, 3))
        for status in ("recovering", "paused", "incomplete"):
            capture.status = status
            self.assertEqual(capture.progress_percent, 45.71)
        capture.status = "running"
        self.assertEqual(capture.status, "running")
        self.assertEqual(capture.next_batch()[0].name, "Test16")
        self.assertEqual(capture.results["Test0"].status, "layout_mismatch")
        self.assertIsNone(capture.results["Test0"].value)
        while capture.next_batch():
            batch = capture.next_batch()
            capture.apply(
                batch,
                {d.name: vbus.ParameterObservation(d.index, 0, "read") for d in batch},
            )
        self.assertEqual(capture.status, "complete")
        self.assertEqual(capture.offset, 35)
        self.assertEqual(capture.progress_percent, 100)
        self.assertEqual(capture.export(True)["parameters"]["Test34"]["raw_value"], 0)

    def test_checkpoint_roundtrip_and_rejection(self):
        parsed = catalog.parse_menu(menu(), "test")
        controller = SimpleNamespace(
            channel=0, address=0x7112, source="BX", serial="test"
        )
        capture = discovery.ConfigurationCapture(parsed, controller)
        first = capture.next_batch()[:1]
        capture.apply(
            first, {first[0].name: vbus.ParameterObservation(17, 215, "read")}
        )
        capture.retry_count = 3
        capture.consecutive_failures = 2
        capture.error = "VBus bus acquisition failed"
        stored = capture.checkpoint()
        restored = discovery.ConfigurationCapture.restore(
            stored, parsed, controller, capture.changeset
        )
        self.assertEqual(restored.status, "paused")
        self.assertEqual(restored.offset, 1)
        self.assertEqual(restored.retry_count, 3)
        self.assertEqual(restored.consecutive_failures, 2)
        self.assertEqual(restored.error, "VBus bus acquisition failed")
        self.assertEqual(restored.results, capture.results)
        self.assertEqual(restored.next_batch(), capture.next_batch())
        restored.apply(
            restored.next_batch(),
            {"UnknownType": vbus.ParameterObservation(None, None, "not_resolved")},
        )
        self.assertEqual(
            discovery.ConfigurationCapture.restore(
                restored.checkpoint(), parsed, controller, capture.changeset
            ).status,
            "complete",
        )
        for changed in (
            {**stored, "offset": 2},
            {**stored, "changeset": 1},
            {**stored, "error": "untrusted credential or payload"},
            {**stored, "observations": [["Password", 18, 1234, "read"]]},
            {**stored, "observations": [[first[0].name, 18, 1234, "read"]]},
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                discovery.ConfigurationCapture.restore(
                    changed, parsed, controller, capture.changeset
                )

    def test_sensitive_filter_and_priority(self):
        definitions = (
            catalog.Definition("WsuMenu_Test", 3, "volatile", None, {}),
            catalog.Definition("Bedienercode", 55, "unspecified", None, {}),
            catalog.Definition("Alias", 55, "persistent", None, {}),
            catalog.Definition(
                "MesseModus_BedienercodeReset", 18225, "persistent", None, {}
            ),
            catalog.Definition("Schema", 86, "unspecified", None, {}),
            catalog.Definition("Modul1_Status", 194, "volatile", None, {}),
        )
        capture = discovery.ConfigurationCapture(
            catalog.Catalog("test", definitions), SimpleNamespace(address=0x7112)
        )
        self.assertEqual(
            [d.name for d in capture.candidates],
            ["Schema", "Modul1_Status", "WsuMenu_Test"],
        )
        capture.results["Bedienercode"] = vbus.ParameterObservation(55, 1234, "read")
        exported = capture.export(True)
        self.assertEqual(exported["counts"]["sensitive_redacted"], 3)
        self.assertNotIn("Bedienercode", exported["parameters"])
        self.assertNotIn("Alias", exported["parameters"])
        self.assertNotIn("metadata", exported["parameters"]["Schema"])

    def test_parameterization_evidence_does_not_grant_write_access(self):
        for storage, metadata, expected in (
            ("persistent", {}, "storage_only"),
            ("volatile", {}, "storage_only"),
            ("unspecified", {}, "optimizer_candidate"),
            (
                "volatile",
                {"allow_parameterization": "true"},
                "explicit_parameterization_hint",
            ),
        ):
            definition = catalog.Definition("Setting", 1, storage, None, metadata)
            self.assertEqual(catalog.parameterization_evidence(definition), expected)

    def test_compound_parent_reads_extend_legacy_checkpoint(self):
        name = "Setpoint"
        child = "Setpoint_K"
        selector = "TemperatureHysteresisSelector"
        xml = f"""
        <root>
          <type id="HysteresisProxy" selectorValueRef="{selector}"/>
          <value id="{selector}" index="60" idHash="{vbus.parameter_hash(selector)}"/>
          <value id="{name}" index="100" storage="abstract"
                 idHash="{vbus.parameter_hash(name)}">
            <type id="Proxy" base="HysteresisProxy"/>
          </value>
          <value id="{child}" index="101" compoundValueRef="{name}"
                 idHash="{vbus.parameter_hash(child)}"/>
          <value id="Unverified" index="200" storage="abstract" idHash="0">
            <type id="UnverifiedProxy" base="HysteresisProxy"/>
          </value>
          <value id="Unverified_K" index="201" compoundValueRef="Unverified"
                 idHash="{vbus.parameter_hash("Unverified_K")}"/>
        </root>""".encode()
        parsed = catalog.parse_menu(xml, "test")
        controller = SimpleNamespace(
            address=0x7112, channel=0, source="BX", serial="test"
        )
        capture = discovery.ConfigurationCapture(parsed, controller)
        self.assertEqual(capture.candidates[-1].name, name)
        self.assertNotIn("Unverified", [d.name for d in capture.candidates])
        legacy = capture.base_candidates
        capture.apply(
            legacy,
            {d.name: vbus.ParameterObservation(d.index, 1, "read") for d in legacy},
        )
        stored = capture.checkpoint()
        stored["status"] = "complete"
        stored["finished_at"] = stored["started_at"]
        restored = discovery.ConfigurationCapture.restore(
            stored, parsed, controller, capture.changeset
        )
        self.assertEqual(restored.status, "paused")
        self.assertEqual(restored.offset, len(legacy))
        self.assertTrue(restored.extension_pending)
        self.assertEqual(restored.results, capture.results)
        self.assertEqual([d.name for d in restored.next_batch()], [name])
        restored.apply(
            restored.next_batch(), {name: vbus.ParameterObservation(100, 65, "read")}
        )
        self.assertEqual(restored.status, "complete")
        compatible = restored.storage_checkpoint()
        self.assertEqual(compatible["status"], "complete")
        self.assertEqual(compatible["offset"], len(legacy))
        self.assertEqual(len(compatible["observations"]), len(legacy))
        self.assertEqual(
            compatible["extension"]["observations"], [[name, 100, 65, "read"]]
        )
        roundtrip = discovery.ConfigurationCapture.restore(
            compatible, parsed, controller, capture.changeset
        )
        self.assertEqual(roundtrip.status, "complete")
        self.assertEqual(roundtrip.results, restored.results)
        # The legacy prefix is independently valid and resumable after rollback.
        legacy_only = {k: v for k, v in compatible.items() if k != "extension"}
        resumed = discovery.ConfigurationCapture.restore(
            legacy_only, parsed, controller, capture.changeset
        )
        self.assertEqual(resumed.status, "paused")
        self.assertEqual(resumed.offset, len(legacy))
        self.assertTrue(resumed.extension_pending)
        # Explicit pause after expansion starts must not be mistaken for
        # the legacy completed prefix, even at exactly the same offset.
        resumed.status = "paused"
        paused = discovery.ConfigurationCapture.restore(
            resumed.storage_checkpoint(), parsed, controller, capture.changeset
        )
        self.assertFalse(paused.extension_pending)
        self.assertEqual(paused.status, "paused")
        row = restored.export(True)["parameters"][name]
        self.assertEqual(row["status"], "read")
        self.assertEqual(row["raw_value"], 65)
        self.assertEqual(row["write_access"], "not_verified")
        self.assertEqual(row["write_access_reason"], "compound_parent_write_unverified")

    def test_configuration_evidence_preserves_compound_and_selector_boundary(self):
        selector = catalog.Definition("Unit", 60, "unspecified", "Enum", {})
        parent = catalog.Definition(
            "Setpoint",
            100,
            "abstract",
            "Temperature",
            {"selector_ref": "Unit"},
            "non_value_definition",
        )
        child = catalog.Definition(
            "Setpoint_C",
            101,
            "unspecified",
            "Number",
            {"compound_ref": "Setpoint", "type_chain": ["Number"]},
        )
        definitions = {d.name: d for d in (selector, parent, child)}
        evidence = catalog.configuration_evidence(child, definitions)
        self.assertEqual(evidence["write_access"], "not_verified")
        self.assertEqual(evidence["write_access_reason"], "compound_target_unverified")
        self.assertEqual(evidence["compound_target"], "Setpoint")
        self.assertEqual(evidence["selector_dependencies"], ("Unit",))
        self.assertEqual(evidence["storage_action"], "not_verified")
        capture = discovery.ConfigurationCapture(
            catalog.Catalog("test", tuple(definitions.values())),
            SimpleNamespace(address=0x7112),
        )
        row = capture.export(True)["parameters"]["Setpoint_C"]
        self.assertEqual(row["write_access_reason"], "compound_target_unverified")
        self.assertEqual(row["status"], "not_scanned")

    def test_rpt_decimal_comma_quant_and_numeric_sentinels(self):
        definition = catalog.Definition(
            "Differential_K",
            123,
            "unspecified",
            "Temperature",
            {
                "type_chain": ["Temperature", "Number"],
                "minimum": "1,0",
                "maximum": "20,0",
                "quant": "0,5",
                "storeFactor": "0.1",
                "displayFactor": "0.1",
                "value_text": [{"value": "999.9", "label": "-"}],
            },
        )
        self.assertEqual(catalog.encode_numeric_value(definition, 6.5), 65)
        for value in (6.1, 999.9, 0.5, 20.5, True):
            with self.subTest(value=value), self.assertRaises(catalog.CatalogError):
                catalog.encode_numeric_value(definition, value)
        definition.metadata["quant_step"] = "alternate"
        with self.assertRaises(catalog.CatalogError):
            catalog.encode_numeric_value(definition, 6.5)

    def test_native_function_inventory_and_known_wire_decoding(self):
        def definition(name, index, base, labels=()):
            return catalog.Definition(
                name,
                index,
                "unspecified",
                base,
                {
                    "type_chain": [base],
                    "value_text": [
                        {"value": None, "id": label, "label": label} for label in labels
                    ],
                },
            )

        rows = (
            definition("Anlage_Wf1_Type", 10, "Anlage_WfX_Type", ("Frei", "Mixer")),
            definition("Anlage_Wf1_Aktiviert_Modus", 11, "ActivityMode"),
            definition("Anlage_Wf1_Relais1_Nr", 12, "AktorNr"),
            definition("Anlage_Wf2_Type", 13, "Anlage_WfX_Type", ("Frei", "Mixer")),
            definition("Anlage_Wf2_Relais1_Nr", 14, "AktorNr"),
            definition("Anlage_Wf3_Type", 15, "Anlage_WfX_Type", ("Frei", "Mixer")),
            definition(
                "Relais_R1_AktorFunktion", 16, "AktorFunktion", ("Free", "Pump")
            ),
        )
        rows[2].metadata["menu_refs"] = [{"menu": "Anlage_Wf1_Mixer"}]
        capture = discovery.ConfigurationCapture(
            catalog.Catalog("test", rows), SimpleNamespace(address=0x7112)
        )
        capture.results = {
            d.name: vbus.ParameterObservation(d.index, raw, "read")
            for d, raw in zip(rows, (1, 2, 4, 0, 5, 99, 1), strict=True)
        }
        inventory = capture.native_functions()["functions"]
        self.assertEqual(inventory["Anlage_Wf1"]["type"], "Mixer")
        self.assertEqual(inventory["Anlage_Wf1"]["activity_mode"], "switch_controlled")
        self.assertEqual(
            inventory["Anlage_Wf1"]["assignments"]["Anlage_Wf1_Relais1_Nr"],
            {
                "reference": 4,
                "reference_type": "AktorNr",
                "applicability": "selected_function_reference",
            },
        )
        self.assertEqual(inventory["Anlage_Wf2"]["status"], "unused")
        self.assertEqual(inventory["Anlage_Wf2"]["assignments"], {})
        self.assertEqual(inventory["Anlage_Wf3"]["status"], "unknown")
        export = capture.export(True)["parameters"]
        self.assertEqual(
            export["Anlage_Wf1_Relais1_Nr"]["applicability"],
            "selected_function_reference",
        )
        self.assertEqual(
            export["Anlage_Wf2_Relais1_Nr"]["applicability"], "function_unused"
        )
        self.assertEqual(
            capture.export(False)["parameters"]["Anlage_Wf1_Relais1_Nr"][
                "applicability"
            ],
            "stale",
        )
        self.assertIsNone(catalog.decoded_value(rows[-1], 1))
        self.assertEqual(catalog.decoded_value(rows[0], 1), "Mixer")
        temp = catalog.Definition(
            "Target_C",
            20,
            "unspecified",
            "TemperatureCelsius",
            {
                "type_chain": ["TemperatureCelsius", "Temperature", "Number"],
                "storeFactor": "0.1",
                "displayFactor": "1.0",
                "unit": "°C",
            },
        )
        self.assertEqual(catalog.decoded_value(temp, 600), 60)
        # Read semantics do not enable writing an unverified parent/child.
        with self.assertRaises(catalog.CatalogError):
            catalog.encode_numeric_value(temp, 60)

    def test_native_set_day_codec(self):
        # Observed native RPT 2.08 offline export, 2026-11-27, issue #10.
        monday = bytes.fromhex("20284850ffffffffffffffff")
        tuesday = bytes.fromhex("3a43ffffffffffffffffffff")
        self.assertEqual(
            discovery.decode_native_day(monday),
            [
                {"start_minute": 480, "end_minute": 600},
                {"start_minute": 1080, "end_minute": 1200},
            ],
        )
        self.assertEqual(
            discovery.decode_native_day(tuesday),
            [{"start_minute": 870, "end_minute": 1005}],
        )
        self.assertEqual(discovery.decode_native_day(bytes([255] * 12)), [])
        for malformed in (
            bytes(12),
            bytes(11),
            bytes.fromhex("2020ffffffffffffffffffff"),
            bytes.fromhex("20283027ffffffffffffffff"),
            bytes.fromhex("ffff2028ffffffffffffffff"),
            bytes.fromhex("205fffffffffffffffffffff")[:11],
            bytes.fromhex("205f5f60ffffffffffffffff"),
            bytes.fromhex("20ffffffffffffffffffffff"),
        ):
            self.assertIsNone(discovery.decode_native_day(malformed))

    def test_native_set_day_encoder_roundtrip_and_rejection(self):
        for payload in (
            bytes.fromhex("20284850ffffffffffffffff"),
            bytes.fromhex("3a43ffffffffffffffffffff"),
            bytes([255] * 12),
            bytes(range(12)),
            bytes.fromhex("005fffffffffffffffffffff"),
            bytes.fromhex("5e5fffffffffffffffffffff"),
        ):
            self.assertEqual(
                discovery.encode_native_day(discovery.decode_native_day(payload)),
                payload,
            )
        self.assertEqual(
            discovery.decode_native_day(bytes.fromhex("5e5fffffffffffffffffffff")),
            [{"start_minute": 1410, "end_minute": 1425}],
        )
        for windows in (
            [{"start_minute": 0, "end_minute": 1440}],
            [{"start_minute": 1, "end_minute": 60}],
            [{"start_minute": 0, "end_minute": 0}],
            [{"start_minute": True, "end_minute": 60}],
            [{"start_minute": 0, "end_minute": 60}] * 7,
            [
                {"start_minute": 0, "end_minute": 60},
                {"start_minute": 45, "end_minute": 90},
            ],
            [{"start_minute": 0}],
        ):
            with self.subTest(windows=windows), self.assertRaises(ValueError):
                discovery.encode_native_day(windows)

    def test_blob_size_inherits_maximum_and_rejects_invalid_evidence(self):
        for declaration, expected in (
            ('size="8"/>', 12),
            ('size="16"/>', 16),
            ('size="invalid"/>', None),
            ('size=""/>', None),
            ('size="12"><size>12</size></type>', 12),
            ('size="12"><size>16</size></type>', None),
            ("><size>16</size></type>", 16),
            ("><size>12</size><size>16</size></type>", None),
        ):
            with self.subTest(declaration=declaration):
                xml = (
                    '<root><type id="Blob" isBuiltIn="true"/>'
                    '<type id="BaseBlob" base="Blob" size="12"/>'
                    f'<value id="Day" index="10" idHash="{vbus.parameter_hash("Day")}">'
                    f'<type id="DayBlob" base="BaseBlob" {declaration}'
                    "</value></root>"
                ).encode()
                definition = catalog.parse_menu(xml, "test").by_name["Day"]
                self.assertEqual(definition.metadata.get("size_bytes"), expected)
                self.assertEqual(
                    definition.metadata.get("size_unverified", False),
                    expected is None,
                )

    def test_weekly_program_candidate_requires_complete_verified_source(self):
        import struct

        source = catalog.source_for(0x7112, catalog.BX_PLUS_CHANGESET)
        definitions = tuple(
            catalog.Definition(
                name,
                index,
                "unspecified",
                kind,
                {
                    "type_chain": [kind],
                    **({"size_bytes": 12} if kind == "Blob" else {}),
                },
            )
            for name, index, kind in (
                ("Wsu1_Belegt", 18414, "Boolean"),
                ("Wsu1_Schaltuhr_Woche_Initialisiert", 18418, "Boolean"),
                ("Wsu1_Schaltuhr_Woche_TagMo_Daten", 18419, "Blob"),
                ("Anlage_Wf1_SchaltuhrNr", 6620, "WochenschaltuhrNr"),
            )
        )
        controller = SimpleNamespace(address=source.address)
        words = struct.unpack("<iii", bytes.fromhex("20284850ffffffffffffffff"))
        capture = discovery.ConfigurationCapture(
            catalog.Catalog(source.digest, definitions, source), controller
        )
        flag, initialized, day, reference = definitions
        capture.results = {
            flag.name: vbus.ParameterObservation(flag.index, 1, "read"),
            initialized.name: vbus.ParameterObservation(initialized.index, 1, "read"),
            day.name: vbus.ParameterObservation(day.index, words[0], "read", words),
            reference.name: vbus.ParameterObservation(reference.index, 1, "read"),
        }
        exported = capture.weekly_program_evidence()
        result = exported["programs"]["Wsu1"]["days"]["Mo"]
        self.assertTrue(result["payload_verified"])
        self.assertEqual(
            exported["programs"]["Wsu1"]["schedule_status"], "partial_payload"
        )
        self.assertEqual(result["size_bytes"], 12)
        self.assertEqual(result["candidate_windows"][0]["start_minute"], 480)
        for bad_size in (None, 8, 16):
            day.metadata["size_bytes"] = bad_size
            self.assertNotIn(
                "candidate_windows",
                capture.weekly_program_evidence()["programs"]["Wsu1"]["days"]["Mo"],
            )
        del day.metadata["size_bytes"]
        fallback = capture.weekly_program_evidence()["programs"]["Wsu1"]["days"]["Mo"]
        self.assertIsNone(fallback["size_bytes"])
        self.assertIsNone(fallback["size_evidence"])
        self.assertNotIn("candidate_windows", fallback)
        self.assertEqual(result["candidate_status"], "wire_word_mapping_verified")
        self.assertEqual(
            exported["references"][reference.name]["candidate_program"], "Wsu1"
        )
        day.metadata["size_bytes"] = 12
        capture.results[day.name] = vbus.ParameterObservation(
            day.index, words[0], "read", (words[0], None, words[2])
        )
        self.assertNotIn(
            "candidate_windows",
            capture.weekly_program_evidence()["programs"]["Wsu1"]["days"]["Mo"],
        )
        capture.results[day.name] = vbus.ParameterObservation(
            day.index, words[0], "read", words
        )
        capture.catalog = catalog.Catalog(source.digest, definitions)
        self.assertNotIn(
            "candidate_windows",
            capture.weekly_program_evidence()["programs"]["Wsu1"]["days"]["Mo"],
        )
        self.assertNotIn(
            "candidate_program",
            capture.weekly_program_evidence()["references"][reference.name],
        )
        capture.catalog = catalog.Catalog(source.digest, definitions, source)
        capture.results[flag.name] = vbus.ParameterObservation(flag.index, 0, "read")
        self.assertNotIn(
            "candidate_program",
            capture.weekly_program_evidence()["references"][reference.name],
        )
        self.assertFalse(
            capture.weekly_program_evidence()["programs"]["Wsu1"]["days"]["Mo"][
                "payload_verified"
            ]
        )

    def test_weekly_program_evidence_never_invents_schedule_payload(self):
        blob = catalog.Definition(
            "Wsu23_Schaltuhr_Woche_TagMo_Daten",
            10,
            "unspecified",
            "Blob",
            {"type_chain": ["Blob"]},
        )
        reference = catalog.Definition(
            "Anlage_Wf1_SchaltuhrNr",
            11,
            "unspecified",
            "WochenschaltuhrNr",
            {"type_chain": ["WochenschaltuhrNr"]},
        )
        capture = discovery.ConfigurationCapture(
            catalog.Catalog("test", (blob, reference)),
            SimpleNamespace(address=0x7112),
        )
        capture.results = {
            blob.name: vbus.ParameterObservation(10, 0, "read"),
            reference.name: vbus.ParameterObservation(11, 23, "read"),
        }
        result = capture.export(True)["weekly_programs"]
        week = result["programs"]["Wsu23"]
        self.assertEqual(week["schedule_status"], "unknown")
        day = week["days"]["Mo"]
        self.assertTrue(day["scalar_observed"])
        self.assertFalse(day["payload_verified"])
        self.assertEqual(result["references"][reference.name]["reference"], 23)
        self.assertEqual(result["write_access"], "not_verified")
        self.assertEqual(capture.export(False)["weekly_programs"]["status"], "stale")

    def test_weekly_program_allocation_is_not_payload_evidence(self):
        rows = tuple(
            catalog.Definition(name, index, "unspecified", None, metadata)
            for name, index, metadata in (
                ("Wsu2_Belegt", 10, {"type_chain": ["Boolean"]}),
                (
                    "Wsu2_Schaltuhr_Woche_Initialisiert",
                    11,
                    {"type_chain": ["Boolean"]},
                ),
                ("Wsu2_Schaltuhr_Woche_TagMo_Daten", 12, {"type_chain": ["Blob"]}),
            )
        )
        capture = discovery.ConfigurationCapture(
            catalog.Catalog("test", rows), SimpleNamespace(address=0x7112)
        )
        for allocated, initialized, status in (
            (0, 0, "unallocated"),
            (1, 0, "uninitialized"),
            (1, 1, "payload_unverified"),
            (2, 1, "unknown"),
        ):
            capture.results = {
                d.name: vbus.ParameterObservation(d.index, value, "read")
                for d, value in zip(rows, (allocated, initialized, 0), strict=True)
            }
            week = capture.weekly_program_evidence()["programs"]["Wsu2"]
            self.assertEqual(week["schedule_status"], status)
            self.assertFalse(week["days"]["Mo"]["payload_verified"])

    def test_packed_day_checkpoint_preserves_scalar_compatibility(self):
        rows = tuple(
            catalog.Definition(
                name,
                index,
                "unspecified",
                None,
                {
                    "type_chain": [kind],
                    **({"size_bytes": 12} if kind == "Blob" else {}),
                },
            )
            for name, index, kind in (
                ("Wsu2_Belegt", 10, "Boolean"),
                ("Wsu2_Schaltuhr_Woche_Initialisiert", 11, "Boolean"),
                ("Wsu2_Schaltuhr_Woche_TagMo_Daten", 12, "Blob"),
            )
        )
        controller = SimpleNamespace(
            channel=0, address=0x7112, source="test", serial="test"
        )
        parsed = catalog.Catalog("test", rows)
        capture = discovery.ConfigurationCapture(parsed, controller)
        self.assertEqual(len(capture.next_batch()), 2)
        self.assertEqual(len(capture.packed_days), 1)
        capture.apply(
            rows[:2],
            {d.name: vbus.ParameterObservation(d.index, 1, "read") for d in rows[:2]},
        )
        day = rows[2]
        capture.apply(
            (day,),
            {day.name: vbus.ParameterObservation(12, 1, "read", (1, -1, 2))},
        )
        stored = capture.storage_checkpoint()
        self.assertEqual(stored["observations"][-1], [day.name, 12, 1, "read"])
        restored = discovery.ConfigurationCapture.restore(
            stored, parsed, controller, capture.changeset
        )
        self.assertEqual(restored.results[day.name].packed_words, (1, -1, 2))
        item = restored.weekly_program_evidence()["programs"]["Wsu2"]["days"]["Mo"]
        self.assertEqual(item["observed_words"], [1, -1, 2])
        self.assertFalse(item["payload_verified"])
        restored.results[day.name] = vbus.ParameterObservation(
            12, 1, "read", (1, -1, 3)
        )
        changes = discovery.compare_captures(capture, restored)["changes"]
        self.assertEqual(
            changes[day.name]["packed_word_evidence"]["status"],
            "observed_words_changed",
        )
        self.assertEqual(changes[day.name]["before_raw"], 1)
        self.assertEqual(changes[day.name]["after_raw"], 1)
        restored.results[day.name] = vbus.ParameterObservation(12, 1, "read")
        changes = discovery.compare_captures(capture, restored)["changes"]
        self.assertEqual(
            changes[day.name]["packed_word_evidence"]["status"], "coverage_changed"
        )
        restored.results[day.name] = vbus.ParameterObservation(12, 2, "read")
        changes = discovery.compare_captures(capture, restored)["changes"]
        self.assertEqual(
            changes[day.name]["packed_word_evidence"]["status"],
            "observed_words_changed",
        )
        stored["packed_words"][day.name] = [1, None, 0]
        restored = discovery.ConfigurationCapture.restore(
            stored, parsed, controller, capture.changeset
        )
        self.assertEqual(restored.results[day.name].packed_words, (1, None, 0))
        stored["packed_words"][day.name][0] = 2
        with self.assertRaises(ValueError):
            discovery.ConfigurationCapture.restore(
                stored, parsed, controller, capture.changeset
            )

    def test_function_context_is_catalogue_driven_not_fixed_slot_count(self):
        rows = (
            catalog.Definition(
                "Anlage_Wf23_Type",
                10,
                "unspecified",
                "Anlage_WfX_Type",
                {
                    "type_chain": ["Anlage_WfX_Type"],
                    "value_text": [
                        {"id": name, "value": None}
                        for name in ("Frei", "Alpha", "Beta")
                    ],
                },
            ),
            catalog.Definition(
                "Anlage_Wf23_Beta_Target",
                11,
                "unspecified",
                "Number",
                {"menu_refs": [{"menu": "Anlage_Wf23_Beta"}]},
            ),
            catalog.Definition(
                "Anlage_Wf23_Alpha_Target",
                12,
                "unspecified",
                "Number",
                {"menu_refs": [{"menu": "Anlage_Wf23_Alpha", "mask": "Enabled"}]},
            ),
            catalog.Definition(
                "Anlage_Wf230_Alpha_Target", 13, "unspecified", "Number", {}
            ),
        )
        capture = discovery.ConfigurationCapture(
            catalog.Catalog("test", rows), SimpleNamespace(address=0x7112)
        )
        capture.results[rows[0].name] = vbus.ParameterObservation(10, 1, "read")
        functions, contexts = capture.function_context()
        self.assertEqual(functions["Anlage_Wf23"]["slot"], 23)
        self.assertEqual(contexts[rows[1].name]["applicability"], "other_function_type")
        self.assertEqual(
            contexts[rows[2].name]["applicability"], "conditional_unverified"
        )
        self.assertNotIn(rows[3].name, contexts)

    def test_dedicated_solar_context_is_not_generic_type_or_write_permission(self):
        rows = (
            catalog.Definition("Solar_SystemId", 3416, "unspecified", "Number", {}),
            catalog.Definition(
                "Solar_Wf1_Type",
                4409,
                "unspecified",
                "Solar_WfX_Type",
                {
                    "type_chain": ["Solar_WfX_Type"],
                    "value_text": [
                        {"id": name, "value": None} for name in ("Frei", "Alpha")
                    ],
                },
            ),
            catalog.Definition(
                "Solar_Wf1_ExtWT_Relais1_Nr",
                4102,
                "unspecified",
                "AktorNr",
                {"type_chain": ["AktorNr"]},
            ),
            catalog.Definition(
                "Solar_Wf1_Roehrenkollektor_Aktiviert_Modus",
                3834,
                "unspecified",
                "ActivityMode",
                {},
            ),
            catalog.Definition(
                "Solar_Wf1_Alpha_Target", 4417, "unspecified", "Number", {}
            ),
        )
        source = catalog.CATALOG_SOURCES[0]
        capture = discovery.ConfigurationCapture(
            catalog.Catalog(source.digest, rows, source),
            SimpleNamespace(address=source.address),
        )
        for system_id in (None, 0, 1):
            for generic_type in (0, 1):
                with self.subTest(system_id=system_id, generic_type=generic_type):
                    capture.results.clear()
                    for row, raw in zip(
                        rows, (system_id, generic_type, 2, 1, 10), strict=True
                    ):
                        if raw is not None:
                            capture.results[row.name] = vbus.ParameterObservation(
                                row.index, raw, "read"
                            )
                    functions, contexts = capture.function_context()
                    external = functions["Solar_Wf1_ExtWT"]
                    self.assertEqual(external["status"], "topology_unverified")
                    self.assertEqual(external["system_id_raw"], system_id)
                    self.assertEqual(
                        external["assignments"][rows[2].name]["reference"], 2
                    )
                    self.assertEqual(
                        functions["Solar_Wf1_Roehrenkollektor"]["activity_mode"],
                        "enabled",
                    )
                    self.assertEqual(
                        contexts[rows[2].name]["applicability"],
                        "solar_topology_unverified",
                    )
                    self.assertEqual(
                        contexts[rows[4].name]["function_slot"], "Solar_Wf1"
                    )
                    self.assertEqual(
                        functions["Solar_Wf1"]["status"],
                        "configured" if generic_type else "unused",
                    )
                    self.assertEqual(
                        catalog.configuration_evidence(
                            rows[2], capture.catalog.by_name
                        )["write_access"],
                        "not_verified",
                    )

    def test_compound_projection_requires_exact_selector_and_parent_evidence(self):
        parent = catalog.Definition(
            "Target",
            100,
            "abstract",
            "TemperatureProxy",
            {"compound_parent_read_candidate": True},
            "non_value_definition",
        )
        selector = catalog.Definition(
            "TemperatureHysteresisSelector", 60, "unspecified", None, {}
        )
        children = tuple(
            catalog.Definition(
                f"Target_{suffix}",
                index,
                "unspecified",
                base,
                {
                    "compound_ref": parent.name,
                    "type_chain": [base, "Number"],
                    "storeFactor": "0.1",
                    "displayFactor": "1",
                },
            )
            for suffix, index, base in (
                ("C", 101, "TemperatureCelsius"),
                ("F", 102, "TemperatureFahrenheit"),
            )
        )
        capture = discovery.ConfigurationCapture(
            catalog.Catalog("test", (selector, parent, *children)),
            SimpleNamespace(address=0x7112),
        )
        capture.results = {
            selector.name: vbus.ParameterObservation(60, 0, "read"),
            children[0].name: vbus.ParameterObservation(101, 600, "read"),
            children[1].name: vbus.ParameterObservation(102, 1400, "read"),
        }
        row = capture.compound_parameters()["Target"]
        self.assertEqual(row["value"], 60)
        self.assertEqual(row["unit"], "°C")
        self.assertEqual(row["evidence"], "parent_not_observed")
        capture.results[parent.name] = vbus.ParameterObservation(100, 600, "read")
        self.assertEqual(
            capture.compound_parameters()["Target"]["evidence"],
            "parent_matches_selected_child",
        )
        capture.results[selector.name] = vbus.ParameterObservation(60, 1, "read")
        row = capture.compound_parameters()["Target"]
        self.assertEqual(row["value"], 140)
        self.assertEqual(row["unit"], "°F")
        self.assertEqual(row["evidence"], "parent_encoding_unverified")
        self.assertEqual(row["write_access"], "not_verified")
        capture.results[selector.name] = vbus.ParameterObservation(60, 2, "read")
        row = capture.compound_parameters()["Target"]
        self.assertIsNone(row["value"])
        self.assertEqual(row["evidence"], "selector_unknown")

    def test_numeric_sentinel_and_unverified_display_units(self):
        metadata = {
            "type_chain": ["Number"],
            "storeFactor": "0.1",
            "displayFactor": "0.1",
            "value_text": [{"value": "-999.9", "label": "-"}],
        }
        definition = catalog.Definition("Reading", 1, "persistent", None, metadata)
        self.assertIsNone(catalog.decoded_value(definition, -9999))
        self.assertEqual(catalog.decoded_value(definition, 215), 21.5)
        metadata["displayFactor"] = "86400"
        self.assertIsNone(catalog.decoded_value(definition, 215))

    def test_exact_numeric_encoding_and_rejection(self):
        definition = catalog.Definition(
            "Setpoint",
            123,
            "persistent",
            "Number",
            {
                "type_chain": ["Number"],
                "minimum": "-10",
                "maximum": "80",
                "step": "0.5",
                "storeFactor": "0.1",
            },
        )
        self.assertEqual(catalog.encode_numeric_value(definition, -2.5), -25)
        self.assertEqual(catalog.encode_numeric_value(definition, 21.5), 215)
        self.assertEqual(catalog.decoded_value(definition, -25), -2.5)
        for value in (81, 21.1, "NaN", "Infinity", True):
            with self.subTest(value=value), self.assertRaises(catalog.CatalogError):
                catalog.encode_numeric_value(definition, value)
        metadata = dict(definition.metadata)
        del metadata["step"]
        incomplete = catalog.Definition(
            "Setpoint", 123, "persistent", "Number", metadata
        )
        with self.assertRaises(catalog.CatalogError):
            catalog.encode_numeric_value(incomplete, 21.5)

    def test_preserve_menu_and_quant_evidence(self):
        name = "Setpoint"
        xml = f"""
        <root>
          <type id="Number"/>
          <value id="{name}" idHash="{vbus.parameter_hash(name)}" index="23"
                 allowParameterization="true" compoundValueRef="Parent">
            <type id="SetpointType" base="Number">
              <quant step="2">0,5</quant><displayFactor>0.1</displayFactor>
            </type>
          </value>
          <menu id="Example" type="Conditional">
            <line valueRef="{name}" mask="1" maskVal="1" extraRef="Dependency">
              <text lang="ref">Vorlaufsoll{{temperatur}}</text>
              <text lang="debug">Unusable internal title</text>
            </line>
          </menu>
        </root>""".encode()
        definition = catalog.parse_menu(xml, "test").definitions[0]
        self.assertEqual(definition.metadata["menu_labels"], ["Vorlaufsolltemperatur"])
        self.assertEqual(definition.metadata["quant"], "0,5")
        self.assertEqual(definition.metadata["quant_step"], "2")
        self.assertEqual(definition.metadata["allow_parameterization"], "true")
        self.assertEqual(definition.metadata["compound_ref"], "Parent")
        self.assertEqual(
            definition.metadata["menu_refs"],
            [
                {
                    "mask": "1",
                    "maskVal": "1",
                    "extraRef": "Dependency",
                    "menu": "Example",
                    "menu_type": "Conditional",
                }
            ],
        )
        with self.assertRaises(catalog.CatalogError):
            catalog.encode_numeric_value(definition, 20)

    def test_explicit_enum_only(self):
        definition = catalog.Definition(
            "Mode",
            123,
            "persistent",
            "Mode",
            {
                "value_text": [
                    {"value": "2", "label": "Normal"},
                    {"value": "7", "label": "Economy"},
                ]
            },
        )
        self.assertEqual(
            catalog.explicit_options(definition), {2: "Normal", 7: "Economy"}
        )
        self.assertEqual(catalog.decoded_value(definition, 7), "Economy")
        self.assertIsNone(catalog.decoded_value(definition, 0))
        definition.metadata["value_text"].append({"value": None, "label": "Unknown"})
        self.assertEqual(catalog.explicit_options(definition), {})

    def test_rpt_native_time_preferences_decode_stored_minutes(self):
        for chain, minimum, maximum, raw in (
            (["Time"], "1", "1439", 65),
            (["DayTime", "Time"], "00:00", "23:45", 720),
            (["Time"], "1:00", "15:00", 180),
        ):
            definition = catalog.Definition(
                "NativeTime",
                41000,
                "unspecified",
                chain[0],
                {
                    "type_chain": chain,
                    "minimum": minimum,
                    "maximum": maximum,
                    "quant": "01:00",
                    "rpt_storage": "preferences",
                },
            )
            self.assertEqual(catalog.decoded_value(definition, raw), raw)
            self.assertIsNone(catalog.decoded_value(definition, -1))
            self.assertIsNone(catalog.decoded_value(definition, 1440))
            for invalid in (
                {"minimum": "unresolved"},
                {"maximum": "23:99"},
                {"storeFactor": "0.1"},
                {"displayFactor": "0.1"},
                {"unresolved_base": "Unknown"},
            ):
                self.assertIsNone(
                    catalog.decoded_value(
                        replace(
                            definition, metadata={**definition.metadata, **invalid}
                        ),
                        raw,
                    )
                )

    def test_catalog_source_and_verified_download(self):
        source = catalog.source_for(0x7112, 0x2734DABC)
        with self.assertRaises(catalog.CatalogError):
            catalog.source_for(0x7E11, 0x2734DABC)
        with self.assertRaises(catalog.CatalogError):
            catalog.source_for(0x7112, 123)
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr(source.menu_member, menu())
        raw = data.getvalue()
        from dataclasses import replace

        source = replace(source, digest=hashlib.sha256(raw).hexdigest())
        response = MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = source.url
        response.read.return_value = raw
        with TemporaryDirectory() as directory:
            path = Path(directory) / source.filename
            with (
                patch.object(catalog, "CATALOG_SOURCES", (source,)),
                patch.object(catalog, "urlopen", return_value=response),
            ):
                with self.assertRaises(catalog.CatalogMissing):
                    catalog.load_catalog(path, source)
                downloaded = catalog.download_catalog(path, source)
                self.assertEqual(downloaded, catalog.load_catalog(path, source))
                self.assertTrue(downloaded.matches(source.address, source.changeset))
                self.assertFalse(downloaded.matches(0x7E11, source.changeset))
                self.assertFalse(downloaded.matches(source.address, 123))
                self.assertFalse(
                    catalog.parse_menu(menu(), source.digest).matches(
                        source.address, source.changeset
                    )
                )
                self.assertEqual(path.read_bytes(), raw)
                # A verified local archive is sufficient while offline.
                with patch.object(
                    catalog, "urlopen", side_effect=OSError("offline")
                ) as offline:
                    self.assertEqual(catalog.load_catalog(path, source), downloaded)
                    offline.assert_not_called()
                    with self.assertRaises(catalog.CatalogError):
                        catalog.download_catalog(path, source)
                    self.assertEqual(path.read_bytes(), raw)
                    missing = path.with_name("missing.zip")
                    with self.assertRaises(catalog.CatalogError):
                        catalog.download_catalog(missing, source)
                    self.assertFalse(missing.exists())
                response.read.return_value = b"wrong digest"
                with self.assertRaises(catalog.CatalogError):
                    catalog.download_catalog(path, source)
                self.assertEqual(path.read_bytes(), raw)

    def test_verified_stored_index_selection_preserves_unknown_and_sensitive(self):
        source = catalog.CATALOG_SOURCES[0]
        parsed = catalog.parse_menu(menu(), source.digest)
        trusted = replace(parsed, source=source)
        names = {"TemperatureLimit": 17, "UnknownType": 19}
        self.assertEqual(
            trusted.verified_index_names(source.address, source.changeset, names),
            {"TemperatureLimit"},
        )
        self.assertFalse(
            parsed.verified_index_names(source.address, source.changeset, names)
        )
        for address, changeset, expected in (
            (source.address + 1, source.changeset, names),
            (source.address, source.changeset + 1, names),
            (source.address, source.changeset, {"TemperatureLimit": 19}),
            (source.address, source.changeset, {"Password": 18}),
        ):
            with self.assertRaises(catalog.CatalogError):
                trusted.verified_index_names(address, changeset, expected)
        self.assertEqual(
            trusted.verified_index_names(
                source.address,
                source.changeset,
                {"TemperatureLimit": 17, "Unlisted": 99},
                allow_unknown=True,
            ),
            {"TemperatureLimit"},
        )
        with self.assertRaises(catalog.CatalogError):
            trusted.verified_index_names(
                source.address, source.changeset, {"Unlisted": 18}, allow_unknown=True
            )
        alias = replace(
            trusted.by_name["TemperatureLimit"], name="OtherLimit", index=18
        )
        aliased = replace(trusted, definitions=(*trusted.definitions, alias))
        with self.assertRaises(catalog.CatalogError):
            aliased.verified_index_names(
                source.address, source.changeset, {"OtherLimit": 18}
            )
        duplicate = replace(alias, index=17)
        ambiguous = replace(trusted, definitions=(*trusted.definitions, duplicate))
        self.assertFalse(
            ambiguous.verified_index_names(
                source.address, source.changeset, {"TemperatureLimit": 17}
            )
        )

    def test_normalized_catalogue_rejects_conflicting_definitions(self):
        first = catalog.Definition("Limit", 17, "unspecified", "Number", {})
        second = catalog.Definition("Limit", 18, "unspecified", "Number", {})
        with self.assertRaises(catalog.CatalogError):
            _ = catalog.Catalog("test", (first, second)).by_name

    def test_invalid_xml_and_archive_rejected(self):
        with self.assertRaises(catalog.CatalogError):
            catalog.parse_menu(b"<!DOCTYPE x><x/>", "test")
        with self.assertRaises(catalog.CatalogError):
            catalog.load_catalog("/nonexistent/archive.zip")

    def test_catalogue_binding_rejects_unapproved_metadata_changes(self):
        configuration = importlib.import_module(f"{PACKAGE}.configuration")
        setting = configuration.Setting(
            "Limit", 17, "Limit", "number", True, limits=("0", "100", "1", "1")
        )
        definition = catalog.Definition(
            "Limit",
            17,
            "unspecified",
            "Number",
            {"type_chain": ["Number"], "minimum": "0", "maximum": "100"},
        )
        bound = configuration.bind_setting(setting, {"Limit": definition})
        self.assertEqual(bound.encode(42), 42)
        self.assertEqual(bound.decode(42), 42)
        self.assertEqual(bound.value_definition.metadata["step"], "1")
        for altered in (
            catalog.Definition(
                "Limit", 18, "unspecified", "Number", definition.metadata
            ),
            catalog.Definition("Limit", 17, "volatile", "Number", definition.metadata),
            catalog.Definition(
                "Limit",
                17,
                "unspecified",
                "Number",
                {**definition.metadata, "maximum": "101"},
            ),
            catalog.Definition(
                "Limit",
                17,
                "unspecified",
                "Number",
                {**definition.metadata, "quant": "2"},
            ),
        ):
            with self.assertRaises(catalog.CatalogError):
                configuration.bind_setting(setting, {"Limit": altered})
        self.assertIsNone(setting.value_definition)

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_registered_native_firmware_contracts(self):
        """Verify native tables directly in the registered build."""
        archive_path = Path(os.environ["RPT_ARCHIVE"])
        self.assertEqual(
            hashlib.sha256(archive_path.read_bytes()).hexdigest(),
            catalog.BX_PLUS_SHA256,
        )
        # Registered and owner-supplied builds have identical XML/image but
        # different DLL hashes, image bases and section sizes. Do not assume
        # that a supplied-build callback address applies to the registered one.
        expected = {
            "BXPLUS_2.08/DeltaSol_BXPlus_208.dll": (
                "a5b6ecc469c65fdd45b49a1c3f1543973677720a8fcf40f1ea363c483982a71c"
            ),
            "BXPLUS_2.08/bxplus_208.xml": (
                "dcd82d53056e78b8a26209b9b4012f3b3787d12e2f835bf270cc7b616968ccd3"
            ),
            "BXPLUS_2.08/BXPlus_208-Menu.xml": (
                "5311e1a5c2da8fe606c8dc49093202e6607d93e1b51430e84a93d4a56ec6e60e"
            ),
            "BXPLUS_2.08/Resol_BXPlus.png": (
                "e70397a53ff8f09d79af19cb431e9f1b65e83af6f5cd4aafe35441e6bf3ee9c2"
            ),
        }
        with zipfile.ZipFile(archive_path) as archive:
            actual = {
                name: hashlib.sha256(archive.read(name)).hexdigest()
                for name in expected
            }
            self.assertEqual(
                sorted(name for name in archive.namelist() if not name.endswith("/")),
                sorted(expected),
            )
            binary = archive.read("BXPLUS_2.08/DeltaSol_BXPlus_208.dll")
            root = ET.fromstring(archive.read(catalog.BX_PLUS_MENU))
        self.assertEqual(actual, expected)

        pe = struct.unpack_from("<I", binary, 60)[0]
        self.assertEqual(binary[pe : pe + 4], b"PE\x00\x00")
        self.assertEqual(struct.unpack_from("<H", binary, pe + 4)[0], 0x14C)
        count = struct.unpack_from("<H", binary, pe + 6)[0]
        optional_size = struct.unpack_from("<H", binary, pe + 20)[0]
        optional = pe + 24
        base = struct.unpack_from("<I", binary, optional + 28)[0]
        self.assertEqual(base, 0x6A880000)
        sections = {}
        for i in range(count):
            offset = optional + optional_size + i * 40
            name, size, address, raw_size, raw_offset = struct.unpack_from(
                "<8sIIII", binary, offset
            )
            sections[name.rstrip(b"\x00").decode("ascii")] = (
                size,
                address,
                raw_size,
                raw_offset,
            )
        self.assertEqual(sections[".text"][0], 1125220)

        def locate(absolute, length, section):
            _, address, raw_size, raw_offset = sections[section]
            rva = absolute - base
            self.assertGreaterEqual(rva, address)
            self.assertLessEqual(rva + length, address + raw_size)
            return raw_offset + rva - address

        values = {node.get("id"): int(node.get("index")) for node in root.iter("value")}
        self.assertEqual(len(values), 15680)
        # Compare actual projection against independent XML type ancestry.
        # All slots are static candidates, not an installed controller.
        configuration = importlib.import_module(f"{PACKAGE}.configuration")
        types_by_id = {
            node.get("id"): node for node in root.iter("type") if node.get("id")
        }
        slots = {}
        native_references = {}
        for node in root.iter("value"):
            name = node.get("id")
            match = re.match(
                r"^((Anlage_Wf|Heizung_Wf|Heizung_Heizkreis|Solar_Wf|"
                r"Solar_Kol|Solar_Sp|Wmz|Heizung_RelaisAnforderung|"
                r"Heizung_RelaisPumpe|Heizung_RelaisVentil)([0-9]+))_",
                name,
            )
            if not match:
                continue
            fields, sensors = slots.setdefault(match.groups(), ({}, set()))
            fields[name] = values[name]
            native_type = node.find("type")
            seen = set()
            while native_type is not None and native_type.get("id") not in seen:
                type_id = native_type.get("id")
                seen.add(type_id)
                base_type = types_by_id.get(native_type.get("base"))
                if base_type is None:
                    if re.fullmatch(r"Sensor\w*Nr", type_id):
                        sensors.add(name)
                    break
                native_type = base_type
            kinds = {
                kind
                for native_type, kind in (
                    ("AktorNr", "actor_reference"),
                    ("RelaisOderAusgangAlleNr", "output_reference"),
                    ("RelaisAllNr", "output_reference"),
                    ("WochenschaltuhrNr", "weekly_reference"),
                )
                if native_type in seen
            }
            if name in sensors:
                kinds.add("sensor_reference")
            if len(kinds) == 1 and node.get("storage", "preferences") in (
                "preferences",
                "persistent",
            ):
                native_references[name] = (values[name], kinds.pop())
        self.assertEqual(
            sum(
                len(sensors)
                for (_, family, _), (_, sensors) in slots.items()
                if not family.startswith("Heizung_Relais")
            ),
            612,
        )
        for (slot, family, number), (fields, sensors) in slots.items():
            if family.startswith("Heizung_Relais"):
                continue
            self.assertEqual(
                configuration.native_sensor_reference_names(slot, fields),
                sensors,
                slot,
            )
        ids = sorted(set(values.values()) | {54, 57, 58})
        self.assertEqual(len(ids), 15683)
        # The registered DLL is a distinct build: locate the native hash
        # table by its full XML-derived suffix, not the supplied-build RVA.
        expected_hashes = {}
        volatile_zero = set()
        native_counts = Counter()
        for node in root.iter("value"):
            name, index = node.get("id"), int(node.get("index"))
            storage = node.get("storage", "preferences")
            hashed = storage != "struct" and (
                storage != "volatile" or node.get("allowParameterization") == "true"
            )
            expected_hashes[index] = vbus.parameter_hash(name) if hashed else 0
            native_counts[storage, hashed] += 1
            if storage == "volatile" and not hashed:
                volatile_zero.add(name)
        self.assertEqual(
            native_counts,
            {
                ("preferences", True): 7492,
                ("persistent", True): 712,
                ("abstract", True): 2438,
                ("volatile", True): 7,
                ("volatile", False): 3116,
                ("struct", False): 1915,
            },
        )
        start = 1 + max(
            i for i, index in enumerate(ids) if index not in expected_hashes
        )
        suffix = [expected_hashes[index] for index in ids[start:]]
        needle = struct.pack(f"<{len(suffix)}I", *suffix)
        self.assertEqual(binary.count(needle), 1)
        hash_offset = binary.index(needle) - 4 * start
        self.assertGreaterEqual(hash_offset, 0)
        hashes = dict(
            zip(
                ids,
                struct.unpack_from(f"<{len(ids)}I", binary, hash_offset),
                strict=True,
            )
        )
        self.assertEqual(
            {index: hashes[index] for index in expected_hashes}, expected_hashes
        )
        self.assertEqual(
            catalog.load_catalog(archive_path).zero_hash_names, volatile_zero
        )
        print(
            "NATIVE_HASH_TABLE",
            f"offset={hash_offset:#x}",
            f"volatile_zero={len(volatile_zero)}",
            flush=True,
        )
        table = struct.pack(f"<{len(ids)}H", *ids)
        self.assertEqual(binary.count(table), 1)
        native = catalog.load_catalog(archive_path)
        self.assertEqual(len(native.function_inventory_fields), 62)
        for slot, fields in native.function_inventory_fields.items():
            self.assertEqual(set(fields), {"type", "number", "activity"}, slot)
            self.assertEqual(fields["type"].name, slot + "_Type")
            self.assertEqual(fields["number"].name, slot + "_Nr")
            self.assertEqual(fields["activity"].name, slot + "_Aktiviert_Modus")
            for definition in fields.values():
                self.assertEqual(definition.index, values[definition.name])
        projected_references = {
            name: (definition.index, kind)
            for fields in native.function_reference_fields.values()
            for name, (kind, definition) in fields.items()
        }
        expected_references = {
            name: evidence
            for name, evidence in native_references.items()
            if name in native.exact_index_names
            and evidence[0] not in native.sensitive_indices
        }
        self.assertEqual(projected_references, expected_references)
        # Exact descriptor contains 18 dedicated instances. Independently
        # verify ownership, not merely the union of discovered field names.
        dedicated_roots = {
            f"Solar_Wf{number}_{kind}"
            for kind, count in (
                ("Roehrenkollektor", 3),
                ("Bypass", 3),
                ("CsBypass", 1),
                ("Frostschutz", 3),
                ("ExtWT", 5),
                ("Zieltemperatur", 1),
                ("Bereitschaft", 1),
                ("DrainBack", 1),
            )
            for number in range(1, count + 1)
        }
        for root in dedicated_roots:
            expected = {
                name for name in expected_references if name.startswith(root + "_")
            }
            self.assertEqual(
                set(native.function_reference_fields.get(root, {})), expected, root
            )
            generic = root.rsplit("_", 1)[0]
            self.assertFalse(
                expected & native.function_reference_fields.get(generic, {}).keys(),
                root,
            )
        # Prove the independent read-only reference contracts against the
        # actual pinned XML, not an isolated synthetic reference index.
        # Keep the original assertion; report the actual descriptor before
        # testing classification so a namespace mismatch is diagnosable.
        for slot in range(1, 8):
            meter = f"Wmz{slot}"
            print(
                "NATIVE_HQM_REFERENCE_DESCRIPTOR",
                [
                    (
                        row.name,
                        row.index,
                        row.type_id,
                        row.metadata,
                        row.excluded,
                    )
                    for row in native.definitions
                    if row.name.startswith(meter + "_") and "Bezugsrelais" in row.name
                ],
                flush=True,
            )
        for slot in range(1, 8):
            meter = f"Wmz{slot}"
            refs = native.function_reference_fields[meter]
            name = meter + "_Bezugsrelais1_Nr"
            self.assertIn(name, refs, sorted(refs))
            self.assertEqual(refs[name][0], "output_reference")
            descriptor = refs[name][1]
            self.assertEqual(descriptor.index, 17373 + (slot - 1) * 133)
            self.assertEqual(descriptor.metadata["type_chain"][-1], "RelaisAllNr")
            self.assertEqual(descriptor.metadata["minimum"], "0")
            self.assertEqual(descriptor.metadata["maximum"], "45")
            flag = meter + "_OBezugsrelais1"
            (condition,) = bx_plus.bx_plus_reference_conditions(
                meter, 1, name, catalog=native
            )
            flow = meter + "_OVolumenstromSensor"
            self.assertEqual(
                condition.expected, {flow: values[flow], flag: values[flag]}
            )
            for raw, relay, expected in (
                (0, None, True),
                (1, 1, True),
                (1, 0, False),
                (1, None, False),
                (None, 1, False),
            ):
                with self.subTest(meter=meter, flow=raw, relay=relay):
                    self.assertIs(condition.matches({flow: raw, flag: relay}), expected)
        for root in sorted(dedicated_roots):
            name = root + "_Aktiviert_SensorSchalter_Nr"
            refs = native.function_reference_fields.get(root, {})
            activity = native.function_activity_field(root)
            if activity is not None and name in refs:
                (condition,) = bx_plus.bx_plus_reference_conditions(
                    root, None, name, catalog=native
                )
                self.assertEqual(
                    (condition.name, condition.index), (activity.name, activity.index)
                )
                self.assertTrue(condition.matches({activity.name: 2}))
                self.assertFalse(condition.matches({activity.name: 1}))
        capture = discovery.ConfigurationCapture(native, None)
        requested = {
            definition.name: definition.index for definition in capture.candidates
        }
        direct = native.verified_index_names(
            native.source.address, native.source.changeset, requested
        )
        self.assertGreater(len(direct), 7000)
        self.assertNotIn("Schema", direct)
        for name in direct:
            self.assertEqual(requested[name], values[name])
            self.assertNotIn(values[name], native.sensitive_indices)
            self.assertIn(
                native.by_name[name].metadata["rpt_storage"],
                ("preferences", "persistent"),
            )
        print(
            "NATIVE_INDEX_CAPTURE",
            f"eligible={len(direct)}",
            f"candidates={len(requested)}",
            flush=True,
        )
        index_offset = binary.index(table)
        pointer_offset = (index_offset + len(table) + 31) & ~31
        pointers = struct.unpack_from(f"<{len(ids)}I", binary, pointer_offset)
        descriptors = {
            index: struct.unpack_from("<4I", binary, locate(ptr, 16, ".rdata"))
            for index, ptr in zip(ids, pointers, strict=True)
        }
        for index in values.values():
            for callback in descriptors[index][2:]:
                locate(callback, 1, ".text")

        def descriptor(name):
            return descriptors[values[name]]

        # Independently locate the native sensor switch table in the
        # registered DLL. Do not copy addresses from the supplied build.
        cases = []
        _, text_rva, text_size, text_offset = sections[".text"]
        code = binary[text_offset : text_offset + text_size]
        # Independently locate the mask dispatch and composite-mask tables
        # in the registered DLL, then join each condition's exact parameter
        # descriptor. Addresses from the private build are not trust pins.
        dispatch = bytes.fromhex("2d008000003dbc0b00000f87")
        self.assertEqual(code.count(dispatch), 1)
        pos = code.index(dispatch) + len(dispatch) + 4
        self.assertEqual(code[pos : pos + 3], bytes.fromhex("8b0485"))
        self.assertEqual(code[pos + 7 : pos + 9], bytes.fromhex("ffe0"))
        jump_table = struct.unpack_from("<I", code, pos + 3)[0]
        jumps = struct.unpack_from(
            "<3005I", binary, locate(jump_table, 3005 * 4, ".rdata")
        )
        _, data_rva, data_size, data_offset = sections[".rdata"]
        data = binary[data_offset : data_offset + data_size]
        first_name = b"AktorAuswahl_AnforderungNr_Vorhanden\x00"
        self.assertEqual(data.count(first_name), 1)
        first_ptr = base + data_rva + data.index(first_name)
        needle = struct.pack("<I", first_ptr)
        self.assertEqual(data.count(needle), 1)
        name_ptrs = struct.unpack_from("<3005I", data, data.index(needle))
        mask_names = []
        for ptr in name_ptrs:
            start = locate(ptr, 1, ".rdata")
            end = binary.index(b"\x00", start)
            mask_names.append(binary[start:end].decode("ascii"))
        self.assertEqual(mask_names[-1], "ZzzNop")
        self.assertEqual(len(set(mask_names)), 3005)
        mask_ids = {name: 0x8000 + i for i, name in enumerate(mask_names)}
        composition = bytes.fromhex("66817decbc0b77140fb745ec0fb78400")
        self.assertEqual(code.count(composition), 1)
        pos = code.index(composition) + len(composition)
        offsets_address = struct.unpack_from("<I", code, pos)[0]
        offsets = struct.unpack_from(
            "<3005H", binary, locate(offsets_address, 3005 * 2, ".rdata")
        )
        members_marker = bytes.fromhex("3d3310000077168b45f00fb78400")
        self.assertEqual(code.count(members_marker), 1)
        pos = code.index(members_marker) + len(members_marker)
        members_address = struct.unpack_from("<I", code, pos)[0]
        members = struct.unpack_from(
            "<4148H", binary, locate(members_address, 4148 * 2, ".rdata")
        )

        def mask_bytes(name, length):
            target = jumps[mask_ids[name] - 0x8000]
            start = locate(target, length, ".text")
            return binary[start : start + length]

        for number in range(1, 8):
            slot = f"Heizung_Heizkreis{number}"
            mask = slot + "_Relais6_Vorhanden"
            pointer, flags, *_ = descriptor(slot + "_Relais6_Nr")
            self.assertEqual(flags, 7)
            self.assertEqual(offsets[mask_ids[mask] - 0x8000], 0)
            self.assertEqual(
                mask_bytes(mask, 9),
                bytes.fromhex("0fb605")
                + struct.pack("<I", pointer)
                + bytes.fromhex("84c0"),
            )
        for number in (1, 2):
            slot = f"Heizung_RelaisAnforderung{number}"
            active = slot + "_Aktiv"
            enabled = slot + "_OAusgang1Aktiviert"
            compound = active + "," + enabled
            member_offset = offsets[mask_ids[compound] - 0x8000]
            self.assertGreater(member_offset, 0)
            self.assertEqual(
                members[member_offset : member_offset + 3],
                (mask_ids[active], mask_ids[enabled], 0),
            )
            pointer, flags, *_ = descriptor(slot + "_Status")
            self.assertEqual(flags, 7)
            self.assertEqual(
                mask_bytes(active, 9),
                bytes.fromhex("0fb605")
                + struct.pack("<I", pointer)
                + bytes.fromhex("3c0a"),
            )
            pointer, flags, *_ = descriptor(slot + "_OAusgang1")
            self.assertEqual(flags, 0xFFFE)
            self.assertEqual(
                mask_bytes(enabled, 12),
                bytes.fromhex("0fb605")
                + struct.pack("<I", pointer)
                + bytes.fromhex("83e00284c0"),
            )
        print("NATIVE_STATUS_MASK_EQUIVALENCE", "7 burner + 2 demand", flush=True)

        for number in range(1, 66):
            slot = bx_plus.bx_plus_sensor_reference_slot(number)
            group, port = slot.split("/")
            owner = (
                "Regler"
                if group == "controller"
                else "Virtuell"
                if group == "virtual"
                else "Modul" + group[1:]
            )
            root = descriptor(f"Sensor_{owner}_{port}")[0]
            needle = bytes.fromhex("c745fc") + struct.pack("<I", root)
            self.assertEqual(code.count(needle), 1, slot)
            cases.append(base + text_rva + code.index(needle))
        table = struct.pack("<65I", *cases)
        self.assertEqual(binary.count(table), 1)
        null_target = struct.unpack_from("<I", binary, binary.index(table) - 4)[0]
        null_offset = locate(null_target, 7, ".text")
        self.assertEqual(
            binary[null_offset : null_offset + 7], bytes.fromhex("c745fc00000000")
        )
        self.assertIsNone(bx_plus.bx_plus_sensor_reference_slot(0))
        self.assertIsNone(bx_plus.bx_plus_sensor_reference_slot(66))

        for circuit in range(1, 8):
            name = f"Heizung_Heizkreis{circuit}_Betriebsart"
            self.assertEqual(values[name], 14014 + 495 * (circuit - 1))
            self.assertEqual(descriptor(name)[1], 0x10007)
        self.assertEqual(descriptor("Urlaubsfunktion_Tage")[1], 0x8)

        allocation_table = bytes(8)
        for slot in range(51):
            prefix = f"Wsu{slot}"
            week = f"{prefix}_Schaltuhr_Woche"
            monday = descriptor(f"{week}_TagMo_Daten")[0]
            for day, label in enumerate(("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")):
                pointer, flags, _, _ = descriptor(f"{week}_Tag{label}_Daten")
                self.assertEqual(flags, 0x400C)
                self.assertEqual(pointer, monday + 12 * day)
            self.assertEqual(descriptor(f"{week}_Initialisiert")[0], monday + 85)
            self.assertEqual(descriptor(f"{prefix}_Belegt")[0], monday + 87)
            if slot:
                root_pointer = descriptor(prefix)[0]
                allocation_table += struct.pack(
                    "<IHH", root_pointer, values[prefix], values[week]
                )
                native_monday, native_ttl = struct.unpack_from(
                    "<II", binary, locate(root_pointer, 8, ".rdata")
                )
                self.assertEqual(native_monday, monday)
                self.assertEqual(native_ttl, descriptor(f"{prefix}_Ttl")[0])
        self.assertEqual(binary.count(allocation_table), 1)
        print(
            "Registered native evidence: 15683 IDs, 357 day descriptors, "
            "50 nonzero allocation records; index/allocator file offsets:",
            hex(index_offset),
            hex(binary.index(allocation_table)),
        )
        # Fingerprints of complete address-independent instruction blocks
        # inspected in the supplied DLL. Compare actual instructions, not just
        # the descriptor layout, without copying vendor bytecode to the repo.
        _, text_rva, text_size, text_offset = sections[".text"]
        code = memoryview(binary)[text_offset : text_offset + text_size]
        # Reuse the same native descriptor join for the shared activity
        # contract. The independent build must agree on both the storage
        # relationship and the actual normalized evaluator instructions.
        configuration = importlib.import_module(f"{PACKAGE}.configuration")
        activity = {setting.name for setting in bx_plus.BX_PLUS_ACTIVITY_SETTINGS}
        pairs = set()
        for name in activity:
            pointer, flags, first, second = descriptor(name)
            switch = name.removesuffix("_Modus") + "_SensorSchalter_Nr"
            self.assertEqual(pointer, descriptor(switch)[0] + 1)
            self.assertEqual(flags, 7)
            pairs.add((first, second))
        self.assertEqual(len(pairs), 1)
        # The six shared-heating activity editors install an actual change
        # callback (unlike the generic registration flags below).
        for family in ("Anforderung", "Pumpe", "Ventil"):
            for slot in (1, 2):
                name = f"Heizung_Relais{family}{slot}_Aktiviert_Modus"
                _, flags, editor, _ = descriptor(name)
                self.assertEqual(flags, 0x10007)
                offset = locate(editor, 52, ".text")
                wrapper = bytearray(binary[offset : offset + 52])
                self.assertEqual(wrapper[34], 0xE8)
                self.assertEqual(wrapper[42:45], bytes.fromhex("c7405c"))
                callback = struct.unpack_from("<I", wrapper, 45)[0]
                locate(callback, 1, ".text")
                wrapper[35:39] = bytes(4)
                wrapper[45:49] = bytes(4)
                self.assertEqual(
                    hashlib.sha256(wrapper).hexdigest(),
                    "5d5f9fc28f3b333a17f0b8f675e830870e80ac6a92a2e4743dd2a968bb44d533",
                )
        registration_pairs = set()
        registration_flags = {
            f"Anlage_Wf{slot}_{suffix}": flags
            for slot in range(1, 17)
            for suffix, flags in (
                ("Feststoffkessel_OMischer", 0xFFFA),
                ("Funktionsblock_OVolumenstrom", 0xFFFB),
            )
        }
        registration_flags.update(
            {
                f"Heizung_Wf{slot}_{suffix}": flags
                for slot in range(1, 17)
                for suffix, flags in (
                    ("ThBwErwaermung_OLadepumpe", 0xFFFD),
                    ("BwVorerwaermung_OVentil", 0xFFF9),
                )
            }
        )
        registration_flags.update(
            {
                f"Heizung_Heizkreis{circuit}_Raumthermostat{room}_Option": 0xFFFF
                for circuit in range(1, 8)
                for room in range(1, 6)
            }
        )
        self.assertEqual(len(registration_flags), 99)
        for name, flags in registration_flags.items():
            native = descriptor(name)
            # Upper word is the change-callback flag, not the menu editor.
            self.assertEqual(native[1], flags)
            registration_pairs.add(native[2:])
        self.assertEqual(len(registration_pairs), 1)
        for slot in range(1, 3):
            name = f"Heizung_RelaisAnforderung{slot}_OMindestlaufzeit"
            self.assertEqual(descriptor(name)[1], 0xFFF9)
            self.assertIn(descriptor(name)[2:], registration_pairs)
        # Fixed native evidence inventory from the remaining V1 review.
        # This is not a write allowlist: a generic editor and a value-change
        # callback are distinct, and neither proves registration preservation.
        review_families = {
            "Anlage_WTUmwaelzpumpe_Aktiviert_Modus": (1, 0x7),
            "Anlage_WfX_Feststoffkessel_OMischer": (16, 0xFFFA),
            "Anlage_WfX_Funktionsblock_OVolumenstrom": (16, 0xFFFB),
            "Heizung_HeizkreisX_Fernzugriff_Modus": (7, 0x7),
            "Heizung_HeizkreisX_OFernzugriff": (7, 0xFFFF),
            "Heizung_HeizkreisX_ONachheizung": (7, 0xFFFB),
            "Heizung_HeizkreisX_RaumthermostatX_Option": (35, 0xFFFF),
            "Heizung_RelaisAnforderungX_Aktiviert_Modus": (2, 0x10007),
            "Heizung_RelaisAnforderungX_OAusgangX": (2, 0xFFFE),
            "Heizung_RelaisAnforderungX_ORelaisX": (2, 0xFFFF),
            "Heizung_RelaisPumpeX_Aktiviert_Modus": (2, 0x10007),
            "Heizung_RelaisVentilX_Aktiviert_Modus": (2, 0x10007),
            "Heizung_WfX_BwVorerwaermung_OVentil": (16, 0xFFF9),
            "Heizung_WfX_ThBwErwaermung_OLadepumpe": (16, 0xFFFD),
            "Solar_Losreissimpuls": (1, 0xF),
            "Solar_ORuecklaufSensor": (1, 0xFFFA),
            "Solar_OVorlaufSensor": (1, 0xFFFB),
            "Solar_WfX_DrainBack_OBooster": (1, 0xFFFF),
        }
        review = {family: [] for family in review_families}
        for row in catalog.load_catalog(archive_path).definitions:
            family = re.sub(r"(?<=\D)\d+", "X", row.name)
            if (
                family in review
                and row.metadata.get("menu_refs")
                and not row.excluded
                and not row.metadata.get("compound_ref")
                and row.metadata.get("rpt_storage") in ("preferences", "persistent")
            ):
                review[family].append(row.name)
        for family, names in review.items():
            with self.subTest(native_review_family=family):
                count, expected_flag = review_families[family]
                self.assertEqual(len(names), count)
                flags = Counter()
                editor_pairs = set()
                for name in names:
                    pointer, flag, editor, reader = descriptor(name)
                    flags[hex(flag)] += 1
                    editor_pairs.add((hex(editor - base), hex(reader - base)))
                    self.assertNotEqual(pointer, 0)
                self.assertEqual(flags, {hex(expected_flag): count})
                print(
                    "Native remaining family:",
                    family,
                    sorted(flags.items()),
                    sorted(editor_pairs),
                )
        delay_pairs = set()
        for slot in range(1, 17):
            root = f"Anlage_Wf{slot}_Funktionsblock"
            flag = descriptor(root + "_OMindestausschaltzeit")
            duration = descriptor(root + "_dtMindestausschaltzeit")
            self.assertEqual(flag[1], 0xFFFC)
            self.assertEqual(flag[0] - duration[0], 42)
            delay_pairs.add(flag[2:])
        self.assertEqual(len(delay_pairs), 1)
        for actor in range(1, 101):
            root = f"Aktor{actor}"
            role = descriptor(root + "_Funktion")[0]
            self.assertEqual(descriptor(root + "_RelaisNr")[0], role + 2)
            self.assertEqual(descriptor(root + "_AusgangNr")[0], role + 3)
            for name, index in configuration.ActorReferences.actor_layout(
                actor
            ).items():
                self.assertEqual(values[name], index)
        relay_base = descriptor("Relais_Regler_R1_AktorFunktion")[0]
        for number in range(1, 46):
            layout = configuration.ActorReferences.output_layout(("relay", number))
            role = next(iter(layout))
            self.assertEqual(descriptor(role)[0], relay_base + 4 * (number - 1))
            for name, index in layout.items():
                self.assertEqual(values[name], index)
        for number in range(1, 5):
            layout = configuration.ActorReferences.output_layout(("analog", number))
            role = next(iter(layout))
            self.assertEqual(descriptor(role)[0], relay_base + 4 * (44 + number))
            for name, index in layout.items():
                self.assertEqual(values[name], index)
        decoder_prefix = bytes.fromhex("5589e583ec108b4508c1f808")
        decoder_matches = []
        position = text_offset
        while (
            position := binary.find(decoder_prefix, position, text_offset + text_size)
        ) >= 0:
            if hashlib.sha256(binary[position : position + 115]).hexdigest() == (
                "8eff49107718eba0bd1cbef241e3220dd4e081f46e8ba52262acac0e6f5657ad"
            ):
                decoder_matches.append(position)
            position += 1
        self.assertEqual(len(decoder_matches), 1)
        prefix = bytes.fromhex("5589e583ec388b450c8845e4807de400747a8b45")
        matches = []
        position = text_offset
        while (position := binary.find(prefix, position, text_offset + text_size)) >= 0:
            body = bytearray(binary[position : position + 150])
            if body[0x5B] == 0xE8:
                body[0x5C:0x60] = bytes(4)
                if hashlib.sha256(body).hexdigest() == (
                    "7abb4b99cbd75f3c497e17444b38044bfffa1bbd43399e0207b464c54ee43795"
                ):
                    matches.append(text_rva + position - text_offset)
            position += 1
        print("Native shared activity evaluator:", [hex(x) for x in matches])
        self.assertEqual(len(matches), 1)
        fingerprints = (
            (
                "VBus read Blob",
                157,
                0x07E4416A,
                "cd077ffb2dd1e1c9fc4550c548850e87109fadf987039835beeed5ff1d300757",
            ),
            (
                "VBus write Blob",
                166,
                0x61CE4F13,
                "e742b2836e8580be998f7dd5f3df00382876ff393f061b5dcbc4db49051f13ff",
            ),
            (
                "VBus bulk Blob",
                189,
                0x15E35D69,
                "f682fd4cc40bf542bde79f4608042b2093de3e23c80dc5a1174db22fa3e2b300",
            ),
            (
                "VBus bulk command",
                23,
                0x6EB10750,
                "af86a19f2d78fc815e96c3419102e693c1e7fa0a63e334ec35dbf5f4b89bb067",
            ),
        )
        locations = {}
        for label, length, checksum, digest in fingerprints:
            matches = []
            for i in range(len(code) - length + 1):
                candidate = code[i : i + length]
                if (
                    zlib.adler32(candidate) == checksum
                    and hashlib.sha256(candidate).hexdigest() == digest
                ):
                    matches.append(text_rva + i)
            print("Native instruction fingerprint:", label, [hex(x) for x in matches])
            with self.subTest(label=label):
                self.assertEqual(len(matches), 1)
            if len(matches) == 1:
                locations[label] = matches[0]
        if len(locations) == len(fingerprints):
            self.assertEqual(
                locations["VBus bulk Blob"] - locations["VBus bulk command"],
                0x6C,
            )
        # Compare native branch control flow, retaining all jumps and
        # constants. Only PE-declared address relocations and external CALL
        # displacements are normalized. The verified bulk branch locates it.
        reloc_rva, reloc_length = struct.unpack_from("<II", binary, optional + 136)
        reloc_offset = locate(base + reloc_rva, reloc_length, ".reloc")
        reloc_end = reloc_offset + reloc_length
        relocations = set()
        while reloc_offset < reloc_end:
            page, length = struct.unpack_from("<II", binary, reloc_offset)
            self.assertGreaterEqual(length, 8)
            self.assertEqual(length % 2, 0)
            self.assertLessEqual(reloc_offset + length, reloc_end)
            for offset in range(reloc_offset + 8, reloc_offset + length, 2):
                item = struct.unpack_from("<H", binary, offset)[0]
                kind = item >> 12
                if kind:
                    self.assertEqual(kind, 3)
                    relocations.add(page + (item & 0xFFF))
            reloc_offset += length

        # Direct relocated storage references are useful positive evidence;
        # absence is not proof because native code also accesses record offsets.
        references = {}
        for rva in sorted(relocations):
            if text_rva <= rva < text_rva + text_size - 3:
                offset = text_offset + rva - text_rva
                address = struct.unpack_from("<I", binary, offset)[0]
                references.setdefault(address, []).append(rva)
        parsed = catalog.load_catalog(archive_path).by_name
        for family, names in review.items():
            representative = min(names, key=lambda name: values[name])
            pointer, flags, editor, reader = descriptor(representative)
            row = parsed[representative]
            direct = references.get(pointer, [])
            print(
                "Native lifecycle evidence:",
                representative,
                row.index,
                row.metadata.get("type_chain"),
                "options",
                catalog.ordinal_options(row),
                "menu",
                row.metadata.get("menu_refs"),
                "storage references",
                len(direct),
                [hex(rva) for rva in direct[:8]],
            )
            self.assertEqual(flags, review_families[family][1])
            self.assertEqual(values[representative], row.index)
            for rva in direct:
                self.assertIn(rva, relocations)
            if flags & 0x10000:
                offset = locate(editor, 52, ".text")
                callback = struct.unpack_from("<I", binary, offset + 45)[0]
                self.assertIn(
                    editor + 45 - base,
                    relocations,
                )
                print(
                    "Native change callback RVA:", representative, hex(callback - base)
                )

        # Exact registered native lifecycle call graph (research 4.42).
        # A registry transition is not a scalar activity preference. Assert
        # the verified call targets without requiring an external disassembler.
        def direct_call_target(rva):
            offset = locate(base + rva, 5, ".text")
            self.assertEqual(binary[offset], 0xE8)
            return rva + 5 + struct.unpack_from("<i", binary, offset + 1)[0]

        for activate, lookup, remove in (
            (0x71E3, 0x722F, 0x724D),
            (0x766D, 0x76B9, 0x76D7),
            (0x7794, 0x77E0, 0x77FE),
        ):
            self.assertEqual(direct_call_target(activate), 0xF9E38)
            self.assertEqual(direct_call_target(lookup), 0xF9563)
            self.assertEqual(direct_call_target(remove), 0xF9ECD)
        self.assertEqual(direct_call_target(0xF9E7D), 0xF816A)
        self.assertEqual(direct_call_target(0xF9FDF), 0xF6540)
        self.assertEqual(direct_call_target(0xFA020), 0xF6758)
        self.assertEqual(direct_call_target(0xFA058), 0xF722F)
        indirect = locate(base + 0xFA038, 2, ".text")
        self.assertEqual(binary[indirect], 0xFF)
        self.assertEqual(binary[indirect + 1] & 0x38, 0x10)
        # Full setup is a separate path; periodic translation is not proof
        # of re-registration following a generic VBus preference write.
        self.assertEqual(direct_call_target(0x2C18), 0x35263)
        self.assertEqual(direct_call_target(0x2C23), 0x34E20)
        self.assertEqual(direct_call_target(0x2C58), 0x34E20)

        # Four native allocation options, all 16 instances per family.
        # Type is at record +188 (arrangement) or +72 (heating).
        # A cleared option can erase the associated persistent assignment;
        # this is native commissioning, not an independent runtime toggle.
        batch = (
            (
                "Anlage_Wf",
                "Feststoffkessel_OMischer",
                251,
                0xFFFA,
                13,
                (("Relais2_Nr", -176), ("Relais3_Nr", -172)),
            ),
            (
                "Anlage_Wf",
                "Funktionsblock_OVolumenstrom",
                251,
                0xFFFB,
                14,
                (("SensorVolumenstrom1_Nr", -166),),
            ),
            (
                "Heizung_Wf",
                "ThBwErwaermung_OLadepumpe",
                151,
                0xFFFD,
                14,
                (("Relais2_Nr", -56),),
            ),
            (
                "Heizung_Wf",
                "BwVorerwaermung_OVentil",
                151,
                0xFFF9,
                14,
                (("Relais2_Nr", -56),),
            ),
        )
        for prefix, suffix, stride, flag, offset, companions in batch:
            first = prefix + "1_" + suffix
            for slot in range(1, 17):
                root = prefix + str(slot)
                name = root + "_" + suffix
                origin = descriptor(root + "_Type")[0]
                native = descriptor(name)
                self.assertEqual(values[name], values[first] + stride * (slot - 1))
                self.assertEqual(native[1], flag)
                self.assertEqual(native[0] - origin, offset)
                self.assertEqual(parsed[name].metadata["rpt_storage"], "preferences")
                self.assertIn("Boolean", parsed[name].metadata["type_chain"])
                for companion, relative in companions:
                    reference = descriptor(root + "_" + companion)
                    self.assertEqual(reference[0] - origin, relative)
                    self.assertEqual(reference[1], 7)

        # Verify the actual option bit, associated reference address and
        # shared setup callee at each of the five native registration sites.
        for call, bit, flag_offset, ref_offset, target in (
            (0x137B5, 5, 0xC9, 0x0C, 0x108B3),
            (0x13846, 5, 0xC9, 0x10, 0x108B3),
            (0x141DC, 4, 0xCA, 0x16, 0xFF84),
            (0x1CE5F, 2, 0x56, 0x10, 0x108B3),
            (0x1DEB1, 6, 0x56, 0x10, 0x108B3),
        ):
            self.assertEqual(direct_call_target(call), target)
            start = locate(base + call - 80, 80, ".text")
            body = binary[start : start + 80]
            displacement = (
                bytes((0x0F, 0xB6, 0x40, flag_offset))
                if flag_offset < 128
                else bytes((0x0F, 0xB6, 0x80)) + struct.pack("<I", flag_offset)
            )
            self.assertTrue(displacement in body, hex(call))
            self.assertTrue(bytes((0xC0, 0xE8, bit)) in body, hex(call))
            self.assertTrue(
                any(
                    body[i] == 0x8D
                    and body[i + 1] & 0xC7 == 0x40
                    and body[i + 2] == ref_offset
                    for i in range(len(body) - 2)
                ),
                hex(call),
            )
        # Both shared helpers clear the persisted reference on their disabled
        # path. The actor helper additionally clears the associated actor
        # record and marks both regions dirty.
        for address, opcode in (
            (0xFFCF, "837d0c00"),
            (0x10054, "c60000"),
            (0x10919, "837d0c00"),
            (0x109A7, "66c7000000"),
            (0x109B1, "c6400200"),
            (0x109BA, "c6400300"),
            (0x109DE, "c60000"),
        ):
            expected = bytes.fromhex(opcode)
            start = locate(base + address, len(expected), ".text")
            self.assertEqual(binary[start : start + len(expected)], expected)
        for call in (0x1006D, 0x109D6, 0x109F7):
            self.assertEqual(direct_call_target(call), 0xD3C61)

        # Final 70-entry review: hardware registration, native function
        # membership, input/output selection and the permanently hidden option.
        # Exact slot layout and actual setup call sites, not menu text alone.
        for circuit in range(1, 8):
            root = f"Heizung_Heizkreis{circuit}"
            off = 495 * (circuit - 1)
            origin = descriptor(root + "_Type")[0]
            for suffix, index, relative, flag in (
                ("ONachheizung", 13705, 0, 0xFFFB),
                ("Relais5_Nr", 13788, -292, 7),
                ("Relais6_Nr", 14003, -180, 7),
                ("OFernzugriff", 14044, 2, 0xFFFF),
                ("Fernzugriff_Modus", 14045, -16, 7),
                ("Fernzugriff_SensorBAS_Nr", 14047, -177, 7),
                ("Fernzugriff_SensorFV_Nr", 14051, -176, 7),
            ):
                name = root + "_" + suffix
                self.assertEqual(values[name], index + off)
                self.assertEqual(descriptor(name)[:2], (origin + relative, flag))
            for room in range(1, 6):
                prefix = f"{root}_Raumthermostat{room}"
                option = prefix + "_Option"
                actor = prefix + "_Relais1_Nr"
                delta = 32 * (room - 1)
                self.assertEqual(values[option], 13819 + off + delta)
                self.assertEqual(values[actor], 13842 + off + delta)
                self.assertEqual(
                    descriptor(option)[:2],
                    (origin - 267 + 20 * (room - 1), 0xFFFF),
                )
                self.assertEqual(
                    descriptor(actor)[:2],
                    (origin - 282 + 20 * (room - 1), 7),
                )
        for call, flag_at, ref_at in (
            (0x17E40, 0x136, 0x12),
            (0x17E90, 0x136, 0x82),
            (0x17ED4, 0x2B, 0x1C),
            (0x17F18, 0x3F, 0x30),
            (0x17F5C, 0x53, 0x44),
            (0x17FA0, 0x67, 0x58),
            (0x17FE4, 0x7B, 0x6C),
            (0x2FFAA, 0xC, 0x4),
        ):
            self.assertEqual(direct_call_target(call), 0x108B3)
            start = locate(base + call - 65, 65, ".text")
            body = binary[start : start + 65]
            for opcode, displacement in ((0xB6, flag_at), (0x8D, ref_at)):
                if displacement < 128:
                    pattern = bytes((opcode, 0x40, displacement))
                else:
                    pattern = bytes((opcode, 0x80)) + struct.pack("<I", displacement)
                # Ignore only the destination register in ModR/M.
                self.assertTrue(
                    any(
                        body[i] == pattern[0]
                        and body[i + 1] & 0xC7 == pattern[1]
                        and body[i + 2 : i + len(pattern)] == pattern[2:]
                        for i in range(len(body) - len(pattern) + 1)
                    ),
                    hex(call),
                )

        for name, companion, call, address_at, flag in (
            (
                "Solar_OVorlaufSensor",
                "Solar_VorlaufSensor_Nr",
                0x2C021,
                0x2C013,
                0xFFFB,
            ),
            (
                "Solar_ORuecklaufSensor",
                "Solar_RuecklaufSensor_Nr",
                0x2C05E,
                0x2C050,
                0xFFFA,
            ),
        ):
            self.assertEqual(descriptor(name)[1], flag)
            self.assertEqual(direct_call_target(call), 0x10082)
            offset = locate(base + address_at, 4, ".text")
            self.assertEqual(
                struct.unpack_from("<I", binary, offset)[0],
                descriptor(companion)[0],
            )
        self.assertEqual(direct_call_target(0x100C0), 0xFF84)
        self.assertEqual(descriptor("Solar_Wf1_DrainBack_OBooster")[1], 0xFFFF)
        self.assertEqual(
            descriptor("Solar_Wf1_DrainBack_Relais1_Nr")[0],
            descriptor("Solar_Wf1_DrainBack_OBooster")[0] - 8,
        )
        # The remote selector chooses between two distinct physical input
        # references or the virtual App input, not a heating operating mode.
        for address, opcode in (
            (0x174FD, "0fb68038010000"),
            (0x17520, "0fb68026010000"),
            (0x1752A, "83f802"),
            (0x17538, "83f801"),
            (0x1860A, "0fb68038010000"),
            (0x1862D, "0fb68026010000"),
        ):
            expected = bytes.fromhex(opcode)
            start = locate(base + address, len(expected), ".text")
            self.assertEqual(binary[start : start + len(expected)], expected)
        for slot in range(1, 3):
            root = f"Heizung_RelaisAnforderung{slot}"
            off = 221 * (slot - 1)
            origin = descriptor(root + "_Type")[0]
            for suffix, index, relative, flag in (
                ("ORelais1", 10734, 12, 0xFFFF),
                ("OAusgang1", 10744, 12, 0xFFFE),
                ("Relais1_Nr", 10735, 3, 0x10007),
                ("Ausgang1_Nr", 10745, 4, 0x10007),
                ("ARelais1_Nr", 10737, -43, 7),
                ("AAusgang1_Nr", 10747, -39, 7),
            ):
                name = root + "_" + suffix
                self.assertEqual(values[name], index + off)
                self.assertEqual(descriptor(name)[:2], (origin + relative, flag))
        # Native scheme setup sets the output-type bit with the companion
        # physical output number. This is not the existing manual mode.
        for name, companion, bit_at, number_at, bit in (
            (
                "Heizung_RelaisAnforderung1_ORelais1",
                "Heizung_RelaisAnforderung1_Relais1_Nr",
                0x3718D,
                0x3719B,
                1,
            ),
            (
                "Heizung_RelaisAnforderung1_OAusgang1",
                "Heizung_RelaisAnforderung1_Ausgang1_Nr",
                0x3945D,
                0x3946B,
                2,
            ),
        ):
            for target, address in ((name, bit_at), (companion, number_at)):
                offset = locate(base + address, 4, ".text")
                self.assertEqual(
                    struct.unpack_from("<I", binary, offset)[0],
                    descriptor(target)[0],
                )
            offset = locate(base + bit_at + 4, 3, ".text")
            self.assertEqual(binary[offset : offset + 3], bytes((0x83, 0xC8, bit)))
        hidden = parsed["Anlage_WTUmwaelzpumpe_Aktiviert_Modus"]
        self.assertEqual(
            {ref.get("mask") for ref in hidden.metadata["menu_refs"]}, {"Never"}
        )

        # Keep the prior startup-duration editor evidence as an assertion.
        self.assertEqual(descriptor("Solar_Losreissimpuls")[2] - base, 0x6B972)
        self.assertEqual(direct_call_target(0x6B994), 0x4FEF6)
        self.assertEqual(direct_call_target(0x6B9A7), 0x10C124)
        self.assertEqual(direct_call_target(0x6B9BA), 0x10C152)

        # Only compact exact metadata; large inherited role tables add no
        # transition evidence.
        for name in (
            "Solar_Losreissimpuls",
            "Heizung_Heizkreis1_Fernzugriff_Modus",
            "Heizung_Heizkreis1_Fernzugriff_SensorBAS_Nr",
            "Heizung_Heizkreis1_Fernzugriff_SensorFV_Nr",
        ):
            row = parsed[name]
            print(
                "Native selected metadata:",
                name,
                row.index,
                {
                    key: row.metadata.get(key)
                    for key in (
                        "type_chain",
                        "value_text",
                        "unit",
                        "minimum",
                        "maximum",
                        "quant",
                        "storeFactor",
                        "rpt_storage",
                        "menu_refs",
                    )
                },
            )

        def fingerprint(start, length, calls, relocation_count, expected):
            offset = locate(base + start, length, ".text")
            body = bytearray(binary[offset : offset + length])
            reloc = sorted(
                r - start for r in relocations if start <= r < start + length
            )
            self.assertEqual(len(reloc), relocation_count)
            for pos in reloc:
                self.assertLessEqual(pos + 4, length)
                body[pos : pos + 4] = bytes(4)
            targets = {}
            for pos in calls:
                self.assertEqual(body[pos], 0xE8)
                targets[pos] = (
                    start + pos + 5 + struct.unpack_from("<i", body, pos + 1)[0]
                )
                body[pos + 1 : pos + 5] = bytes(4)
            actual = hashlib.sha256(body).hexdigest()
            print("Native normalized fingerprint:", hex(start), actual)
            self.assertEqual(actual, expected)
            return targets

        # The full normalized handler differs across builds (46134041013).
        # Verify just the relevant bulk branches and their storage callees.
        # Addresses are anchored to the independently matched command block.
        stage = locations["VBus bulk command"]
        begin = fingerprint(
            stage - 414,
            242,
            (
                0x2B,
                0x3D,
                0x4D,
                0x58,
                0x5D,
                0x68,
                0x7A,
                0x86,
                0x92,
                0xD4,
                0xE8,
            ),
            6,
            "3a95ed342c3803e7a05f3ea91b24307e503d7cf5041ea1dd2b2f6a27ecaf9171",
        )
        commit = fingerprint(
            stage - 172,
            172,
            (0x46, 0x8E, 0xA2),
            7,
            "ed541bcef617e8bdda4dc11f45c63e8730523295ddf8ccc2b1d49ecec7c15e05",
        )
        writes = fingerprint(
            stage,
            495,
            (0x3D, 0x14C, 0x185, 0x1D1, 0x1E5),
            4,
            "a368b721434d098f8986c700aa605335ee5b93cf4b1ba310b1b852c31196ee75",
        )
        self.assertEqual(begin[0xD4], commit[0x8E])
        self.assertEqual(commit[0x8E], writes[0x1D1])
        fingerprint(
            commit[0x46],
            245,
            (0x12, 0x39, 0x63, 0xC1, 0xE9),
            9,
            "5e0867c3c52e06568928f10944d58ee15b875c6921987e89e0e56e8390dfa949",
        )
        dirty = fingerprint(
            writes[0x185],
            77,
            (0x23, 0x45),
            2,
            "f3f9f943ec77a2f881142737033a2d3a2f42dd53f7b2ba89af4d97751d852f1b",
        )
        self.assertEqual(dirty[0x23], dirty[0x45])
        print("Native bulk branch and storage helper contracts verified:", hex(stage))
        # The two JNI block comparisons in run 46133822341 did not match;
        # JNI is not the integration's transport. These four VBus blocks
        # establish byte order and immediate mutation, not
        # permission, commit durability or live physical recovery.

    def test_independent_peer_room_setpoint_native_grids(self):
        peer = importlib.import_module("qualify_ha")
        self.assertEqual(peer.room_setpoint_wire(200, False, True), 680)
        self.assertEqual(peer.room_setpoint_wire(680, True, False), 200)
        # A valid 70°F request has no exact whole-Celsius representation.
        self.assertEqual(peer.validate_room_setpoint(700, True), 700)
        self.assertEqual(peer.room_setpoint_wire(700, True, True), 700)
        self.assertEqual(peer.validate_room_setpoint(210, False), 210)
        for raw, fahrenheit in ((690, True), (205, False), (880, True), (90, False)):
            with self.assertRaises(AssertionError):
                peer.validate_room_setpoint(raw, fahrenheit)

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_full_engineering_report_transport(self):
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        diagnostics = importlib.import_module(f"{PACKAGE}.diagnostics")
        profile = parameters.PROFILES[0]
        path = Path(package.__path__[0]) / "dashboard.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        tree.body = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name in ("engineering_catalogue", "pack_engineering_report")
        ]
        namespace = {
            "base64": base64,
            "gzip": gzip,
            "json": json,
            "HomeAssistantError": ValueError,
            "is_sensitive": catalog.is_sensitive,
            "configuration_evidence": catalog.configuration_evidence,
            "menu_parameter_reason": diagnostics.menu_parameter_reason,
        }
        exec(compile(tree, str(path), "exec"), namespace)  # noqa: S102
        contracts, inventory = namespace["engineering_catalogue"](
            profile, parsed, SimpleNamespace(changeset=catalog.BX_PLUS_CHANGESET)
        )
        sensitive = {
            row.index
            for row in parsed.definitions
            if row.index is not None and catalog.is_sensitive(row)
        }
        self.assertEqual(
            set(inventory),
            {
                row.name
                for row in parsed.definitions
                if not catalog.is_sensitive(row) and row.index not in sensitive
            },
        )
        capture = discovery.ConfigurationCapture(
            parsed, SimpleNamespace(address=0x7112)
        ).export(True)
        # Stress the maximum metadata duplication, even for unread definitions.
        for name, row in capture["parameters"].items():
            if name in inventory:
                row["metadata"] = inventory[name]["metadata"]
        report = {
            "reference_inventory": inventory,
            "operational_contracts": contracts,
            "configuration_discovery": capture,
        }
        original = json.dumps(report, ensure_ascii=False, separators=(",", ":"))
        payload = namespace["pack_engineering_report"](report)
        self.assertEqual(payload["encoding"], "gzip+base64")
        wire_size = len(json.dumps(payload).encode())
        self.assertLess(wire_size, 4 * 1024 * 1024 - 512)
        unpacked = json.loads(gzip.decompress(base64.b64decode(payload["data"])))
        pool = unpacked.pop("metadata_pool")
        values = unpacked.pop("metadata_values")
        for rows in (
            unpacked["reference_inventory"],
            unpacked["configuration_discovery"]["parameters"],
        ):
            for row in rows.values():
                if "metadata_ref" in row:
                    scalar, refs = pool[row.pop("metadata_ref")]
                    row["metadata"] = {
                        **scalar,
                        **{key: values[index] for key, index in refs.items()},
                    }
        self.assertEqual(unpacked, json.loads(original))
        print(
            f"ENGINEERING_REPORT definitions={len(inventory)} "
            f"original={len(original.encode())} wire={wire_size}",
            flush=True,
        )

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_complete_native_hardware_rotation_uses_each_first_pass_word_once(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        profile = parameters.PROFILES[0]
        inputs = {
            name: row[1]
            for name, row in profile.native_input_registry(parsed).items()
            if row[4] is not None
        }
        outputs = {
            name: index
            for name, index, _, _ in profile.native_output_registry().values()
        }
        expected = inputs | outputs
        switch_words = self.exact_switch_words(parsed)
        self.assertEqual(
            {name: index for name, index in inputs.items() if name in switch_words},
            switch_words,
        )
        self.assertEqual(len(inputs.keys() - switch_words.keys()), 167)
        self.assertEqual(len(outputs), 49)
        self.assertEqual(len(expected), len(inputs) + len(outputs))
        observed = set()
        session = MagicMock(post_write_recovery=False)
        refused = "Sensor_Virtuell_Hk1_Status"

        def read(_address, names, _changeset, **_kwargs):
            self.assertLessEqual(len(names), parameters.HARDWARE_ROLES_PER_REFRESH)
            self.assertFalse(observed.intersection(names))
            self.assertEqual(names, {name: expected[name] for name in names})
            observed.update(names)
            return {
                name: vbus.ParameterObservation(
                    index,
                    None if name == refused else 0,
                    "read_refused" if name == refused else "read",
                )
                for name, index in names.items()
            }

        session.read_parameter_observations.side_effect = read
        snapshot = None
        for _ in range(ceil(len(expected) / parameters.HARDWARE_ROLES_PER_REFRESH)):
            hardware = parameters.read_hardware_registry(
                session, profile, profile.configuration_changeset, parsed, snapshot
            )
            snapshot = parameters.RelayDiscovery(profile, {}, {}, **hardware)
        self.assertEqual(observed, expected.keys())
        self.assertEqual(snapshot.input_roles.keys(), inputs.keys())
        self.assertEqual(len(snapshot.output_roles), 49)
        self.assertEqual(snapshot.input_roles[refused][0].status, "read_refused")
        self.assertLessEqual(
            session.read_parameter_observations.call_count,
            ceil(len(expected) / parameters.HARDWARE_ROLES_PER_REFRESH),
        )
        session.write_verified.assert_not_called()

        # The same complete inventory must be visible to native HA. An
        # unresolved virtual word must not be reported as a verified value.
        endpoints = {
            "00_0010_7112_0100__000_2_0": SimpleNamespace(
                bus_src="Controller", product_details={"serial": "gateway"}
            )
        }
        inventory = parameters.device_inventory(endpoints)
        _, controller = parameters.find_profile(inventory)
        snapshot = replace(
            snapshot,
            controller=controller,
            changeset=profile.configuration_changeset,
            selector_plan=parameters.selector_read_plan(
                parameters.selector_layout(
                    profile,
                    profile.settings_for(profile.configuration_changeset, parsed),
                    parsed,
                ),
                parsed,
                snapshot.selector_hints,
                profile=profile,
                hardware_groups={"controller"},
            ),
        )
        relay = SimpleNamespace(
            data=snapshot,
            last_update_success=True,
            _configuration_catalog=lambda: parsed,
        )
        runtime = SimpleNamespace(
            coordinator=SimpleNamespace(
                observed_inventory=inventory,
                historical_data=endpoints,
                last_update_success=True,
                data=endpoints,
                capability_identities={},
                unobserved_module_keys=set(),
                stale_http_keys=set(),
            ),
            vbus_coordinator=relay,
        )
        report = diagnostics.controller_discovery_summary(runtime, controller)
        self.assertEqual(
            report["groups"]["controller"]["virtual_port_inventory"], "unresolved"
        )
        functions = report["native_function_inventory"]["functions"]
        expected_functions = {
            f"{family}{number}"
            for family, count in (
                ("Anlage_Wf", 16),
                ("Heizung_Wf", 16),
                ("Heizung_Heizkreis", 7),
                ("Solar_Wf", 16),
                ("Wmz", 7),
                ("Solar_Kol", 3),
                ("Solar_Sp", 5),
                ("Heizung_RelaisAnforderung", 2),
                ("Heizung_RelaisPumpe", 2),
                ("Heizung_RelaisVentil", 2),
                ("Wsu", 50),
            )
            for number in range(1, count + 1)
        }
        self.assertEqual(set(functions), expected_functions)
        self.assertTrue(all(row["status"] == "unknown" for row in functions.values()))
        for family, base, stride in (
            ("Anforderung", 10724, 221),
            ("Pumpe", 11166, 29),
            ("Ventil", 11224, 21),
        ):
            for slot in (1, 2):
                root = f"Heizung_Relais{family}{slot}"
                index = base + stride * (slot - 1)
                self.assertEqual(parsed.by_name[root + "_Type"].index, index)
                self.assertEqual(
                    parsed.by_name[root + "_Aktiviert_Modus"].index, index + 3
                )
        self.assertEqual(report["native_function_inventory"]["relationships"], {})
        evidence = report["native_function_inventory"]["evidence_summary"]
        self.assertEqual(evidence["fully_understood"], 0)
        self.assertEqual(evidence["configured_slots"], 0)
        self.assertEqual(report["hardware_coverage"]["inputs"]["pending"], 0)
        self.assertEqual(report["hardware_coverage"]["outputs"]["pending"], 0)
        # The native status sensor owns whole-report reuse. Standalone
        # projections remain independent; do not retain a second full
        # report alongside the sensor's completed presentation.
        duplicate = diagnostics.controller_discovery_summary(runtime, controller)
        self.assertEqual(duplicate, report)
        duplicate["groups"]["controller"]["ports"].clear()
        self.assertEqual(
            diagnostics.controller_discovery_summary(runtime, controller), report
        )
        self.assertNotIn(
            ("controller_discovery_summary",), snapshot._native_read_projection
        )

        # A same-snapshot HTTP source-quality change is not the same
        # diagnostic context. Do not retain the earlier report.
        telemetry = runtime.coordinator
        endpoint = next(iter(endpoints))
        telemetry.capability_identities[endpoint] = (
            controller.key_for_address(controller.address) + "/input/S1/value"
        )
        current_report = diagnostics.controller_discovery_summary(runtime, controller)
        self.assertEqual(
            current_report["groups"]["controller"]["reported_io_properties"][
                "input/S1/value"
            ],
            "reported_current",
        )
        telemetry.stale_http_keys.add(endpoint)
        cached_report = diagnostics.controller_discovery_summary(runtime, controller)
        self.assertEqual(
            cached_report["groups"]["controller"]["reported_io_properties"][
                "input/S1/value"
            ],
            "reported_cached",
        )
        telemetry.stale_http_keys.clear()
        telemetry.capability_identities.clear()
        relay._last_reconciled_at = datetime.now(UTC)
        reconciled = diagnostics.controller_discovery_summary(runtime, controller)
        self.assertEqual(
            reconciled["structural_reconciliation"]["last_reconciled_at"],
            relay._last_reconciled_at.isoformat(),
        )
        _, stamp = snapshot.input_roles[refused]
        relay.data = replace(
            snapshot,
            input_roles={
                **snapshot.input_roles,
                refused: (vbus.ParameterObservation(inputs[refused], 7, "read"), stamp),
            },
        )
        report = diagnostics.controller_discovery_summary(runtime, controller)
        self.assertEqual(
            report["groups"]["controller"]["virtual_port_inventory"], "observed"
        )
        # The existing native diagnostic entity exposes the same relation
        # evidence with or without the optional dashboard. Registry links
        # remain a permission-scoped dashboard concern.
        hints = {
            "Solar_SystemId": vbus.ParameterObservation(3416, 20201, "read"),
            "Solar_Kol1_Sensor1_Nr": vbus.ParameterObservation(3536, 13, "read"),
            "Solar_Kol2_Sensor1_Nr": vbus.ParameterObservation(3550, 0, "read"),
        }
        relay.data = replace(
            relay.data,
            selector_hints=hints,
            selector_observation_times=dict.fromkeys(hints, datetime.now(UTC)),
        )
        report = diagnostics.controller_discovery_summary(runtime, controller)
        relations = report["native_function_inventory"]["relationships"]
        first = next(
            row
            for row in relations["Solar_Kol1"]
            if row["parameter"] == "Solar_Kol1_Sensor1_Nr"
        )
        self.assertEqual(first["number"], 13)
        self.assertEqual(first["reference_quality"], "read")
        self.assertEqual(first["source_slot"], "controller/S13")
        self.assertEqual(first["source_port"], "input/S9")
        self.assertIsNone(first["source_object"])
        evidence = report["native_function_inventory"]["evidence_summary"]
        self.assertIn("Solar_Kol1", evidence["by_slot"])
        self.assertEqual(
            evidence["by_slot"]["Solar_Kol1"]["completion_evidence"]["activity"],
            "inapplicable",
        )
        self.assertFalse(evidence["by_slot"]["Solar_Kol2"]["fully_understood"])
        second = next(
            row
            for row in relations["Solar_Kol2"]
            if row["parameter"] == "Solar_Kol2_Sensor1_Nr"
        )
        self.assertEqual(second["resolution"], "unassigned")
        # A current index/value without a confirming timestamp is not complete
        # relationship evidence, even when its native source can be displayed.
        dated = relay.data
        relay.data = replace(dated, selector_observation_times={})
        report = diagnostics.controller_discovery_summary(runtime, controller)
        first = next(
            row
            for row in report["native_function_inventory"]["relationships"][
                "Solar_Kol1"
            ]
            if row["parameter"] == "Solar_Kol1_Sensor1_Nr"
        )
        self.assertNotEqual(first["reference_quality"], "read")
        self.assertFalse(
            report["native_function_inventory"]["evidence_summary"]["by_slot"][
                "Solar_Kol1"
            ]["fully_understood"]
        )
        relay.data = replace(
            dated, cached_selectors=frozenset({"Solar_Kol1_Sensor1_Nr"})
        )
        report = diagnostics.controller_discovery_summary(runtime, controller)
        first = next(
            row
            for row in report["native_function_inventory"]["relationships"][
                "Solar_Kol1"
            ]
            if row["parameter"] == "Solar_Kol1_Sensor1_Nr"
        )
        self.assertEqual(first["resolution"], "unresolved")
        self.assertEqual(first["reference_quality"], "cached")
        self.assertIsNone(first["source_object"])
        self.assertNotIn("source_slot", first)
        relay.last_update_success = False
        report = diagnostics.controller_discovery_summary(runtime, controller)
        self.assertEqual(
            report["groups"]["controller"]["virtual_port_inventory"], "not_confirmed"
        )
        self.assertEqual(report["native_function_inventory"]["relationships"], {})

        # Completion is not a permanent monitoring stop; the next turn renews
        # only its selected observations, preserving all other timestamps.
        observed.clear()
        renewed = parameters.read_hardware_registry(
            session, profile, profile.configuration_changeset, parsed, snapshot
        )
        self.assertGreater(len(observed), 0)
        self.assertLessEqual(len(observed), parameters.HARDWARE_ROLES_PER_REFRESH)
        for name, record in snapshot.input_roles.items():
            if name not in observed:
                self.assertEqual(renewed["input_roles"][name], record)
        for slot, record in snapshot.output_roles.items():
            if profile.native_output_registry()[slot][0] not in observed:
                self.assertEqual(renewed["output_roles"][slot], record)
        session.write_verified.assert_not_called()

    def exact_switch_words(self, parsed):
        # Independent exact vendor cohort: one volatile logical State word
        # immediately before its inversion preference at each switch port.
        words = {
            row.name: row.index
            for row in parsed.definitions
            if re.fullmatch(r"SensorSchalter_(Regler|Modul[1-5])_S\d+_Wert", row.name)
            and row.metadata.get("rpt_storage") == "volatile"
            and "SensorSchalterWert" in row.metadata.get("type_chain", ())
            and "State" in row.metadata.get("type_chain", ())
        }
        self.assertEqual(len(words), 45)
        for name, index in words.items():
            self.assertEqual(
                parsed.by_name[name.removesuffix("_Wert") + "_Invertiert"].index,
                index + 1,
            )
        return words

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_vendor_read_reconciliation(self):
        # Keep the independent read report runnable even when another exact
        # archive assertion fails. It uses the same pinned catalogue and owner.
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        self.assertEqual(parsed.digest, catalog.BX_PLUS_SHA256)
        definitions = {d.name: d for d in parsed.definitions}
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        profile = parameters.PROFILES[0]
        bound = profile.settings_for(catalog.BX_PLUS_CHANGESET, parsed)
        # A menu reference does not grant write permission; the inventory
        # is evidence, not an automatic allowlist.
        # Reconcile the complete read surface independently of the write
        # review below. Menu membership and an index do not prove applicability.
        # Keep distinct evidence paths, including unresolved variants of a
        # shared field, rather than counting a writable variant as read parity.
        # Derive the denominator from the exact declared catalogue, not the
        # implemented owner maps. Otherwise an entirely unclassified stored
        # reference or scalar silently disappears from the coverage report.
        read_fields = {
            name: definition
            for name, definition in definitions.items()
            if definition.metadata.get("menu_refs")
            and not definition.metadata.get("compound_ref")
            and definition.index not in parsed.sensitive_indices
            and (
                (
                    name in parsed.exact_index_names
                    and definition.metadata.get("rpt_storage")
                    in ("preferences", "persistent")
                )
                or (
                    name in parsed.menu_preference_fields
                    and (
                        definition.metadata.get("compound_parent_read_candidate")
                        or definition.metadata.get("compound_child_read_candidate")
                    )
                )
            )
        }
        self.assertTrue(parsed.menu_preference_fields.keys() <= read_fields.keys())
        # Every field in the independently derived exact menu read surface
        # has a descriptive title (including the original untitled rows).
        self.assertEqual(len(read_fields), 4565)
        self.assertEqual(
            [
                name
                for name, row in read_fields.items()
                if not row.metadata.get("menu_labels")
            ],
            [],
        )
        self.assertEqual(
            parsed.by_name["Wmz7_Impulszaehler_ZaehlerstandJahr"].metadata[
                "menu_labels"
            ],
            ["HQM 7 pulse count — this year"],
        )
        self.assertIsNone(
            catalog.bx_plus_untitled_menu_label(
                "Wmz7_Impulszaehler_ZaehlerstandJahr", 18187
            )
        )

        paths = {name: set() for name in read_fields}

        def record(name, path):
            if name in paths:
                paths[name].add(path)

        for setting in bound:
            definition = read_fields.get(setting.name)
            if definition is not None and setting.index == definition.index:
                record(setting.name, "typed_setting")

        # Count actual native acquisition owners, including registry-only
        # slots that cannot establish a physical device. A readable registry
        # word is not proof of an applicable HA property or a write binding.
        def record_exact(name, index, path):
            definition = read_fields.get(name)
            if definition is not None and definition.index == index:
                record(name, path)

        record_exact("Schema", profile.schema_index, "native_layout_verification")
        for name, index in parameters.selector_layout(profile, bound, parsed):
            record_exact(name, index, "structural_identity")
        for flags in profile.module_registry.values():
            for name, index in flags:
                record_exact(name, index, "native_module_registry")
        for name, row in profile.native_input_registry(parsed).items():
            if row[4] is not None:
                record_exact(name, row[1], "native_input_registry")
        for name, index, _, _ in profile.native_output_registry().values():
            record_exact(name, index, "native_output_registry")
        # A physical ordinal companion is acquired by the existing actor
        # reference plan, not an independent editable property or new owner.
        for fields in parsed.function_reference_fields.values():
            for kind, definition in fields.values():
                if kind != "actor_reference":
                    continue
                for _, name, index in parameters.native_actor_physical_contracts(
                    profile, definition.name, definition.index
                ):
                    record_exact(name, index, "native_actor_physical_companion")
        for slot in (1, 2):
            for suffix, index in (("Relais1_Nr", 10735), ("Ausgang1_Nr", 10745)):
                name = f"Heizung_RelaisAnforderung{slot}_{suffix}"
                self.assertEqual(read_fields[name].index, index + 221 * (slot - 1))
                self.assertIn("native_actor_physical_companion", paths[name])

        for name, definition in parsed.controller_preference_fields.items():
            if (
                bx_plus.bx_plus_installation_preference_conditions(parsed, definition)
                is not None
            ):
                record(name, "controller_read_predicate")
        for fields in parameters.controller_reference_contracts(
            profile, parsed
        ).values():
            for name, (kind, definition, _) in fields.items():
                record(name, "controller_reference_predicate")
                if kind == "actor_reference":
                    role = name.removesuffix("_Nr") + "_Funktion"
                    companion = read_fields.get(role)
                    if (
                        companion is not None
                        and "AktorFunktion" in companion.metadata.get("type_chain", ())
                        and companion.metadata.get("struct_ref")
                        == definition.metadata.get("struct_ref")
                    ):
                        record_exact(
                            role, definition.index + 1, "native_actor_role_companion"
                        )
        holiday_role = "Solar_Urlaubsfunktion_Ueberwaermeabfuhr_Relais1_Funktion"
        self.assertEqual(read_fields[holiday_role].index, 6363)
        self.assertIn("native_actor_role_companion", paths[holiday_role])
        for fields in parameters.native_hardware_preference_layout(
            profile, parsed
        ).values():
            for name, (definition, _, registry_read) in fields.items():
                if registry_read:
                    record(name, "native_input_registry")
                if (
                    bx_plus.bx_plus_installation_preference_conditions(
                        parsed, definition
                    )
                    is not None
                ):
                    record(name, "hardware_read_predicate")
        for group in profile.groups:
            for name, index in parameters._relay_parameters(
                group, range(1, len(group.indices) + 1)
            ).items():
                definition = read_fields.get(name)
                if definition is not None and definition.index == index:
                    record(name, "native_relay_owner")

        # Reconcile the existing actual telemetry proxy owner, not a second
        # preference read or an assumed physical port. The native packet's
        # first nine temperature values have already verified exact bindings.
        controller = parameters.DeviceIdentity(
            0, profile.address, "Controller", "fixture"
        )
        inventory = {controller: []}
        for number in range(9):
            endpoint = SimpleNamespace(
                product_details={"serial": "fixture"},
                bus_src="Controller",
                unit="°C",
            )
            key = f"00_0010_{profile.address:04X}_0100__{2 * number:03d}_2_0"
            candidates = parameters.telemetry_parameter_candidates(
                key, endpoint, controller, catalog.BX_PLUS_CHANGESET, parsed, inventory
            )
            native = number + 1 if number < 8 else 13
            parent = f"Sensor_Regler_S{native}_Wert"
            index = 224 + 17 * (native - 1)
            self.assertEqual(
                dict(candidates).get("temperature_proxy"),
                (("TemperatureHysteresisSelector", 60), (parent, index)),
            )
            record_exact(parent, index, "native_temperature_proxy")

        roots = set()
        for root, (_, family, selector) in parsed.function_selectors.items():
            for ordinal, kind in catalog.ordinal_options(selector).items():
                if kind == "Frei":
                    continue
                roots.add((root, ordinal, kind))
                if family == "solar_optional":
                    for number in range(1, 6):
                        alias = profile.native_function_alias(family, kind, number)
                        if alias is None:
                            continue
                        roots.add((alias, ordinal, None))
                        if activity := parsed.function_activity_field(alias):
                            record(activity.name, "structural_identity")
        roots.update((f"Solar_Kol{n}", None, None) for n in range(1, 4))
        roots.update((f"Solar_Sp{n}", None, None) for n in range(1, 5))
        for family, kind in (("Anforderung", 1), ("Pumpe", 2), ("Ventil", 3)):
            roots.update(
                (f"Heizung_Relais{family}{n}", kind, None) for n in range(1, 3)
            )

        unresolved_variants = set()
        other_menu_variants = set()
        for root, ordinal, kind in sorted(roots, key=str):
            candidates = dict(parsed.function_preference_candidates(root, kind))
            candidates.update(
                {
                    name: definition
                    for name, (_, definition) in parsed.applicable_function_references(
                        root, kind
                    ).items()
                }
            )
            for name, variants in profile.function_selection_contracts.items():
                if name in read_fields and any(
                    owner == root and selection.index == read_fields[name].index
                    for owner, _, selection in variants
                ):
                    candidates[name] = read_fields[name]
            for name in candidates.keys() & read_fields.keys():
                conditions = profile.native_reference_conditions(
                    root, ordinal, name, catalog=parsed
                )
                if conditions is not None:
                    record(name, "function_read_predicate")
                elif not paths[name] & {"structural_identity"}:
                    # Selection contracts intentionally list the full native
                    # mask pool before the selected type predicate is applied.
                    # Only exact vendor menu evidence can exclude a variant;
                    # common, unknown or mixed menus remain unresolved.
                    menus = read_fields[name].metadata.get("menu_refs", ())
                    other_menus = parsed.other_function_menus(root, kind)
                    variant = (root, ordinal, name)
                    if menus and all(ref.get("menu") in other_menus for ref in menus):
                        other_menu_variants.add(variant)
                    else:
                        unresolved_variants.add(variant)

        self.assertFalse(unresolved_variants & other_menu_variants)
        # Native identities, typed settings and read predicates are evidence
        # of an implemented owner, not a proof of every vendor-computed mask.
        # Preserve unresolved rows explicitly even when a write binding exists.
        read_summary = Counter(
            "+".join(sorted(owners)) if owners else "no_reviewed_read_owner"
            for owners in paths.values()
        )
        self.assertEqual(sum(read_summary.values()), len(read_fields))
        read_missing = sorted(name for name, owners in paths.items() if not owners)
        print("Exact read surface:", len(read_fields), sorted(read_summary.items()))
        print("No reviewed read owner, exact IDs:", read_missing)
        non_read = {
            name: diagnostics.menu_parameter_reason(profile, read_fields[name])
            for name in read_missing
        }
        dispositions = {
            name: reason
            for name, reason in non_read.items()
            if reason
            in (
                "native_menu_permanently_hidden",
                "unsupported_native_topology_slot",
                "native_other_hardware_menu",
            )
        }
        self.assertEqual(len(read_fields), 4565)
        self.assertEqual(len(dispositions), 48)
        self.assertEqual(set(read_missing), dispositions.keys())
        self.assertFalse(unresolved_variants)
        print("Explicit non-read dispositions:", sorted(dispositions.items()))
        print(
            "Unresolved read owners:", sorted(set(read_missing) - dispositions.keys())
        )
        # Keep exact native evidence in the existing report for the remaining
        # rows, rather than relying on inferred names or a reduced denominator.
        for name in read_missing:
            row = read_fields[name]
            print(
                "Residual RPT descriptor:",
                name,
                row.index,
                {
                    key: row.metadata.get(key)
                    for key in ("rpt_storage", "struct_ref", "type_chain", "menu_refs")
                },
            )
        print(
            "No reviewed read owner, families:",
            sorted(
                Counter(
                    re.sub(r"(?<=\D)\d+", "X", name) for name in read_missing
                ).items()
            ),
        )
        print(
            "Variants without independent read predicate:",
            sorted(unresolved_variants, key=str),
        )
        print(
            "Variants excluded by exact other-type menus:",
            sorted(other_menu_variants, key=str),
        )

        # The registered enum and dedicated structure differ in case. Exercise
        # the same exact native selection in acquisition and live projection.
        root, alias = "Solar_Wf8", "Solar_Wf1_DrainBack"
        selector = parsed.function_selectors[root][2]
        self.assertEqual(catalog.ordinal_options(selector)[10], "Drainback")
        values = {
            root + "_Type": 10,
            root + "_Nr": 1,
            alias + "_Aktiviert_Modus": 2,
            alias + "_OBooster": 1,
            "Solar_SystemId": 10201,
        }
        hints = {
            name: parameters.ParameterObservation(
                parsed.by_name[name].index, raw, "read"
            )
            for name, raw in values.items()
        }
        layout = dict(
            parameters.reference_selector_layout((), parsed, hints, profile=profile)
        )
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=parameters.DeviceIdentity(0, profile.address, "BX Plus", "test"),
            changeset=profile.configuration_changeset,
            selector_hints=hints,
        )
        function = snapshot.native_functions(parsed)[root]
        self.assertEqual(function["type"], "Drainback")
        self.assertEqual(function["native_alias"], alias)
        self.assertEqual(function["activity_mode"], "switch_controlled")
        for suffix, index in (
            ("Aktiviert_SensorSchalter_Nr", 4386),
            ("OBooster", 4392),
            ("Relais1_Nr", 4397),
        ):
            name = alias + "_" + suffix
            self.assertEqual(layout[name], index)
            self.assertIn("function_read_predicate", paths[name])
            self.assertTrue(
                snapshot.native_sensor_role_applicability(parsed, root, function, name)
            )
        self.assertEqual(
            bx_plus.bx_plus_function_presentation(
                root, function, alias + "_Relais1_Nr"
            ),
            {"function_role": "function_pump"},
        )

        # All newly reviewed Solar suppression fields must be covered by the
        # actual pinned archive and independent read rules, not a typed editor.
        for family, count, ordinal, prefix, base, stride in (
            ("Heizung_Wf", 16, 2, "", 11282, 151),
            ("Heizung_Heizkreis", 7, 1, "Nachheizung_", 14141, 495),
        ):
            for number in range(1, count + 1):
                root = family + str(number)
                for offset, suffix in enumerate(
                    ("OSolarAus", "SolarAus_SpeicherMaske", "SolarAus_OTSoll")
                ):
                    name = root + "_" + prefix + suffix
                    with self.subTest(read_contract=name):
                        self.assertEqual(
                            parsed.by_name[name].index,
                            base + (number - 1) * stride + offset,
                        )
                        conditions = profile.native_reference_conditions(
                            root, ordinal, name, catalog=parsed
                        )
                        self.assertIsNotNone(conditions)
                        self.assertTrue(
                            any(dep.name == "Solar_SystemId" for dep in conditions)
                        )
                        self.assertIn("function_read_predicate", paths[name])
        holiday = parsed.by_name["Urlaubsfunktion_Tage"]
        self.assertEqual(
            bx_plus.bx_plus_installation_preference_conditions(parsed, holiday), ()
        )
        self.assertIn("controller_read_predicate", paths[holiday.name])

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_native_only_input_preferences_have_read_owner(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        profile = parameters.PROFILES[0]
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "test")
        inputs = profile.native_input_registry(parsed)
        layout = parameters.native_hardware_preference_layout(
            profile, parsed, {"controller"}
        )["controller"]
        offsets = {
            **{
                f"Sensor_Regler_S{number}_Offset": 228 + 17 * (number - 1)
                for number in (9, 10, 11, 12, 14, 15)
            },
            **{
                f"Sensor_Modul{module}_S{number}_Offset": 923
                + 102 * (module - 1)
                + 17 * (number - 1)
                for module in (3, 4, 5)
                for number in range(1, 7)
            },
        }
        pulses = {
            f"SensorVolumenstromImpuls_Regler_S{number}_VolumenProImpuls": 731
            + 2 * (number - 13)
            for number in (14, 15)
        }
        self.assertEqual(len(offsets), 24)
        self.assertEqual(len(pulses), 2)
        unit = parsed.by_name["TemperatureHysteresisSelector"]
        hints = {unit.name: vbus.ParameterObservation(unit.index, 0, "read")}
        plan = dict(
            parameters.reference_selector_layout(
                (), parsed, hints, profile=profile, hardware_groups={"controller"}
            )
        )
        for name, index in {**offsets, **pulses}.items():
            with self.subTest(name=name):
                definition = parsed.by_name[name]
                self.assertEqual(definition.index, index)
                self.assertEqual(layout[name], (definition, None, False))
                condition = profile.native_installation_preference_conditions(
                    parsed, definition
                )
                self.assertEqual(len(condition), 1)
                type_name = condition[0].name
                self.assertIsNone(inputs[type_name][2])
                self.assertNotIn(type_name, plan)
                self.assertEqual(plan[name], index)
                if name in offsets:
                    for selected in (0, 1):
                        selector, child = parsed.preference_variant(
                            definition, selected
                        )
                        self.assertEqual(selector, unit)
                        self.assertIsNotNone(child)
                        self.assertEqual(child.index, index + 1 + selected)
                        if selected == 0:
                            self.assertEqual(plan[child.name], child.index)
        # A known physical but unobserved module must not become a
        # controller-owned native-only slot.
        self.assertNotIn("Sensor_Modul1_S1_Offset", layout)
        self.assertNotIn("Sensor_Modul2_S1_Offset", layout)
        self.assertEqual(layout["Sensor_Regler_S13_Offset"][1], "input/S9")

        offset = parsed.by_name["Sensor_Regler_S9_Offset"]
        _, child = parsed.preference_variant(offset, 0)
        pulse = parsed.by_name["SensorVolumenstromImpuls_Regler_S14_VolumenProImpuls"]
        observations = {}
        for definition, raw in ((offset, 3), (pulse, 7)):
            condition = profile.native_installation_preference_conditions(
                parsed, definition
            )[0]
            observations[condition.name] = (
                vbus.ParameterObservation(condition.index, raw, "read"),
                None,
            )
        state = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            input_catalog_status="catalog_verified",
            input_catalog_digest=parsed.digest,
            input_layout=inputs,
            input_roles=observations,
            selector_hints={
                **hints,
                child.name: vbus.ParameterObservation(child.index, 10, "read"),
                pulse.name: vbus.ParameterObservation(pulse.index, 10, "read"),
            },
        )
        rows = state.native_readable_hardware_settings(parsed, (controller,))[
            "controller"
        ]
        for definition, codec in ((offset, child), (pulse, pulse)):
            with self.subTest(projection=definition.name):
                row = rows[definition.name]
                self.assertEqual(row["native_applicability"], "applicable")
                self.assertEqual(row["applicability"], "not_confirmed")
                self.assertIsNone(row["native_port"])
                self.assertEqual(row["write_access"], "not_confirmed")
                self.assertIsNotNone(catalog.decoded_value(codec, 10))
                self.assertEqual(row["value"], catalog.decoded_value(codec, 10))
                self.assertEqual(row["quality"], "read")
        stale = replace(
            state,
            cached_hardware=frozenset(("input", name) for name in observations),
        )
        rows = stale.native_readable_hardware_settings(parsed, (controller,))[
            "controller"
        ]
        self.assertEqual(rows[offset.name]["native_applicability"], "not_confirmed")
        self.assertEqual(rows[pulse.name]["native_applicability"], "not_confirmed")

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_relay_balances_and_unmapped_native_slots(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        profile = parameters.PROFILES[0]
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "test")
        layout = parameters.native_hardware_preference_layout(
            profile, parsed, {"controller"}
        )["controller"]
        plan = dict(
            parameters.reference_selector_layout(
                (), parsed, {}, profile=profile, hardware_groups={"controller"}
            )
        )
        hints = {}
        for number in range(1, 6):
            name = f"Relais_Regler_R{number}_Betriebssekunden"
            row = parsed.by_name[name]
            index = 1978 + 14 * (number - 1)
            self.assertEqual(row.index, index)
            self.assertEqual(row.metadata["rpt_storage"], "persistent")
            self.assertEqual(layout[name], (row, f"output/R{number}", False))
            self.assertEqual(
                profile.native_installation_preference_conditions(parsed, row), ()
            )
            self.assertEqual(plan[name], index)
            hints[name] = vbus.ParameterObservation(index, 3600, "read")
        state = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            selector_hints=hints,
        )
        settings = state.native_readable_hardware_settings(parsed, (controller,))[
            "controller"
        ]
        for name in hints:
            definition = parsed.by_name[name]
            row = settings[name]
            self.assertEqual(catalog.decoded_value(definition, 3600), 1.0)
            self.assertEqual(catalog.decoded_value(definition, 5400), 1.5)
            self.assertIsNone(catalog.decoded_value(definition, -1))
            self.assertEqual(row["value"], 1.0)
            self.assertEqual(row["value_kind"], "history")
            self.assertEqual(row["quality"], "read")
            self.assertEqual(row["applicability"], "applicable")
            self.assertEqual(row["write_access"], "not_confirmed")

        # Native R6-14 and EM3-5 are real descriptor identities, but
        # not installed BX Plus physical relay owners.
        unsupported = {
            f"Relais_Regler_R{number}_{suffix}"
            for number in range(6, 15)
            for suffix in ("Handbetrieb", "Betriebssekunden")
        } | {
            f"Relais_Modul{module}_R{number}_Handbetrieb"
            for module in (3, 4, 5)
            for number in range(1, 6)
        }
        self.assertEqual(len(unsupported), 33)
        for name in unsupported:
            definition = parsed.by_name[name]
            self.assertNotIn(name, layout)
            self.assertNotIn(name, plan)
            self.assertEqual(
                diagnostics.menu_parameter_reason(profile, definition),
                "unsupported_native_topology_slot",
            )
        for name in (
            "Solar_Funktionskontrolle_Unterbrechung_Basis_Aktiviert",
            "Solar_Funktionskontrolle_Kurzschluss_Basis_Aktiviert",
            "Anlage_WTUmwaelzpumpe_Aktiviert_Modus",
        ):
            definition = parsed.by_name[name]
            self.assertTrue(
                all(
                    ref.get("mask") == "Never"
                    for ref in definition.metadata["menu_refs"]
                )
            )
            self.assertEqual(
                diagnostics.menu_parameter_reason(profile, definition),
                "native_menu_permanently_hidden",
            )
        for name in (
            "Solar_Sp5_Vorrang",
            "Solar_Sp5_Aktiviert_SensorSchalter_Nr",
            "Solar_Urlaubsfunktion_Vorrang5",
            "Solar_Urlaubsfunktion_TSp5Max",
        ):
            self.assertEqual(
                diagnostics.menu_parameter_reason(profile, parsed.by_name[name]),
                "unsupported_native_topology_slot",
            )

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_specialized_offsets_and_other_hardware_menus(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        diagnostics = importlib.import_module(f"{PACKAGE}.diagnostics")
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        profile = parameters.PROFILES[0]
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "test")
        unit = parsed.by_name["TemperatureHysteresisSelector"]
        offsets = {
            f"Sensor_Regler_S{number}_Offset": 228 + 17 * (number - 1)
            for number in range(17, 21)
        }
        layout = parameters.native_hardware_preference_layout(
            profile, parsed, {"controller"}
        )["controller"]
        for name, index in offsets.items():
            row = parsed.by_name[name]
            self.assertEqual(row.index, index)
            self.assertEqual(catalog.bx_plus_technical_read_kind(row), "engineering")
            self.assertEqual(parsed.controller_preference_fields[name], row)
            self.assertNotIn(name, layout)
            self.assertEqual(
                profile.native_installation_preference_conditions(parsed, row), ()
            )
            self.assertIsNone(
                catalog.bx_plus_technical_read_kind(replace(row, index=index + 1))
            )
        for selected, suffix in enumerate(("K", "R")):
            hints = {unit.name: vbus.ParameterObservation(unit.index, selected, "read")}
            expected = {}
            for name, index in offsets.items():
                row = parsed.by_name[name]
                selector, child = parsed.preference_variant(row, selected)
                self.assertEqual(selector, unit)
                self.assertIsNotNone(child, name)
                self.assertEqual(
                    (child.name, child.index),
                    (name + "_" + suffix, index + 1 + selected),
                )
                hints[child.name] = vbus.ParameterObservation(child.index, 10, "read")
                expected[name] = child
            plan = dict(
                parameters.reference_selector_layout(
                    (), parsed, hints, profile=profile, hardware_groups={"controller"}
                )
            )
            rows = parameters.RelayDiscovery(
                profile,
                {},
                {},
                controller=controller,
                changeset=profile.configuration_changeset,
                selector_hints=hints,
            ).native_readable_hardware_settings(parsed, (controller,))["controller"]
            for name, child in expected.items():
                self.assertEqual(plan[name], offsets[name])
                self.assertEqual(plan[child.name], child.index)
                self.assertEqual(rows[name]["source_parameter"], child.name)
                self.assertEqual(rows[name]["value"], catalog.decoded_value(child, 10))
                self.assertEqual(rows[name]["quality"], "read")
                self.assertEqual(rows[name]["applicability"], "not_confirmed")
                self.assertTrue(rows[name]["technical_only"])
                self.assertNotIn("native_port", rows[name])
                self.assertEqual(rows[name]["write_access"], "not_confirmed")
        for number in (9, 10, 11, 12, 14, 15, 17, 18):
            name = f"Sensor_Regler_S{number}_Wert"
            row = parsed.by_name[name]
            self.assertTrue(catalog.bx_plus_other_hardware_menu(row))
            self.assertEqual(
                diagnostics.menu_parameter_reason(profile, row),
                "native_other_hardware_menu",
            )
            self.assertNotIn(name, plan)
            self.assertFalse(
                catalog.bx_plus_other_hardware_menu(
                    replace(row, metadata={**row.metadata, "menu_refs": []})
                )
            )
        self.assertFalse(
            catalog.bx_plus_other_hardware_menu(
                parsed.by_name["Sensor_Regler_S13_Wert"]
            )
        )

    def exact_conditional_status_fixture(self, parsed, profile):
        cases = {}
        values = {"TemperatureHysteresisSelector": 0}
        for number in range(1, 8):
            slot = f"Heizung_Heizkreis{number}"
            values[slot + "_Type"] = 1
            values[slot + "_Nr"] = number
            values[slot + "_Relais6_Nr"] = 1
            cases[slot] = (
                slot + "_Brennerstarts",
                14032 + 495 * (number - 1),
                "history",
            )
        for number in (1, 2):
            slot = f"Heizung_RelaisAnforderung{number}"
            values[slot + "_Type"] = 1
            values[slot + "_Nr"] = number
            values[slot + "_Aktiviert_Modus"] = 1
            values[slot + "_Status"] = 10
            values[slot + "_OAusgang1"] = 1
            cases[slot] = (
                slot + "_Status_SollTemperatur",
                10731 + 221 * (number - 1),
                "status",
            )
        expected = {}
        for slot, (name, index, kind) in cases.items():
            row = parsed.by_name[name]
            self.assertEqual(row.index, index)
            self.assertEqual(catalog.bx_plus_conditional_status_kind(row), kind)
            self.assertIn(name, parsed.function_preference_fields[slot])
            self.assertIsNotNone(
                profile.native_reference_conditions(slot, 1, name, catalog=parsed)
            )
            source = row if kind == "history" else parsed.preference_variant(row, 0)[1]
            self.assertIsNotNone(source, name)
            values[source.name] = 10 if kind == "history" else 425
            expected[name] = source
        hints = {
            name: vbus.ParameterObservation(parsed.by_name[name].index, raw, "read")
            for name, raw in values.items()
        }
        return cases, hints, expected

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_read_plan_reuses_only_unchanged_structural_inputs(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        profile = parameters.PROFILES[0]
        _, hints, expected = self.exact_conditional_status_fixture(parsed, profile)
        base = parameters.selector_layout(
            profile,
            profile.settings_for(profile.configuration_changeset, parsed),
            parsed,
        )
        plan = parameters.selector_read_plan(
            base, parsed, hints, profile=profile, hardware_groups={"controller"}
        )
        self.assertTrue(
            plan.reusable_for(base, parsed, profile, hints, (), {"controller"})
        )
        self.assertFalse(plan.reusable_for(base, parsed, profile, hints, (), {"M1"}))
        self.assertFalse(
            plan.reusable_for(base, parsed, replace(profile), hints, (), {"controller"})
        )
        self.assertFalse(
            plan.reusable_for(base, replace(parsed), profile, hints, (), {"controller"})
        )
        self.assertFalse(
            plan.reusable_for(
                base, parsed, profile, hints, {"Solar_SystemId"}, {"controller"}
            )
        )
        self.assertEqual(
            plan.structural,
            tuple(
                parameters.reference_selector_layout(
                    base, parsed, hints, profile=profile, include_preferences=False
                )
            ),
        )
        self.assertEqual(
            plan.references,
            tuple(
                parameters.reference_selector_layout(
                    (), parsed, hints, profile=profile, include_preferences=False
                )
            ),
        )
        self.assertEqual(plan.selectors[: len(plan.structural)], plan.structural)
        counter = expected["Heizung_Heizkreis1_Brennerstarts"]
        self.assertIn(counter.name, dict(plan.selectors))
        self.assertNotIn(counter.name, dict(plan.inputs))
        self.assertTrue(
            plan.matches(
                {
                    **hints,
                    counter.name: vbus.ParameterObservation(counter.index, 11, "read"),
                }
            )
        )
        for name in ("Heizung_Heizkreis1_Type", "TemperatureHysteresisSelector"):
            self.assertIn(name, dict(plan.inputs))
            self.assertFalse(
                plan.matches(
                    {
                        **hints,
                        name: replace(
                            hints[name], value=0 if name.endswith("_Type") else 1
                        ),
                    }
                )
            )
            self.assertFalse(
                plan.matches(
                    {**hints, name: replace(hints[name], status="read_refused")}
                )
            )
        changed = dict(hints)
        changed.pop("Heizung_Heizkreis1_Type")
        self.assertFalse(plan.matches(changed))

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_conditional_status_acquisition_and_native_masks(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        profile = parameters.PROFILES[0]
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "test")
        cases, hints, expected = self.exact_conditional_status_fixture(parsed, profile)
        plan = dict(
            parameters.reference_selector_layout((), parsed, hints, profile=profile)
        )
        state = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            selector_hints=hints,
            selector_observation_times=dict.fromkeys(hints, datetime.now(UTC)),
        )
        functions = state.native_functions(parsed)
        settings = state.native_readable_function_settings(parsed, functions)
        for slot, (name, index, kind) in cases.items():
            source = expected[name]
            row = settings[slot][name]
            if bx_plus.bx_plus_runtime_temperature(parsed, name):
                self.assertNotIn(name, plan)  # abstract, not a wire value
            else:
                self.assertEqual(plan[name], index)
            self.assertEqual(plan[source.name], source.index)
            self.assertEqual(row["source_parameter"], source.name)
            self.assertEqual(
                row["value"], catalog.decoded_value(source, hints[source.name].value)
            )
            self.assertEqual(row["quality"], "read")
            self.assertEqual(row["value_kind"], kind)
            self.assertFalse(row.get("technical_only", False))
            self.assertEqual(row["applicability"], "applicable")
            self.assertEqual(row["write_access"], "not_confirmed")
            conditions = profile.native_reference_conditions(
                slot, 1, name, catalog=parsed
            )
            for dep in conditions:
                self.assertEqual(plan[dep.name], dep.index)
                active = hints[dep.name].value
                inactive = 9 if dep.name.endswith("_Status") else 0
                invalid = (
                    11
                    if dep.name.endswith("_Status")
                    else 101
                    if kind == "history"
                    else 2
                )
                for value, cached, applicability in (
                    (active, False, "applicable"),
                    (inactive, False, "inactive"),
                    (invalid, False, "not_confirmed"),
                    (None, False, "not_confirmed"),
                    (active, True, "not_confirmed"),
                ):
                    changed = dict(hints)
                    if value is None:
                        changed.pop(dep.name)
                    else:
                        changed[dep.name] = vbus.ParameterObservation(
                            dep.index, value, "read"
                        )
                    updated = replace(
                        state,
                        selector_hints=changed,
                        cached_selectors=frozenset({dep.name} if cached else ()),
                    )
                    projected = updated.native_readable_function_settings(
                        parsed, updated.native_functions(parsed)
                    )[slot][name]
                    self.assertEqual(projected["applicability"], applicability)
                    self.assertEqual(projected["write_access"], "not_confirmed")
        runtime = {
            name: index
            for name, index in plan.items()
            if bx_plus.bx_plus_demand_status_read(parsed, name, index)
        }
        self.assertEqual(
            runtime,
            {
                "Heizung_RelaisAnforderung1_Status": 10726,
                "Heizung_RelaisAnforderung2_Status": 10947,
            },
        )
        self.assertFalse(
            bx_plus.bx_plus_demand_status_read(
                parsed, "Heizung_RelaisAnforderung1_Status", 10727
            )
        )
        session = MagicMock()
        parameters._read_operational_observations(
            session,
            profile,
            profile.configuration_changeset,
            runtime,
            parsed,
            runtime_names=runtime,
        )
        self.assertEqual(
            set(session.read_parameter_observations.call_args.kwargs["direct"]),
            runtime.keys(),
        )

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_historical_zero_hash_selectors_use_exact_existing_read_owners(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        profile = parameters.PROFILES[0]
        analog = {
            f"Ausgang_Regler_A{n}_AktorFunktion": 2602 + 15 * (n - 1)
            for n in range(1, 5)
        }
        runtime = {
            **{f"Solar_Kol{n}_Sensor1_Nr": 3536 + 14 * (n - 1) for n in range(1, 4)},
            **{f"Solar_Sp{n}_Sensor1_Nr": 3576 + 36 * (n - 1) for n in range(1, 6)},
            "Solar_ParallelbeladungMoeglich": 3439,
            "Heizung_Estrichtrocknung_TVorlaufSoll_C": 17207,
            "SDKarte_Status_KarteVorhanden": 18227,
            "SDKarte_Status_KarteVoll": 18231,
        }
        self.assertEqual(len(analog) + len(runtime), 16)
        for name, index in runtime.items():
            self.assertTrue(bx_plus.bx_plus_selector_runtime_read(parsed, name, index))
            self.assertFalse(
                bx_plus.bx_plus_selector_runtime_read(parsed, name, index + 1)
            )
        self.assertFalse(bx_plus.bx_plus_selector_runtime_read(parsed, "Schema", 1))
        session = MagicMock()
        parameters._read_operational_observations(
            session,
            profile,
            profile.configuration_changeset,
            runtime,
            parsed,
            runtime_names=runtime,
        )
        kwargs = session.read_parameter_observations.call_args.kwargs
        self.assertEqual(set(kwargs["direct"]), runtime.keys())
        self.assertEqual(kwargs["schema"], profile.schema_index)
        self.assertTrue(kwargs["reuse_schema"])
        self.assertEqual(
            parsed.verified_index_names(
                profile.address,
                profile.configuration_changeset,
                analog,
                runtime_names=analog,
            ),
            analog.keys(),
        )
        plan = parameters.selector_read_plan(
            tuple(analog.items()),
            parsed,
            {},
            profile=profile,
            include_preferences=False,
        )
        self.assertTrue(analog.keys().isdisjoint(dict(plan.selectors)))
        now = datetime.now(UTC)
        state = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=parameters.DeviceIdentity(0, profile.address, "BX Plus", "test"),
            changeset=profile.configuration_changeset,
            output_roles={
                f"analog/A{n}": (vbus.ParameterObservation(index, 7, "read"), now)
                for n, index in enumerate(analog.values(), 1)
            },
        )
        self.assertEqual(
            state.native_condition_values(parsed, analog), dict.fromkeys(analog, 7)
        )
        cached = replace(state, cached_hardware=frozenset({("output", "analog/A1")}))
        self.assertNotIn(
            "Ausgang_Regler_A1_AktorFunktion",
            cached.native_condition_values(parsed, analog),
        )
        bad = replace(
            state,
            output_roles={
                **state.output_roles,
                "analog/A2": (vbus.ParameterObservation(2618, 7, "read"), now),
                "analog/A3": (
                    vbus.ParameterObservation(2632, None, "read_refused"),
                    now,
                ),
                "analog/A4": (vbus.ParameterObservation(2647, 7, "read"), None),
            },
        )
        self.assertEqual(
            bad.native_condition_values(parsed, analog),
            {"Ausgang_Regler_A1_AktorFunktion": 7},
        )
        session.write_verified.assert_not_called()

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_controller_technical_history_and_engineering(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        profile = parameters.PROFILES[0]
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "test")
        fields = {
            "MesseModus_Display": (18220, "engineering"),
            "MesseModus_HomeTimeout": (18221, "engineering"),
            "MesseModus_Fehlerunterdrueckung": (18222, "engineering"),
            "EntwicklerModus_MittelwertbildungAus": (18223, "engineering"),
            "MesseModus_PrototypeScreen": (18224, "engineering"),
            "Produktionstest_Storage_Test": (18276, "engineering"),
        }
        for number in range(17, 21):
            for suffix, offset in (("MaximumWert", 0), ("MinimumWert", 1)):
                fields[f"SensorLuftfeuchtigkeit_Regler_S{number}_{suffix}"] = (
                    898 + 5 * (number - 17) + offset,
                    "history",
                )
        self.assertEqual(len(fields), 14)
        hints = {}
        for name, (index, kind) in fields.items():
            row = parsed.by_name[name]
            self.assertEqual(row.index, index)
            self.assertEqual(catalog.bx_plus_technical_read_kind(row), kind)
            self.assertIsNone(
                catalog.bx_plus_technical_read_kind(replace(row, index=index + 1))
            )
            self.assertIsNone(
                catalog.bx_plus_technical_read_kind(
                    replace(row, metadata={**row.metadata, "menu_refs": []})
                )
            )
            self.assertIn(name, parsed.controller_preference_fields)
            self.assertEqual(
                profile.native_installation_preference_conditions(parsed, row), ()
            )
            hints[name] = vbus.ParameterObservation(index, 0, "read")
        plan = dict(
            parameters.reference_selector_layout(
                (), parsed, hints, profile=profile, hardware_groups={"controller"}
            )
        )
        writable = {
            setting.name
            for setting in profile.settings_for(profile.configuration_changeset, parsed)
        }
        state = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            selector_hints=hints,
        )
        rows = state.native_readable_hardware_settings(parsed, (controller,))[
            "controller"
        ]
        for name, (index, kind) in fields.items():
            self.assertEqual(plan[name], index)
            self.assertNotIn(name, writable)
            self.assertEqual(rows[name]["value_kind"], kind)
            self.assertTrue(rows[name]["technical_only"])
            self.assertEqual(rows[name]["applicability"], "not_confirmed")
            self.assertEqual(rows[name]["write_access"], "not_confirmed")
            self.assertNotIn("native_port", rows[name])
            self.assertEqual(rows[name]["source_parameter"], name)
            if "Boolean" in parsed.by_name[name].metadata["type_chain"]:
                self.assertIs(rows[name]["value"], False)

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_sensor_balance_and_restart_history(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        profile = parameters.PROFILES[0]
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "test")
        hints = {
            "Sensor_Regler_S1_Type": vbus.ParameterObservation(227, 1, "read"),
            "TemperatureHysteresisSelector": vbus.ParameterObservation(60, 0, "read"),
            "Solar_SystemId": vbus.ParameterObservation(3416, 10201, "read"),
        }
        layout = parameters.native_hardware_preference_layout(
            profile, parsed, {"controller"}
        )["controller"]
        names = {
            "Sensor_Regler_S1_MinimumWert": (231, 173),
            "Sensor_Regler_S1_MaximumWert": (234, 421),
        }
        for name, (index, raw) in names.items():
            row = parsed.by_name[name]
            self.assertEqual(row.index, index)
            self.assertEqual(layout[name], (row, "input/S1", False))
            self.assertEqual(
                profile.native_installation_preference_conditions(parsed, row),
                (
                    parameters.Dependency(
                        "Sensor_Regler_S1_Type", 227, (1, 2, 3), tuple(range(9))
                    ),
                ),
            )
            selector, child = parsed.preference_variant(row, 0)
            self.assertEqual(selector.name, "TemperatureHysteresisSelector")
            self.assertEqual((child.name, child.index), (name + "_C", index + 1))
            hints[name] = vbus.ParameterObservation(index, raw, "read")
            hints[child.name] = vbus.ParameterObservation(child.index, raw, "read")
        counter = "Solar_Funktionskontrolle_Neustarts_Neustarts"
        row = parsed.by_name[counter]
        self.assertEqual(row.index, 6460)
        self.assertIn(counter, parsed.controller_preference_fields)
        self.assertEqual(
            profile.native_installation_preference_conditions(parsed, row), ()
        )
        hints[counter] = vbus.ParameterObservation(6460, 7, "read")
        plan = dict(
            parameters.reference_selector_layout(
                (), parsed, hints, profile=profile, hardware_groups={"controller"}
            )
        )
        for name, (index, _) in names.items():
            self.assertEqual(plan[name], index)
            self.assertEqual(plan[name + "_C"], index + 1)
        self.assertEqual(plan[counter], 6460)
        state = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            selector_hints=hints,
        )
        rows = state.native_readable_hardware_settings(parsed, (controller,))[
            "controller"
        ]
        for name, (_, raw) in names.items():
            self.assertEqual(rows[name]["value"], raw / 10)
            self.assertEqual(rows[name]["value_kind"], "history")
            self.assertEqual(rows[name]["write_access"], "not_confirmed")
            self.assertEqual(rows[name]["native_port"], "input/S1")
        self.assertEqual(rows[counter]["value"], 7)
        self.assertEqual(rows[counter]["value_kind"], "history")
        self.assertEqual(rows[counter]["write_access"], "not_confirmed")
        self.assertNotIn(
            counter,
            {
                setting.name
                for setting in profile.settings_for(
                    profile.configuration_changeset, parsed
                )
            },
        )
        # The input's stored type can withdraw applicability independently
        # from retained historical balance values.
        hints["Sensor_Regler_S1_Type"] = vbus.ParameterObservation(227, 6, "read")
        inactive = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            selector_hints=hints,
        ).native_readable_hardware_settings(parsed, (controller,))["controller"]
        for name in names:
            self.assertEqual(inactive[name]["applicability"], "inactive")
            self.assertEqual(inactive[name]["write_access"], "not_confirmed")

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_native_controller_message_registry(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        profile = parameters.PROFILES[0]
        expected = {
            "Unterbrechung": 6384,
            "Kurzschluss": 6395,
            "dTZuHoch": 6406,
            "Nachtzirkulation": 6416,
            "VlRlVertauscht": 6425,
            "Ueberdruck": 6435,
            "Minderdruck": 6445,
            "Neustarts": 6455,
            "SpeicherMaximal": 6466,
            "Datenspeicher": 6482,
            "Echtzeituhr": 6492,
            "Volumenstromueberwachung": 6501,
        }
        words = {
            f"Solar_Funktionskontrolle_{kind}_Basis_{suffix}": index + offset
            for kind, index in expected.items()
            for suffix, offset in (("MeldungVorhanden", 0), ("NeueMeldungVorhanden", 3))
        }
        actual = bx_plus.bx_plus_message_definitions(parsed)
        self.assertEqual({name: row.index for name, (row, _) in actual.items()}, words)
        layout = dict(
            parameters.reference_selector_layout((), parsed, {}, profile=profile)
        )
        self.assertEqual({name: layout[name] for name in words}, words)
        self.assertTrue(
            all(
                bx_plus.bx_plus_selector_runtime_read(parsed, name, index)
                for name, index in words.items()
            )
        )
        session = MagicMock()
        parameters._read_operational_observations(
            session,
            profile,
            profile.configuration_changeset,
            words,
            parsed,
            runtime_names=words,
        )
        self.assertEqual(
            set(session.read_parameter_observations.call_args.kwargs["direct"]),
            set(words),
        )

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_native_status_targets_use_selected_unit_and_owner(self):
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        profile = parameters.PROFILES[0]
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "test")
        unit = parsed.by_name["TemperatureHysteresisSelector"]
        cases = []
        values = {unit.name: 0, "Solar_SystemId": 10201}
        for number in range(1, 8):
            slot = f"Heizung_Heizkreis{number}"
            values[slot + "_Type"] = 1
            values[slot + "_Nr"] = number
            values[slot + "_System"] = 2
            values[slot + "_Kuehlung_Taupunkt_Modus"] = 2
            cases.extend(
                (
                    (slot, slot, 1, "TVorlaufSoll", 13811 + 495 * (number - 1)),
                    (
                        slot,
                        slot,
                        1,
                        "Kuehlung_Taupunkt_Wert",
                        14102 + 495 * (number - 1),
                    ),
                )
            )
        for number in range(1, 6):
            slot = f"Solar_Wf{number}"
            root = f"Solar_Wf{number}_ExtWT"
            values.update(
                {slot + "_Type": 9, slot + "_Nr": number, root + "_OZieltemperatur": 1}
            )
            cases.append((slot, root, 9, "Status_dTZiel", 4133 + 49 * (number - 1)))
        values.update({"Solar_Wf6_Type": 4, "Solar_Wf6_Nr": 1})
        cases.append(
            ("Solar_Wf6", "Solar_Wf1_Zieltemperatur", 4, "Status_dTZiel", 4352)
        )
        self.assertEqual(len(cases), 20)
        drying = (
            "Heizung_Estrichtrocknung_TVorlaufSoll",
            "Heizung_Estrichtrocknung_Phase",
        )
        fields = {}
        for slot, root, ordinal, suffix, index in cases:
            name = root + "_" + suffix
            row = parsed.by_name[name]
            self.assertEqual(row.index, index)
            self.assertIn(name, parsed.function_preference_fields[root])
            self.assertIsNotNone(
                profile.native_reference_conditions(
                    root, ordinal, name, catalog=parsed
                ),
                name,
            )
            fields[name] = row
        for name, index in zip(drying, (17206, 17211), strict=True):
            row = parsed.by_name[name]
            self.assertEqual(row.index, index)
            self.assertEqual(parsed.controller_preference_fields[name], row)
            self.assertEqual(
                profile.native_installation_preference_conditions(parsed, row), ()
            )
            fields[name] = row
        for name, row in fields.items():
            if name.endswith("_Phase"):
                continue
            for selected in (0, 1):
                selector, child = parsed.preference_variant(row, selected)
                self.assertEqual(selector, unit, name)
                self.assertIsNotNone(child, name)
                self.assertEqual(child.index, row.index + 1 + selected)
                self.assertIsNotNone(catalog.decoded_value(child, 100), child.metadata)
                if selected == 0:
                    values[child.name] = 300 if name == drying[0] else 100
        hints = {
            name: vbus.ParameterObservation(parsed.by_name[name].index, raw, "read")
            for name, raw in values.items()
        }
        layout = dict(
            parameters.reference_selector_layout((), parsed, hints, profile=profile)
        )
        state = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            selector_hints=hints,
            selector_observation_times=dict.fromkeys(hints, datetime.now(UTC)),
        )
        functions = state.native_functions(parsed)
        settings = state.native_readable_function_settings(parsed, functions)
        controller_rows = state.native_readable_controller_settings(parsed)
        for slot, root, ordinal, suffix, index in cases:
            name = root + "_" + suffix
            row = settings[slot][name]
            self.assertEqual(row["applicability"], "applicable", name)
            self.assertEqual(row["value_kind"], "status")
            self.assertEqual(row["quality"], "read", name)
            self.assertEqual(row["write_access"], "not_confirmed")
            if bx_plus.bx_plus_runtime_temperature(parsed, name):
                self.assertNotIn(name, layout)  # abstract, not a wire value
            else:
                self.assertIn(name, layout)
            self.assertEqual(layout[row["source_parameter"]], index + 1)
        self.assertEqual(controller_rows[drying[0]]["value_kind"], "status")
        self.assertEqual(controller_rows[drying[0]]["quality"], "read")
        self.assertEqual(controller_rows[drying[1]]["value_kind"], "status")
        self.assertEqual(controller_rows[drying[1]]["quality"], "not_confirmed")
        self.assertIn(drying[1], layout)
        # Withdraw option applicability without guessing the sampled value.
        for name, raw, expected in (
            ("Heizung_Heizkreis1_Kuehlung_Taupunkt_Modus", 0, "inactive"),
            ("Solar_Wf1_ExtWT_OZieltemperatur", 0, "inactive"),
            ("Solar_Wf1_ExtWT_OZieltemperatur", None, "not_confirmed"),
        ):
            changed = dict(hints)
            if raw is None:
                changed.pop(name)
            else:
                changed[name] = vbus.ParameterObservation(
                    parsed.by_name[name].index, raw, "read"
                )
            updated = replace(state, selector_hints=changed)
            projected = updated.native_readable_function_settings(
                parsed, updated.native_functions(parsed)
            )
            target = (
                ("Heizung_Heizkreis1", "Heizung_Heizkreis1_Kuehlung_Taupunkt_Wert")
                if name.startswith("Heizung")
                else ("Solar_Wf1", "Solar_Wf1_ExtWT_Status_dTZiel")
            )
            self.assertEqual(projected[target[0]][target[1]]["applicability"], expected)

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_actual_output_readback(self):
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        self.assertEqual(parsed.digest, catalog.BX_PLUS_SHA256)
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        controller = parameters.DeviceIdentity(0, 0x7112, "Controller", "fixture")
        inventory = {controller: []}
        for address in (0x6651, 0x6652):
            inventory[parameters.DeviceIdentity(0, address, "Fixture", "fixture")] = []
        # Each physically distinct actual output must resolve on its exact
        # packet, direct-read index and independent owner, not command data.
        outputs = [
            (
                address,
                f"{offset + number:03d}_1_0",
                f"Relais_{owner}_R{number}_Wert",
                base + 14 * (number - 1),
            )
            for address, offset, owner, base in (
                (0x7112, 39, "Regler", 1972),
                (0x7E61, 11, "Modul1", 2168),
                (0x7E62, 11, "Modul2", 2238),
            )
            for number in range(1, 6)
        ] + [
            (0x7112, "064_1_0", "Ausgang_Regler_A1_Wert", 2603),
            (0x7112, "065_1_0", "Ausgang_Regler_A2_Wert", 2618),
        ]
        for address, field, name, index in outputs:
            with self.subTest(output=name):
                endpoint = SimpleNamespace(
                    product_details={"serial": "fixture"},
                    bus_src="Controller" if address == 0x7112 else "Fixture",
                    unit="%",
                )
                key = f"00_0010_{address:04X}_0100__{field}"
                args = (key, endpoint, controller, catalog.BX_PLUS_CHANGESET, parsed)
                plan = ("output_percent", ((name, index),))
                self.assertEqual(parameters.telemetry_read_plan(*args, inventory), plan)
                self.assertIsNone(parameters.telemetry_read_plan(*args, {}))
                self.assertEqual(parameters.telemetry_read_guards((plan,)), {})
                self.assertTrue(
                    bx_plus.bx_plus_selector_runtime_read(parsed, name, index)
                )
                self.assertFalse(
                    bx_plus.bx_plus_selector_runtime_read(parsed, name, index + 1)
                )
                self.assertEqual(
                    parsed.verified_index_names(
                        controller.address,
                        catalog.BX_PLUS_CHANGESET,
                        {name: index},
                        runtime_names={name},
                    ),
                    {name},
                )
                for value in (0, 37, 100):
                    read = {name: vbus.ParameterObservation(index, value, "read")}
                    self.assertEqual(
                        parameters.telemetry_read_observation(plan, read, "%", parsed),
                        (name, index, value, "%"),
                    )
                    self.assertIsNone(
                        parameters.telemetry_read_observation(plan, read, "W", parsed)
                    )
                for bad in (
                    vbus.ParameterObservation(index, -1, "read"),
                    vbus.ParameterObservation(index, 101, "read"),
                    vbus.ParameterObservation(index, True, "read"),
                    vbus.ParameterObservation(index + 1, 37, "read"),
                    vbus.ParameterObservation(index, None, "read_refused"),
                ):
                    self.assertIsNone(
                        parameters.telemetry_read_observation(
                            plan, {name: bad}, "%", parsed
                        )
                    )
                endpoint.unit = "W"
                self.assertIsNone(parameters.telemetry_read_plan(*args, inventory))
                endpoint.unit = "%"
                endpoint.product_details = {"serial": "foreign"}
                self.assertIsNone(parameters.telemetry_read_plan(*args, inventory))
        for excluded in (
            "Ausgang_Regler_A3_Wert",
            "Ausgang_Regler_A4_Wert",
            "Relais_Modul3_R1_Wert",
            "Relais_Regler_R1_Handbetrieb",
        ):
            self.assertIsNone(
                bx_plus.bx_plus_output_measurement_definition(parsed, excluded)
            )
        command = SimpleNamespace(
            product_details={"serial": "fixture"}, bus_src="Controller", unit="%"
        )
        self.assertIsNone(
            parameters.telemetry_read_plan(
                "00_6651_7112_0200__000_1_0",
                command,
                controller,
                catalog.BX_PLUS_CHANGESET,
                parsed,
                inventory,
            )
        )

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_heating_circuit_packet_readback_and_capture_cohort(self):
        from qualify_ha import qualification_fixture_names

        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        self.assertEqual(parsed.digest, catalog.BX_PLUS_SHA256)
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        controller = parameters.DeviceIdentity(0, 0x7112, "Controller", "fixture")
        expected = qualification_fixture_names()
        capture = discovery.ConfigurationCapture(
            parsed, controller, catalog.BX_PLUS_CHANGESET
        )
        original = capture.base_candidates
        with patch.object(
            discovery.ConfigurationCapture,
            "base_candidates",
            property(lambda _: tuple(row for row in original if row.name in expected)),
        ):
            self.assertEqual({row.name for row in capture.candidates}, expected)
            self.assertEqual(len(capture.candidates), len(expected))
        self.assertIn("Heizung_Heizkreis1_TVorlaufSoll", expected)
        for slot in range(1, 8):
            address = 0x7120 + slot
            root = f"Heizung_Heizkreis{slot}"
            base = 13684 + 495 * (slot - 1)
            owner = parameters.DeviceIdentity(0, address, "Heating", "fixture")
            inventory = {controller: [], owner: []}
            for field, unit, kind, tail, index, value in (
                ("000_2_0", "°C", "heating_target", "_TVorlaufSoll_C", base + 128, 425),
                (
                    "000_2_0",
                    "°F",
                    "heating_target",
                    "_TVorlaufSoll_F",
                    base + 129,
                    1085,
                ),
                ("002_1_0", "", "heating_reason", "_Betriebsstatus", base + 3, 21),
            ):
                with self.subTest(slot=slot, unit=unit, kind=kind):
                    endpoint = SimpleNamespace(
                        product_details={"serial": "fixture"},
                        bus_src="Heating",
                        unit=unit,
                    )
                    key = f"00_0010_{address:04X}_0100__{field}"
                    args = (
                        key,
                        endpoint,
                        controller,
                        catalog.BX_PLUS_CHANGESET,
                        parsed,
                    )
                    name = root + tail
                    guards = ((root + "_Type", base), (root + "_Nr", base + 1))
                    raw = [1, slot]
                    if kind == "heating_target":
                        guards += (("TemperatureHysteresisSelector", 60),)
                        raw += [int(unit == "°F")]
                        self.assertTrue(
                            bx_plus.bx_plus_selector_runtime_read(parsed, name, index)
                        )
                    plan = (kind, (*guards, (name, index)))
                    self.assertEqual(
                        parameters.telemetry_read_plan(*args, inventory), plan
                    )
                    self.assertIsNone(
                        parameters.telemetry_read_plan(*args, {controller: []})
                    )
                    self.assertEqual(
                        parameters.telemetry_read_guards((plan,)),
                        {guard: {name} for guard, _ in guards},
                    )
                    observations = {
                        n: vbus.ParameterObservation(i, v, "read")
                        for (n, i), v in zip(plan[1], (*raw, value), strict=True)
                    }
                    decode = parameters.telemetry_read_observation
                    self.assertEqual(
                        decode(plan, observations, unit, parsed),
                        (
                            name,
                            index,
                            value / 10 if kind == "heating_target" else value,
                            unit,
                        ),
                    )
                    for component in plan[1]:
                        wrong = observations | {
                            component[0]: vbus.ParameterObservation(
                                component[1], None, "read_refused"
                            )
                        }
                        self.assertIsNone(decode(plan, wrong, unit, parsed))
                    for component, wrong_value in (
                        (guards[0], 0),
                        (guards[1], slot + 1),
                    ):
                        wrong = observations | {
                            component[0]: vbus.ParameterObservation(
                                component[1], wrong_value, "read"
                            )
                        }
                        self.assertIsNone(decode(plan, wrong, unit, parsed))
                    for invalid in (
                        (9999, -9999, 8888, True)
                        if kind == "heating_target"
                        else (-1, 22, True)
                    ):
                        wrong = observations | {
                            name: vbus.ParameterObservation(index, invalid, "read")
                        }
                        self.assertIsNone(decode(plan, wrong, unit, parsed))
                    if kind == "heating_target":
                        wrong = observations | {
                            "TemperatureHysteresisSelector": vbus.ParameterObservation(
                                60, 1 - int(unit == "°F"), "read"
                            )
                        }
                        self.assertIsNone(decode(plan, wrong, unit, parsed))
                    else:
                        for ordinal in range(22):
                            observed = observations | {
                                name: vbus.ParameterObservation(index, ordinal, "read")
                            }
                            self.assertEqual(
                                decode(plan, observed, unit, parsed),
                                (name, index, ordinal, unit),
                            )

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_specialized_input_guards_and_decoding(self):
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        self.assertEqual(parsed.digest, catalog.BX_PLUS_SHA256)
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        controller = parameters.DeviceIdentity(0, 0x7112, "Controller", "fixture")
        inventory = {controller: []}
        # Independent native register/guard table, not derived from the production contract.
        cases = (
            (
                "018_2_0",
                "W/m²",
                "SensorEinstrahlung_Regler_S16_Wert",
                682,
                321,
                321,
                ((683, 4),),
            ),
            (
                "024_4_0",
                "l/h",
                "SensorVolumenstrom_Regler_S13_Wert_LpH",
                582,
                1234,
                1234,
                ((431, 7), (61, 0), (578, 7)),
            ),
            (
                "028_4_0",
                "L/h",
                "SensorVolumenstrom_Regler_S19_Wert_LpH",
                647,
                345,
                345,
                ((749, 1), (61, 0), (643, 10)),
            ),
            (
                "032_4_0",
                "l/h",
                "SensorVolumenstrom_Regler_S20_Wert_LpH",
                660,
                456,
                456,
                ((754, 1), (61, 0), (656, 7)),
            ),
            (
                "036_2_0",
                "bar",
                "SensorDruck_Regler_S19_Wert_Bar",
                711,
                123,
                1.23,
                ((749, 2), (62, 0), (709, 7)),
            ),
            (
                "020_2_0",
                "°C",
                "Sensor_Regler_S19_Wert_C",
                531,
                432,
                43.2,
                ((749, 1), (60, 0), (528, 1)),
            ),
            (
                "020_2_0",
                "°F",
                "Sensor_Regler_S19_Wert_F",
                532,
                1085,
                108.5,
                ((749, 2), (60, 1), (528, 1)),
            ),
            (
                "022_2_0",
                "°C",
                "Sensor_Regler_S20_Wert_C",
                548,
                321,
                32.1,
                ((754, 3), (60, 0), (545, 1)),
            ),
            (
                "022_2_0",
                "°F",
                "Sensor_Regler_S20_Wert_F",
                549,
                899,
                89.9,
                ((754, 1), (60, 1), (545, 1)),
            ),
        )
        for field, unit, name, index, raw, expected, guards in cases:
            with self.subTest(field=field, unit=unit):
                endpoint = SimpleNamespace(
                    product_details={"serial": "fixture"},
                    bus_src="Controller",
                    unit=unit,
                )
                args = (
                    f"00_0010_7112_0100__{field}",
                    endpoint,
                    controller,
                    catalog.BX_PLUS_CHANGESET,
                    parsed,
                )
                plan = parameters.telemetry_read_plan(*args, inventory)
                self.assertIsNotNone(plan)
                self.assertEqual(plan[0], "specialized_input")
                self.assertEqual(plan[1][-1], (name, index))
                self.assertEqual(
                    tuple(i for _, i in plan[1][:-1]), tuple(i for i, _ in guards)
                )
                self.assertIsNone(parameters.telemetry_read_plan(*args, {}))
                self.assertTrue(
                    bx_plus.bx_plus_selector_runtime_read(parsed, name, index)
                )
                self.assertFalse(
                    bx_plus.bx_plus_selector_runtime_read(parsed, name, index + 1)
                )
                self.assertEqual(
                    parameters.telemetry_read_guards((plan,)),
                    {n: {name} for n, _ in plan[1][:-1]},
                )
                read = {
                    n: vbus.ParameterObservation(i, v, "read")
                    for (n, i), (_, v) in zip(plan[1][:-1], guards, strict=True)
                }
                read[name] = vbus.ParameterObservation(index, raw, "read")
                decode = parameters.telemetry_read_observation
                self.assertEqual(
                    decode(plan, read, unit, parsed), (name, index, expected, unit)
                )
                for guard, gi in plan[1][:-1]:
                    for bad in (
                        vbus.ParameterObservation(gi, 99, "read"),
                        vbus.ParameterObservation(gi, None, "read_refused"),
                        vbus.ParameterObservation(gi + 1, read[guard].value, "read"),
                    ):
                        self.assertIsNone(
                            decode(plan, read | {guard: bad}, unit, parsed)
                        )
                for bad in (
                    vbus.ParameterObservation(index, 1000000000, "read"),
                    vbus.ParameterObservation(index, True, "read"),
                    vbus.ParameterObservation(index, None, "read_refused"),
                ):
                    self.assertIsNone(decode(plan, read | {name: bad}, unit, parsed))
                if unit in ("°C", "°F"):
                    self.assertIsNone(
                        decode(
                            plan,
                            read
                            | {name: vbus.ParameterObservation(index, 8888, "read")},
                            unit,
                            parsed,
                        )
                    )
                else:
                    self.assertIsNone(
                        decode(
                            plan,
                            read | {name: vbus.ParameterObservation(index, -1, "read")},
                            unit,
                            parsed,
                        )
                    )
        conflict = SimpleNamespace(
            product_details={"serial": "fixture"}, bus_src="Controller", unit="bar"
        )
        self.assertIsNone(
            parameters.telemetry_read_plan(
                "00_0010_7112_0100__038_2_0",
                conflict,
                controller,
                catalog.BX_PLUS_CHANGESET,
                parsed,
                inventory,
            )
        )

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real archive not provided")
    def test_exact_vendor_archive(self):
        parsed = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        self.assertEqual(parsed.digest, catalog.BX_PLUS_SHA256)
        inputs = bx_plus.bx_plus_input_registry(parsed)
        switch_words = self.exact_switch_words(parsed)
        self.assertEqual({name: inputs[name][1] for name in switch_words}, switch_words)
        self.assertTrue(all(inputs[name][4] is not None for name in switch_words))
        self.assertEqual(len(inputs.keys() - switch_words.keys()), 312)
        self.assertEqual(len({row[0] for row in inputs.values()}), 66)
        self.assertEqual(
            sum(
                row[4] is not None
                for name, row in inputs.items()
                if name not in switch_words
            ),
            167,
        )
        # Independent native-only inversion cohort. Physical S9 is native
        # S13; unsupported controller and expansion slots remain unmapped.
        unmapped_inversions = {
            **{
                f"SensorSchalter_Regler_S{number}_Invertiert": 763 + 4 * (number - 1)
                for number in (9, 10, 11, 12, 14, 15)
            },
            **{
                f"SensorSchalter_Modul{module}_S{number}_Invertiert": 1428
                + 4 * (6 * (module - 1) + number - 1)
                for module in (3, 4, 5)
                for number in range(1, 7)
            },
        }
        self.assertEqual(len(unmapped_inversions), 24)
        self.assertEqual(
            {
                name: row[1]
                for name, row in inputs.items()
                if name.endswith("_Invertiert")
            },
            unmapped_inversions,
        )
        for name, index in unmapped_inversions.items():
            row = parsed.by_name[name]
            self.assertEqual(row.index, index)
            self.assertEqual(row.metadata["rpt_storage"], "preferences")
            self.assertIn("Boolean", row.metadata["type_chain"])
            self.assertIsNone(inputs[name][2])
            self.assertEqual(inputs[name][4], {0: "normal", 1: "inverted"})
        for name, index in (
            ("SensorGrundfosAnalog_Regler_S17_Type", 737),
            ("SensorGrundfosAnalog_Regler_S17_VolumenstromMinimum", 739),
            ("SensorGrundfosAnalog_Regler_S17_VolumenstromMaximum", 740),
            ("SensorGrundfosAnalog_Regler_S17_DruckMaximum", 741),
            ("SensorGrundfosAnalog_Regler_S18_Type", 743),
            ("SensorGrundfosAnalog_Regler_S18_VolumenstromMinimum", 745),
            ("SensorGrundfosAnalog_Regler_S18_VolumenstromMaximum", 746),
            ("SensorGrundfosAnalog_Regler_S18_DruckMaximum", 747),
            ("SensorFlowrotor_Regler_S21_Type", 759),
        ):
            row = parsed.by_name[name]
            self.assertEqual(row.index, index)
            self.assertEqual(row.metadata["rpt_storage"], "preferences")
            number = row.metadata["struct_ref"].rsplit("_", 1)[-1]
            self.assertEqual(inputs[name][:3], (f"controller/{number}", index, None))
            self.assertIsNotNone(inputs[name][4])
            self.assertTrue(
                any(
                    ref["menu"] == f"EingaengeAusgaenge_Eingaenge_Regler_{number}"
                    for ref in row.metadata["menu_refs"]
                )
            )
        screed = parsed.by_name["Heizung_Estrichtrocknung_HeizkreisMaske"]
        self.assertEqual(screed.index, 17216)
        self.assertIn("HeizkreisEstrichtrocknungMaske", screed.metadata["type_chain"])
        self.assertEqual(
            inputs["Sensor_Virtuell_Hk1_Moeglich"][:3], ("virtual/Hk1", 1697, None)
        )
        self.assertEqual(
            inputs["Sensor_Virtuell_Fv7_Status"][:3], ("virtual/Fv7", 1919, None)
        )
        self.assertEqual(inputs["Sensor_Regler_S1_Type"][1], 227)
        self.assertEqual(inputs["Sensor_Regler_S1_Type"][4][3], "Pt1000")
        self.assertEqual(inputs["Sensor_Virtuell_Fv7_Status"][4][7], "OK")
        for native, physical in ((13, 9), (19, 11), (20, 12)):
            self.assertEqual(
                inputs[f"Sensor_Regler_S{native}_Wert_C"][2],
                ("controller", f"input/S{physical}"),
            )
        self.assertIsNone(inputs["Sensor_Regler_S9_Wert_C"][2])
        self.assertIsNone(inputs["Sensor_Regler_S11_Wert_C"][2])
        self.assertEqual(
            inputs["SensorEinstrahlung_Regler_S16_Type"][2],
            ("controller", "input/S10"),
        )
        self.assertEqual(inputs["SensorGrundfosDigital_Regler_S19_Type"][4][1], "VFD")
        self.assertEqual(inputs["SensorVolumenstrom_Regler_S13_Status"][4][7], "OK")
        self.assertNotIn("Sensor_Virtuell_S1_Type", inputs)
        definitions = {d.name: d for d in parsed.definitions}
        self.assertGreater(len(definitions), 7000)
        self.assertEqual(definitions["Schema"].index, 86)
        pressure = {
            name: row
            for name, row in parsed.menu_preference_fields.items()
            if row.metadata.get("compound_child_read_candidate")
            and row.metadata.get("selector_ref") == "PressureSelector"
        }
        self.assertEqual(len(pressure), 64)
        for name, parent in pressure.items():
            self.assertNotIn(name, parsed.exact_index_names)
            self.assertFalse(parent.metadata.get("compound_parent_read_candidate"))
            for ordinal, suffix in enumerate(("Bar", "Psi")):
                selector, child = parsed.preference_variant(parent, ordinal)
                self.assertEqual(
                    (selector.name, selector.index), ("PressureSelector", 62)
                )
                self.assertEqual(child.name, name + "_" + suffix)
                self.assertEqual(child.index, parent.index + 1 + ordinal)
                self.assertEqual(child.metadata["rpt_storage"], "preferences")
                self.assertEqual(
                    catalog.decoded_value(child, 123),
                    1.23 if ordinal == 0 else 12.3,
                )
        # The independent vendor menus account for all stored scalar/proxy
        # properties of every current arrangement function menu.
        for slot in range(1, 17):
            root = f"Anlage_Wf{slot}"
            for kind, ordinal, count in (
                ("Parallelrelais", 1, 4),
                ("Mischer", 2, 2),
                ("Boilerladung", 3, 3),
                ("Fehlerrelais", 4, 0),
                ("Waermeaustausch", 5, 8),
                ("Feststoffkessel", 6, 12),
                ("Ruecklaufanhebung", 8, 4),
                ("Funktionsblock", 9, 19),
                ("Strahlungsschalter", 10, 3),
                ("RLBeimischung", 11, 8),
                ("Volumenstromueberwachung", 12, 1),
            ):
                rows = {
                    name: row
                    for name, row in parsed.function_preference_candidates(
                        root, kind
                    ).items()
                    if any(
                        ref.get("menu") == f"{root}_{kind}"
                        for ref in row.metadata["menu_refs"]
                    )
                    and name not in parsed.function_reference_fields.get(root, {})
                    and name != root + "_Aktiviert_Modus"
                    and name != root + "_RLBeimischung_HeizkreisInternMaske"
                }
                self.assertEqual(len(rows), count, (root, kind, sorted(rows)))
                for name in rows:
                    self.assertIsNotNone(
                        bx_plus.bx_plus_reference_conditions(
                            root, ordinal, name, catalog=parsed
                        ),
                        name,
                    )
        # Every selected arrangement menu reference is independently
        # represented by a reviewed role contract, not an editable control.
        for slot in range(1, 17):
            root = f"Anlage_Wf{slot}"
            for ordinal, kind in (
                (1, "Parallelrelais"),
                (2, "Mischer"),
                (3, "Boilerladung"),
                (4, "Fehlerrelais"),
                (5, "Waermeaustausch"),
                (6, "Feststoffkessel"),
                (8, "Ruecklaufanhebung"),
                (9, "Funktionsblock"),
                (10, "Strahlungsschalter"),
                (11, "RLBeimischung"),
                (12, "Volumenstromueberwachung"),
            ):
                for name, (_, row) in parsed.function_reference_fields[root].items():
                    if any(
                        ref.get("menu") == f"{root}_{kind}"
                        for ref in row.metadata.get("menu_refs", ())
                    ):
                        self.assertIsNotNone(
                            bx_plus.bx_plus_reference_conditions(
                                root, ordinal, name, catalog=parsed
                            ),
                            (kind, name),
                        )
        for slot in range(1, 17):
            root = f"Anlage_Wf{slot}"
            offset = (slot - 1) * 251
            mask = parsed.by_name[root + "_RLBeimischung_HeizkreisInternMaske"]
            self.assertEqual(mask.index, 6783 + offset)
            self.assertIn("HeizkreisMaske", mask.metadata["type_chain"])
            conditions = bx_plus.bx_plus_reference_conditions(
                root, 11, mask.name, catalog=parsed
            )
            self.assertEqual(conditions[0].index, 6782 + offset)
            timer = parsed.by_name[root + "_SchaltuhrNr"]
            self.assertEqual(timer.index, 6620 + offset)
            for ordinal in (3, 5, 9):
                conditions = bx_plus.bx_plus_reference_conditions(
                    root, ordinal, timer.name, catalog=parsed
                )
                self.assertEqual(conditions[0].index, 6574 + offset)
        for meter in range(1, 8):
            slot = f"Wmz{meter}"
            offset = (meter - 1) * 133
            fields = parsed.function_preference_candidates(slot, "Wmz")
            impulse = parsed.function_preference_candidates(slot, "Impulszaehler")
            if meter == 1:
                references = parsed.applicable_function_references(slot, "Wmz")
                # The exact catalogue reuses static menu filtering, not values.
                # Returned mappings remain independent of other consumers.
                with patch.object(
                    catalog, "ordinal_options", side_effect=AssertionError("refilter")
                ):
                    repeated = parsed.function_preference_candidates(slot, "Wmz")
                    self.assertEqual(repeated, fields)
                    repeated.clear()
                    self.assertEqual(
                        parsed.function_preference_candidates(slot, "Wmz"), fields
                    )
                    repeated_refs = parsed.applicable_function_references(slot, "Wmz")
                    self.assertEqual(repeated_refs, references)
                    repeated_refs.clear()
                    self.assertEqual(
                        parsed.applicable_function_references(slot, "Wmz"), references
                    )
                    self.assertEqual(
                        parsed.function_preference_candidates(slot, "Impulszaehler"),
                        impulse,
                    )
                self.assertFalse(replace(parsed)._function_menu_layouts)
            # The original CSV menus have 18 persistent heat/volume fields
            # per HQM. The independent impulse status menu has five counters.
            # Exercise both selected-type inventories and their read predicates.
            periods = (
                "",
                "Heute",
                "Gestern",
                "Woche",
                "Vorwoche",
                "Monat",
                "Vormonat",
                "Jahr",
                "Vorjahr",
            )
            heat_history = {
                f"{slot}_{quantity}{period}_{unit}"
                for period in periods
                for quantity, unit in (("Wert", "Wh"), ("Volumen", "L"))
            }
            pulse_history = {
                f"{slot}_Impulszaehler_Zaehlerstand{period}"
                for period in ("", "Heute", "Woche", "Monat", "Jahr")
            }
            csv_history = {
                name
                for name, row in parsed.function_preference_fields[slot].items()
                if any(
                    ref.get("menu") == "Datenlogger_CSV_BX_Plus"
                    and ref.get("mask") == slot + "_Wmz_Vorhanden"
                    for ref in row.metadata["menu_refs"]
                )
            }
            self.assertEqual(csv_history, heat_history)
            self.assertTrue(heat_history <= fields.keys())
            self.assertTrue(pulse_history <= impulse.keys())
            self.assertFalse(heat_history & impulse.keys())
            self.assertFalse(pulse_history & fields.keys())
            for selected, history in ((1, heat_history), (2, pulse_history)):
                for name in history:
                    self.assertEqual(
                        bx_plus.bx_plus_reference_conditions(
                            slot, selected, name, catalog=parsed
                        ),
                        (),
                        name,
                    )
                    self.assertIsNone(
                        bx_plus.bx_plus_reference_conditions(
                            slot, 3 - selected, name, catalog=parsed
                        ),
                        name,
                    )
            parent = fields[slot + "_Durchfluss"]
            self.assertTrue(parent.metadata["compound_child_read_candidate"])
            for ordinal, suffix in enumerate(("LpMin", "GpMin")):
                selector, child = parsed.preference_variant(parent, ordinal)
                self.assertEqual((selector.name, selector.index), ("FlowSelector", 61))
                self.assertEqual(child.name, parent.name + "_" + suffix)
                self.assertEqual(child.index, 17348 + offset + ordinal)
                self.assertEqual(catalog.decoded_value(child, 123), 12.3)
            factor = fields[slot + "_AlternativAnzeigeFaktor"]
            self.assertEqual(catalog.decoded_value(factor, 5000000), 0.5)
            self.assertIsNone(catalog.decoded_value(factor, 0))
            self.assertIsNone(catalog.decoded_value(factor, 1000000001))
            self.assertEqual(
                catalog.decoded_value(fields[slot + "_FrostschutzArt"], 1),
                "Propylenglykol",
            )
            for suffix in (
                "OVolumenstromSensor",
                "OBezugsrelais1",
                "Durchfluss",
                "FrostschutzArt",
                "FrostschutzGehalt",
                "OAlternativAnzeige",
                "AlternativAnzeigeEinheit",
                "AlternativAnzeigeFaktor",
            ):
                name = slot + "_" + suffix
                self.assertNotIn(name, impulse)
                self.assertIsNotNone(
                    bx_plus.bx_plus_reference_conditions(slot, 1, name, catalog=parsed)
                )
        self.assertEqual(
            catalog.native_time_unit(parsed.by_name["SDKarte_Logging_Intervall"]), "s"
        )
        self.assertEqual(
            catalog.native_time_unit(parsed.by_name["Blockierschutz_tStartzeit"]), "min"
        )
        for slot in range(1, 17):
            self.assertEqual(
                catalog.native_time_unit(
                    parsed.by_name[f"Heizung_Wf{slot}_Zirkulation_dtLaufzeit"]
                ),
                "s",
            )
        for owner, count in (("Regler", 15), *((f"Modul{n}", 6) for n in range(1, 6))):
            for port in range(1, count + 1):
                prefix = f"{owner}_S{port}"
                for name, allowed in (
                    (f"Sensor_{prefix}_Type", ()),
                    (f"Sensor_{prefix}_Offset", (1, 2, 3)),
                    (f"SensorSchalter_{prefix}_Invertiert", (6,)),
                ):
                    definition = parsed.menu_preference_fields[name]
                    conditions = bx_plus.bx_plus_installation_preference_conditions(
                        parsed, definition
                    )
                    self.assertIsNotNone(conditions, name)
                    if allowed:
                        self.assertEqual(conditions[0].allowed, allowed)
                        self.assertEqual(
                            conditions[0].index,
                            parsed.by_name[f"Sensor_{prefix}_Type"].index,
                        )
                    else:
                        self.assertEqual(conditions, ())
        for port in (13, 14, 15):
            name = f"SensorVolumenstromImpuls_Regler_S{port}_VolumenProImpuls"
            self.assertEqual(
                bx_plus.bx_plus_installation_preference_conditions(
                    parsed, parsed.menu_preference_fields[name]
                )[0].allowed,
                (7,),
            )
        for port in (19, 20):
            name = f"SensorGrundfosDigital_Regler_S{port}_FlowRange"
            self.assertEqual(
                bx_plus.bx_plus_installation_preference_conditions(
                    parsed, parsed.menu_preference_fields[name]
                )[0].allowed,
                (1,),
            )
        self.assertIn("Blockierschutz_dtLaufzeit", parsed.controller_preference_fields)
        self.assertIn("Solar_Pendelpause", parsed.controller_preference_fields)
        switch_type = definitions["Sensor_Modul1_S3_Type"]
        self.assertEqual(switch_type.index, 956)
        self.assertEqual(catalog.ordinal_options(switch_type)[6], "Schalter")
        self.assertEqual(definitions["SensorSchalter_Modul1_S3_Wert"].index, 1435)
        self.assertIn(
            "SensorSchalterWert",
            definitions["SensorSchalter_Modul1_S3_Wert"].metadata["type_chain"],
        )
        self.assertEqual(definitions["SensorSchalter_Modul1_S3_Invertiert"].index, 1436)
        # Extract exact catalogue metadata for physical input/output candidates.
        # This is research evidence only, not a declared HTTP equivalence.
        candidates = [
            (
                row.name,
                row.index,
                row.metadata.get("rpt_storage"),
                row.type_id,
                row.metadata.get("storeFactor"),
            )
            for row in definitions.values()
            if re.fullmatch(
                r"Sensor_(?:Regler|Modul[12])_S[1-9X][0-9]?_Wert"
                r"|Relais_(?:Regler|Modul[12])_R[1-9]_"
                r"(?:Drehzahl|Status|Handbetrieb|ODrehzahl)",
                row.name,
            )
        ]
        print("RPT physical read candidates:", candidates, flush=True)
        # Examine the children of exact native input-value proxies rather than
        # guessing a temperature scalar from a sensor number. Report storage,
        # parent reference, type chain, bounds and scaling for review.
        input_parents = {row[0] for row in candidates if row[0].startswith("Sensor_")}
        input_children = [
            (
                row.name,
                row.index,
                row.metadata.get("rpt_storage"),
                row.excluded,
                row.metadata.get("compound_ref"),
                row.metadata.get("type_chain"),
                row.metadata.get("minimum"),
                row.metadata.get("maximum"),
                row.metadata.get("storeFactor"),
            )
            for row in definitions.values()
            if row.metadata.get("compound_ref") in input_parents
            or any(row.name.startswith(parent + "_") for parent in input_parents)
        ]
        print("RPT physical input children:", input_children, flush=True)
        for owner, base, count in (
            ("Regler", 225, 9),
            ("Modul1", 920, 6),
            ("Modul2", 1022, 6),
        ):
            for number in range(1, count + 1):
                for offset, suffix, kind in (
                    (0, "C", "TemperatureCelsiusSensor"),
                    (1, "F", "TemperatureFahrenheitSensor"),
                ):
                    parent = f"Sensor_{owner}_S{number}_Wert"
                    row = definitions[f"{parent}_{suffix}"]
                    self.assertEqual(row.index, base + 17 * (number - 1) + offset)
                    self.assertIsNone(row.excluded)
                    self.assertEqual(row.metadata["compound_ref"], parent)
                    self.assertEqual(row.metadata["rpt_storage"], "volatile")
                    self.assertEqual(row.metadata["storeFactor"], "0.1")
                    self.assertIn(kind, row.metadata["type_chain"])
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        controller = parameters.DeviceIdentity(0, 0x7112, "Controller", "fixture")
        inventory = {controller: []}
        for address in (0x6651, 0x6652, *range(0x7131, 0x7138)):
            inventory[parameters.DeviceIdentity(0, address, "Fixture", "fixture")] = []
        for address, count in ((0x7112, 9), (0x7E61, 6), (0x7E62, 6)):
            for number in range(count):
                endpoint = SimpleNamespace(
                    product_details={"serial": "fixture"},
                    bus_src="Controller" if address == 0x7112 else "Fixture",
                    unit="°C",
                )
                key = f"00_0010_{address:04X}_0100__{2 * number:03d}_2_0"
                candidates = parameters.telemetry_parameter_candidates(
                    key,
                    endpoint,
                    controller,
                    catalog.BX_PLUS_CHANGESET,
                    parsed,
                    inventory,
                )
                self.assertEqual(
                    [kind for kind, _ in candidates],
                    ["temperature_scalar", "temperature_proxy"],
                    key,
                )
                if address == 0x7112 and number == 8:
                    self.assertEqual(
                        candidates[0][1], (("Sensor_Regler_S13_Wert_C", 429),)
                    )
                    self.assertEqual(
                        candidates[1][1][-1], ("Sensor_Regler_S13_Wert", 428)
                    )
        endpoint = SimpleNamespace(
            product_details={"serial": "fixture"}, bus_src="Controller", unit="°C"
        )
        key = "00_0010_7112_0100__000_2_0"
        plan = parameters.temperature_read_plan
        capture = SimpleNamespace(
            status="complete",
            catalog=parsed,
            controller=controller,
            changeset=catalog.BX_PLUS_CHANGESET,
            results={
                "TemperatureHysteresisSelector": vbus.ParameterObservation(
                    60, 0, "read"
                ),
                "Sensor_Regler_S1_Wert_C": vbus.ParameterObservation(
                    None, None, "not_resolved"
                ),
                "Sensor_Regler_S1_Wert": vbus.ParameterObservation(224, 371, "read"),
                "Sensor_Regler_S1_MinimumWert": vbus.ParameterObservation(
                    231, 173, "read"
                ),
                "Sensor_Regler_S1_MinimumWert_C": vbus.ParameterObservation(
                    232, 173, "read"
                ),
            },
        )
        args = (key, endpoint, controller, catalog.BX_PLUS_CHANGESET, parsed, inventory)
        self.assertEqual(plan(*args)[0], "temperature_scalar")
        proxy = plan(*args, capture)
        self.assertEqual(
            proxy,
            (
                "temperature_proxy",
                (("TemperatureHysteresisSelector", 60), ("Sensor_Regler_S1_Wert", 224)),
            ),
        )
        decode = parameters.temperature_read_observation
        self.assertEqual(
            decode(proxy, capture.results, "°C"),
            ("Sensor_Regler_S1_Wert", 224, 37.1, "°C"),
        )
        capture.results["TemperatureHysteresisSelector"] = vbus.ParameterObservation(
            60, 1, "read"
        )
        self.assertEqual(
            decode(proxy, capture.results, "°C"),
            ("Sensor_Regler_S1_Wert", 224, 37.1, "°F"),
        )
        for raw in (8888, -8888, 9999, -9999):
            capture.results["Sensor_Regler_S1_Wert"] = vbus.ParameterObservation(
                224, raw, "read"
            )
            self.assertIsNone(decode(proxy, capture.results, "°C"))
        capture.results["Sensor_Regler_S1_Wert"] = vbus.ParameterObservation(
            224, None, "read_refused"
        )
        self.assertIsNone(decode(proxy, capture.results, "°C"))
        self.assertEqual(plan(*args, capture)[0], "temperature_scalar")
        for address in range(0x7131, 0x7138):
            for field, unit, expected in (
                ("000_4_0", "Wh", "energy_counter"),
                ("008_4_0", "Wh", "energy_counter"),
                ("012_4_0", "Wh", "energy_counter"),
                ("016_4_0", "l", "volume_counter"),
                ("004_4_0", "W", "power_scalar"),
            ):
                endpoint = SimpleNamespace(
                    product_details={"serial": "fixture"}, bus_src="Fixture", unit=unit
                )
                key = f"00_0010_{address:04X}_0100__{field}"
                candidates = parameters.telemetry_parameter_candidates(
                    key,
                    endpoint,
                    controller,
                    catalog.BX_PLUS_CHANGESET,
                    parsed,
                    inventory,
                )
                self.assertEqual([kind for kind, _ in candidates], [expected], key)
                self.assertEqual(
                    len(candidates[0][1]), 3 if expected == "energy_counter" else 2
                )
                plan = candidates[0]
                parts = plan[1]
                raw = [1, 123, 2] if expected == "energy_counter" else [1, 123]
                observed = {
                    name: vbus.ParameterObservation(index, value, "read")
                    for (name, index), value in zip(parts, raw, strict=True)
                }
                decoded = parameters.telemetry_read_observation(
                    plan, observed, unit, parsed
                )
                expected_value = 2000000123 if expected == "energy_counter" else 123
                self.assertIsNotNone(decoded, (key, plan))
                self.assertEqual(decoded[2], expected_value, (key, plan))
                guards = parameters.telemetry_read_guards((plan,))
                self.assertEqual(guards[parts[0][0]], {name for name, _ in parts[1:]})
                if expected == "energy_counter":
                    self.assertEqual(guards[parts[2][0]], {parts[1][0]})
                observed[parts[0][0]] = vbus.ParameterObservation(
                    parts[0][1], 0, "read"
                )
                self.assertIsNone(
                    parameters.telemetry_read_observation(plan, observed, unit, parsed)
                )
                observed[parts[0][0]] = vbus.ParameterObservation(
                    parts[0][1], 1, "read"
                )
                observed[parts[-1][0]] = vbus.ParameterObservation(
                    parts[-1][1], None, "read_refused"
                )
                self.assertIsNone(
                    parameters.telemetry_read_observation(plan, observed, unit, parsed)
                )
                self.assertEqual(
                    parameters.telemetry_parameter_candidates(
                        key, endpoint, controller, catalog.BX_PLUS_CHANGESET, parsed, {}
                    ),
                    (),
                )
        # All review-only references must exist at their exact pinned
        # indices, but may not be selected by the active read planner.
        for address, field, unit, expected in ((0x7112, "038_2_0", "bar", (722, 711)),):
            if 0x7121 <= address <= 0x7127:
                inventory[
                    parameters.DeviceIdentity(0, address, "Fixture", "fixture")
                ] = []
            endpoint = SimpleNamespace(
                product_details={"serial": "fixture"},
                bus_src="Controller" if address == 0x7112 else "Fixture",
                unit=unit,
            )
            key = f"00_0010_{address:04X}_0100__{field}"
            args = (
                key,
                endpoint,
                controller,
                catalog.BX_PLUS_CHANGESET,
                parsed,
                inventory,
            )
            candidates = parameters.telemetry_parameter_candidates(*args)
            self.assertEqual(
                tuple(index for _, ((_, index),) in candidates), expected, key
            )
            self.assertTrue(all(kind == "review_only" for kind, _ in candidates))
            self.assertIsNone(parameters.telemetry_read_plan(*args))
        self.assertEqual(
            Counter(row.metadata["rpt_storage"] for row in definitions.values()),
            {
                "preferences": 7492,
                "volatile": 3123,
                "abstract": 2438,
                "struct": 1915,
                "persistent": 712,
            },
        )
        # Independent MX 2xx optimizer and BX Plus SET evidence agree on
        # the 51 x 9 timer layout. Verify the exact pinned RPT independently.
        for slot in range(51):
            prefix = f"Wsu{slot}"
            base = 18401 + 13 * slot
            for suffix, offset, kind in (
                ("_Belegt", 0, "Boolean"),
                ("_Schaltuhr_Woche_Initialisiert", 4, "Boolean"),
                *(
                    (f"_Schaltuhr_Woche_Tag{day}_Daten", 5 + i, "Blob")
                    for i, day in enumerate(("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"))
                ),
            ):
                row = definitions[prefix + suffix]
                self.assertEqual(row.index, base + offset)
                self.assertIn(kind, row.metadata["type_chain"])
                if kind == "Blob":
                    self.assertEqual(row.metadata["size_bytes"], 12)
                    self.assertEqual(row.metadata["rpt_storage"], "preferences")
                self.assertIsNone(row.excluded)
        # Corroborate the generic Solar function instance selector separately
        # from its type-specific storage. No ordinal-to-instance assumption.
        for slot in range(1, 17):
            prefix = f"Solar_Wf{slot}"
            self.assertEqual(
                definitions[prefix + "_Type"].index, 4409 + (slot - 1) * 120
            )
            self.assertEqual(definitions[prefix + "_Nr"].index, 4410 + (slot - 1) * 120)
        # Dedicated native families are separate from generic Solar_Wf Type.
        capture = discovery.ConfigurationCapture(
            parsed, SimpleNamespace(address=0x7112)
        )
        self.assertEqual(len(capture.packed_days), 357)
        for name in capture.packed_days:
            self.assertEqual(
                capture.weekly_day_shape(definitions[name]),
                (12, "rpt_declared"),
            )
        slots, members = capture.function_slots
        dedicated = {
            name
            for name, (_, family, _) in slots.items()
            if family == "solar_dedicated"
        }
        self.assertEqual(len(dedicated), 18)
        self.assertIn("Solar_Wf5_ExtWT", dedicated)
        self.assertIn("Solar_Wf1_DrainBack", dedicated)
        self.assertIn(
            definitions["Solar_Wf1_ExtWT_Relais1_Nr"], members["Solar_Wf1_ExtWT"]
        )
        self.assertNotIn(
            definitions["Solar_Wf1_ExtWT_Relais1_Nr"], members["Solar_Wf1"]
        )
        # Corroborate the production write contracts against the exact RPT,
        # not the earlier optimizer indices.
        configuration = importlib.import_module(f"{PACKAGE}.configuration")
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        profile = parameters.PROFILES[0]
        # Measure the actual pinned firmware contract set, not a synthetic
        # subset. The regression is deterministic: warm calls must not bind.
        start = perf_counter()
        bound = profile.settings_for(catalog.BX_PLUS_CHANGESET, parsed)
        cold = perf_counter() - start
        start = perf_counter()
        with patch.object(
            parameters, "bind_setting", wraps=parameters.bind_setting
        ) as bind:
            for _ in range(20):
                self.assertIs(
                    profile.settings_for(catalog.BX_PLUS_CHANGESET, parsed), bound
                )
            bind.assert_not_called()
        warm = (perf_counter() - start) / 20
        print(
            f"PROFILE_BINDING contracts={len(bound)} cold={cold:.6f}s "
            f"warm_mean={warm:.6f}s",
            flush=True,
        )
        # The independent HA peer must match the actual vendor catalogue,
        # not just its own fixture maps or the integration's assumptions.
        peer = importlib.import_module("qualify_ha")
        room = "Heizung_Heizkreis1_Raumthermostat1_TRaum"
        for suffix, fahrenheit, low, high, step in (
            ("_C", False, 100, 300, 10),
            ("_F", True, 500, 860, 20),
        ):
            definition = definitions[room + suffix]
            for raw in range(low, high + 1, step):
                self.assertEqual(
                    catalog.encode_numeric_value(definition, Decimal(raw) / 10),
                    peer.validate_room_setpoint(raw, fahrenheit),
                )
        for group in (
            peer.CONFIG_SELECTORS,
            peer.CONFIG_SETTINGS,
            peer.TIMER_VALUES,
            peer.COMPOUND_ALIASES,
            peer.TEMPERATURE_ALIASES,
        ):
            for name, row in group.items():
                self.assertIn(name, definitions)
                self.assertEqual(definitions[name].index, row[0], name)
        for setting in profile.settings:
            with self.subTest(contract=setting.name, unit=setting.unit):
                compiled = configuration.bind_setting(setting, parsed.by_name)
                self.assertIn(compiled, bound)
                self.assertEqual(compiled.name, setting.name)
                self.assertEqual(compiled.expected, setting.expected)
        options = bx_plus.BX_PLUS_PROGRAM_OPTIONS
        self.assertEqual(len({setting.name for setting in options}), 51)
        for setting in options:
            target = definitions[setting.name]
            self.assertEqual(target.metadata["rpt_storage"], "preferences")
            self.assertTrue(target.metadata["menu_refs"])
            self.assertEqual(target.index, setting.index)
            self.assertTrue(setting.save)
            if setting.kind == "switch":
                self.assertIn("Boolean", target.metadata["type_chain"])
                self.assertTrue(
                    any(
                        "BooleanNop" in ref.get("mask", "")
                        for ref in target.metadata["menu_refs"]
                    )
                )
            else:
                self.assertEqual(setting.kind, "select")
                self.assertEqual(
                    catalog.ordinal_options(target), {0: "Tag", 1: "TagNacht"}
                )
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
            for rule in setting.requested_conditions:
                for dependency in rule.alternatives:
                    self.assertEqual(
                        definitions[dependency.name].index, dependency.index
                    )
        thermal = bx_plus.BX_PLUS_THERMAL_OPTIONS
        self.assertEqual(len({setting.name for setting in thermal}), 80)
        self.assertEqual(len(thermal), 160)
        for setting in thermal:
            target = definitions[setting.name]
            self.assertEqual(target.index, setting.index)
            self.assertEqual(target.metadata["rpt_storage"], "preferences")
            self.assertIn("Boolean", target.metadata["type_chain"])
            self.assertTrue(
                any(
                    "BooleanNop" in ref.get("mask", "")
                    for ref in target.metadata["menu_refs"]
                )
            )
            self.assertTrue(setting.save)
            self.assertEqual(setting.kind, "switch")
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
        timers = bx_plus.BX_PLUS_WEEKLY_TIMER_OPTIONS
        self.assertEqual(len({setting.name for setting in timers}), 74)
        self.assertEqual(len(timers), 106)
        for setting in timers:
            target = definitions[setting.name]
            reference = setting.timer_reference
            self.assertEqual(target.index, setting.index)
            self.assertIn("Boolean", target.metadata["type_chain"])
            self.assertEqual(target.metadata["rpt_storage"], "preferences")
            self.assertIn(
                "WochenschaltuhrNr", definitions[reference.name].metadata["type_chain"]
            )
            self.assertTrue(
                any(
                    ref.get("extraRef") == reference.name
                    for ref in target.metadata["menu_refs"]
                )
            )
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
        for slot in range(1, 51):
            allocation, days = configuration.WeeklyProgram.layout(slot)
            for name, index in {**allocation, **days}.items():
                self.assertEqual(definitions[name].index, index)
            for name in days:
                self.assertEqual(definitions[name].metadata["size_bytes"], 12)
                self.assertIn("Blob", definitions[name].metadata["type_chain"])
        coordination = bx_plus.BX_PLUS_COORDINATION_OPTIONS
        self.assertEqual(len({setting.name for setting in coordination}), 170)
        for setting in coordination:
            target = definitions[setting.name]
            self.assertEqual(target.index, setting.index)
            self.assertTrue(target.metadata["menu_refs"])
            self.assertTrue(setting.save)
            if setting.kind == "switch":
                self.assertEqual(target.metadata["rpt_storage"], "preferences")
                self.assertIn("Boolean", target.metadata["type_chain"])
            else:
                self.assertEqual(setting.kind, "number")
                self.assertTrue(target.metadata["compound_parent_read_candidate"])
                self.assertIn("FlowProxy", target.metadata["type_chain"])
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
        modes = bx_plus.BX_PLUS_OPERATING_MODE_OPTIONS
        self.assertEqual(len({setting.name for setting in modes}), 65)
        self.assertEqual(len(modes), 91)
        for setting in modes:
            target = definitions[setting.name]
            self.assertEqual(target.index, setting.index)
            self.assertEqual(target.metadata["rpt_storage"], "preferences")
            self.assertTrue(target.metadata["menu_refs"])
            self.assertTrue(setting.save)
            if setting.kind == "select":
                self.assertEqual(
                    set(catalog.ordinal_options(target)),
                    {raw for _, raw in setting.options},
                )
            else:
                self.assertIn("Boolean", target.metadata["type_chain"])
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
        room_controls = bx_plus.BX_PLUS_ROOM_THERMAL_CONTROLS
        self.assertEqual(len({setting.name for setting in room_controls}), 85)
        self.assertEqual(len(room_controls), 117)
        for setting in room_controls:
            target = definitions[setting.name]
            self.assertEqual(target.index, setting.index)
            self.assertTrue(target.metadata["menu_refs"])
            self.assertTrue(setting.save)
            if setting.kind == "select":
                self.assertEqual(
                    set(catalog.ordinal_options(target)),
                    set(setting.native_options or dict(setting.options).values()),
                )
            elif setting.kind == "switch":
                self.assertIn("Boolean", target.metadata["type_chain"])
            else:
                self.assertEqual(setting.kind, "number")
                self.assertTrue(target.metadata["compound_parent_read_candidate"])
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
        activity = bx_plus.BX_PLUS_ACTIVITY_SETTINGS
        self.assertEqual(len({setting.name for setting in activity}), 83)
        self.assertEqual(len(activity), 250)
        for setting in activity:
            target = definitions[setting.name]
            self.assertEqual(target.index, setting.index)
            self.assertEqual(target.metadata["rpt_storage"], "preferences")
            self.assertIn("ActivityMode", target.metadata["type_chain"])
            self.assertEqual(set(catalog.ordinal_options(target)), {0, 1, 2})
            self.assertTrue(target.metadata["menu_refs"])
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
        for slot in range(1, 17):
            root = f"Heizung_Wf{slot}"
            variant = definitions[root + "_Zirkulation_Variante"]
            self.assertEqual(
                [item.get("id") for item in variant.metadata["value_text"]],
                [
                    "Thermisch",
                    "Schaltuhr",
                    "ThermischUndUhr",
                    "Anforderung",
                    "AnforderungUndUhr",
                ],
            )
            self.assertTrue(
                all(
                    item.get("value") is None for item in variant.metadata["value_text"]
                )
            )
            self.assertEqual(variant.index, 11405 + (slot - 1) * 151)
            setting = next(
                s
                for s in activity
                if s.name == root + "_Aktiviert_Modus"
                and s.installed_by.allowed == (4,)
            )
            self.assertEqual(setting.dependencies[0].allowed, tuple(range(5)))
            self.assertEqual(
                {ref.name for ref in setting.weekly_references(1)},
                {root + "_SchaltuhrNr"},
            )
        # The complete real menu and the independent archive peer's declared
        # workload must never trade fewer grants for more planned scalar reads.
        # The remainder of the native I/O verification still occurs on the wire.
        for rows, require_reduction in (
            (tuple(row for row in bound if row.weekly_slot is None), False),
            (
                tuple(
                    row
                    for row in bound
                    if row.weekly_slot is None
                    and row.name in peer.qualification_fixture_names()
                ),
                True,
            ),
        ):
            original = list(parameters._native_setting_batches(rows, profile.address))
            current = list(parameters.setting_batches(rows, profile.address))
            self.assertEqual(
                Counter(id(row) for row in rows),
                Counter(id(row) for batch in current for row in batch),
            )
            before = sum(
                len({name for row in batch for name in row.expected})
                for batch in original
            )
            after = sum(
                len({name for row in batch for name in row.expected})
                for batch in current
            )
            self.assertLessEqual(len(current), len(original))
            self.assertLessEqual(after, before)
            if require_reduction:
                self.assertLess(len(current), len(original))
                self.assertLess(after, before)
        self.assertEqual(len(bound), len(profile.settings) + 350)
        self.assertEqual(len([s for s in bound if s.weekly_slot is not None]), 350)
        bound_names = {setting.name for setting in bound}
        menu_preferences = {
            name
            for name, row in definitions.items()
            if row.metadata.get("menu_refs")
            and (not row.excluded or row.metadata.get("compound_parent_read_candidate"))
            and (
                row.metadata.get("rpt_storage") in ("preferences", "persistent")
                or row.metadata.get("compound_parent_read_candidate")
            )
            and not row.metadata.get("compound_ref")
        }
        self.assertIn("Heizung_Heizkreis1_Heizsystem_Gerade_TAussen1", menu_preferences)
        self.assertIn("Heizung_Heizkreis1_Mischer_dTEin", menu_preferences)
        flow = {
            f"Anlage_Wf{slot}_Funktionsblock_Volumenstrom{suffix}"
            for slot in range(1, 17)
            for suffix in ("Ein", "Aus")
        }
        self.assertTrue(flow <= menu_preferences)
        self.assertTrue(flow <= bound_names)
        self.assertEqual(
            len({s.name for s in bound if s.name.endswith("_OFeststoffkesselAus")}), 23
        )
        self.assertEqual(
            len(
                {
                    s.name
                    for s in bound
                    if s.name.endswith("_RLBeimischung_OHeizkreisIntern")
                }
            ),
            16,
        )
        unbound = menu_preferences - bound_names
        families = Counter(re.sub(r"(?<=\D)\d+", "X", name) for name in unbound)
        print(
            "Exact menu review surface:",
            len(menu_preferences),
            "menu preferences/proxies;",
            len(menu_preferences & bound_names),
            "bound;",
            len(unbound),
            "without typed contracts;",
            len(families),
            "normalized families",
        )
        print("Unbound native menu families:", sorted(families.items()))
        # Every remaining preference is explicitly accounted for, including
        # open reviews. A read-only scope reason is not a native access bit.
        reasons = Counter(bx_plus.native_menu_review_reason(name) for name in unbound)
        self.assertEqual(sum(reasons.values()), len(unbound))
        print("Native menu review categories:", sorted(reasons.items()))
        pending = Counter(
            re.sub(r"(?<=\D)\d+", "X", name)
            for name in unbound
            if bx_plus.native_menu_review_reason(name)
            in (
                "program_option_review_required",
                "native_registration_transition_unverified",
                "native_deallocation_preservation_unverified",
                "native_operating_contract_unverified",
                "hydraulic_applicability_review_required",
                "manual_override_contract_unverified",
            )
        )
        print("Pending semantic menu review:", sorted(pending.items()))
        self.assertFalse(pending, "Unresolved native operational menu contracts")
        for slot in range(1, 17):
            prefix = f"Anlage_Wf{slot}"
            self.assertEqual(
                catalog.ordinal_options(definitions[prefix + "_Type"])[11],
                "RLBeimischung",
            )
            for suffix in ("dTEin", "dTAus"):
                target = definitions[f"{prefix}_RLBeimischung_{suffix}"]
                self.assertTrue(
                    any(
                        ref.get("menu") == f"{prefix}_RLBeimischung"
                        for ref in target.metadata["menu_refs"]
                    )
                )
                self.assertEqual(target.storage, "abstract")
        self.assertEqual(
            catalog.ordinal_options(definitions["Solar_Beladungstyp"]),
            {0: "Pendelladung", 1: "SukzessiveLadung"},
        )
        for circuit in range(1, 8):
            root = f"Heizung_Heizkreis{circuit}"
            target = definitions[root + "_Betriebsart"]
            self.assertEqual(
                catalog.ordinal_options(target),
                {
                    0: "Automatik",
                    1: "Tag",
                    2: "Nacht",
                    3: "Sommer",
                    4: "Urlaub",
                    5: "Aus",
                },
            )
            self.assertEqual(target.storage, "unspecified")
            self.assertEqual(definitions[root + "_Betriebsstatus"].storage, "volatile")
            self.assertTrue(
                any(
                    ref.get("menu") == f"Status_{root}"
                    for ref in target.metadata["menu_refs"]
                )
            )
            self.assertFalse(any(s.name == root + "_Betriebsstatus" for s in bound))
        # All linked status menus refer to the same master preference.
        master = definitions["Heizung_Heizkreis1_Betriebsart"]
        self.assertTrue(
            {f"Status_Heizung_Heizkreis{n}" for n in range(1, 8)}.issubset(
                {ref.get("menu") for ref in master.metadata["menu_refs"]}
            )
        )
        solar_optional = bx_plus.BX_PLUS_SOLAR_DEDICATED_SETTINGS
        self.assertEqual(len({s.name for s in solar_optional}), 52)
        for setting in solar_optional:
            target = definitions[setting.name]
            self.assertTrue(target.metadata["menu_refs"])
            self.assertEqual(
                definitions[setting.installed_by.name].index,
                setting.installed_by.index,
            )
            self.assertTrue(
                {"SensorNr", "SensorEinstrahlungNr", "InstanzMaske"}.intersection(
                    definitions[setting.installed_by.name].metadata["type_chain"]
                )
            )
            for dependency in setting.dependencies:
                if dependency.name.endswith("_KollektorMaske"):
                    self.assertIn(
                        "InstanzMaske",
                        definitions[dependency.name].metadata["type_chain"],
                    )
                if dependency.name.startswith("Solar_Kol"):
                    self.assertEqual(definitions[dependency.name].storage, "volatile")
        pulse = next(
            setting for setting in bound if setting.name == "Solar_Losreissimpuls"
        )
        self.assertEqual(pulse.index, 3438)
        self.assertEqual(pulse.limits, ("10", "300", "1", "1"))
        self.assertEqual(pulse.unit, "s")
        self.assertEqual(pulse.encode(25), 25)
        self.assertEqual(pulse.decode(300), 300)
        self.assertEqual(definitions[pulse.name].metadata["rpt_storage"], "preferences")
        self.assertIn(
            {"mask": "UserLevel_EL2", "menu": "Solar_Experte", "menu_type": None},
            definitions[pulse.name].metadata["menu_refs"],
        )
        for setting in bx_plus.BX_PLUS_SOLAR_LOADING_LOGIC_SETTINGS:
            target = definitions[setting.name]
            self.assertTrue(target.metadata["menu_refs"])
            if setting.kind == "switch":
                self.assertEqual(target.storage, "unspecified")
                self.assertIn("Boolean", target.metadata["type_chain"])
                self.assertTrue(
                    any(
                        ref.get("menu") == "Solar_Grundeinstellungen_Ladelogik"
                        for ref in target.metadata["menu_refs"]
                    )
                )
            elif setting.name == "Solar_Spreizladung_dTDifferenz":
                self.assertEqual(target.storage, "abstract")
                capability = definitions["Solar_ParallelbeladungMoeglich"]
                self.assertEqual(capability.index, 3439)
                self.assertEqual(capability.storage, "volatile")
                self.assertIn("Boolean", capability.metadata["type_chain"])
                self.assertTrue(
                    any(
                        "Solar_ParallelbeladungMoeglich" in ref.get("mask", "")
                        for ref in definitions["Solar_OSpreizladung"].metadata[
                            "menu_refs"
                        ]
                    )
                )
            else:
                self.assertEqual(target.metadata["unit"].strip(), setting.unit)
                self.assertEqual(target.storage, "unspecified")
        for setting in bx_plus.BX_PLUS_SETTINGS:
            definition = definitions[setting.name]
            self.assertEqual(definition.index, setting.index)
            self.assertIsNone(definition.excluded)
            self.assertEqual(definition.storage, "unspecified")
            self.assertTrue(
                any(
                    ref.get("menu") == "Grundeinstellungen"
                    for ref in definition.metadata["menu_refs"]
                )
            )
            self.assertFalse(definition.metadata.get("compound_ref"))
            self.assertFalse(definition.metadata.get("selector_ref"))
            if setting.kind == "switch":
                self.assertIn("Boolean", definition.metadata["type_chain"])
            else:
                labels = [item["label"] for item in definition.metadata["value_text"]]
                self.assertEqual(len(labels), len(setting.options))
                self.assertEqual([raw for _, raw in setting.options], [0, 1])
        for setting in bx_plus.BX_PLUS_LOGGING_SETTINGS:
            target = definitions[setting.name]
            self.assertEqual(target.storage, "unspecified")
            self.assertTrue(
                any(
                    ref.get("menu") == "SDKarte"
                    and "SDKarte_Status_KarteVorhanden" in ref.get("mask", "")
                    and "SDKarte_Status_KarteNichtVoll" in ref.get("mask", "")
                    for ref in target.metadata["menu_refs"]
                )
            )
            if setting.kind == "number":
                self.assertEqual(target.metadata["minimum"], "1")
                self.assertEqual(target.metadata["maximum"], "1200")
                self.assertEqual(target.metadata["quant_step"], "1")
            else:
                self.assertEqual(
                    catalog.ordinal_options(target), {0: "Linear", 1: "Zyklisch"}
                )
        # Every generated mixer slot must match the exact firmware layout,
        # documented setting and ordinal semantics. The live Type and
        # ActivityMode checks still gate every native action.
        self.assertEqual(len(bx_plus.BX_PLUS_DIFFERENTIAL_SETTINGS), 352)
        for setting in bx_plus.BX_PLUS_DIFFERENTIAL_SETTINGS:
            parent = definitions[setting.name]
            self.assertEqual(parent.index, setting.index)
            self.assertEqual(parent.storage, "abstract")
            self.assertTrue(parent.metadata["compound_parent_read_candidate"])
            self.assertEqual(
                parent.metadata["selector_ref"], "TemperatureHysteresisSelector"
            )
            selector = definitions[setting.installed_by.name]
            self.assertEqual(selector.index, setting.installed_by.index)
            self.assertEqual(
                selector.metadata["value_text"][setting.installed_by.allowed[0]]["id"],
                setting.name.split("_")[2],
            )
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
            for name, _, alias, _ in setting.compound_mirrors:
                child = definitions[alias]
                self.assertEqual(child.metadata["compound_ref"], name)
                if name == setting.name:
                    self.assertEqual(
                        catalog.numeric_encoding(child),
                        tuple(Decimal(v) for v in setting.limits),
                    )
        comfort = bx_plus.BX_PLUS_HEATING_COMFORT_SETTINGS
        self.assertEqual(len(comfort), 288)
        self.assertEqual(len([s for s in comfort if s.kind == "select"]), 7)
        self.assertEqual(
            len(
                {
                    s.name
                    for s in comfort
                    if "SommerTag" in s.name or "SommerNacht" in s.name
                }
            ),
            28,
        )
        self.assertEqual(
            len({s.name for s in comfort if s.name.endswith("_dTAbsenkung")}), 35
        )
        vacation = next(s for s in bound if s.name == "Urlaubsfunktion_Tage")
        self.assertEqual(vacation.limits, ("0", "200", "1", "1"))
        self.assertEqual(
            vacation.expected,
            {"Urlaubsfunktion_Tage": 19063, "InbetriebnahmeAbgeschlossen": 68},
        )
        for setting in (s for s in comfort if s.compound_mirrors):
            parent = definitions[setting.name]
            self.assertEqual(parent.index, setting.index)
            self.assertTrue(parent.metadata["compound_parent_read_candidate"])
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
            for name, _, alias, _ in setting.compound_mirrors:
                child = definitions[alias]
                self.assertEqual(child.metadata["compound_ref"], name)
                self.assertEqual(
                    catalog.numeric_encoding(child),
                    tuple(Decimal(v) for v in setting.limits),
                )
        self.assertEqual(len(bx_plus.BX_PLUS_LOADING_SETTINGS), 128)
        for setting in bx_plus.BX_PLUS_LOADING_SETTINGS:
            parent = definitions[setting.name]
            self.assertEqual(parent.index, setting.index)
            self.assertTrue(parent.metadata["compound_parent_read_candidate"])
            selector = definitions[setting.installed_by.name]
            self.assertEqual(
                selector.metadata["value_text"][setting.installed_by.allowed[0]]["id"],
                setting.name.split("_")[2],
            )
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
            for name, _, alias, _ in setting.compound_mirrors:
                child = definitions[alias]
                self.assertEqual(child.metadata["compound_ref"], name)
                limits = (
                    setting.limits
                    if name == setting.name
                    else dict(setting.peer_limits)[name]
                )
                self.assertEqual(
                    catalog.numeric_encoding(child),
                    tuple(Decimal(v) for v in limits),
                )
        self.assertEqual(len(bx_plus.BX_PLUS_THERMOSTAT_SETTINGS), 128)
        for setting in bx_plus.BX_PLUS_THERMOSTAT_SETTINGS:
            parent = definitions[setting.name]
            self.assertEqual(parent.index, setting.index)
            self.assertTrue(parent.metadata["compound_parent_read_candidate"])
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
            for name, _, alias, _ in setting.compound_mirrors:
                self.assertEqual(definitions[alias].metadata["compound_ref"], name)
                if name == setting.name:
                    self.assertEqual(
                        catalog.numeric_encoding(definitions[alias]),
                        tuple(Decimal(v) for v in setting.limits),
                    )
        self.assertEqual(len(bx_plus.BX_PLUS_REFERENCE_SETTINGS), 64)
        for setting in bx_plus.BX_PLUS_REFERENCE_SETTINGS:
            self.assertIn(setting.name, bound_names)
            target = definitions[setting.name]
            self.assertEqual(target.index, setting.index)
            self.assertTrue(target.metadata["menu_refs"])
            self.assertEqual(target.metadata["rpt_storage"], "preferences")
            if setting.kind == "select":
                self.assertEqual(set(catalog.ordinal_options(target)), {0, 1, 2, 3})
            else:
                self.assertIn("Boolean", target.metadata["type_chain"])
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
        self.assertEqual(len(bx_plus.BX_PLUS_TIMING_SETTINGS), 160)
        for setting in bx_plus.BX_PLUS_TIMING_SETTINGS:
            target = definitions[setting.name]
            self.assertEqual(target.index, setting.index)
            self.assertIsNone(target.excluded)
            self.assertEqual(target.storage, "unspecified")
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
            self.assertTrue(target.metadata["menu_refs"])
            if setting.kind == "switch":
                self.assertIn("Boolean", target.metadata["type_chain"])
                self.assertTrue(
                    any(
                        ref.get("menu") == setting.name.rsplit("_", 1)[0]
                        and "BooleanNop" in ref.get("mask", "")
                        for ref in target.metadata["menu_refs"]
                    )
                )
            elif setting.name.endswith("_Funktionsblock_dtMindestausschaltzeit"):
                self.assertEqual(target.metadata["minimum"], "1")
                self.assertEqual(target.metadata["maximum"], "1439")
                self.assertEqual(target.metadata["quant"], "1")
                self.assertEqual(target.metadata["quant_step"], "1")
            elif "Time" in target.metadata["type_chain"]:
                self.assertEqual(target.metadata["minimum"], "1:00")
                self.assertEqual(target.metadata["maximum"], "15:00")
                self.assertEqual(target.metadata["quant"], "00:15")
            else:
                self.assertEqual(
                    Decimal(target.metadata["minimum"]), Decimal(setting.limits[0])
                )
                self.assertEqual(
                    Decimal(target.metadata["maximum"]), Decimal(setting.limits[1])
                )
                self.assertEqual(target.metadata["unit"].strip(), setting.unit)
        self.assertEqual(len(bx_plus.BX_PLUS_MIXER_SETTINGS), 16)
        for setting in bx_plus.BX_PLUS_MIXER_SETTINGS:
            target = definitions[setting.name]
            self.assertEqual(target.index, setting.index)
            self.assertIsNone(target.excluded)
            self.assertEqual(target.storage, "unspecified")
            self.assertIn("Number", target.metadata["type_chain"])
            self.assertEqual(target.metadata["minimum"], "1")
            self.assertEqual(target.metadata["maximum"], "20")
            self.assertEqual(target.metadata["unit"].strip(), "s")
            self.assertFalse(target.metadata.get("compound_ref"))
            self.assertFalse(target.metadata.get("selector_ref"))
            self.assertTrue(
                any(
                    ref["menu"] == setting.name.removesuffix("_dtIntervall")
                    and not ref.get("mask")
                    for ref in target.metadata["menu_refs"]
                )
            )
            selector = definitions[setting.installed_by.name]
            self.assertEqual(selector.index, setting.installed_by.index)
            self.assertEqual(selector.metadata["value_text"][2]["id"], "Mischer")
            activity = definitions[setting.dependencies[0].name]
            self.assertEqual(activity.index, setting.dependencies[0].index)
            self.assertEqual(activity.metadata["value_text"][1]["label"], "Aktiviert")
        self.assertEqual(len(bx_plus.BX_PLUS_HQM_SETTINGS), 21)
        for setting in bx_plus.BX_PLUS_HQM_SETTINGS:
            self.assertEqual(
                setting.owner_address, 0x7130 + int(setting.name.split("_")[0][3:])
            )
            target = definitions[setting.name]
            self.assertEqual(target.index, setting.index)
            self.assertIsNone(target.excluded)
            self.assertEqual(target.storage, "unspecified")
            self.assertTrue(target.metadata["menu_refs"])
            self.assertFalse(target.metadata.get("compound_ref"))
            self.assertFalse(target.metadata.get("selector_ref"))
            selector = definitions[setting.installed_by.name]
            self.assertEqual(selector.index, setting.installed_by.index)
            self.assertEqual(selector.metadata["value_text"][1]["id"], "Wmz")
            for dependency in setting.dependencies:
                self.assertEqual(definitions[dependency.name].index, dependency.index)
            if setting.kind == "switch":
                self.assertIn("Boolean", target.metadata["type_chain"])
            elif setting.kind == "select":
                self.assertEqual(
                    [item["id"] for item in target.metadata["value_text"]],
                    ["CO2", "Oel", "Gas", "Kohle"],
                )
            else:
                self.assertEqual(target.metadata["minimum"], "0.0000001")
                self.assertEqual(target.metadata["maximum"], "100")
                self.assertEqual(target.metadata["storeFactor"], "0.0000001")
                self.assertEqual(target.metadata["displayFactor"], "0.0000001")
                self.assertEqual(target.metadata["quant"], "1")
                self.assertEqual(setting.encode(0.5000001), 5000001)
        self.assertEqual(len(bx_plus.BX_PLUS_HEATING_SETTINGS), 7)
        for setting in bx_plus.BX_PLUS_HEATING_SETTINGS:
            target = definitions[setting.name]
            self.assertEqual(target.index, setting.index)
            self.assertIsNone(target.excluded)
            self.assertEqual(target.storage, "unspecified")
            self.assertIn("Number", target.metadata["type_chain"])
            self.assertEqual(target.metadata["minimum"], "0.3")
            self.assertEqual(target.metadata["maximum"], "3")
            self.assertEqual(target.metadata["quant"], "0.1")
            self.assertEqual(target.metadata["storeFactor"], "0.1")
            self.assertEqual(target.metadata["displayFactor"], "0.1")
            self.assertEqual(
                {ref["mask"] for ref in target.metadata["menu_refs"]},
                {
                    setting.name.replace("Heizkurve", "Heizsystem_Kennlinie"),
                    setting.name.replace("Heizkurve", "Heizsystem_Raumeinfluss"),
                },
            )
            selector = definitions[setting.installed_by.name]
            self.assertEqual(selector.index, setting.installed_by.index)
            self.assertEqual(selector.metadata["value_text"][1]["id"], "Intern")
            for dependency in setting.dependencies:
                self.assertEqual(definitions[dependency.name].index, dependency.index)
            modes = definitions[setting.dependencies[1].name].metadata["value_text"]
            self.assertEqual(
                [modes[i]["id"] for i in (1, 5)], ["Kennlinie", "Raumeinfluss"]
            )
        self.assertEqual(len(bx_plus.BX_PLUS_ADDITIONAL_OPERATING_SETTINGS), 435)
        self.assertEqual(len(bx_plus.BX_PLUS_HEATING_OPERATING_SETTINGS), 373)
        for setting in bx_plus.BX_PLUS_HEATING_OPERATING_SETTINGS:
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
            if setting.name.endswith("TVorlaufVorgabe"):
                self.assertTrue(
                    definitions[setting.name].metadata["compound_parent_read_candidate"]
                )
                self.assertEqual(
                    {peer.operation for peer in setting.relative_constraints},
                    {"ge", "le"},
                )
                self.assertTrue(
                    any(
                        ref.get("mask", "").endswith("_Heizsystem_Konstant")
                        for ref in definitions[setting.name].metadata["menu_refs"]
                    )
                )
        self.assertEqual(len(bx_plus.BX_PLUS_SOLAR_STORE_SETTINGS), 84)
        self.assertEqual(len(bx_plus.BX_PLUS_SOLAR_COLLECTOR_SETTINGS), 6)
        for setting in bx_plus.BX_PLUS_ADDITIONAL_OPERATING_SETTINGS:
            if setting.name.startswith("Anlage_WTUmwaelzpumpe_"):
                self.assertEqual(
                    setting.installed_by.name, "Anlage_WTUmwaelzpumpe_Relais_Nr"
                )
                continue
            selector = definitions[setting.installed_by.name]
            self.assertEqual(
                selector.metadata["value_text"][setting.installed_by.allowed[0]]["id"],
                setting.name.split("_")[2],
            )
        for setting in bx_plus.BX_PLUS_SOLAR_STORE_SETTINGS:
            # Topology evidence must be volatile native references, not
            # persistent configuration defaults or a guessed SystemId.
            for ref in (setting.installed_by, *setting.dependencies[:2]):
                definition = definitions[ref.name]
                self.assertEqual(definition.index, ref.index)
                self.assertEqual(definition.storage, "volatile")
                self.assertTrue(
                    {"SensorNr", "AktorNr", "RelaisNr", "AusgangNr"}.intersection(
                        definition.metadata["type_chain"]
                    )
                )
        self.assertEqual(len(bx_plus.BX_PLUS_TRANSFER_SETTINGS), 256)
        self.assertEqual(len(bx_plus.BX_PLUS_SOLID_FUEL_MIXER_SETTINGS), 80)
        for setting in (
            *bx_plus.BX_PLUS_TRANSFER_SETTINGS,
            *bx_plus.BX_PLUS_SOLID_FUEL_MIXER_SETTINGS,
        ):
            parent = definitions[setting.name]
            self.assertEqual(parent.index, setting.index)
            selector = definitions[setting.installed_by.name]
            self.assertEqual(
                selector.metadata["value_text"][setting.installed_by.allowed[0]]["id"],
                setting.name.split("_")[2],
            )
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
            if not setting.compound_mirrors:
                self.assertEqual(parent.storage, "unspecified")
                self.assertEqual(
                    catalog.numeric_encoding(parent),
                    tuple(Decimal(v) for v in setting.limits),
                )
                continue
            self.assertEqual(parent.storage, "abstract")
            self.assertTrue(parent.metadata["compound_parent_read_candidate"])
            self.assertEqual(
                parent.metadata["selector_ref"], "TemperatureHysteresisSelector"
            )
            for name, _, alias, _ in setting.compound_mirrors:
                child = definitions[alias]
                self.assertEqual(child.metadata["compound_ref"], name)
                self.assertEqual(
                    catalog.numeric_encoding(child),
                    tuple(Decimal(v) for v in setting.limits),
                )
        self.assertEqual(len(bx_plus.BX_PLUS_PUMP_SETTINGS), 30)
        for setting in bx_plus.BX_PLUS_PUMP_SETTINGS:
            target = definitions[setting.name]
            self.assertEqual(target.index, setting.index)
            self.assertIsNone(target.excluded)
            self.assertEqual(target.storage, "unspecified")
            self.assertIn("Number", target.metadata["type_chain"])
            self.assertEqual(target.metadata["minimum"], "20")
            self.assertEqual(target.metadata["maximum"], "100")
            self.assertEqual(target.metadata["unit"], "%")
            self.assertFalse(target.metadata.get("compound_ref"))
            self.assertFalse(target.metadata.get("selector_ref"))
            role = definitions[setting.optional_role.name]
            self.assertEqual(role.index, setting.optional_role.index)
            for raw, semantic_id in bx_plus.PUMP_ROLES:
                self.assertEqual(role.metadata["value_text"][raw]["id"], semantic_id)
            for name, index in setting.expected.items():
                self.assertEqual(definitions[name].index, index)
                self.assertIsNone(definitions[name].excluded)
        self.assertEqual(definitions["Bedienercode"].excluded, "sensitive")
        self.assertEqual(
            definitions["MesseModus_BedienercodeReset"].excluded, "sensitive"
        )
        capture = discovery.ConfigurationCapture(
            parsed, SimpleNamespace(address=0x7112)
        )
        self.assertEqual(capture.next_batch()[0].name, "Schema")
        self.assertNotIn("Bedienercode", capture.export(True)["parameters"])
        self.assertEqual(len(capture.base_candidates), 11325)
        self.assertEqual(len(capture.packed_days), 357)
        self.assertEqual(len({name.split("_")[0] for name in capture.packed_days}), 51)
        self.assertTrue(
            all(
                definitions[name].index is not None
                and all(
                    definitions[flag].index == index for flag, index in flags.items()
                )
                for name, flags in capture.packed_days.items()
            )
        )
        parents = capture.candidates[len(capture.base_candidates) :]
        self.assertIn("Solar_Sp1_dTein", {d.name for d in parents})
        self.assertIn("Anlage_Wf1_Feststoffkessel_dTEin", {d.name for d in parents})
        self.assertTrue(all(not catalog.is_sensitive(d) for d in parents))
        print("RPT read-only compound parent extension:", len(parents))
        self.assertEqual(definitions["Relais_Regler_R4_Handbetrieb"].index, 2019)
        self.assertEqual(definitions["Modul1_Vorhanden"].storage, "volatile")
        self.assertEqual(
            catalog.decoded_value(definitions["Relais_Regler_R4_Handbetrieb"], 2),
            "Auto",
        )
        self.assertGreater(sum(d.excluded is None for d in definitions.values()), 1000)
        counts = {}
        for definition in definitions.values():
            status = definition.excluded or "candidate"
            counts[status] = counts.get(status, 0) + 1
        print("Exact vendor archive: definitions", len(definitions), counts)
        self.assertEqual(
            catalog.encode_numeric_value(definitions["Solar_Sp1_dTein_K"], 6.5),
            65,
        )
        self.assertEqual(
            catalog.encode_numeric_value(
                definitions["Anlage_Wf1_Feststoffkessel_dTEin_K"], 6
            ),
            60,
        )
        # Targeted firmware evidence, not live values or redistributed XML.
        for name in (
            "Relais_Regler_R1_MinDrehzahl",
            "Relais_Regler_R1_MaxDrehzahl",
            "Relais_Regler_R1_ODrehzahl",
            "Relais_Regler_R1_OAdapter",
            "Relais_Modul1_R1_MinDrehzahl",
            "Solar_SystemId",
            "Solar_Sp1_dTein",
            "Solar_Sp1_dTein_K",
            "Solar_Sp1_dTein_R",
            "Anlage_Wf1_Type",
            "Anlage_Wf1_Aktiviert_Modus",
            "Anlage_Wf1_Feststoffkessel_dTEin",
            "Anlage_Wf1_Feststoffkessel_dTEin_K",
            "Anlage_Wf1_Feststoffkessel_dTEin_R",
            "Heizung_Heizkreis1_Betriebsstatus",
            "Wmz1_Type",
            "Wmz1_FrostschutzGehalt",
            "Wmz1_OAlternativAnzeige",
            "Wmz1_AlternativAnzeigeEinheit",
            "Anlage_Wf1_Mischer_dtIntervall",
            "Heizung_Heizkreis1_Type",
            "Heizung_Heizkreis1_Aktiviert_Modus",
            "Heizung_Heizkreis1_Heizkurve",
            "Heizung_Heizkreis1_System",
            "Heizung_Heizkreis1_Heizsystem",
            "Wmz1_AlternativAnzeigeFaktor",
            "Heizung_Heizkreis1_dTTageskorrektur_K",
            "Heizung_Heizkreis1_dTNachtkorrektur_K",
        ):
            d = definitions.get(name)
            if d is None:
                print("RPT exact contract absent:", name)
                continue
            relevant = {
                k: d.metadata[k]
                for k in (
                    "type_chain",
                    "selector_ref",
                    "selector_refs",
                    "compound_ref",
                    "minimum",
                    "maximum",
                    "quant",
                    "quant_step",
                    "storeFactor",
                    "displayFactor",
                    "unit",
                    "value_text",
                    "menu_refs",
                    "allow_parameterization",
                    "force_use",
                )
                if k in d.metadata
            }
            print("RPT exact contract:", name, d.index, d.storage, relevant)

        # Aggregate schema evidence only: no vendor data or site values bundled.
        with zipfile.ZipFile(os.environ["RPT_ARCHIVE"]) as archive:
            # Identify additional machine-readable firmware artifacts in the
            # exact pinned vendor package (e.g. optimizer definitions).
            # Report names and sizes only; do not redistribute vendor content.
            print(
                "RPT archive inventory:",
                [
                    (item.filename, item.file_size)
                    for item in archive.infolist()
                    if not item.is_dir()
                ],
            )
            # RPT 2.02 DeviceProperties selects the actual parameter filter
            # from the device descriptor. The app contains several filters,
            # so class presence alone does not establish device behavior.
            descriptor = ET.fromstring(archive.read("BXPLUS_2.08/bxplus_208.xml"))
            filters = [
                node.get("classname", "").rsplit(".", 1)[-1]
                for node in descriptor.iter()
                if node.tag.rsplit("}", 1)[-1] == "parameterfilter"
            ]
            self.assertEqual(filters, ["MX2Filter"])
            # Static research only: identify whether the shipped RPT assembly
            # contains relevant named symbols. No execution, decompilation
            # or vendor binary contents in the release or CI artifacts.
            binary = archive.read("BXPLUS_2.08/DeltaSol_BXPlus_208.dll")

            identifiers = set(re.findall(rb"[A-Za-z_][A-Za-z0-9_]{3,100}", binary))
            keywords = (
                b"wochenschalt",
                b"schaltuhr",
                b"zeitfenster",
                b"blob",
                b"systemid",
            )
            print(
                "RPT assembly symbol evidence:",
                [
                    (
                        keyword.decode(),
                        sum(keyword in symbol.lower() for symbol in identifiers),
                    )
                    for keyword in keywords
                ],
            )
            root = ET.fromstring(archive.read(catalog.BX_PLUS_MENU))
        # Targeted structural evidence for the remaining protocol blockers.
        # Output tag/attribute names and counts only, never proprietary XML.
        for type_id in ("Blob", "Solar_SystemId", "WochenschaltuhrTag"):
            nodes = [n for n in root.iter("type") if n.get("id") == type_id]
            print(
                "RPT type structure:",
                type_id,
                [(sorted(n.attrib), sorted({child.tag for child in n})) for n in nodes],
            )
        print(
            "RPT solar presence definition tags:",
            sorted(
                {
                    n.tag
                    for n in root.iter()
                    if n.get("id") in ("Solar_Sp1_Vorhanden", "Solar_Mehrspeicher")
                }
            ),
        )
        value_attributes = Counter()
        value_children = Counter()
        tags = Counter(node.tag for node in root.iter())
        for node in root.iter("value"):
            value_attributes.update(node.attrib.keys())
            value_children.update(child.tag for child in node)
        print("RPT value attribute coverage:", sorted(value_attributes.items()))
        print("RPT value child coverage:", sorted(value_children.items()))
        print("RPT XML element coverage:", sorted(tags.items()))
        print(
            "RPT allowParameterization flags:",
            sorted(
                Counter(
                    node.get("allowParameterization")
                    for node in root.iter("value")
                    if node.get("allowParameterization") is not None
                ).items()
            ),
        )
        print(
            "RPT explicit parameterization safe candidates:",
            [
                (d.name, d.storage, d.type_id)
                for d in capture.candidates
                if d.metadata.get("allow_parameterization") == "true"
            ],
        )
        print(
            "RPT menu type frequencies:",
            Counter(n.get("type") for n in root.iter("menu")).most_common(12),
        )
        print(
            "RPT line attribute coverage:",
            sorted(Counter(k for n in root.iter("line") for k in n.attrib).items()),
        )
        print(
            "RPT menu attribute coverage:",
            sorted(Counter(k for n in root.iter("menu") for k in n.attrib).items()),
        )
        print(
            "RPT quant attribute coverage:",
            sorted(Counter(k for n in root.iter("quant") for k in n.attrib).items()),
        )
        print(
            "RPT quant value frequencies:",
            Counter((n.text or "").strip() for n in root.iter("quant")).most_common(12),
        )
        print(
            "RPT typed metadata coverage:",
            dict(
                Counter(
                    key
                    for definition in capture.candidates
                    for key in definition.metadata
                )
            ),
        )


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_catalogue_load_reuses_verified_owner_result(self):
        path = Path(package.__path__[0]) / "__init__.py"
        function = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "_async_catalog"
        )
        source = SimpleNamespace(address=0xEEEE, changeset=1, filename="catalog.zip")
        vendor = SimpleNamespace(matches=MagicMock(return_value=True))
        loads = MagicMock(return_value=vendor)
        ns = {
            "__package__": PACKAGE,
            "load_catalog": loads,
            "download_catalog": MagicMock(),
            "CatalogMissing": catalog.CatalogMissing,
            "run_parameter_job": importlib.import_module(
                f"{PACKAGE}.parameters"
            ).run_parameter_job,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[function], type_ignores=[]), str(path), "exec"),
            ns,
        )
        entered = asyncio.Event()
        release = asyncio.Event()
        executor_calls = 0

        async def execute(load):
            nonlocal executor_calls
            executor_calls += 1
            entered.set()
            await release.wait()
            return load()

        hass = SimpleNamespace(
            config=SimpleNamespace(path=lambda *parts: "/".join(parts)),
            async_add_executor_job=execute,
        )
        runtime = SimpleNamespace(
            catalogue_identity=None, catalogue_lock=asyncio.Lock()
        )

        async def request():
            result = await ns["_async_catalog"](hass, source, runtime=runtime)
            runtime.catalogue_identity = ("controller", source.changeset, result)
            return result

        first = asyncio.create_task(request())
        await entered.wait()
        second = asyncio.create_task(request())
        cancelled = asyncio.create_task(request())
        await asyncio.sleep(0)
        cancelled.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await cancelled
        release.set()
        self.assertEqual(await asyncio.gather(first, second), [vendor, vendor])
        self.assertEqual(executor_calls, 1)
        loads.assert_called_once()
        other = SimpleNamespace(address=0xEEEE, changeset=2, filename="other.zip")
        self.assertIs(await ns["_async_catalog"](hass, other, runtime=runtime), vendor)
        self.assertEqual(executor_calls, 2)
        loads.side_effect = catalog.CatalogMissing("missing")
        ns["download_catalog"].return_value = vendor
        with self.assertRaises(catalog.CatalogMissing):
            await ns["_async_catalog"](hass, other, runtime=runtime)
        ns["download_catalog"].assert_not_called()
        self.assertIs(
            await ns["_async_catalog"](hass, other, acquire=True, runtime=runtime),
            vendor,
        )
        ns["download_catalog"].assert_called_once()
        loads.side_effect = None
        runtime.catalogue_identity = None
        entered.clear()
        release.clear()
        prior_calls = executor_calls
        first = asyncio.create_task(request())
        await entered.wait()
        first.cancel()
        second = asyncio.create_task(request())
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        self.assertEqual(executor_calls, prior_calls + 1)
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await first
        self.assertIs(await second, vendor)
        self.assertEqual(executor_calls, prior_calls + 2)

    async def test_checkpoint_merge_keeps_capture_and_observations(self):
        path = Path(package.__path__[0]) / "__init__.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        function = next(
            node
            for node in tree.body
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "_async_merge_checkpoint"
        )
        ns = {}
        exec(  # noqa: S102
            compile(ast.Module(body=[function], type_ignores=[]), str(path), "exec"),
            ns,
        )
        stored = {"capture": {"identity": "legacy"}, "native_inventory": {"old": 1}}

        async def save(value):
            stored.clear()
            stored.update(value)

        runtime = SimpleNamespace(
            storage_lock=asyncio.Lock(),
            capture_store=SimpleNamespace(
                async_load=AsyncMock(side_effect=lambda: dict(stored)),
                async_save=AsyncMock(side_effect=save),
            ),
        )
        await asyncio.gather(
            ns["_async_merge_checkpoint"](runtime, {"native_observations": {"new": 2}}),
            ns["_async_merge_checkpoint"](runtime, {"resume": True}),
        )
        self.assertEqual(stored["capture"], {"identity": "legacy"})
        self.assertEqual(stored["native_inventory"], {"old": 1})
        self.assertEqual(stored["native_observations"], {"new": 2})
        self.assertTrue(stored["resume"])
        self.assertEqual(runtime.capture_store.async_save.await_count, 2)
        # An unchanged observation or capture must not rewrite the Store.
        await ns["_async_merge_checkpoint"](
            runtime, {"native_observations": {"new": 2}, "resume": True}
        )
        self.assertEqual(runtime.capture_store.async_save.await_count, 2)
        # An absent key differs from a stored null and must still be persisted.
        await ns["_async_merge_checkpoint"](runtime, {"rejected_capture": None})
        self.assertEqual(runtime.capture_store.async_save.await_count, 3)
        self.assertIn("rejected_capture", stored)
        runtime.capture_store.async_load.side_effect = None
        runtime.capture_store.async_load.return_value = ["invalid"]
        with self.assertRaises(ValueError):
            await ns["_async_merge_checkpoint"](runtime, {"resume": False})
        self.assertTrue(stored["resume"])

    async def test_checkpoint_saves_scoped_live_observations(self):
        from dataclasses import replace

        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        profile = parameters.PROFILES[0]
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "gateway")
        changeset = profile.configuration_changeset
        setting = parameters.Setting("Test", 100, "Test", "switch", True)
        cap = parameters.ConfigurationCapability(
            setting, controller, controller, changeset, 1
        )
        stamp = datetime.now(UTC)
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=changeset,
            configuration={cap.unique_id: cap},
            observation_times={cap.unique_id: stamp},
        )
        self.assertIsNone(snapshot.observed_at)

        path = Path(package.__path__[0]) / "__init__.py"
        functions = [
            node
            for node in ast.parse(path.read_text(encoding="utf-8")).body
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name in ("_async_save_observations", "_async_merge_checkpoint")
        ]
        ns = {
            "datetime": datetime,
            "find_profile": lambda inventory: (profile, inventory),
            "telemetry_checkpoint": lambda *_: {},
            "monotonic": perf_counter,
            "HomeAssistantError": RuntimeError,
            "_LOGGER": logging.getLogger(__name__),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"),
            ns,
        )
        stored = {"capture": {"identity": "existing"}}

        async def save(value):
            stored.clear()
            stored.update(value)

        telemetry = SimpleNamespace(
            api=SimpleNamespace(
                product_details={"serial": controller.serial},
                gateway_checkpoint=lambda: {"verified": True},
                parameter_timing=dict,
            ),
            http_timing=SimpleNamespace(checkpoint=dict),
            telemetry_observations={},
            last_update_success=True,
            observed_inventory=controller,
        )
        relay = SimpleNamespace(data=snapshot)
        runtime = SimpleNamespace(
            coordinator=telemetry,
            vbus_coordinator=relay,
            performance_test=SimpleNamespace(checkpoint=lambda _: {}),
            storage_lock=asyncio.Lock(),
            capture_store=SimpleNamespace(
                async_load=AsyncMock(side_effect=lambda: dict(stored)),
                async_save=AsyncMock(side_effect=save),
            ),
        )
        persist = ns["_async_save_observations"]
        await persist(runtime)
        self.assertEqual(stored["capture"], {"identity": "existing"})
        native = stored["native_observations"]
        self.assertEqual(native["inventory"], snapshot.inventory_checkpoint())
        self.assertEqual(
            native["inventory"]["settings"][0]["observed_at"], stamp.isoformat()
        )
        # No timestamp or historical-only evidence cannot replace the
        # previously verified checkpoint, even for the same controller.
        relay.data = replace(snapshot, observation_times={})
        await persist(runtime)
        relay.data = replace(snapshot, configuration={}).reconcile(snapshot)
        self.assertFalse(relay.data.configuration)
        self.assertIn(cap.unique_id, relay.data.known_settings)
        await persist(runtime)
        # Same-epoch older evidence cannot overwrite the last valid value.
        relay.data = replace(
            snapshot, configuration={cap.unique_id: replace(cap, raw=0)}
        )
        telemetry.last_update_success = False
        await persist(runtime)
        self.assertEqual(stored["native_observations"], native)
        runtime.capture_store.async_save.assert_awaited_once()

        # A missing catalogue can leave a smaller rebound inventory. Keep
        # its previously verified rows even when the remaining value changes.
        sibling = {**native["inventory"]["settings"][0], "name": "Other"}
        native["inventory"]["settings"].append(sibling)
        relay.data = replace(
            relay.data, observation_times={cap.unique_id: stamp + timedelta(seconds=1)}
        )
        telemetry.api.gateway_checkpoint = lambda: None
        await persist(runtime)
        saved = stored["native_observations"]
        self.assertEqual(len(saved["inventory"]["settings"]), 2)
        self.assertEqual(saved["inventory"]["settings"][0]["raw"], 0)
        self.assertIn(sibling, saved["inventory"]["settings"])
        self.assertEqual(stored["gateway"], {"verified": True})
        telemetry.observed_inventory = replace(controller, serial="different")
        await persist(runtime)
        self.assertEqual(stored["native_observations"], saved)

        # A positively different layout never inherits the previous rows.
        telemetry.last_update_success = True
        telemetry.observed_inventory = controller
        relay.data = replace(relay.data, changeset=changeset + 1)
        await persist(runtime)
        self.assertEqual(len(stored["native_observations"]["inventory"]["settings"]), 1)

    async def test_native_observations_restore_without_capture(self):
        path = Path(package.__path__[0]) / "__init__.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        functions = [
            node
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name
            in ("_async_restore_observations", "_async_catalog", "_remember_catalogue")
        ]
        parameters = importlib.import_module(f"{PACKAGE}.parameters")
        profile = parameters.PROFILES[0]
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "gateway")
        cap = parameters.RelayCapability(
            profile.groups[0],
            4,
            profile.groups[0].indices[3],
            profile.configuration_changeset,
            controller,
            controller,
            False,
            2,
            "controller",
        )
        manual = parameters.RelayCapability(
            profile.groups[0],
            1,
            profile.groups[0].indices[0],
            profile.configuration_changeset,
            controller,
            controller,
            True,
            1,
            "controller",
        )
        known = {cap.unique_id: cap, manual.unique_id: manual}
        analog_setting = next(
            setting
            for setting in profile.settings
            if setting.name == "Ausgang_Regler_A1_Handbetrieb"
        )
        analog = parameters.ConfigurationCapability(
            analog_setting, controller, controller, profile.configuration_changeset, 2
        )
        live = parameters.RelayDiscovery(
            profile,
            known,
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            configuration={analog.unique_id: analog},
        )
        stored = {
            "native_observations": {
                "controller": [
                    0,
                    controller.address,
                    controller.source,
                    controller.serial,
                ],
                "changeset": profile.configuration_changeset,
                "inventory": live.inventory_checkpoint(),
            }
        }
        runtime = SimpleNamespace(
            coordinator=SimpleNamespace(
                observed_inventory={}, last_update_success=True
            ),
            vbus_coordinator=SimpleNamespace(
                data=None,
                last_update_success=True,
                _observations_rebind_pending=True,
                async_update_listeners=MagicMock(),
                invalidate_inventory_refresh=MagicMock(),
            ),
            capture_store=SimpleNamespace(async_load=AsyncMock(return_value=stored)),
            catalogue_identity=None,
            closing=False,
        )
        ns = {
            "find_profile": lambda _: (profile, controller),
            "RelayDiscovery": parameters.RelayDiscovery,
            "source_for": catalog.source_for,
            "CatalogError": catalog.CatalogError,
            "HomeAssistantError": RuntimeError,
            "_LOGGER": logging.getLogger(__name__),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"),
            ns,
        )
        real_catalog = ns["_async_catalog"]
        hass = SimpleNamespace(async_add_executor_job=asyncio.to_thread)
        ns["_async_catalog"] = AsyncMock(side_effect=catalog.CatalogError("missing"))
        self.assertTrue(await ns["_async_restore_observations"](hass, runtime))
        relay = runtime.vbus_coordinator
        self.assertFalse(relay.last_update_success)
        self.assertFalse(relay.data.capabilities)
        # Restoring a real previously manual relay must not promote it to a
        # live capability or schedule bus work before the live planner runs.
        self.assertEqual(relay.data.known_relays, known)
        self.assertEqual(
            relay.data.known_relays[manual.unique_id].current_option, "Min"
        )
        relay.async_update_listeners.assert_called_once()
        self.assertEqual(relay.data.known_settings, {analog.unique_id: analog})
        self.assertFalse(relay.data.configuration)
        # A capture-only catalogue is not valid parameter metadata. It must
        # behave like a missing archive for static historical recovery.
        relay.data = None
        ns["_async_catalog"] = AsyncMock(
            return_value=catalog.Catalog("capture-only", ())
        )
        self.assertTrue(await ns["_async_restore_observations"](hass, runtime))
        self.assertIsNone(runtime.catalogue_identity)
        self.assertFalse(relay.data.configuration)
        self.assertEqual(relay.data.known_settings, {analog.unique_id: analog})
        self.assertEqual(relay.data.restoration_read_names(), {analog_setting.name})
        self.assertIn(analog.unique_id, relay.data.unverified_bindings)
        # A successfully loaded exact catalogue survives into the next live
        # refresh without a second parse; restored values remain historical.
        relay.data = None
        source = catalog.source_for(controller.address, profile.configuration_changeset)
        vendor = catalog.Catalog(source.digest, (), source)
        ns["_async_catalog"] = AsyncMock(return_value=vendor)
        self.assertFalse(await ns["_async_restore_observations"](hass, runtime))
        self.assertEqual(
            runtime.catalogue_identity, (controller, source.changeset, vendor)
        )
        self.assertFalse(relay.last_update_success)
        self.assertFalse(relay.data.capabilities)
        relay.invalidate_inventory_refresh.assert_called_once()
        ns["_async_catalog"].assert_awaited_once()
        # No HA config/path or executor is supplied: only the verified fast
        # path can succeed for the same archive identity.
        self.assertIs(await real_catalog(None, source, runtime=runtime), vendor)
        # Later catalogue recovery rebinds missing history without replacing
        # an already live observation or authorizing its historical sibling.
        relay.data = replace(live, capabilities={cap.unique_id: cap})
        relay.last_update_success = True
        relay._prioritize_restored_overrides = MagicMock()
        await ns["_async_restore_observations"](hass, runtime)
        self.assertEqual(relay.data.capabilities, {cap.unique_id: cap})
        self.assertEqual(relay.data.known_relays, known)
        self.assertTrue(relay.last_update_success)
        relay._prioritize_restored_overrides.assert_called_once_with(
            only={manual.unique_id}
        )
        relay.data = None
        stored["native_observations"]["controller"][-1] = "different"
        self.assertTrue(await ns["_async_restore_observations"](hass, runtime))
        self.assertIsNone(relay.data)
        runtime.capture_store.async_load.return_value = {}
        ns["_async_catalog"].reset_mock()
        self.assertFalse(await ns["_async_restore_observations"](hass, runtime))
        ns["_async_catalog"].assert_not_awaited()
        self.assertIsNone(relay.data)

    async def test_rejected_checkpoint_keeps_verified_runtime_catalogue(self):
        # Execute the actual integration restore and catalogue accessor, using
        # real catalog/capture classes and a private Store test double.
        path = Path(package.__path__[0]) / "__init__.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        functions = [
            node
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name
            in ("_remember_catalogue", "_async_restore_capture", "_async_save_capture")
        ]
        relay = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "DeltasolVBusCoordinator"
        )
        functions.extend(
            node
            for node in relay.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "_configuration_catalog"
        )
        source = catalog.source_for(0x7112, catalog.BX_PLUS_CHANGESET)
        vendor = catalog.Catalog(source.digest, (), source)
        controller = SimpleNamespace(
            address=source.address, channel=0, serial="test", source="test"
        )
        runtime = SimpleNamespace(
            coordinator=SimpleNamespace(
                api=SimpleNamespace(supports_parameter_access=True)
            ),
            vbus_coordinator=SimpleNamespace(
                invalidate_inventory_refresh=MagicMock(),
                _observations_rebind_pending=True,
                data=SimpleNamespace(inventory_cursor=None),
            ),
            capture_store=SimpleNamespace(
                async_load=AsyncMock(return_value={"capture": {"identity": "old"}}),
                async_save=AsyncMock(),
            ),
            capture=None,
            capture_needs_confirmation=False,
            catalogue_identity=None,
            rejected_capture=None,
            checkpoint_error=None,
            closing=False,
        )
        hass = SimpleNamespace(async_add_executor_job=asyncio.to_thread)
        ns = {
            "_catalog_identity": lambda _: (controller, source),
            "capture_identity": lambda _: controller,
            "datetime": datetime,
            "source_for": catalog.source_for,
            "_async_catalog": AsyncMock(return_value=vendor),
            "ConfigurationCapture": discovery.ConfigurationCapture,
            "CheckpointError": discovery.CheckpointError,
            "CatalogMissing": catalog.CatalogMissing,
            "CatalogUnavailable": catalog.CatalogUnavailable,
            "CatalogError": catalog.CatalogError,
            "VBusError": vbus.VBusError,
            "HomeAssistantError": RuntimeError,
            "_LOGGER": logging.getLogger(__name__),
            "find_profile": lambda _: (None, controller),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"),
            ns,
        )
        self.assertFalse(await ns["_async_restore_capture"](hass, runtime))
        self.assertEqual(runtime.checkpoint_error, "checkpoint_incompatible")
        self.assertEqual(runtime.checkpoint_rejection_reason, "missing_field")
        self.assertIsNone(runtime.capture)
        self.assertEqual(runtime.rejected_capture, {"identity": "old"})
        runtime.capture_store.async_save.assert_not_called()
        runtime.vbus_coordinator.invalidate_inventory_refresh.assert_called_once()
        runtime.capture_store.async_load.return_value = {
            "capture": {"changeset": source.changeset + 1}
        }
        self.assertFalse(await ns["_async_restore_capture"](hass, runtime))
        self.assertEqual(runtime.checkpoint_rejection_reason, "changeset")
        self.assertEqual(runtime.rejected_capture, {"changeset": source.changeset + 1})
        runtime.capture_store.async_save.assert_not_called()
        # Identical verified catalogue must not restart the inventory plan.
        runtime.vbus_coordinator.invalidate_inventory_refresh.assert_called_once()
        coordinator = SimpleNamespace(
            runtime=runtime,
            telemetry=SimpleNamespace(observed_inventory={}),
            data=SimpleNamespace(controller=controller, changeset=source.changeset),
        )
        self.assertIs(ns["_configuration_catalog"](coordinator), vendor)
        coordinator.data.changeset += 1
        self.assertIsNone(ns["_configuration_catalog"](coordinator))

        # The same valid checkpoint remains readable during VBus outage,
        # but does not update the live catalogue or overwrite the checkpoint.
        historical = discovery.ConfigurationCapture(
            vendor, controller, source.changeset
        )
        historical.status = "complete"
        historical.finished_at = historical.started_at
        runtime.capture_store.async_load.return_value = {
            "capture": historical.storage_checkpoint(),
            "resume": False,
        }
        runtime.catalogue_identity = None
        runtime.vbus_coordinator.invalidate_inventory_refresh.reset_mock()
        runtime.coordinator.last_update_success = True
        runtime.coordinator.data = {}
        self.assertTrue(
            await ns["_async_restore_capture"](hass, runtime, historical=True)
        )
        self.assertTrue(runtime.capture_needs_confirmation)
        self.assertEqual(runtime.checkpoint_error, "checkpoint_waiting_for_controller")
        self.assertIsNone(runtime.catalogue_identity)
        runtime.vbus_coordinator.invalidate_inventory_refresh.assert_not_called()
        self.assertEqual(runtime.capture.started_at, historical.started_at)
        await ns["_async_save_capture"](runtime)
        runtime.capture_store.async_save.assert_not_called()
        self.assertTrue(await ns["_async_restore_capture"](hass, runtime))
        self.assertFalse(runtime.capture_needs_confirmation)
        # Catalogue confirmation already requested full revalidation.
        # A completed capture must not replace that request with rotation.
        invalidate = runtime.vbus_coordinator.invalidate_inventory_refresh
        invalidate.assert_called_once_with()
        self.assertIsNone(runtime.checkpoint_error)
        self.assertEqual(runtime.capture.started_at, historical.started_at)
        # When the verified catalogue was already restored, the capture
        # itself must still request a complete native inventory refresh.
        invalidate.reset_mock()
        self.assertTrue(await ns["_async_restore_capture"](hass, runtime))
        invalidate.assert_called_once_with()

        # An identity change while the real checkpoint validation is running
        # must not publish the old controller's archive as a new live context.
        original_capture = runtime.capture
        changed = SimpleNamespace(address=source.address, serial="other")
        ns["monotonic"] = lambda: 10
        ns["DISCOVERY_START_RETRY_SECONDS"] = 60

        async def changed_during_restore(job):
            result = await asyncio.to_thread(job)
            ns["_catalog_identity"] = lambda _: (changed, source)
            return result

        hass.async_add_executor_job = changed_during_restore
        self.assertFalse(await ns["_async_restore_capture"](hass, runtime))
        self.assertIs(runtime.capture, original_capture)
        self.assertEqual(runtime.checkpoint_error, "checkpoint_waiting_for_controller")

    def runtime(self, operation):
        definitions = tuple(
            catalog.Definition(f"Test{n}", n + 1, "unspecified", None, {})
            for n in range(35)
        )
        capture = discovery.ConfigurationCapture(
            catalog.Catalog("test", definitions), SimpleNamespace(address=0x7112)
        )

        telemetry = SimpleNamespace(last_update_success=True, data={})

        async def read_batch(capture, names):
            if not telemetry.last_update_success:
                raise vbus.VBusTransientError(
                    "Controller telemetry is unavailable", "telemetry"
                )
            return operation(
                telemetry.data, capture.controller, names, capture.changeset
            )

        return SimpleNamespace(
            capture=capture,
            stop_capture=False,
            resume_on_load=False,
            capture_wakeup=asyncio.Event(),
            notify_capture=lambda: None,
            coordinator=telemetry,
            performance_test=discovery.VBusPerformanceTest(),
            vbus_coordinator=SimpleNamespace(async_read_configuration_batch=read_batch),
        )

    def observations_for(self, names):
        return {
            name: vbus.ParameterObservation(index, 0, "read")
            for name, index in names.items()
        }

    async def test_small_scalar_calibration_does_not_limit_archive_read_batches(self):
        requests = []

        def operation(data, controller, names, changeset):
            requests.append(dict(names))
            return self.observations_for(names)

        runtime = self.runtime(operation)
        controller = SimpleNamespace(
            address=0x7112, channel=0, serial="gateway", source="BX Plus"
        )
        runtime.capture.controller = controller
        snapshot = SimpleNamespace(
            controller=controller,
            changeset=runtime.capture.changeset,
            capabilities={
                "verified": SimpleNamespace(
                    name="Test0", index=1, matches=lambda inventory: bool(inventory)
                )
            },
            configuration={},
            current_read_binding=lambda uid, cap: True,
        )
        measurement = runtime.performance_test
        measurement.request()
        now = datetime.now(UTC)
        while measurement.due(now):
            names = measurement.plan(snapshot, {"verified": True}, now)
            measurement.record(
                names,
                self.observations_for(names),
                {},
                {"sessions": 1, "read_requests": len(names)},
                0.1,
                (20, 0),
                (20, 0),
            )
        self.assertTrue(measurement.compatible_measurement(snapshot))
        self.assertEqual(measurement.latest["maximum_verified_batch"], 1)
        await discovery.capture_batches(runtime)
        self.assertEqual(runtime.capture.status, "complete")
        self.assertEqual(runtime.capture.offset, 35)
        self.assertEqual([len(batch) for batch in requests], [16, 16, 3])
        self.assertEqual(
            {name: index for batch in requests for name, index in batch.items()},
            {f"Test{n}": n + 1 for n in range(35)},
        )

    async def test_capture_reuses_exact_compound_children_without_claiming_parent_read(
        self,
    ):
        selector = catalog.Definition(
            "TemperatureHysteresisSelector", 60, "unspecified", None, {}
        )
        parent = catalog.Definition(
            "Target",
            100,
            "abstract",
            "TemperatureProxy",
            {
                "compound_parent_read_candidate": True,
                "selector_ref": selector.name,
                "struct_ref": "Target",
                "type_chain": ["TemperatureProxy"],
            },
            "non_value_definition",
        )
        children = (
            catalog.Definition(
                "Target_C",
                101,
                "persistent",
                "Number",
                {
                    "compound_ref": parent.name,
                    "struct_ref": "Target",
                    "type_chain": ["Number", "TemperatureCelsius"],
                    "storeFactor": "0.1",
                    "displayFactor": "1",
                },
            ),
            catalog.Definition(
                "Target_F",
                102,
                "persistent",
                "Number",
                {
                    "compound_ref": parent.name,
                    "struct_ref": "Target",
                    "type_chain": ["Number", "TemperatureFahrenheit"],
                    "storeFactor": "0.1",
                    "displayFactor": "1",
                },
            ),
        )
        controller = SimpleNamespace(
            address=0x7112, channel=0, serial="gateway", source="BX Plus"
        )

        def prepared_capture(selector_observed):
            capture = discovery.ConfigurationCapture(
                catalog.Catalog("compound", (selector, parent, *children)),
                controller,
            )
            capture.apply(
                capture.base_candidates,
                {
                    selector.name: vbus.ParameterObservation(
                        selector.index,
                        0 if selector_observed else None,
                        "read" if selector_observed else "not_resolved",
                    ),
                    children[0].name: vbus.ParameterObservation(101, 600, "read"),
                    children[1].name: vbus.ParameterObservation(102, 1400, "read"),
                },
            )
            return capture

        requests = []

        def operation(data, owner, names, changeset):
            requests.append(dict(names))
            return {
                name: vbus.ParameterObservation(index, 600, "read")
                for name, index in names.items()
            }

        runtime = self.runtime(operation)
        runtime.capture = prepared_capture(selector_observed=True)
        await discovery.capture_batches(runtime)
        self.assertEqual(requests, [])
        self.assertEqual(runtime.capture.status, "complete")
        self.assertEqual(
            runtime.capture.results[parent.name],
            vbus.ParameterObservation(None, None, "not_resolved"),
        )
        compound = runtime.capture.compound_parameters()[parent.name]
        self.assertEqual(compound["value"], 60)
        self.assertEqual(compound["evidence"], "parent_not_observed")

        runtime = self.runtime(operation)
        runtime.capture = prepared_capture(selector_observed=False)
        await discovery.capture_batches(runtime)
        self.assertEqual(requests, [{parent.name: parent.index}])
        self.assertEqual(runtime.capture.status, "complete")
        self.assertEqual(
            runtime.capture.results[parent.name],
            vbus.ParameterObservation(parent.index, 600, "read"),
        )
        self.assertEqual(
            runtime.capture.compound_parameters()[parent.name]["evidence"],
            "selector_unknown",
        )

    async def test_retries_same_batch_without_losing_checkpoint(self):
        attempts = []

        def operation(data, controller, names, changeset):
            attempts.append(tuple(names))
            if len(attempts) in (2, 4):
                raise vbus.VBusTransientError(
                    "VBus parameter response failed",
                    "response",
                    command=0x0300,
                    index=17,
                )
            return self.observations_for(names)

        runtime = self.runtime(operation)
        with patch.object(discovery, "RETRY_DELAYS", (0,)):
            await discovery.capture_batches(runtime)
        self.assertEqual(runtime.capture.status, "complete")
        self.assertEqual(runtime.capture.offset, 35)
        self.assertEqual(runtime.capture.retry_count, 2)
        self.assertEqual(attempts[1], attempts[2])
        self.assertEqual(attempts[3], attempts[4])
        self.assertEqual(runtime.capture.consecutive_failures, 0)
        self.assertIsNone(runtime.capture.error)

    async def test_prolonged_outage_recovers_beyond_backoff_schedule(self):
        attempts = []
        checkpoints = []
        delays = []

        def operation(data, controller, names, changeset):
            attempts.append(tuple(names))
            # Commit the first batch, then exceed the entire retry schedule.
            if 2 <= len(attempts) <= 6:
                raise vbus.VBusTransientError(
                    "VBus gateway connection failed", "connect"
                )
            return self.observations_for(names)

        runtime = self.runtime(operation)
        capture = runtime.capture
        started = capture.started_at

        async def checkpoint():
            checkpoints.append((capture.status, capture.offset))

        async def wait_for(awaitable, timeout):
            awaitable.close()
            delays.append(timeout)
            raise TimeoutError

        with (
            patch.object(discovery, "RETRY_DELAYS", (2, 5)),
            patch.object(discovery.asyncio, "wait_for", side_effect=wait_for),
        ):
            await discovery.capture_batches(runtime, checkpoint)
        self.assertEqual(delays, [2, 5, 5, 5, 5])
        self.assertEqual(capture.status, "complete")
        self.assertEqual(capture.offset, 35)
        self.assertEqual(capture.started_at, started)
        self.assertEqual(capture.retry_count, 5)
        self.assertEqual(capture.consecutive_failures, 0)
        self.assertEqual(capture.last_failure["phase"], "connect")
        self.assertEqual(attempts[1:7], [attempts[1]] * 6)
        self.assertIn(("recovering", 16), checkpoints)
        self.assertEqual(checkpoints[-1], ("complete", 35))

    async def test_incomplete_batch_stops_without_partial_commit_and_can_resume(self):
        def operation(data, controller, names, changeset):
            observations = self.observations_for(names)
            if runtime.capture.offset:
                observations.pop(next(reversed(observations)))
            return observations

        runtime = self.runtime(operation)
        with self.assertLogs(discovery.__name__, level="ERROR"):
            await discovery.capture_batches(runtime)
        self.assertEqual(runtime.capture.status, "incomplete")
        self.assertEqual(runtime.capture.error, "parameter_error")
        self.assertEqual(runtime.capture.offset, 16)
        self.assertEqual(len(runtime.capture.results), 16)
        self.assertFalse(runtime.resume_on_load)

        async def read(capture, names):
            return self.observations_for(names)

        runtime.vbus_coordinator.async_read_configuration_batch = read
        await discovery.capture_batches(runtime)
        self.assertEqual(runtime.capture.status, "complete")
        self.assertEqual(runtime.capture.offset, 35)
        self.assertIsNone(runtime.capture.error)

    async def test_pause_interrupts_backoff(self):
        def operation(*args):
            raise vbus.VBusTransientError("VBus gateway connection failed", "connect")

        runtime = self.runtime(operation)
        recovering = asyncio.Event()

        def notify():
            if runtime.capture.status == "recovering":
                recovering.set()

        runtime.notify_capture = notify
        with patch.object(discovery, "RETRY_DELAYS", (60,)):
            task = asyncio.create_task(discovery.capture_batches(runtime))
            await asyncio.wait_for(recovering.wait(), timeout=1)
            runtime.stop_capture = True
            runtime.capture_wakeup.set()
            await asyncio.wait_for(task, timeout=1)
        self.assertEqual(runtime.capture.status, "paused")
        self.assertEqual(runtime.capture.offset, 0)
        self.assertIsNone(runtime.capture.retry_in_seconds)

    async def test_pause_before_next_grant_preserves_checkpoint(self):
        runtime = self.runtime(
            lambda data, controller, names, changeset: self.observations_for(names)
        )
        original = runtime.vbus_coordinator.async_read_configuration_batch

        async def read(capture, names):
            if capture.offset:
                runtime.stop_capture = True
                return None
            return await original(capture, names)

        runtime.vbus_coordinator.async_read_configuration_batch = read
        await discovery.capture_batches(runtime)
        self.assertEqual(runtime.capture.status, "paused")
        self.assertEqual(runtime.capture.offset, 16)

    async def test_hard_failures_are_not_retried(self):
        for message in (
            "VBus gateway rejected connection or credentials",
            "Controller identity changed during discovery",
            "Controller changeset changed during discovery",
            "Unrecognized controller parameter layout",
        ):
            with self.subTest(message=message):

                def operation(*args, message=message):
                    raise vbus.VBusError(message)

                runtime = self.runtime(operation)
                await discovery.capture_batches(runtime)
                self.assertEqual(runtime.capture.status, "incomplete")
                self.assertEqual(runtime.capture.retry_count, 0)
                self.assertEqual(runtime.capture.error, message)
                self.assertEqual(
                    runtime.resume_on_load, runtime.capture.authentication_blocked
                )

    async def test_temporary_telemetry_loss_recovers(self):
        runtime = self.runtime(
            lambda data, controller, names, changeset: self.observations_for(names)
        )
        runtime.coordinator.last_update_success = False

        def notify():
            if runtime.capture.status == "recovering":
                runtime.coordinator.last_update_success = True

        runtime.notify_capture = notify
        with patch.object(discovery, "RETRY_DELAYS", (0,)):
            await discovery.capture_batches(runtime)
        self.assertEqual(runtime.capture.status, "complete")
        self.assertEqual(runtime.capture.retry_count, 1)
        self.assertEqual(runtime.capture.last_failure["phase"], "telemetry")

    async def test_active_cancellation_retains_committed_progress_and_resume(self):
        runtime = self.runtime(
            lambda data, controller, names, changeset: self.observations_for(names)
        )
        entered = asyncio.Event()
        original = runtime.vbus_coordinator.async_read_configuration_batch

        async def read(capture, names):
            if capture.offset:
                entered.set()
                await asyncio.Event().wait()
            return await original(capture, names)

        runtime.vbus_coordinator.async_read_configuration_batch = read
        task = asyncio.create_task(discovery.capture_batches(runtime))
        await asyncio.wait_for(entered.wait(), timeout=1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(runtime.capture.status, "paused")
        self.assertEqual(runtime.capture.offset, 16)
        self.assertTrue(runtime.resume_on_load)
        self.assertEqual(runtime.capture.error, "capture_cancelled")
