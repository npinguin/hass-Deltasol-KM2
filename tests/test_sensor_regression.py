"""Dependency-free regression tests for DeltaSol sensor coordinator updates.

Execute the production sensor property implementations in isolation so tests
do not require a running Home Assistant instance.
"""

import ast
import asyncio
import importlib
import json
import logging
import re
import sys
import types
import unittest
from collections import namedtuple
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from pathlib import Path
from threading import Lock, RLock
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

SENSOR_SOURCE = (
    Path(__file__).resolve().parents[1] / "custom_components" / "deltasol" / "sensor.py"
)
INITIAL_TIME = datetime(2026, 1, 1, tzinfo=UTC)
UPDATE_TIME = datetime(2026, 1, 2, tzinfo=UTC)

# Use real controller-neutral contracts and profile semantics. Only the
# HA-dependent source tests below still require an isolated namespace.
package = types.ModuleType("_deltasol_sensor_tests")
package.__path__ = [str(SENSOR_SOURCE.parent)]
sys.modules[package.__name__] = package
configuration = importlib.import_module(f"{package.__name__}.configuration")
parameters = importlib.import_module(f"{package.__name__}.parameters")


class SensorDeviceClass:
    TEMPERATURE = "temperature"
    ENERGY = "energy"
    POWER = "power"
    VOLUME_FLOW_RATE = "volume_flow_rate"
    DATE = "date"


class SensorStateClass:
    MEASUREMENT = "measurement"
    TOTAL_INCREASING = "total_increasing"


def load_sensor_properties():
    """Load the actual production methods without HA import dependencies."""
    tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
    entity = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "DeltasolSensor"
    )
    methods = {
        "available",
        "_live_available",
        "_display_historical",
        "_display_endpoint",
        "_live_endpoint",
        "_live_key",
        "_observation_key",
        "native_value",
        "_value_from_endpoint",
        "device_class",
        "state_class",
        "_last_updated",
        "_last_observed_value",
        "native_unit_of_measurement",
        "_measurement_projection",
        "_handle_coordinator_update",
        "extra_state_attributes",
    }
    entity.bases = []
    entity.keywords = []
    entity.body = [
        node
        for node in entity.body
        if isinstance(node, ast.FunctionDef) and node.name in methods
    ]
    # The HA @callback decorator is an identity decorator for these tests.
    namespace = {
        "DOMAIN": "deltasol",
        "re": re,
        "callback": lambda function: function,
        "date": date,
        "dt_util": SimpleNamespace(now=lambda: UPDATE_TIME),
        "datetime": datetime,
        "UTC": UTC,
        "_LOGGER": logging.getLogger(__name__),
        "SensorDeviceClass": SensorDeviceClass,
        "SensorStateClass": SensorStateClass,
        "UnitOfTemperature": SimpleNamespace(CELSIUS="°C", FAHRENHEIT="°F"),
        "TemperatureConverter": SimpleNamespace(
            convert=lambda value, source, target: (
                (value - 32) * 5 / 9 if target == "°C" else value * 9 / 5 + 32
            )
        ),
        "EnergyConverter": SimpleNamespace(VALID_UNITS={"Wh", "kWh"}),
        "PowerConverter": SimpleNamespace(
            VALID_UNITS={"W", "kW"},
            convert=lambda value, source, target: (
                value * 1000 if target == "W" else value / 1000
            ),
        ),
        "VolumeFlowRateConverter": SimpleNamespace(VALID_UNITS={"L/h"}),
        "Mapping": dict,
        "Any": object,
        "isfinite": isfinite,
        "timedelta": timedelta,
        "MIN_SCAN_INTERVAL": 5,
        "UnitOfVolumeFlowRate": SimpleNamespace(LITERS_PER_HOUR="L/h"),
    }
    coordinator_tree = ast.parse(
        SENSOR_SOURCE.with_name("__init__.py").read_text(encoding="utf-8")
    )
    functions = [
        node
        for node in coordinator_tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name
        in (
            "normalized_unit",
            "measurement_value",
            "reserved_temperature",
            "temperature_route_needs_fallback",
            "temperature_fallback_candidates",
            "telemetry_fallback_candidates",
            "measurement_read_due",
            "measurement_lookup_unresolved",
            "disabled_temperature_routes",
            "native_monitoring_disabled",
            "disabled_static_setting_names",
            "select_equivalent_sensor_routes",
            "packet_observation_order",
            "current_telemetry",
            "stale_packet_keys",
            "http_recovery_reason",
            "http_renewal_evidence",
            "reconcile_telemetry",
            "passive_route_index",
        )
    ]
    exec(  # noqa: S102
        compile(
            ast.Module(body=functions, type_ignores=[]), str(SENSOR_SOURCE), "exec"
        ),
        namespace,
    )
    namespace.update(
        {
            name: getattr(parameters, name)
            for name in (
                "http_field_identity",
                "http_route_alias",
                "http_property_identity",
                "same_http_route_metadata",
                "equivalent_packet_groups",
                "telemetry_equivalence_groups",
                "telemetry_structure_signature",
                "module_source_status",
                "module_route_presence",
                "unobserved_module_routes",
                "module_temperature_groups",
                "device_inventory",
                "find_device",
                "find_profile",
            )
        }
    )
    namespace["is_operating_control"] = configuration.is_operating_control
    namespace["http_packet_field"] = configuration.http_packet_field
    # Only our checked-in sensor.py methods are executed in this test harness.
    exec(  # noqa: S102
        compile(
            ast.fix_missing_locations(ast.Module(body=[entity], type_ignores=[])),
            str(SENSOR_SOURCE),
            "exec",
        ),
        namespace,
    )
    return namespace["DeltasolSensor"], namespace["reconcile_telemetry"]


def load_semantic_publication_projection():
    """Load the production timestamp-insensitive semantic projection."""
    path = SENSOR_SOURCE.with_name("configuration_entity.py")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    nodes = [
        node
        for node in tree.body
        if (
            isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name)
                and target.id == "_OBSERVATION_TIME_ATTRIBUTES"
                for target in node.targets
            )
        )
        or (
            isinstance(node, ast.FunctionDef)
            and node.name == "semantic_publication_projection"
        )
    ]
    namespace = {"Mapping": Mapping}
    exec(  # noqa: S102
        compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"),
        namespace,
    )
    return namespace["semantic_publication_projection"]


class CommunicationDiagnosticTests(unittest.TestCase):
    def test_one_projection_per_push_and_no_redundant_state_write(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        entity = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef)
            and node.name == "CommunicationDiagnosticSensor"
        )
        namespace = {
            "SensorEntity": SimpleNamespace,
            "EntityCategory": SimpleNamespace(DIAGNOSTIC="diagnostic"),
            "callback": lambda fn: fn,
        }
        exec(  # noqa: S102
            compile(
                ast.Module(body=[entity], type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            namespace,
        )
        cls = namespace["CommunicationDiagnosticSensor"]
        sensor = cls.__new__(cls)
        sensor._attr_native_value = None
        sensor._attr_extra_state_attributes = None
        sensor._summary = Mock(
            side_effect=[
                {"status": "connected", "successful_polls": 1},
                {"status": "connected", "successful_polls": 1},
                {"status": "connection_error", "successful_polls": 1},
                {"status": "connected", "successful_polls": 2},
            ]
        )
        sensor.async_write_ha_state = Mock()
        self.assertTrue(sensor._refresh_summary())
        sensor._publish_summary()
        sensor.async_write_ha_state.assert_not_called()
        sensor._publish_summary()
        self.assertEqual(sensor._attr_native_value, "connection_error")
        self.assertEqual(sensor._attr_extra_state_attributes, {"successful_polls": 1})
        sensor._publish_summary()
        self.assertEqual(sensor._attr_native_value, "connected")
        self.assertEqual(sensor._attr_extra_state_attributes, {"successful_polls": 2})
        self.assertEqual(sensor._summary.call_count, 4)
        self.assertEqual(sensor.async_write_ha_state.call_count, 2)
        self.assertEqual(
            cls._unrecorded_attributes,
            frozenset({"native_source_inventory", "passive_observation"}),
        )
        passive = {"topology": [{"receipt_age_seconds": 0.1}]}
        sensor._summary = Mock(
            return_value={
                "status": "connected",
                "successful_sessions": 3,
                "passive_observation": passive,
            }
        )
        sensor._publish_summary()
        self.assertEqual(sensor._attr_native_value, "connected")
        self.assertEqual(sensor._attr_extra_state_attributes["successful_sessions"], 3)
        self.assertEqual(
            sensor._attr_extra_state_attributes["passive_observation"], passive
        )


class TelemetryContinuityTests(unittest.TestCase):
    def test_telemetry_owner_publishes_and_withdraws_active_fallback(self):
        _, reconcile = load_sensor_properties()
        namespace = reconcile.__globals__
        namespace.update(datetime=datetime, UTC=UTC)
        path = SENSOR_SOURCE.with_name("__init__.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        owner = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef)
            and node.name == "DeltasolTelemetryCoordinator"
        )
        methods = [
            node
            for node in owner.body
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "publish_parameter_fallbacks",
                "withdraw_parameter_fallbacks",
            )
        ]
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        endpoint = namedtuple(
            "Endpoint",
            "value unit packet_at snapshot_at parameter_mapping http_packet_at",
        )(20, "°C", INITIAL_TIME, INITIAL_TIME, None, None)
        owner = SimpleNamespace(
            telemetry_observations={"sensor": (endpoint, INITIAL_TIME)},
            fallback_keys=set(),
            async_update_listeners=Mock(),
        )
        namespace["publish_parameter_fallbacks"](
            owner,
            {"sensor": None},
            {"sensor": ("Temperature", 225, 21.5, "°C")},
            SimpleNamespace(address=0x7112),
            0x2734DABC,
        )
        current, stamp = owner.telemetry_observations["sensor"]
        self.assertEqual(current.value, 21.5)
        self.assertEqual(current.parameter_mapping, "7112/2734DABC/Temperature/225")
        self.assertEqual(current.http_packet_at, INITIAL_TIME)
        self.assertIsNone(current.packet_at)
        self.assertGreaterEqual(stamp, INITIAL_TIME)
        self.assertEqual(owner.fallback_keys, {"sensor"})
        namespace["withdraw_parameter_fallbacks"](owner)
        self.assertFalse(owner.fallback_keys)
        self.assertEqual(owner.telemetry_observations["sensor"], (current, stamp))
        self.assertEqual(owner.async_update_listeners.call_count, 2)

    def test_passive_packet_candidates_preserve_exact_route_and_provenance(self):
        _, reconcile = load_sensor_properties()
        namespace = reconcile.__globals__
        namespace.update(datetime=datetime, UTC=UTC)
        path = SENSOR_SOURCE.with_name("__init__.py")
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name == "passive_packet_candidates"
        )
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        candidates = namespace["passive_packet_candidates"]
        endpoint = namedtuple(
            "Endpoint",
            "value unit bus_src bus_dest product_details packet_at snapshot_at "
            "parameter_mapping http_packet_at",
        )(
            20,
            "°C",
            "BX Plus",
            "Datalogger",
            {"serial": "gateway"},
            INITIAL_TIME,
            INITIAL_TIME,
            None,
            None,
        )
        key = "00_0010_7112_0100__000_2_0"
        other = "00_0010_7113_0100__000_2_0"
        wrong_channel = "01_0010_7112_0100__000_2_0"
        wrong_dest = "00_6651_7112_0100__000_2_0"
        wrong_unit = "00_0010_7112_0100__002_2_0"
        owner = SimpleNamespace(
            last_update_success=True,
            api=SimpleNamespace(product="km2", product_details={"serial": "gateway"}),
            data={
                key: endpoint,
                other: endpoint,
                wrong_channel: endpoint,
                wrong_dest: endpoint,
                wrong_unit: endpoint._replace(unit="bar"),
            },
            unobserved_module_keys=set(),
        )
        field = SimpleNamespace(
            field_id="000_2_0", unit_code="DegreesCelsius", unit_text="°C", type_id=1
        )
        second = SimpleNamespace(**{**vars(field), "field_id": "002_2_0"})
        catalog = SimpleNamespace(
            decode_fields=Mock(return_value=((field, 21.5), (second, 22)))
        )
        packet = SimpleNamespace(source=0x7112, destination=0x10, command=0x100)
        result = candidates(owner, catalog, packet, 0, "gateway")
        self.assertEqual(set(result), {key})
        self.assertEqual(result[key].value, 21.5)
        self.assertIsNone(result[key].packet_at)
        self.assertIsNone(result[key].snapshot_at)
        self.assertEqual(result[key].http_packet_at, INITIAL_TIME)
        self.assertEqual(owner.data[key], endpoint)
        identity = namespace["http_field_identity"]
        count = Mock(wraps=identity)
        namespace["http_field_identity"] = count
        index = namespace["passive_route_index"](
            owner.data, "gateway", owner.unobserved_module_keys
        )
        self.assertEqual(count.call_count, len(owner.data))
        count.reset_mock()
        self.assertEqual(
            candidates(owner, catalog, packet, 0, "gateway", routes=index), result
        )
        count.assert_not_called()
        namespace["http_field_identity"] = identity
        self.assertEqual(candidates(owner, catalog, packet, 0, "other"), {})
        owner.unobserved_module_keys.add(key)
        self.assertEqual(candidates(owner, catalog, packet, 0, "gateway"), {})
        owner.unobserved_module_keys.clear()
        catalog.decode_fields.return_value = ((field, 999.9),)
        self.assertEqual(candidates(owner, catalog, packet, 0, "gateway"), {})
        catalog.decode_fields.return_value = ((field, 21.5),)
        owner.data["00_0010_7112_10_0100__000_2_0"] = endpoint
        self.assertEqual(candidates(owner, catalog, packet, 0, "gateway"), {})
        owner.last_update_success = False
        self.assertEqual(candidates(owner, catalog, packet, 0, "gateway"), {})

    def test_passive_comparison_preserves_http_authority_and_reports_receipt_age(self):
        _, reconcile = load_sensor_properties()
        namespace = reconcile.__globals__
        namespace["monotonic"] = lambda: 100.0
        path = SENSOR_SOURCE.with_name("__init__.py")
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name == "compare_passive_broadcasts"
        )
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        endpoint = namedtuple("Endpoint", "value unit")
        data = {"a": endpoint(20, "W"), "b": endpoint(30, "W")}
        packet = SimpleNamespace(source=0x7112, destination=0x10, command=0x100)
        owner = SimpleNamespace(
            passive_observation={"status": "not_started"},
            _passive_catalog_status="verified",
            _passive_catalog=SimpleNamespace(
                device_name=Mock(return_value=("matched", "BX Plus"))
            ),
            api=SimpleNamespace(
                product_details={"serial": "gateway"},
                supports_parameter_access=True,
                dedicated_passive_stream=True,
                passive_broadcast_snapshot=Mock(
                    return_value=(
                        2,
                        0,
                        ((packet, 95.0, 2),),
                        ((0x7112, 0x20, 0x20, 0x0500, 99.0),),
                    )
                ),
            ),
            passive_packet_candidates=Mock(
                return_value={"a": endpoint(20, "W"), "b": endpoint(35, "W")}
            ),
            select_passive_observations=Mock(return_value=0),
            clear_passive_selection=Mock(),
            unobserved_module_keys=set(),
            telemetry_observations={"old": "retained"},
            fallback_keys={"old"},
        )
        namespace["http_field_identity"] = lambda key, endpoint: ("device", key)
        namespace["passive_route_index"] = Mock(return_value={})
        namespace["measurement_value"] = lambda endpoint, unit: endpoint.value
        compare = namespace["compare_passive_broadcasts"]
        compare(owner, data)
        result = owner.passive_observation
        self.assertEqual(result["source"], "dedicated_passive_socket")
        self.assertEqual(result["matched_field_count"], 2)
        self.assertEqual(result["equal_value_count"], 1)
        self.assertEqual(result["different_value_count"], 1)
        self.assertEqual(result["oldest_matched_receipt_seconds"], 5)
        self.assertEqual(result["observed_wire_protocols"], ["0x10", "0x20"])
        self.assertEqual(result["topology"][0]["device_label"], "BX Plus")
        self.assertEqual(result["topology"][1]["evidence"], "recent_wire_trace")
        self.assertEqual(result["topology"][1]["receipt_age_seconds"], 1)
        self.assertEqual(result["receipt_renewal"], "first_observation")
        self.assertEqual(result["newest_wire_receipt_seconds"], 1)
        self.assertFalse(result["live_authority"])
        self.assertEqual(data["b"].value, 30)
        self.assertEqual(owner.telemetry_observations, {"old": "retained"})
        self.assertEqual(owner.fallback_keys, {"old"})
        namespace["monotonic"] = lambda: 110.0
        compare(owner, data)
        self.assertEqual(owner.passive_observation["status"], "observed_no_renewal")
        self.assertEqual(owner.passive_observation["receipt_renewal"], "not_renewed")
        self.assertEqual(owner.passive_observation["newest_wire_receipt_seconds"], 11)
        owner.api.passive_broadcast_snapshot.return_value = (
            3,
            0,
            ((packet, 109.0, 3),),
            ((0x7112, 0x20, 0x31, 0x0500, 109.0),),
        )
        compare(owner, data)
        self.assertEqual(owner.passive_observation["receipt_renewal"], "renewed")
        self.assertEqual(
            owner.passive_observation["observed_wire_protocols"], ["0x10", "0x31"]
        )
        self.assertFalse(owner.passive_observation["live_authority"])
        # Independent snapshots may contain repeated exact route samples.
        # The newest receipt wins regardless of enumeration order, while
        # contradictory observations at the same instant remain unselected.
        owner.api.passive_broadcast_snapshot.return_value = (
            6,
            0,
            ((packet, 109.0, 3), (packet, 108.0, 2), (packet, 109.0, 4)),
            (),
        )
        owner.passive_packet_candidates.side_effect = [
            {"a": endpoint(20, "W"), "b": endpoint(35, "W")},
            {"a": endpoint(25, "W"), "b": endpoint(30, "W")},
            {"a": endpoint(20, "W"), "b": endpoint(36, "W")},
        ]
        compare(owner, data)
        self.assertEqual(owner.passive_observation["matched_field_count"], 2)
        self.assertEqual(owner.passive_observation["ambiguous_field_count"], 1)
        self.assertEqual(owner.passive_observation["selectable_field_count"], 1)
        self.assertEqual(owner.passive_observation["equal_value_count"], 1)
        self.assertEqual(owner.passive_observation["different_value_count"], 0)
        self.assertEqual(
            owner.select_passive_observations.call_args.args[1],
            {"a": (endpoint(20, "W"), 109.0)},
        )
        owner.passive_packet_candidates.side_effect = None
        owner.api.dedicated_passive_stream = False
        compare(owner, data)
        self.assertEqual(owner.passive_observation["source"], "shared_active_socket")
        self.assertFalse(owner.passive_observation["live_authority"])
        owner.api.passive_broadcast_snapshot.return_value = None
        compare(owner, data)
        self.assertEqual(
            owner.passive_observation,
            {
                "status": "stream_unavailable",
                "catalogue_status": "verified",
                "catalogue_available": True,
            },
        )

    def test_passive_activity_coalesces_and_publishes_only_canonical_changes(self):
        _, reconcile = load_sensor_properties()
        namespace = reconcile.__globals__
        path = SENSOR_SOURCE.with_name("__init__.py")
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "notify_passive_activity",
                "_release_passive_notification",
                "_schedule_passive_publication",
                "_publish_passive_activity",
                "stop_passive_publication",
            )
        ]
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        loop = Mock()
        owner = SimpleNamespace(
            hass=SimpleNamespace(loop=loop),
            _passive_notification_lock=Lock(),
            _passive_notification_pending=False,
            _passive_publish_handle=None,
            _http_refresh_active=False,
            _http_timing_allowed=Mock(return_value=True),
            last_update_success=True,
            telemetry_observations={"sensor": "old"},
            passive_observation={"status": "waiting_for_broadcast"},
            passive_keys=set(),
            data={"sensor": "http"},
            compare_passive_broadcasts=Mock(),
            async_update_listeners=Mock(),
            clear_passive_selection=Mock(),
        )
        for method in methods:
            setattr(owner, method.name, namespace[method.name].__get__(owner))

        for _ in range(50):
            owner.notify_passive_activity()
        loop.call_soon_threadsafe.assert_called_once_with(
            owner._schedule_passive_publication
        )
        owner._schedule_passive_publication()
        loop.call_later.assert_called_once_with(1, owner._publish_passive_activity)
        owner._publish_passive_activity()
        owner.compare_passive_broadcasts.assert_called_once_with(owner.data)
        owner.async_update_listeners.assert_not_called()
        self.assertFalse(owner._passive_notification_pending)

        def publish(data):
            owner.telemetry_observations = {"sensor": "wire"}
            owner.passive_keys.add("sensor")

        owner.compare_passive_broadcasts.side_effect = publish
        owner.notify_passive_activity()
        owner._schedule_passive_publication()
        owner._publish_passive_activity()
        self.assertEqual(owner.telemetry_observations["sensor"], "wire")
        self.assertEqual(owner.data["sensor"], "http")
        owner.async_update_listeners.assert_called_once()

        # A new frame must publish even while HTTP is in flight. The last
        # committed exact HTTP identity and native snapshot remain unchanged.
        owner._http_refresh_active = True

        def publish_during_http(data):
            owner.telemetry_observations = {"sensor": "new wire"}
            self.assertEqual(data, {"sensor": "http"})

        owner.compare_passive_broadcasts.side_effect = publish_during_http
        owner.notify_passive_activity()
        owner._schedule_passive_publication()
        owner._publish_passive_activity()
        self.assertEqual(owner.compare_passive_broadcasts.call_count, 3)
        self.assertEqual(owner.telemetry_observations["sensor"], "new wire")
        self.assertEqual(owner.async_update_listeners.call_count, 2)

        # A completed failed HTTP request is different from a pending one.
        owner.last_update_success = False
        owner._publish_passive_activity()
        self.assertEqual(owner.compare_passive_broadcasts.call_count, 3)
        owner.last_update_success = True
        owner._http_refresh_active = False
        owner.compare_passive_broadcasts.side_effect = lambda data: (
            owner.passive_keys.clear()
        )
        owner.notify_passive_activity()
        owner._schedule_passive_publication()
        owner._publish_passive_activity()
        self.assertFalse(owner.passive_keys)
        self.assertEqual(owner.async_update_listeners.call_count, 3)
        owner.notify_passive_activity()
        owner._schedule_passive_publication()
        owner._http_timing_allowed.return_value = False
        owner.stop_passive_publication()
        loop.call_later.return_value.cancel.assert_called_once()
        owner.clear_passive_selection.assert_called_once()
        owner._schedule_passive_publication()
        owner._publish_passive_activity()
        self.assertEqual(owner.compare_passive_broadcasts.call_count, 4)

        # A wire-only route becomes visible in native diagnostics even when
        # no physical sensor value or selection changes.
        owner._http_timing_allowed.return_value = True
        route = {
            "channel": 0,
            "source_address": "0x7112",
            "destination_address": "0x0010",
            "protocol": "0x31",
            "command": "0x0001",
            "device_match": "semantic_mapping_unconfirmed",
            "device_label": None,
        }
        owner.compare_passive_broadcasts.side_effect = lambda data: (
            owner.passive_observation.update(topology=[route])
        )
        owner._publish_passive_activity()
        self.assertEqual(owner.async_update_listeners.call_count, 4)
        # Receipt age alone is not a new topology or value.
        route["receipt_age_seconds"] = 2
        owner._publish_passive_activity()
        self.assertEqual(owner.async_update_listeners.call_count, 4)

    def test_passive_catalogue_retry_is_bounded_and_independent(self):
        _, reconcile = load_sensor_properties()
        namespace = reconcile.__globals__
        path = SENSOR_SOURCE.with_name("__init__.py")
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name
            in ("schedule_passive_catalog", "async_prepare_passive_observation")
        ]

        class CatalogError(Exception):
            pass

        class CatalogMissing(CatalogError):
            pass

        class CatalogUnavailable(CatalogError):
            pass

        clock = [0]
        namespace.update(
            CatalogError=CatalogError,
            CatalogMissing=CatalogMissing,
            CatalogUnavailable=CatalogUnavailable,
            DISCOVERY_START_RETRY_SECONDS=60,
            monotonic=lambda: clock[0],
        )
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        catalog = object()

        async def exercise():
            def create_task(hass, coroutine, name):
                return asyncio.create_task(coroutine, name=name)

            entry = SimpleNamespace(
                async_create_background_task=Mock(side_effect=create_task)
            )
            runtime = SimpleNamespace(passive_catalog_task=None)
            owner = SimpleNamespace(
                hass=SimpleNamespace(
                    config_entries=SimpleNamespace(
                        async_get_entry=Mock(return_value=entry)
                    )
                ),
                entry_id="test",
                api=SimpleNamespace(
                    product="km2",
                    supports_parameter_access=True,
                    dedicated_passive_stream=True,
                ),
                _http_runtime=runtime,
                _http_timing_allowed=Mock(return_value=True),
                _passive_catalog=None,
                _passive_catalog_status="not_started",
                _passive_catalog_attempts=0,
                _passive_catalog_retry_at=0,
                passive_observation={"status": "observing", "topology": ["retained"]},
                async_passive_catalog=AsyncMock(
                    side_effect=(CatalogUnavailable(), catalog)
                ),
                async_update_listeners=Mock(),
                notify_passive_activity=Mock(),
            )
            for method in methods:
                setattr(owner, method.name, namespace[method.name].__get__(owner))
            owner.schedule_passive_catalog()
            pending = runtime.passive_catalog_task
            owner.schedule_passive_catalog()
            self.assertIs(runtime.passive_catalog_task, pending)
            await pending
            self.assertEqual(owner._passive_catalog_status, "unavailable")
            self.assertEqual(owner.passive_observation["topology"], ["retained"])
            owner.schedule_passive_catalog()
            self.assertEqual(entry.async_create_background_task.call_count, 1)
            clock[0] = 60
            owner.schedule_passive_catalog()
            await runtime.passive_catalog_task
            self.assertIs(owner._passive_catalog, catalog)
            self.assertTrue(owner.passive_observation["catalogue_available"])
            owner.schedule_passive_catalog()
            self.assertEqual(owner.async_passive_catalog.await_count, 2)

            # An invalid pinned catalogue is not repeatedly downloaded.
            owner._passive_catalog = None
            owner._passive_catalog_status = "not_started"
            owner._passive_catalog_attempts = 0
            owner.async_passive_catalog.side_effect = CatalogError()
            owner.schedule_passive_catalog()
            await runtime.passive_catalog_task
            self.assertEqual(owner._passive_catalog_status, "rejected")
            clock[0] = 600
            owner.schedule_passive_catalog()
            self.assertEqual(owner.async_passive_catalog.await_count, 3)

            # Closing the existing owner never admits another acquisition.
            owner._passive_catalog_status = "not_started"
            owner._http_timing_allowed.return_value = False
            owner.schedule_passive_catalog()
            self.assertEqual(owner.async_passive_catalog.await_count, 3)

        asyncio.run(exercise())

    def test_selected_passive_receipt_uses_canonical_history_and_expires(self):
        _, reconcile = load_sensor_properties()
        namespace = reconcile.__globals__
        path = SENSOR_SOURCE.with_name("__init__.py")
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name in ("select_passive_observations", "expire_passive_selection")
        ]
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        key = "00_0010_7112_0100__000_2_0"
        endpoint = namedtuple(
            "Endpoint", "value unit parameter_mapping product_details bus_src bus_dest"
        )(20, "°C", None, {"serial": "gateway"}, "BX Plus", "Datalogger")
        data = {key: endpoint}
        owner = SimpleNamespace(
            api=SimpleNamespace(dedicated_passive_stream=True),
            _http_timing_allowed=Mock(return_value=True),
            clear_passive_selection=Mock(),
            _schedule_passive_expiry=Mock(),
            async_update_listeners=Mock(),
            _passive_receipts={},
            _passive_expiry_handle=None,
            passive_observation={},
            telemetry_observations={key: (endpoint, INITIAL_TIME)},
            fallback_keys={key},
            unobserved_module_keys=set(),
            stale_http_keys=set(),
        )
        profile = SimpleNamespace(
            telemetry_binding=Mock(return_value=(0x7112, "input/S1/temperature"))
        )
        namespace.update(
            datetime=datetime,
            UTC=UTC,
            find_profile=lambda inventory: (profile, "controller"),
            device_inventory=lambda data: data,
            http_field_identity=lambda key, endpoint: (
                key,
                endpoint.product_details["serial"],
            ),
            monotonic=lambda: 105.0,
        )
        select = namespace["select_passive_observations"]
        candidate = endpoint._replace(value=22)
        self.assertEqual(select(owner, data, {key: (candidate, 95.0)}, 100.0), 1)
        selected = owner.telemetry_observations[key]
        self.assertEqual(selected[0].value, 22)
        self.assertEqual(selected[0].parameter_mapping, "broadcast/" + key)
        self.assertFalse(owner.fallback_keys)
        self.assertEqual(data[key].value, 20)
        self.assertEqual(select(owner, data, {key: (candidate, 95.0)}, 101.0), 1)
        self.assertEqual(owner.telemetry_observations[key], selected)
        namespace["expire_passive_selection"](owner)
        self.assertFalse(owner._passive_receipts)
        self.assertEqual(owner.telemetry_observations[key], selected)
        owner.async_update_listeners.assert_called_once()
        self.assertEqual(select(owner, data, {key: (candidate, 95.0)}, 105.0), 0)
        self.assertEqual(select(owner, data, {key: (candidate, 106.0)}, 105.0), 0)
        self.assertEqual(select(owner, data, {key: (candidate, 105.0)}, 106.0), 1)
        owner.api.dedicated_passive_stream = False
        self.assertEqual(select(owner, data, {key: (candidate, 106.0)}, 107.0), 0)
        owner.clear_passive_selection.assert_called_once()

        # A recently received exact wire packet can supersede an older
        # cached HTTP packet even if the GET completed after wire receipt.
        owner.api.dedicated_passive_stream = True
        owner._passive_receipts.clear()
        owner.telemetry_observations = {key: (endpoint, datetime.now(UTC))}
        owner.stale_http_keys = {key}
        self.assertEqual(select(owner, data, {key: (candidate, 105.0)}, 110.0), 1)
        selected = owner.telemetry_observations[key]
        self.assertEqual(selected[0].value, 22)
        self.assertLess(selected[1], datetime.now(UTC))
        self.assertEqual(select(owner, data, {key: (candidate, 104.0)}, 110.0), 0)

        # A delayed frame must not displace a non-cached HTTP observation.
        owner._passive_receipts.clear()
        owner.stale_http_keys.clear()
        owner.telemetry_observations = {key: (endpoint, datetime.now(UTC))}
        self.assertEqual(select(owner, data, {key: (candidate, 105.0)}, 110.0), 0)
        self.assertEqual(owner.telemetry_observations[key][0], endpoint)

    def test_background_read_gap_uses_measured_released_grant_service(self):
        path = SENSOR_SOURCE.with_name("__init__.py")
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef) and node.name == "_background_read_gap"
        )
        namespace = {"MIN_SCAN_INTERVAL": 5, "DISCOVERY_BATCH_GAP_SECONDS": 1}
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        gap = namespace["_background_read_gap"]
        health = {
            "phase_timings": {"session": {"last_seconds": 8}},
            "last_release_confirmation": "controller_live_packet",
            "consecutive_transport_failures": 0,
        }
        owner = SimpleNamespace(
            api=SimpleNamespace(
                parameter_timing=lambda: {"cooldown_seconds": 1.5},
                parameter_transport_health=lambda: health,
            )
        )
        self.assertEqual(gap(owner), 8)
        health["phase_timings"]["session"]["last_seconds"] = 20
        self.assertEqual(gap(owner), 20)
        health["consecutive_transport_failures"] = 1
        self.assertEqual(gap(owner), 1.5)
        health["consecutive_transport_failures"] = 0
        health["last_release_confirmation"] = None
        self.assertEqual(gap(owner), 1.5)
        health["last_release_confirmation"] = "controller_live_packet"
        health["phase_timings"]["session"]["last_seconds"] = 3
        self.assertEqual(gap(owner), 1.5)

    def test_unresolved_measurement_retry_is_bounded_and_exact(self):
        _, reconcile = load_sensor_properties()
        ns = reconcile.__globals__
        due = ns["measurement_read_due"]
        unresolved = ns["measurement_lookup_unresolved"]
        plan = ("power_scalar", (("Type", 1), ("Power", 2)))
        sibling = ("temperature_scalar", (("Temperature", 3),))
        context = ("controller", 123, False, "catalogue")
        plans = {"power": plan, "temperature": sibling}
        observations = {
            "power": (None, INITIAL_TIME),
            "temperature": (None, INITIAL_TIME),
        }
        retries = {"power": (context, plan, INITIAL_TIME, 30)}
        self.assertEqual(
            due(plans, retries, context, observations, 29), {"temperature": sibling}
        )
        self.assertEqual(due(plans, retries, context, observations, 30), plans)
        self.assertFalse(retries)
        for changed_context, changed_plan, changed_stamp in (
            (("other", 123, False, "catalogue"), plan, INITIAL_TIME),
            (("controller", 124, False, "catalogue"), plan, INITIAL_TIME),
            (("controller", 123, True, "catalogue"), plan, INITIAL_TIME),
            (("controller", 123, False, "new"), plan, INITIAL_TIME),
            (context, sibling, INITIAL_TIME),
            (context, plan, UPDATE_TIME),
        ):
            retry = {"power": (context, plan, INITIAL_TIME, 30)}
            self.assertEqual(
                due(
                    {"power": changed_plan},
                    retry,
                    changed_context,
                    {"power": (None, changed_stamp)},
                    1,
                ),
                {"power": changed_plan},
            )
            self.assertFalse(retry)
        retry = {"power": (context, plan, INITIAL_TIME, 30)}
        self.assertEqual(due({}, retry, context, observations, 1), {})
        self.assertFalse(retry)
        self.assertTrue(
            unresolved(
                plan, {"Power": SimpleNamespace(status="not_resolved", index=None)}
            )
        )
        for status, index in (
            ("read_refused", 2),
            ("layout_mismatch", 99),
            ("read", 2),
        ):
            self.assertFalse(
                unresolved(plan, {"Power": SimpleNamespace(status=status, index=index)})
            )
        self.assertFalse(unresolved(plan, {}))

    def test_measurement_demand_preserves_age_until_exact_evidence_changes(self):
        _, reconcile = load_sensor_properties()
        due = reconcile.__globals__["measurement_read_due"]
        plan = ("temperature_scalar", (("Temperature", 3),))
        observations = {"z": (None, UPDATE_TIME), "a": (None, INITIAL_TIME)}
        first_due = {}
        retries = {}
        self.assertEqual(
            list(due({"z": plan}, retries, "owner", observations, 10, first_due)),
            ["z"],
        )
        plans = {"a": plan, "z": plan}
        self.assertEqual(
            list(due(plans, retries, "owner", observations, 20, first_due)),
            ["z", "a"],
        )
        retries["z"] = ("owner", plan, UPDATE_TIME, 50)
        self.assertEqual(
            list(due(plans, retries, "owner", observations, 30, first_due)), ["a"]
        )
        self.assertEqual(
            list(due(plans, retries, "owner", observations, 50, first_due)),
            ["z", "a"],
        )
        due({"a": plan}, retries, "owner", observations, 51, first_due)
        self.assertEqual(
            list(due(plans, retries, "owner", observations, 52, first_due)),
            ["a", "z"],
        )
        observations["a"] = (None, UPDATE_TIME)
        self.assertEqual(
            list(due(plans, retries, "owner", observations, 53, first_due)),
            ["z", "a"],
        )
        self.assertEqual(
            list(due(plans, retries, "other-owner", observations, 54, first_due)),
            ["a", "z"],
        )

    def test_all_configuration_platforms_use_the_existing_vbus_owner(self):
        path = SENSOR_SOURCE.with_name("configuration_entity.py")
        method = next(
            node
            for node in ast.parse(path.read_text(encoding="utf-8")).body
            if isinstance(node, ast.FunctionDef)
            and node.name == "register_configuration_entities"
        )
        registry = SimpleNamespace(
            async_get_entity_id=Mock(return_value=None),
            async_get=Mock(return_value=None),
        )
        namespace = {
            "callback": lambda fn: fn,
            "DOMAIN": "deltasol",
            "er": SimpleNamespace(async_get=lambda hass: registry),
            "obsolete_native_registrations": lambda coordinator: (set(), set()),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        register = namespace["register_configuration_entities"]
        for kind in ("select", "number", "switch", "text"):
            with self.subTest(kind=kind):
                capability = SimpleNamespace(setting=SimpleNamespace(kind=kind))
                owner = SimpleNamespace(
                    data=SimpleNamespace(
                        configuration={"uid": capability},
                        retained_settings={"uid": (capability, None)},
                    ),
                    hass=None,
                    async_add_listener=Mock(),
                )
                entry = SimpleNamespace(
                    entry_id="entry",
                    runtime_data=SimpleNamespace(vbus_coordinator=owner),
                    async_on_unload=Mock(),
                )
                add = Mock()
                entity = SimpleNamespace(unique_id="uid")
                factory = Mock(return_value=entity)
                register(entry, add, kind, factory)
                factory.assert_called_once_with(owner, capability, registration={})
                add.assert_called_once_with([entity])
                listener = owner.async_add_listener.call_args.args[0]
                listener()
                add.assert_called_once()
                entry.async_on_unload.assert_called_once_with(
                    owner.async_add_listener.return_value
                )
                # A rejected synchronous handoff must not reserve the UID.
                add.reset_mock()
                add.side_effect = RuntimeError("interrupted entity handoff")
                with self.assertRaises(RuntimeError):
                    register(entry, add, kind, factory)
                listener = owner.async_add_listener.call_args.args[0]
                add.side_effect = None
                add.reset_mock()
                listener()
                add.assert_called_once_with([entity])
                listener()
                add.assert_called_once()
        # Reset must not recreate checkpoint-only registrations before the
        # corresponding live capability is discovered again.
        owner.data.configuration = {}
        add.reset_mock()
        factory.reset_mock()
        register(entry, add, kind, factory)
        add.assert_not_called()
        factory.assert_not_called()
        listener = owner.async_add_listener.call_args.args[0]
        registry.async_get_entity_id.return_value = f"{kind}.existing"
        registry.async_get.return_value = SimpleNamespace(
            config_entry_id="other", platform="deltasol", unique_id="uid"
        )
        owner.data.configuration = {"uid": capability}
        listener()
        add.assert_not_called()
        owner.data.configuration = {}
        registry.async_get.return_value.config_entry_id = "entry"
        listener()
        add.assert_called_once_with([entity])
        # Keep the original retained-first registration order, including a
        # live override of an overlapping historical row.
        retained = SimpleNamespace(
            unique_id="retained", setting=SimpleNamespace(kind=kind)
        )
        live = SimpleNamespace(unique_id="live", setting=SimpleNamespace(kind=kind))
        override = SimpleNamespace(
            unique_id="override", setting=SimpleNamespace(kind=kind)
        )
        owner.data.configuration = {"live": live, "override": override}
        owner.data.retained_settings = {
            "retained": (retained, None),
            "override": (retained, None),
        }
        registry.async_get_entity_id.side_effect = lambda _kind, _domain, uid: (
            f"{kind}.{uid}" if uid == "retained" else None
        )
        registry.async_get.return_value = SimpleNamespace(
            config_entry_id="entry", platform="deltasol", unique_id="retained"
        )
        ordered = []
        add.reset_mock()

        def create(_owner, cap, **_kwargs):
            ordered.append(cap)
            return SimpleNamespace(unique_id=cap.unique_id)

        register(entry, add, kind, create)
        self.assertEqual(ordered, [retained, override, live])
        # HTTP-only entries retain the same telemetry and no parameter owner.
        entry.runtime_data.vbus_coordinator = None
        add.reset_mock()
        register(entry, add, "select", factory)
        add.assert_not_called()

    def test_relay_registration_retries_interrupted_handoff(self):
        path = SENSOR_SOURCE.with_name("select.py")
        setup = next(
            node
            for node in ast.parse(path.read_text(encoding="utf-8")).body
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "async_setup_entry"
        )
        entity = SimpleNamespace(unique_id="relay")
        namespace = {
            "callback": lambda fn: fn,
            "register_configuration_entities": Mock(),
            "ConfigurationSelect": object(),
            "DeltasolRelaySelect": Mock(return_value=entity),
            "relay_name": Mock(return_value="Relay"),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[setup], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        owner = SimpleNamespace(
            data=SimpleNamespace(known_relays={"relay": object()}),
            async_add_listener=Mock(),
        )
        entry = SimpleNamespace(
            runtime_data=SimpleNamespace(
                coordinator=SimpleNamespace(data={}), vbus_coordinator=owner
            ),
            async_on_unload=Mock(),
        )
        add = Mock(side_effect=RuntimeError("interrupted relay handoff"))
        with self.assertRaises(RuntimeError):
            asyncio.run(namespace["async_setup_entry"](None, entry, add))
        listener = owner.async_add_listener.call_args.args[0]
        add.side_effect = None
        add.reset_mock()
        listener()
        add.assert_called_once_with([entity])
        listener()
        add.assert_called_once()

    def test_progress_notification_defers_only_read_only_inventory(self):
        tree = ast.parse(SENSOR_SOURCE.with_name("__init__.py").read_text())
        owner = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "DeltasolVBusCoordinator"
        )
        notify = next(
            node
            for node in owner.body
            if isinstance(node, ast.FunctionDef) and node.name == "_notify_progress"
        )
        tree = ast.parse(SENSOR_SOURCE.read_text())
        status = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "DiscoveryStatusSensor"
        )
        publish = next(
            node
            for node in status.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "_publish_relay_inventory"
        )
        ns = {
            "callback": lambda function: function,
            "SelectorReadPlan": parameters.SelectorReadPlan,
            "find_profile": lambda inventory: (None, inventory),
        }
        exec(  # noqa: S102
            compile(
                ast.Module(body=[notify, publish], type_ignores=[]),
                str(SENSOR_SOURCE),
                "exec",
            ),
            ns,
        )
        controller = object()
        profile = object()
        plan = parameters.SelectorReadPlan(
            structural=(("role", 1),),
            selectors=(("role", 1), ("preference", 2)),
            references=(),
            inputs=(),
            catalog=object(),
            profile=profile,
            base=(),
            observed_settings=frozenset(),
            hardware_groups=None,
            include_preferences=True,
        )
        evidence = {
            "controller": controller,
            "profile": profile,
            "changeset": 123,
            "selector_plan": plan,
            "group_status": {"controller": "supported"},
            "module_flags": {},
            "input_catalog_digest": "exact",
            "input_catalog_status": "catalog_verified",
            "input_layout": {},
            "cached_hardware": frozenset(),
            "selector_hints": {"role": 1, "preference": 1},
            "selector_observation_times": {},
            "cached_selectors": frozenset(),
            "input_roles": {},
            "output_roles": {},
            "native_observed_setting_names": lambda _: {"existing"},
        }
        previous = SimpleNamespace(**evidence)
        relay = SimpleNamespace(
            data=SimpleNamespace(**evidence),
            last_update_success=True,
            telemetry=SimpleNamespace(
                last_update_success=True, observed_inventory=controller
            ),
            closing=False,
            defer_inventory_projection=False,
        )
        diagnostic = SimpleNamespace(
            runtime=SimpleNamespace(vbus_coordinator=relay),
            _publish_capture=Mock(),
        )
        controls = Mock()

        def listeners():
            controls()
            ns["_publish_relay_inventory"](diagnostic)

        relay.async_update_listeners = listeners
        ns["_notify_progress"](relay, previous)
        controls.assert_called_once()
        diagnostic._publish_capture.assert_not_called()
        self.assertFalse(relay.defer_inventory_projection)
        self.assertIsNone(relay._progress_control_context)
        listeners()
        diagnostic._publish_capture.assert_called_once()

        # Different verified structure, physical registration, or identity
        # must publish even at an intermediate boundary.
        for change in (
            {"controller": object()},
            {"changeset": 124},
            {"selector_plan": object()},
            {"group_status": {"controller": "not_registered_or_present"}},
            {"input_catalog_digest": None},
            {"cached_hardware": frozenset({("input", "S1")})},
            {"selector_hints": {"role": 2, "preference": 1}},
            {"selector_observation_times": {"role": INITIAL_TIME}},
            {"cached_selectors": frozenset({"role"})},
            {"input_roles": {"S1": 1}},
            {"output_roles": {"R1": 1}},
            {"native_observed_setting_names": lambda _: {"existing", "new"}},
            {"native_observed_setting_names": lambda _: set()},
        ):
            with self.subTest(change=change):
                diagnostic._publish_capture.reset_mock()
                relay.data = SimpleNamespace(**{**evidence, **change})
                ns["_notify_progress"](relay, previous)
                diagnostic._publish_capture.assert_called_once()
                self.assertFalse(relay.defer_inventory_projection)

        diagnostic._publish_capture.reset_mock()
        relay.data = SimpleNamespace(
            **{**evidence, "selector_hints": {"role": 1, "preference": 2}}
        )
        ns["_notify_progress"](relay, previous)
        diagnostic._publish_capture.assert_not_called()

        # Dated renewal of the same role is presentation-only at an
        # intermediate boundary. A changed role, first dated evidence, or
        # historical withdrawal must still publish immediately.
        row = parameters.ParameterObservation(10, 1, "read")
        stamp = INITIAL_TIME
        dated = {
            **evidence,
            "input_roles": {"S1": (row, stamp)},
            "output_roles": {"R1": (row, stamp)},
            "selector_observation_times": {"role": stamp},
        }
        prior = SimpleNamespace(**dated)
        for changes, deferred in (
            (
                {
                    "input_roles": {"S1": (row, stamp + timedelta(seconds=1))},
                    "output_roles": {"R1": (row, stamp + timedelta(seconds=1))},
                },
                True,
            ),
            ({"input_roles": {"S1": (row, None)}}, False),
            (
                {"selector_observation_times": {"role": stamp + timedelta(seconds=1)}},
                True,
            ),
            ({"selector_observation_times": {}}, False),
            (
                {
                    "output_roles": {
                        "R1": (parameters.ParameterObservation(10, 2, "read"), stamp)
                    }
                },
                False,
            ),
            ({"cached_hardware": frozenset({("input", "S1")})}, False),
        ):
            with self.subTest(role_renewal=changes):
                diagnostic._publish_capture.reset_mock()
                controls.reset_mock()
                relay.data = SimpleNamespace(**{**dated, **changes})
                ns["_notify_progress"](relay, prior)
                controls.assert_called_once()
                self.assertEqual(
                    diagnostic._publish_capture.call_count, int(not deferred)
                )
                listeners()
                self.assertEqual(
                    diagnostic._publish_capture.call_count, 1 + int(not deferred)
                )

        diagnostic._publish_capture.reset_mock()
        relay.data = SimpleNamespace(**evidence)
        relay.telemetry.observed_inventory = object()
        ns["_notify_progress"](relay, previous)
        diagnostic._publish_capture.assert_called_once()
        relay.telemetry.observed_inventory = controller
        relay.telemetry.last_update_success = False
        diagnostic._publish_capture.reset_mock()
        ns["_notify_progress"](relay, previous)
        diagnostic._publish_capture.assert_called_once()

        relay.telemetry.last_update_success = True
        # Identical immutable progress needs no new owner projection.
        owner_names = Mock(side_effect=RuntimeError("owner projection"))
        same = SimpleNamespace(
            **{**evidence, "native_observed_setting_names": owner_names}
        )
        relay.data = same
        ns["_notify_progress"](relay, same)
        owner_names.assert_not_called()
        self.assertFalse(relay.defer_inventory_projection)
        self.assertIsNone(relay._progress_control_context)

        # A failed owner comparison must not leave transient progress flags
        # set or publish partially derived inventory.
        relay.defer_inventory_projection = True
        relay._progress_control_context = (previous, same)
        relay.async_update_listeners = Mock()
        with self.assertRaisesRegex(RuntimeError, "owner projection"):
            ns["_notify_progress"](relay, previous)
        relay.async_update_listeners.assert_not_called()
        self.assertFalse(relay.defer_inventory_projection)
        self.assertIsNone(relay._progress_control_context)

        relay.data = SimpleNamespace(**evidence)
        relay.async_update_listeners = Mock(side_effect=RuntimeError("listener"))
        with self.assertRaises(RuntimeError):
            ns["_notify_progress"](relay, previous)
        self.assertFalse(relay.defer_inventory_projection)

    def test_discovery_publication_preserves_evidence_without_duplicate_writes(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        classes = [
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef)
            and node.name
            in ("DiscoverySensor", "DiscoveryStatusSensor", "DiscoveryProgressSensor")
        ]

        class Sensor:
            _attr_native_value = None
            _attr_extra_state_attributes = None

            def async_on_remove(self, remove):
                removers.append(remove)

        removers = []
        hardware = Mock(return_value={"status": "observed"})
        namespace = {
            "SensorEntity": Sensor,
            "EntityCategory": SimpleNamespace(DIAGNOSTIC="diagnostic"),
            "DeviceInfo": dict,
            "PERCENTAGE": "%",
            "callback": lambda fn: fn,
            "physical_identifier": lambda *_: ("deltasol", "controller"),
            "controller_discovery_summary": hardware,
            "ERROR_CODES": {"authentication": "authentication"},
        }
        exec(  # noqa: S102
            compile(
                ast.Module(body=classes, type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            namespace,
        )
        relay = SimpleNamespace(
            defer_inventory_projection=False,
            async_add_listener=Mock(),
            data=object(),
            last_update_success=True,
            _configuration_catalog=Mock(return_value=None),
        )
        runtime = SimpleNamespace(
            capture=None,
            capture_needs_confirmation=False,
            stop_capture=False,
            checkpoint_error=None,
            capture_listeners=set(),
            coordinator=SimpleNamespace(
                hass=None,
                async_add_listener=Mock(),
                structure_revision=1,
                last_update_success=True,
                stale_http_keys=set(),
                unobserved_module_keys=set(),
                passive_keys=set(),
                fallback_keys=set(),
            ),
            vbus_coordinator=relay,
        )
        entry = SimpleNamespace(entry_id="entry", runtime_data=runtime)
        status = namespace["DiscoveryStatusSensor"](entry, "controller")
        progress = namespace["DiscoveryProgressSensor"](entry, "controller")
        self.assertEqual(
            status._unrecorded_attributes, frozenset({"hardware_discovery"})
        )
        self.assertNotIn("rpt_settings", status._unrecorded_attributes)
        self.assertEqual(
            status._attr_extra_state_attributes["hardware_discovery"],
            {"status": "observed"},
        )
        for entity in (status, progress):
            entity.async_write_ha_state = Mock()
            asyncio.run(entity.async_added_to_hass())
        self.assertEqual(status._attr_native_value, "not_started")
        self.assertEqual(progress._attr_native_value, 0)
        self.assertEqual(len(runtime.capture_listeners), 2)
        hardware.assert_called_once()
        for listener in runtime.capture_listeners:
            listener()
        hardware.assert_called_once()
        status.async_write_ha_state.assert_not_called()
        progress.async_write_ha_state.assert_not_called()

        runtime.capture = SimpleNamespace(
            status="running",
            error=None,
            progress_percent=25,
            summary=lambda: {"scanned_count": 1},
        )
        for listener in runtime.capture_listeners:
            listener()
        self.assertEqual(status._attr_native_value, "running")
        self.assertEqual(progress._attr_native_value, 25)
        self.assertEqual(status._attr_extra_state_attributes["scanned_count"], 1)
        for _ in range(3):
            for listener in runtime.capture_listeners:
                listener()
        status.async_write_ha_state.assert_called_once()
        progress.async_write_ha_state.assert_called_once()

        hardware.assert_called_once()
        # Source quality can change even on an identical VBus snapshot.
        hardware.return_value = {"status": "controller_unavailable"}
        runtime.coordinator.last_update_success = False
        status._publish_relay_inventory()
        self.assertEqual(status.async_write_ha_state.call_count, 2)
        self.assertEqual(
            status._attr_extra_state_attributes["hardware_discovery"],
            {"status": "controller_unavailable"},
        )

        relay.data = SimpleNamespace(
            incomplete=True,
            inventory_cursor=object(),
            inventory_pending=(frozenset({"unresolved"}), None),
        )
        hardware.return_value = {"status": "incomplete"}
        status._publish_relay_inventory()
        self.assertEqual(status.async_write_ha_state.call_count, 3)
        self.assertEqual(
            status._attr_extra_state_attributes["hardware_discovery"],
            {"status": "incomplete"},
        )
        relay.last_update_success = False
        hardware.return_value = {"status": "controller_unavailable"}
        status._publish_relay_inventory()
        self.assertEqual(status.async_write_ha_state.call_count, 4)
        self.assertEqual(
            status._attr_extra_state_attributes["hardware_discovery"],
            {"status": "controller_unavailable"},
        )
        relay.last_update_success = True
        relay.data = SimpleNamespace(
            incomplete=False,
            inventory_cursor=None,
            inventory_pending=None,
        )
        runtime.capture.status = "running"
        runtime.capture.summary = lambda: {"scanned_count": 597}
        status._publish_relay_inventory()
        self.assertEqual(status.async_write_ha_state.call_count, 5)
        runtime.stop_capture = True
        status._publish_capture()
        self.assertEqual(status._attr_native_value, "pausing")
        runtime.capture_needs_confirmation = True
        status._publish_capture()
        progress._publish_capture()
        self.assertEqual(status._attr_native_value, "awaiting_controller")
        self.assertIsNone(progress._attr_native_value)

        runtime.capture_needs_confirmation = False
        runtime.stop_capture = False
        runtime.capture.status = "incomplete"
        runtime.capture.error = "authentication"
        runtime.checkpoint_error = "checkpoint"
        status._publish_capture()
        self.assertEqual(status._attr_native_value, "incomplete")
        self.assertEqual(
            status._attr_extra_state_attributes["last_error"], "authentication"
        )
        self.assertEqual(
            status._attr_extra_state_attributes["checkpoint_error"], "checkpoint"
        )
        runtime.capture.status = "complete"
        runtime.capture.progress_percent = 100
        runtime.capture.error = None
        status._publish_capture()
        progress._publish_capture()
        self.assertEqual(status._attr_native_value, "complete")
        self.assertEqual(progress._attr_native_value, 100)
        self.assertEqual(hardware.call_count, 5)
        # Each independent hardware input invalidates the presentation.
        for change in (
            lambda: setattr(relay, "data", object()),
            lambda: setattr(runtime.coordinator, "structure_revision", 2),
            lambda: runtime.coordinator.stale_http_keys.add("S1"),
            lambda: runtime.coordinator.unobserved_module_keys.add("R1"),
            lambda: runtime.coordinator.passive_keys.add("S1"),
            lambda: runtime.coordinator.passive_keys.remove("S1"),
            lambda: runtime.coordinator.fallback_keys.add("S1"),
            lambda: runtime.coordinator.fallback_keys.remove("S1"),
            lambda: setattr(relay, "_hardware_refresh_after", "rotation pending"),
            lambda: setattr(relay, "last_update_success", False),
            lambda: setattr(relay, "_last_reconciled_at", "renewed"),
            lambda: setattr(relay._configuration_catalog, "return_value", object()),
        ):
            count = hardware.call_count
            change()
            status._publish_capture()
            self.assertEqual(hardware.call_count, count + 1)
            status._publish_capture()
            self.assertEqual(hardware.call_count, count + 1)
        for remove in removers:
            remove()
        self.assertFalse(runtime.capture_listeners)

    def test_progress_filters_only_unchanged_live_controller_callbacks(self):
        tree = ast.parse(SENSOR_SOURCE.with_name("__init__.py").read_text())
        owner = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "DeltasolVBusCoordinator"
        )
        methods = [
            node
            for node in owner.body
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "async_add_listener",
                "async_update_listeners",
                "_progress_control_source_current",
                "_unchanged_progress_control",
                "_notify_progress",
            )
        ]

        class NativeCoordinator:
            def async_add_listener(self, update_callback, context=None):
                self.listeners.append((update_callback, context))
                return lambda: self.listeners.remove((update_callback, context))

            def async_update_listeners(self):
                for listener, _context in tuple(self.listeners):
                    listener()

        ns = {
            "callback": lambda function: function,
            "DataUpdateCoordinator": NativeCoordinator,
            "SelectorReadPlan": parameters.SelectorReadPlan,
            "find_profile": lambda inventory: (None, inventory),
            "find_device": lambda inventory, address: (
                module_device if address == module_device.address else None
            ),
        }
        owner.body = methods
        exec(  # noqa: S102
            compile(
                ast.Module(body=[owner], type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            ns,
        )
        relay = ns["DeltasolVBusCoordinator"]()
        relay.listeners = []
        relay.closing = False
        relay._progress_control_context = None
        relay._native_function_device_registration = None
        controller = object()
        module_device = SimpleNamespace(address=0x6651)
        profile = object()
        plan = parameters.SelectorReadPlan(
            structural=(),
            selectors=(),
            references=(),
            inputs=(),
            catalog=object(),
            profile=profile,
            base=(),
            observed_settings=frozenset(),
            hardware_groups=None,
            include_preferences=True,
        )
        relay.last_update_success = True
        relay.recent_relay_actions = ()
        relay._pending_relay_recovery = set()
        relay.telemetry = SimpleNamespace(
            last_update_success=True,
            observed_inventory=controller,
            has_action_identity=Mock(return_value=True),
        )
        caps = {
            str(i): SimpleNamespace(
                device=controller, setting=SimpleNamespace(name=str(i))
            )
            for i in range(100)
        }

        def snapshot(*, changed=(), missing=(), retry=(), reasons=(), withdrawn=()):
            live = {uid: cap for uid, cap in caps.items() if uid not in missing}
            return SimpleNamespace(
                controller=controller,
                profile=profile,
                changeset=123,
                selector_plan=plan,
                group_status={},
                module_flags={},
                input_catalog_digest="exact",
                input_catalog_status="verified",
                input_layout={},
                cached_hardware=frozenset(),
                selector_hints={},
                selector_observation_times={},
                cached_selectors=frozenset(),
                input_roles={},
                output_roles={},
                configuration=live,
                capabilities={},
                native_observed_setting_names=lambda _: {
                    cap.setting.name for cap in live.values()
                },
                command_binding=lambda uid: None if uid in withdrawn else live.get(uid),
                last_observation=lambda uid: (
                    live.get(uid),
                    UPDATE_TIME if uid in changed else INITIAL_TIME,
                ),
                retry_counts=dict.fromkeys(retry, 1),
                property_reasons=dict.fromkeys(reasons, "inactive"),
            )

        controls = {uid: Mock() for uid in caps}
        removers = {
            uid: relay.async_add_listener(control, ("deltasol_configuration", uid))
            for uid, control in controls.items()
        }
        unscoped = Mock()
        relay.async_add_listener(unscoped)

        def publish(previous, current, *, scoped=True, final=False):
            relay.data = current
            if scoped:
                relay._notify_progress(previous)
            else:
                if final:
                    relay._progress_control_context = (previous, current)
                relay.async_update_listeners()
            self.assertIsNone(relay._progress_control_context)
            self.assertFalse(relay.defer_inventory_projection)

        first = snapshot()
        publish(first, first)
        self.assertEqual(sum(c.call_count for c in controls.values()), 100)
        second = snapshot(changed=("1",), retry=("2",), reasons=("3",))
        publish(first, second, scoped=False, final=True)
        self.assertEqual(sum(c.call_count for c in controls.values()), 103)
        for uid in ("1", "2", "3"):
            self.assertEqual(controls[uid].call_count, 2)
        third = snapshot(changed=("1",), retry=("2",), reasons=("3",), withdrawn=("4",))
        publish(second, third)
        self.assertEqual(controls["4"].call_count, 2)
        fourth = snapshot(missing=("5",), withdrawn=("4",))
        publish(third, fourth)
        self.assertEqual(controls["5"].call_count, 2)
        self.assertEqual(unscoped.call_count, 4)
        # Full source/action/final updates always reach every subscription.
        publish(fourth, fourth, scoped=False)
        self.assertEqual(unscoped.call_count, 5)
        self.assertEqual(controls["0"].call_count, 2)
        publish(fourth, fourth)
        # The successful full publication is an exact progress baseline.
        self.assertEqual(controls["0"].call_count, 2)
        removers["0"]()
        publish(fourth, fourth, scoped=False)
        self.assertEqual(controls["0"].call_count, 2)

        def total():
            return sum(control.call_count for control in controls.values())

        # Independent source loss and identity/layout changes must never
        # suppress a native callback, even with identical property evidence.
        for target, attr, value in (
            (relay, "last_update_success", False),
            (relay.telemetry, "last_update_success", False),
            (relay.telemetry, "observed_inventory", object()),
            (relay, "closing", True),
        ):
            with self.subTest(attr=attr):
                previous_value = getattr(target, attr)
                setattr(target, attr, value)
                before = total()
                publish(fourth, fourth)
                self.assertEqual(total() - before, 99)
                setattr(target, attr, previous_value)
                publish(fourth, fourth)
        fifth = snapshot()
        fifth.changeset = 124
        before = total()
        publish(fourth, fifth)
        self.assertEqual(total() - before, 99)
        module = snapshot()
        module.configuration["6"] = SimpleNamespace(
            device=SimpleNamespace(address=0x6652), setting=caps["6"].setting
        )
        publish(fifth, module)
        before = controls["6"].call_count
        publish(module, module)
        self.assertEqual(controls["6"].call_count, before + 1)
        controls["7"].side_effect = RuntimeError("listener")
        changed = snapshot(changed=("7",))
        relay.data = changed
        with self.assertRaises(RuntimeError):
            relay._notify_progress(module)
        self.assertIsNone(relay._progress_control_context)
        self.assertFalse(relay.defer_inventory_projection)
        controls["7"].side_effect = None
        before = controls["7"].call_count
        publish(changed, changed)
        self.assertEqual(controls["7"].call_count, before + 1)

        # A current module setting may skip an unchanged projection, but
        # retained/missing or denied module identity never does.
        observed = snapshot()
        observed.configuration["6"] = SimpleNamespace(
            device=module_device, setting=caps["6"].setting
        )
        publish(changed, observed)
        before = controls["6"].call_count
        publish(observed, observed)
        self.assertEqual(controls["6"].call_count, before)
        relay.telemetry.has_action_identity.return_value = False
        publish(observed, observed)
        self.assertEqual(controls["6"].call_count, before + 1)
        relay.telemetry.has_action_identity.return_value = True
        publish(observed, observed)
        self.assertEqual(controls["6"].call_count, before + 2)
        publish(observed, observed)
        self.assertEqual(controls["6"].call_count, before + 2)

        # Controller relays with no action history can skip the expensive
        # projection; pending recovery and any action history cannot.
        cap = SimpleNamespace(device=controller)
        observed.capabilities["relay"] = cap
        original_binding = observed.command_binding
        original_observation = observed.last_observation
        observed.command_binding = lambda uid: (
            cap if uid == "relay" else original_binding(uid)
        )
        observed.last_observation = lambda uid: (
            (cap, INITIAL_TIME) if uid == "relay" else original_observation(uid)
        )
        control = Mock()
        relay.async_add_listener(control, ("deltasol_relay", "relay"))
        publish(observed, observed)
        publish(observed, observed)
        control.assert_called_once()
        relay._pending_relay_recovery.add("relay")
        publish(observed, observed)
        self.assertEqual(control.call_count, 2)
        relay._pending_relay_recovery.clear()
        relay.recent_relay_actions = ({"outcome": "confirmed"},)
        publish(observed, observed)
        self.assertEqual(control.call_count, 3)
        relay.recent_relay_actions = ()
        publish(observed, observed)
        self.assertEqual(control.call_count, 4)
        publish(observed, observed)
        self.assertEqual(control.call_count, 4)
        publish(observed, observed, scoped=False)
        self.assertEqual(control.call_count, 5)

    def test_inventory_invalidation_requires_complete_revalidation(self):
        tree = ast.parse(SENSOR_SOURCE.with_name("__init__.py").read_text())
        relay = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "DeltasolVBusCoordinator"
        )
        methods = [
            node
            for node in relay.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "invalidate_inventory_refresh"
        ]
        ns = {"datetime": datetime, "UTC": UTC}
        exec(  # noqa: S102
            compile(
                ast.Module(body=methods, type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            ns,
        )
        coordinator = SimpleNamespace(
            _inventory_revision=0,
            _measurement_retries={"old": ()},
            _last_full_attempt=40,
        )
        invalidate = ns["invalidate_inventory_refresh"]
        invalidate(coordinator)
        self.assertIsNone(coordinator._last_full_attempt)
        self.assertEqual(coordinator._inventory_revision, 1)
        self.assertFalse(coordinator._measurement_retries)
        coordinator._last_full_attempt = 100
        invalidate(coordinator)
        self.assertIsNone(coordinator._last_full_attempt)
        self.assertEqual(coordinator._inventory_revision, 2)

    def test_structure_signature_ignores_measurements_and_source_quality(self):
        _, reconcile = load_sensor_properties()
        signature = reconcile.__globals__["telemetry_structure_signature"]
        endpoint = SimpleNamespace(
            product_details={"serial": "serial"},
            bus_src="Controller",
            bus_dest="Broadcast",
            name="Temperature",
            unit="°C",
            value=40,
            packet_at=INITIAL_TIME,
        )
        original = signature({"route": endpoint})
        endpoint.value = 42
        endpoint.packet_at = UPDATE_TIME
        endpoint.parameter_mapping = "vbus"
        self.assertEqual(signature({"route": endpoint}), original)
        self.assertNotEqual(signature({"new": endpoint}), original)
        self.assertNotEqual(signature({}), original)
        for attribute, changed in (
            ("unit", "°F"),
            ("name", "Other"),
            ("bus_src", "Module"),
            ("bus_dest", "Controller"),
            ("product_details", {"serial": "other"}),
        ):
            previous = getattr(endpoint, attribute)
            setattr(endpoint, attribute, changed)
            self.assertNotEqual(signature({"route": endpoint}), original)
            setattr(endpoint, attribute, previous)

    def test_sensor_identity_preserves_entry_ownership(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        functions = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name in ("sensor_identity", "registered_sensor_ids")
        ]
        ns = {"DOMAIN": "deltasol"}
        exec(  # noqa: S102
            compile(
                ast.Module(body=functions, type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            ns,
        )
        identity = ns["sensor_identity"]
        entries = {}
        registry = SimpleNamespace(
            async_get_entity_id=lambda platform, domain, uid: (
                uid if uid in entries else None
            ),
            async_get=lambda uid: SimpleNamespace(config_entry_id=entries[uid]),
        )
        self.assertEqual(identity(registry, "first", "serial", "field"), "serial_field")
        entries["field"] = "first"
        self.assertEqual(identity(registry, "first", "serial", "field"), "field")
        entries["serial_field"] = "second"
        self.assertEqual(identity(registry, "first", "serial", "field"), "field")
        self.assertEqual(
            identity(registry, "second", "serial", "field"), "serial_field"
        )
        self.assertIsNone(identity(registry, "third", "serial", "field"))
        entries["serial_field"] = "first"
        self.assertEqual(
            ns["registered_sensor_ids"](registry, "first", "serial", "field"),
            ("serial_field", "field"),
        )
        self.assertEqual(
            ns["registered_sensor_ids"](registry, "other", "serial", "field"), ()
        )
        # The projection already enumerated native registry rows in this
        # entry. Reuse that invocation-local sensor identity set, keeping the
        # same scoped-before-legacy ordering without repeated registry calls.
        no_lookup = SimpleNamespace(
            async_get_entity_id=Mock(side_effect=AssertionError("redundant lookup")),
            async_get=Mock(side_effect=AssertionError("redundant lookup")),
        )
        for registered, expected in (
            ({"serial_field", "field"}, ("serial_field", "field")),
            ({"field"}, ("field",)),
            ({"serial_field"}, ("serial_field",)),
            ({"other_field"}, ()),
            (set(), ()),
        ):
            self.assertEqual(
                ns["registered_sensor_ids"](
                    no_lookup, "first", "serial", "field", registered_uids=registered
                ),
                expected,
            )

    def test_reset_and_setup_share_native_telemetry_registration_plan(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        names = {
            "registered_sensor_ids",
            "sensor_identity",
            "sensor_registration_plan",
            "module_command_field",
        }
        namespace = {"DOMAIN": "deltasol"}
        exec(  # noqa: S102
            compile(
                ast.Module(
                    body=[
                        node
                        for node in tree.body
                        if isinstance(node, ast.FunctionDef) and node.name in names
                    ],
                    type_ignores=[],
                ),
                str(SENSOR_SOURCE),
                "exec",
            ),
            namespace,
        )
        endpoint = SimpleNamespace(product_details={"serial": "serial"})
        known = dict.fromkeys(
            ("old", "temperature", "alias", "command", "absent", "collision", "new"),
            endpoint,
        )
        current = {key: value for key, value in known.items() if key != "old"}
        rows = {
            "sensor.legacy": SimpleNamespace(config_entry_id="entry"),
            "sensor.foreign": SimpleNamespace(config_entry_id="other"),
        }
        uids = {"old": "sensor.legacy", "serial_collision": "sensor.foreign"}
        registry = SimpleNamespace(
            async_get_entity_id=lambda kind, domain, uid: uids.get(uid),
            async_get=rows.get,
        )
        profile = SimpleNamespace(
            telemetry_binding=lambda key, endpoint, controller: (
                (0x7112, "command/R1") if key == "command" else None
            )
        )
        groups = dict.fromkeys(("temperature", "alias"), ("temperature", "alias"))
        plan = namespace["sensor_registration_plan"]
        expected = {
            "old": "old",
            "serial_temperature": "temperature",
            "serial_new": "new",
        }
        self.assertEqual(
            plan(
                registry, "entry", known, current, groups, {"absent"}, profile, object()
            ),
            (expected, {"serial_collision"}),
        )
        self.assertEqual(
            plan(
                registry,
                "entry",
                known,
                current,
                groups,
                {"absent"},
                profile,
                object(),
                registered={"serial_temperature": "temperature"},
            ),
            ({"old": "old", "serial_new": "new"}, {"serial_collision"}),
        )
        # Existing aliases/transport registrations retain their native IDs;
        # a deleted or historical-only field never creates a replacement.
        uids["serial_command"] = "sensor.legacy"
        uids["alias"] = "sensor.legacy"
        planned, _ = plan(
            registry, "entry", known, current, groups, {"absent"}, profile, object()
        )
        self.assertNotIn("serial_temperature", planned)
        self.assertEqual(planned["alias"], "alias")
        self.assertEqual(planned["serial_command"], "command")

    def test_registry_reset_preserves_references_and_requires_exact_review(self):
        import json
        from hashlib import sha256

        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        names = {
            "module_command_field",
            "command_registry_candidates",
            "canonical_sensor_groups",
            "canonical_sensor_primary",
            "registry_reset_metadata",
            "registry_reset_device_metadata",
            "registry_reset_plan",
            "apply_registry_reset",
            "registry_reset_readback",
        }
        namespace = {
            "DOMAIN": "deltasol",
            "json": json,
            "sha256": sha256,
            "er": SimpleNamespace(
                RegistryEntryHider=SimpleNamespace(INTEGRATION="integration"),
                RegistryEntryDisabler=SimpleNamespace(INTEGRATION="integration"),
            ),
        }
        exec(  # noqa: S102
            compile(
                ast.Module(
                    body=[
                        node
                        for node in tree.body
                        if isinstance(node, ast.FunctionDef) and node.name in names
                    ],
                    type_ignores=[],
                ),
                str(SENSOR_SOURCE),
                "exec",
            ),
            namespace,
        )

        def row(uid, **changes):
            return SimpleNamespace(
                **{
                    "entity_id": f"sensor.{uid}",
                    "unique_id": uid,
                    "config_entry_id": "entry",
                    "platform": "deltasol",
                    "device_id": "device",
                    "name": None,
                    "original_name": uid,
                    "disabled_by": None,
                    "hidden_by": None,
                    "options": {},
                    **changes,
                }
            )

        command = row("command")
        protected = row("used")
        primary = row("direct")
        alias = row(
            "aggregate",
            options={
                "deltasol": {"canonical_alias_of": "direct", "canonical_hidden": True}
            },
            hidden_by="integration",
        )
        unhidden = row(
            "unhidden",
            options={
                "deltasol": {"canonical_alias_of": "direct", "canonical_hidden": True}
            },
        )
        foreign = row("serial_command", config_entry_id="other")
        freed = row("released")
        customized = row("customized", options={"deltasol": {"user_option": "keep"}})
        rows = [
            command,
            protected,
            primary,
            alias,
            unhidden,
            foreign,
            freed,
            customized,
        ]
        endpoint = SimpleNamespace(product_details={"serial": "serial"})
        current = dict.fromkeys(
            ("command", "used", "direct", "aggregate", "unhidden"), endpoint
        )
        profile = SimpleNamespace(
            telemetry_binding=lambda key, endpoint, controller: (
                (0x6651, "command/R1/1/speed") if key in ("command", "used") else None
            )
        )
        controller = SimpleNamespace(native_key="serial/00/7112")
        groups = dict.fromkeys(
            ("direct", "aggregate", "unhidden"), ("direct", "aggregate", "unhidden")
        )
        consumers = {protected.entity_id: ["automation.uses"]}

        def references(entity_id):
            return consumers.get(entity_id, [])

        plan = namespace["registry_reset_plan"](
            rows,
            "entry",
            current,
            profile,
            controller,
            groups,
            references,
            obsolete={("sensor", freed.unique_id), ("sensor", customized.unique_id)},
            expected_native={
                ("sensor", "direct"),
                ("sensor", "missing_function"),
                ("select", "missing_relay"),
            },
        )
        self.assertEqual(
            plan["expected_native"],
            [
                {"kind": "select", "unique_id": "missing_relay"},
                {"kind": "sensor", "unique_id": "missing_function"},
            ],
        )
        self.assertEqual(
            {item["entity_id"] for item in plan["remove"]},
            {command.entity_id, alias.entity_id, freed.entity_id},
        )
        self.assertEqual(
            {item["entity_id"] for item in plan["protected"]},
            {protected.entity_id, customized.entity_id, unhidden.entity_id},
        )
        registry = SimpleNamespace(
            async_get=lambda eid: next(
                (row for row in rows if row.entity_id == eid), None
            ),
            async_remove=Mock(),
        )
        apply = namespace["apply_registry_reset"]
        with self.assertRaises(ValueError):
            apply(registry, plan, "entry", "stale")
        command.name = "New user name"
        with self.assertRaises(ValueError):
            apply(registry, plan, "entry", plan["review"])
        registry.async_remove.assert_not_called()
        command.name = None
        # References can change after the preview. Unknown is not unused.
        for observed in (None, ["automation.new_consumer"]):
            with self.assertRaises(ValueError):
                apply(
                    registry,
                    plan,
                    "entry",
                    plan["review"],
                    references=lambda eid, observed=observed: (
                        observed if eid == command.entity_id else []
                    ),
                )
        registry.async_remove.assert_not_called()
        unknown = namespace["registry_reset_plan"](
            rows,
            "entry",
            current,
            profile,
            controller,
            groups,
            lambda eid: None if eid == command.entity_id else references(eid),
        )
        self.assertNotIn(
            command.entity_id, {item["entity_id"] for item in unknown["remove"]}
        )
        self.assertIn(
            command.entity_id, {item["entity_id"] for item in unknown["protected"]}
        )
        result = apply(registry, plan, "entry", plan["review"], references=references)
        self.assertEqual(
            set(result["removed"]),
            {command.entity_id, alias.entity_id, freed.entity_id},
        )
        self.assertIsNone(result["failure"])
        retained = [row for row in rows if row.entity_id not in result["removed"]]
        registry.async_get = lambda eid: next(
            (row for row in retained if row.entity_id == eid), None
        )
        registry.async_get_entity_id = lambda kind, platform, uid: next(
            (
                row.entity_id
                for row in retained
                if row.unique_id == uid and row.platform == platform
            ),
            None,
        )
        device_registry = SimpleNamespace(async_get=lambda _: None)
        result["reload_succeeded"] = True

        def readback(registry, device_registry, plan, result):
            return namespace["registry_reset_readback"](
                registry, device_registry, plan, result, references=references
            )

        pending = readback(registry, device_registry, plan, result)
        self.assertEqual(pending["status"], "incomplete")
        self.assertEqual(pending["pending_native_rebuild"], plan["expected_native"])
        retained.extend(
            (
                row("missing_relay", entity_id="select.missing_relay"),
                row("missing_function"),
            )
        )
        rebuilt = readback(registry, device_registry, plan, result)
        self.assertEqual(rebuilt["status"], "observed")
        unhidden.options["deltasol"].pop("canonical_hidden")
        self.assertEqual(
            readback(registry, device_registry, plan, result)["status"], "observed"
        )
        observe = namespace["registry_reset_readback"]
        for status in (
            "discovery_pending",
            "controller_unverified",
            "catalogue_unverified",
        ):
            evidence = observe(
                registry,
                device_registry,
                plan,
                result,
                references=references,
                inventory_status=status,
            )
            self.assertEqual(evidence["status"], "incomplete")
            self.assertEqual(evidence["inventory_status"], status)
        additional = {("sensor", "newly_discovered"), ("sensor", "direct")}
        evidence = observe(
            registry,
            device_registry,
            plan,
            result,
            references=references,
            current_expected=additional,
        )
        self.assertEqual(evidence["status"], "incomplete")
        self.assertEqual(
            evidence["pending_native_rebuild"],
            [
                {"kind": "sensor", "unique_id": "newly_discovered"},
            ],
        )
        retained.append(row("newly_discovered"))
        evidence = observe(
            registry,
            device_registry,
            plan,
            result,
            references=references,
            current_expected=additional,
        )
        self.assertEqual(evidence["status"], "observed")
        evidence = observe(
            registry,
            device_registry,
            plan,
            result,
            references=references,
            current_expected=additional,
            unresolved_owners={("sensor", "unresolved")},
        )
        self.assertEqual(evidence["status"], "incomplete")
        self.assertEqual(
            evidence["unresolved_native_owners"],
            [
                {"kind": "sensor", "unique_id": "unresolved"},
            ],
        )
        retained.pop()
        self.assertEqual(
            {item["entity_id"] for item in rebuilt["rebuilt_native"]},
            {"select.missing_relay", "sensor.missing_function"},
        )
        retained[-1].config_entry_id = "foreign"
        self.assertEqual(
            readback(registry, device_registry, plan, result)["pending_native_rebuild"],
            [{"kind": "sensor", "unique_id": "missing_function"}],
        )
        retained[-1].config_entry_id = "entry"
        consumers[protected.entity_id] = []
        customized.options["deltasol"]["user_option"] = "changed"
        evidence = readback(registry, device_registry, plan, result)
        self.assertEqual(evidence["status"], "incomplete")
        self.assertEqual(evidence["retained_references_changed"], [protected.entity_id])
        self.assertEqual(evidence["retained_entities_changed"], [customized.entity_id])
        consumers[protected.entity_id] = ["automation.uses"]
        customized.options["deltasol"]["user_option"] = "keep"
        retained.append(row(command.unique_id, entity_id="sensor.recreated_command"))
        primary.name = "Changed unexpectedly"
        evidence = readback(registry, device_registry, plan, result)
        self.assertEqual(evidence["status"], "incomplete")
        self.assertEqual(evidence["removed_entities_reappeared"], [command.entity_id])
        self.assertEqual(evidence["retained_entities_changed"], [primary.entity_id])
        retained.pop()
        primary.name = None
        result["reload_succeeded"] = False
        self.assertEqual(
            readback(registry, device_registry, plan, result)["status"], "incomplete"
        )

        # HA 2026.12 has an ordered alias list with a computed-name sentinel.
        # The default name is not a user customization. Explicit aliases,
        # ordering and removal of the default name are still protected.
        computed_name = object()
        namespace["er"].COMPUTED_NAME = computed_name
        default = row(
            "command",
            aliases=[computed_name],
            options={"conversation": {"should_expose": False}},
        )
        named = row("named", aliases=[computed_name, "User alias"])
        reordered = row("ordered", aliases=["First alias", computed_name])
        empty = row("empty", aliases=[])
        exposed = row(
            "exposed",
            aliases=[computed_name],
            options={"conversation": {"should_expose": True}},
        )
        customized_exposure = row(
            "customized_exposure",
            aliases=[computed_name],
            options={
                "conversation": {"should_expose": False},
                "sensor": {"display_precision": 2},
            },
        )
        current_rows = [default, named, reordered, empty, exposed, customized_exposure]
        new_plan = namespace["registry_reset_plan"](
            current_rows,
            "entry",
            current,
            profile,
            controller,
            groups,
            references,
            obsolete={("sensor", item.unique_id) for item in current_rows[1:]},
        )
        self.assertEqual(
            [item["entity_id"] for item in new_plan["remove"]],
            [default.entity_id],
        )
        self.assertEqual(
            {item["entity_id"] for item in new_plan["protected"]},
            {
                named.entity_id,
                reordered.entity_id,
                empty.entity_id,
                exposed.entity_id,
                customized_exposure.entity_id,
            },
        )
        self.assertEqual(new_plan["remove"][0]["aliases"], [None])
        self.assertEqual(
            new_plan["remove"][0]["user_options_digest"],
            sha256(b'{"conversation": {"should_expose": false}}').hexdigest(),
        )
        metadata = namespace["registry_reset_metadata"]
        self.assertEqual(metadata(reordered)["aliases"], ["First alias", None])
        json.dumps(new_plan)
        registry.async_get = lambda eid: next(
            (item for item in current_rows if item.entity_id == eid), None
        )
        registry.async_remove.reset_mock()
        default.aliases.append("Added after preview")
        with self.assertRaises(ValueError):
            apply(registry, new_plan, "entry", new_plan["review"])
        registry.async_remove.assert_not_called()
        default.aliases.pop()
        default.options["conversation"]["should_expose"] = True
        with self.assertRaises(ValueError):
            apply(registry, new_plan, "entry", new_plan["review"])
        registry.async_remove.assert_not_called()
        default.options["conversation"]["should_expose"] = False
        applied = apply(registry, new_plan, "entry", new_plan["review"])
        self.assertEqual(applied["removed"], [default.entity_id])
        current_rows.remove(default)
        applied["reload_succeeded"] = True
        reordered.aliases.reverse()
        evidence = readback(registry, device_registry, new_plan, applied)
        self.assertEqual(evidence["retained_entities_changed"], [reordered.entity_id])

    def test_rebuild_cohort_requires_reconciled_current_discovery(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        method = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "native_registry_rebuild_cohort"
        )
        controller = SimpleNamespace(native_key="gateway/00/7112", address=0x7112)
        profile = SimpleNamespace(
            configuration_changeset=42, native_input_registry=object()
        )
        telemetry = SimpleNamespace(
            data={"current": object()},
            historical_data={"old": object()},
            observed_inventory={"source": object()},
            last_update_success=True,
            equivalent_sensor_identity_groups={},
            unobserved_module_keys=set(),
            api=SimpleNamespace(supports_parameter_access=True),
        )
        snapshot = SimpleNamespace(
            controller=controller,
            profile=profile,
            changeset=42,
            inventory_cursor=None,
            inventory_pending=None,
            selector_coverage={"pending": 0},
            cached_selectors=set(),
            hardware_pending=False,
            cached_hardware=set(),
            failed_objects=set(),
            input_catalog_status="catalog_verified",
            input_catalog_digest="exact",
        )
        catalog = SimpleNamespace(
            digest="exact", matches=lambda address, changeset: changeset == 42
        )
        relay = SimpleNamespace(
            data=snapshot,
            last_update_success=True,
            _last_reconciled_at=object(),
            _configuration_catalog=lambda: catalog,
        )
        entry = SimpleNamespace(
            entry_id="entry",
            runtime_data=SimpleNamespace(
                closing=False,
                coordinator=telemetry,
                vbus_coordinator=relay,
            ),
        )
        planner = Mock(return_value=({"serial_current": "current"}, {"serial_blocked"}))
        unresolved = set()
        physical_unresolved = set()

        def native_expected(*args, **kwargs):
            kwargs["unresolved"].update(unresolved)
            return {("number", "function_setting")}

        namespace = {
            "find_profile": lambda inventory: (
                (profile, controller) if inventory else (None, None)
            ),
            "er": SimpleNamespace(async_get=lambda hass: object()),
            "sensor_registration_plan": planner,
            "unresolved_native_sensor_owners": lambda *args: set(physical_unresolved),
            "expected_native_registrations": native_expected,
            "communication_diagnostic_kinds": lambda runtime: ("http_communication",),
        }
        exec(  # noqa: S102
            compile(
                ast.Module(body=[method], type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            namespace,
        )
        cohort = namespace["native_registry_rebuild_cohort"]
        expected, status, owners = cohort(None, entry, controller.native_key)
        self.assertEqual(status, "current")
        self.assertFalse(owners)
        self.assertIn(("sensor", "serial_current"), expected)
        self.assertIn(("sensor", "serial_blocked"), expected)
        self.assertIn(("number", "function_setting"), expected)
        self.assertEqual(
            cohort(None, entry, "foreign"), (set(), "controller_unverified", set())
        )
        for field, value in (
            ("inventory_cursor", "next"),
            ("inventory_pending", (set(), None)),
            ("selector_coverage", {"pending": 1}),
            ("cached_selectors", {"type"}),
            ("hardware_pending", True),
            ("cached_hardware", {("input", "state")}),
            ("failed_objects", {"object"}),
            ("input_catalog_status", "not_confirmed"),
            ("input_catalog_digest", "wrong"),
        ):
            original = getattr(snapshot, field)
            setattr(snapshot, field, value)
            self.assertEqual(
                cohort(None, entry, controller.native_key),
                (expected, "discovery_pending", set()),
            )
            setattr(snapshot, field, original)
        relay._last_reconciled_at = None
        self.assertEqual(
            cohort(None, entry, controller.native_key)[1], "discovery_pending"
        )
        relay._last_reconciled_at = object()
        snapshot.changeset = 43
        self.assertEqual(
            cohort(None, entry, controller.native_key)[1], "catalogue_unverified"
        )
        snapshot.changeset = 42
        unresolved.add(("sensor", "function_without_owner"))
        self.assertEqual(
            cohort(None, entry, controller.native_key),
            (expected, "ownership_pending", unresolved),
        )
        unresolved.clear()
        physical_unresolved.add(("sensor", "serial_current"))
        self.assertEqual(
            cohort(None, entry, controller.native_key),
            (expected, "ownership_pending", physical_unresolved),
        )
        telemetry.last_update_success = False
        self.assertEqual(
            cohort(None, entry, controller.native_key),
            (set(), "controller_unverified", set()),
        )

    def test_rebuild_detects_retained_physical_sensor_owner_conflicts(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        method = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "unresolved_native_sensor_owners"
        )
        physical = configuration.DeviceIdentity(0, 0x6651, "Module", "gateway")
        other = configuration.DeviceIdentity(0, 0x6654, "Other", "gateway")
        target = SimpleNamespace(id="native")
        row = SimpleNamespace(
            entity_id="sensor.original",
            unique_id="uid",
            platform="deltasol",
            config_entry_id="entry",
            device_id="native",
        )
        registry = SimpleNamespace(
            async_get_entity_id=Mock(return_value=row.entity_id),
            async_get=Mock(return_value=row),
            async_update_entity=Mock(),
        )
        devices = SimpleNamespace(async_get_device=Mock(return_value=target))
        local = Mock(return_value=[target])
        physical_binding = Mock(return_value={("sensor", "uid"): {physical}})
        namespace = {
            "DOMAIN": "deltasol",
            "er": SimpleNamespace(async_get=lambda hass: registry),
            "dr": SimpleNamespace(async_get=lambda hass: devices),
            "exclusive_entry_devices": local,
            "module_command_field": lambda profile, controller, key, endpoint: (
                key == "command"
            ),
            "telemetry_device_owner": lambda *args: physical,
            "physical_registry_bindings": physical_binding,
        }
        exec(  # noqa: S102
            compile(
                ast.Module(body=[method], type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            namespace,
        )
        check = namespace["unresolved_native_sensor_owners"]
        current = {"live": object(), "command": object()}
        planned = {"uid": "live", "technical": "command", "historical": "old"}
        for case in (
            "correct",
            "wrong_device",
            "missing_device",
            "shared_device",
            "foreign_entry",
            "ambiguous",
            "missing_entity",
        ):
            with self.subTest(case=case):
                row.device_id = "old" if case == "wrong_device" else "native"
                row.config_entry_id = "foreign" if case == "foreign_entry" else "entry"
                registry.async_get.return_value = (
                    None if case == "missing_entity" else row
                )
                devices.async_get_device.return_value = (
                    None if case == "missing_device" else target
                )
                local.return_value = [] if case == "shared_device" else [target]
                physical_binding.return_value = {
                    ("sensor", "uid"): (
                        {physical, other} if case == "ambiguous" else {physical}
                    )
                }
                self.assertEqual(
                    check(None, "entry", current, (), None, None, planned),
                    set()
                    if case in ("correct", "missing_entity")
                    else {("sensor", "uid")},
                )
                self.assertEqual(
                    physical_binding.call_args.args[3],
                    {"live": {"uid"}, "command": set()},
                )
        registry.async_update_entity.assert_not_called()

    def test_native_rebuild_expectations_use_current_native_snapshot(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        method = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "expected_native_registrations"
        )
        controller = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        module = configuration.DeviceIdentity(1, 0x6651, "EM", "gateway")
        profile = SimpleNamespace(
            groups=(
                SimpleNamespace(key="controller", address=controller.address),
                SimpleNamespace(key="M1", address=module.address),
            )
        )
        device = SimpleNamespace(id="controller")
        registry = object()
        functions = {"Anlage_Wf1": {"status": "configured"}}
        native_plan = Mock(return_value={"Anlage_Wf1": ({}, None)})
        local_owner = Mock(return_value=(device, ("deltasol", "controller")))
        switch_plan = Mock(return_value=({"native_switch": object()}, set()))
        admitted = SimpleNamespace(setting=SimpleNamespace(kind="number"))
        unverified = SimpleNamespace(setting=SimpleNamespace(kind="switch"))
        relay_cap = object()
        snapshot = SimpleNamespace(
            controller=controller,
            profile=profile,
            configuration={"admitted": admitted, "unverified": unverified},
            capabilities={"relay": relay_cap},
            unverified_bindings={"unverified"},
            command_binding=lambda uid: {
                "admitted": admitted,
                "unverified": unverified,
                "relay": relay_cap,
            }.get(uid),
            native_functions=lambda catalog: functions,
            native_readable_hardware_groups=lambda catalog, inventory: {
                "controller",
                "M1",
            },
        )
        relay = SimpleNamespace(
            data=snapshot,
            last_update_success=True,
            telemetry=SimpleNamespace(last_update_success=True),
            _configuration_catalog=lambda: "catalog",
        )
        entry = SimpleNamespace(
            entry_id="entry",
            runtime_data=SimpleNamespace(vbus_coordinator=relay),
        )
        namespace = {
            "dr": SimpleNamespace(async_get=lambda hass: registry),
            "exclusive_entry_devices": lambda registry, entry_id: [device],
            "native_function_device_plan": native_plan,
            "native_read_only_owner": local_owner,
            "native_switch_registration_plan": switch_plan,
            "find_device": lambda inventory, address: next(
                (item for item in inventory if item.address == address), None
            ),
        }
        exec(  # noqa: S102
            compile(
                ast.Module(body=[method], type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            namespace,
        )
        resolve = namespace["expected_native_registrations"]
        inventory = (controller, module)
        self.assertEqual(
            resolve(None, entry, profile, controller, inventory),
            {
                ("number", "admitted"),
                ("select", "relay"),
                ("sensor", "gateway_00_7112_function_Anlage_Wf1_inventory"),
                ("sensor", "gateway_00_7112_rpt_settings"),
                ("binary_sensor", "native_switch"),
            },
        )
        switch_plan.assert_called_once_with(
            None, "entry", controller, inventory, snapshot, "catalog"
        )
        native_plan.assert_called_once_with(
            registry, {"controller"}, controller, profile, inventory, functions
        )
        local_owner.assert_called_once_with(registry, {"controller"}, controller)
        native_plan.return_value = {}
        local_owner.return_value = None
        switch_plan.return_value = ({}, {"native_switch"})
        unresolved = set()
        self.assertEqual(
            resolve(None, entry, profile, controller, inventory, unresolved=unresolved),
            {("number", "admitted"), ("select", "relay")},
        )
        self.assertEqual(
            unresolved,
            {
                ("sensor", "gateway_00_7112_function_Anlage_Wf1_inventory"),
                ("sensor", "gateway_00_7112_rpt_settings"),
                ("sensor", "gateway_00_6651_rpt_settings"),
                ("binary_sensor", "native_switch"),
            },
        )
        relay.last_update_success = False
        self.assertFalse(resolve(None, entry, profile, controller, inventory))
        relay.last_update_success = True
        relay.telemetry.last_update_success = False
        self.assertFalse(resolve(None, entry, profile, controller, inventory))
        relay.telemetry.last_update_success = True
        self.assertFalse(resolve(None, entry, profile, module, inventory))

    def test_canonical_presentation_preserves_and_reverses_native_aliases(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        names = {
            "canonical_sensor_groups",
            "canonical_sensor_primary",
            "canonical_sensor_display_name",
            "reconcile_sensor_presentation",
            "module_command_field",
            "command_registry_candidates",
            "apply_command_registry_cleanup",
        }
        ns = {
            "DOMAIN": "deltasol",
            "er": SimpleNamespace(
                RegistryEntryHider=SimpleNamespace(INTEGRATION="integration"),
                RegistryEntryDisabler=SimpleNamespace(INTEGRATION="integration"),
            ),
        }
        exec(  # noqa: S102
            compile(
                ast.Module(
                    body=[
                        node
                        for node in tree.body
                        if isinstance(node, ast.FunctionDef) and node.name in names
                    ],
                    type_ignores=[],
                ),
                str(SENSOR_SOURCE),
                "exec",
            ),
            ns,
        )

        def row(uid, *, entry="entry", hidden=None, created="2026-01-02"):
            return SimpleNamespace(
                unique_id=uid,
                entity_id=f"sensor.{uid}",
                config_entry_id=entry,
                platform="deltasol",
                device_id="original_device",
                name=None,
                original_name="Original name",
                disabled_by=None,
                hidden_by=hidden,
                created_at=created,
                options={"other": {"preserved": True}},
            )

        primary = row("direct", created="2026-01-01")
        legacy = row("serial_direct")
        aggregate = row("aggregate")
        distinct = row("other")
        user_hidden = row("serial_aggregate", hidden="user")
        foreign = row("serial_other", entry="foreign")
        registry_only = row("missing")
        rows = [
            aggregate,
            legacy,
            foreign,
            user_hidden,
            primary,
            distinct,
            registry_only,
        ]
        endpoint = SimpleNamespace(product_details={"serial": "serial"})
        known = dict.fromkeys(("direct", "aggregate", "other"), endpoint)
        equivalent = dict.fromkeys(("direct", "aggregate"), ("direct", "aggregate"))
        group_rows = ns["canonical_sensor_groups"]
        select = ns["canonical_sensor_primary"]
        display_name = ns["canonical_sensor_display_name"]
        legacy.name = "Buffer temperature"
        self.assertEqual(display_name((primary, legacy), primary), legacy.name)
        self.assertIs(select((primary, legacy)), primary)
        aggregate.name = "Other temperature"
        self.assertIsNone(display_name((primary, legacy, aggregate), primary))
        self.assertIsNone(display_name((primary,), primary))
        primary.name = "Primary temperature"
        self.assertEqual(
            display_name((primary, legacy, aggregate), primary), primary.name
        )
        primary.name = legacy.name = aggregate.name = None
        reconcile = ns["reconcile_sensor_presentation"]

        def update(entity_id, **changes):
            target = next(item for item in rows if item.entity_id == entity_id)
            for key, value in changes.items():
                setattr(target, key, value)

        def update_options(entity_id, domain, options):
            target = next(item for item in rows if item.entity_id == entity_id)
            if options is None:
                target.options.pop(domain, None)
            else:
                target.options[domain] = options

        registry = SimpleNamespace(
            async_update_entity=Mock(side_effect=update),
            async_update_entity_options=Mock(side_effect=update_options),
        )
        # The profile binding, not a display name or unit, owns classification.
        profile = SimpleNamespace(
            telemetry_binding=lambda key, endpoint, controller: (
                (0x6651, "command/R1/1/speed") if key == "other" else None
            )
        )
        candidates = ns["command_registry_candidates"]
        self.assertEqual(
            candidates(rows, "entry", known, profile, object()),
            [
                {
                    "entity_id": distinct.entity_id,
                    "unique_id": distinct.unique_id,
                    "name": distinct.original_name,
                    "action": "hide",
                    "reason": "transport_only",
                    "references": [],
                    "can_disable": False,
                }
            ],
        )
        # A scoped UID can collide with a legacy raw key. Even two
        # command-only routes must not admit a different destination or
        # channel under one registry identity.
        colliding = row("serial_other")
        collision_rows = [*rows, colliding]
        collision_data = {**known, "serial_other": endpoint}
        collision_profile = SimpleNamespace(
            telemetry_binding=lambda key, endpoint, controller: {
                "other": (0x6651, "command/R1/1/speed"),
                "serial_other": (0x6652, "command/R1/2/speed"),
            }.get(key)
        )
        ambiguous = next(
            item
            for item in candidates(
                collision_rows, "entry", collision_data, collision_profile, object()
            )
            if item["entity_id"] == colliding.entity_id
        )
        self.assertEqual(ambiguous["reason"], "ambiguous")
        self.assertIsNone(ambiguous["action"])
        self.assertFalse(ambiguous["can_disable"])
        distinct.name = "User command"
        self.assertIsNone(
            candidates(rows, "entry", known, profile, object())[0]["action"]
        )
        distinct.name = None
        self.assertEqual(candidates(rows, "entry", known, None, None), [])
        distinct.hidden_by = "integration"
        distinct.options["deltasol"] = {"command_cleanup_hidden": True}
        self.assertEqual(
            candidates(rows, "entry", known, profile, object())[0]["action"],
            "restore",
        )
        distinct.hidden_by = None
        distinct.options.pop("deltasol")
        registry.async_get = lambda entity_id: next(
            (item for item in rows if item.entity_id == entity_id), None
        )
        cleanup = ns["apply_command_registry_cleanup"]
        selection = {distinct.entity_id: distinct.unique_id}
        with self.assertRaises(ValueError):
            cleanup(
                registry,
                candidates(rows, "entry", known, profile, object()),
                {**selection, foreign.entity_id: foreign.unique_id},
                "hide",
            )
        self.assertIsNone(distinct.hidden_by)
        cleanup(
            registry,
            candidates(rows, "entry", known, profile, object()),
            selection,
            "hide",
        )
        self.assertEqual(distinct.hidden_by, "integration")
        with self.assertRaises(ValueError):
            cleanup(
                registry,
                candidates(rows, "entry", known, profile, object()),
                selection,
                "hide",
            )
        cleanup(
            registry,
            candidates(rows, "entry", known, profile, object()),
            selection,
            "restore",
        )
        self.assertIsNone(distinct.hidden_by)
        self.assertIsNone(distinct.disabled_by)
        self.assertNotIn("deltasol", distinct.options)
        referenced = candidates(
            rows,
            "entry",
            known,
            profile,
            object(),
            lambda entity_id: ["automation.use"],
        )
        self.assertEqual(referenced[0]["references"], ["automation.use"])
        self.assertFalse(referenced[0]["can_disable"])
        with self.assertRaises(ValueError):
            cleanup(registry, referenced, selection, "disable")
        self.assertIsNone(distinct.disabled_by)
        reviewed = candidates(
            rows, "entry", known, profile, object(), lambda entity_id: []
        )
        self.assertTrue(reviewed[0]["can_disable"])
        cleanup(registry, reviewed, selection, "disable")
        self.assertEqual(distinct.disabled_by, "integration")
        reviewed = candidates(
            rows, "entry", known, profile, object(), lambda entity_id: []
        )
        self.assertEqual(reviewed[0]["action"], "enable")
        cleanup(registry, reviewed, selection, "enable")
        self.assertIsNone(distinct.disabled_by)
        self.assertNotIn("deltasol", distinct.options)
        groups = group_rows(rows, "entry", known, equivalent)
        combined = next(group for group in groups if len(group) == 4)
        self.assertIs(select(combined), primary)
        reconcile(registry, groups)
        for alias in (legacy, aggregate):
            self.assertEqual(alias.hidden_by, "integration")
            self.assertEqual(alias.options["deltasol"]["canonical_alias_of"], "direct")
        self.assertEqual(user_hidden.hidden_by, "user")
        self.assertIsNone(primary.hidden_by)
        self.assertIsNone(distinct.hidden_by)
        self.assertIsNone(foreign.hidden_by)
        self.assertIsNone(registry_only.hidden_by)
        self.assertTrue(all(item.disabled_by is None for item in rows))
        self.assertTrue(all(item.device_id == "original_device" for item in rows))
        self.assertTrue(all(item.name is None for item in rows))
        self.assertTrue(all(item.original_name == "Original name" for item in rows))
        self.assertTrue(all(item.options["other"]["preserved"] for item in rows))

        registry.async_update_entity.reset_mock()
        registry.async_update_entity_options.reset_mock()
        reconcile(registry, group_rows(reversed(rows), "entry", known, equivalent))
        registry.async_update_entity.assert_not_called()
        registry.async_update_entity_options.assert_not_called()
        self.assertIs(select(combined), primary)

        # An existing integration-hidden alias with a custom name is restored.
        aggregate.name = "User temperature"
        reconcile(registry, groups)
        self.assertIsNone(aggregate.hidden_by)
        self.assertEqual(aggregate.name, "User temperature")
        self.assertNotIn("canonical_hidden", aggregate.options["deltasol"])
        self.assertEqual(aggregate.options["deltasol"]["canonical_alias_of"], "direct")
        user_hidden.name = "User hidden temperature"
        reconcile(registry, groups)
        self.assertEqual(user_hidden.hidden_by, "user")

        # An explicit user unhide survives repeated reconciliation.
        aggregate.name = None
        aggregate.hidden_by = None
        reconcile(registry, groups)
        self.assertIsNone(aggregate.hidden_by)
        self.assertIs(select(combined), primary)
        # Dashboard selects only from its permitted/visible subset.
        self.assertIs(select((aggregate,)), aggregate)
        self.assertIs(select((primary, aggregate)), primary)

        # Loss of cross-route binding: undo only our own hidden marker.
        reconcile(registry, group_rows(rows, "entry", known, {}))
        self.assertIsNone(aggregate.hidden_by)
        self.assertNotIn("canonical_alias_of", aggregate.options.get("deltasol", {}))
        self.assertEqual(legacy.hidden_by, "integration")
        self.assertEqual(user_hidden.hidden_by, "user")
        self.assertIsNone(distinct.hidden_by)

        # A lost checkpoint may leave only registry evidence of an alias.
        # Undo integration visibility, but not a user's own hide or other
        # registry options. No missing route is treated as a live binding.
        reconcile(registry, group_rows(rows, "entry", {}, {}))
        self.assertIsNone(legacy.hidden_by)
        self.assertNotIn("canonical_alias_of", legacy.options.get("deltasol", {}))
        self.assertNotIn("canonical_hidden", legacy.options.get("deltasol", {}))
        self.assertEqual(user_hidden.hidden_by, "user")
        self.assertNotIn("canonical_alias_of", user_hidden.options.get("deltasol", {}))
        self.assertTrue(all(item.options["other"]["preserved"] for item in rows))
        self.assertTrue(all(item.device_id == "original_device" for item in rows))
        registry.async_update_entity.reset_mock()
        registry.async_update_entity_options.reset_mock()
        reconcile(registry, group_rows(rows, "entry", {}, {}))
        registry.async_update_entity.assert_not_called()
        registry.async_update_entity_options.assert_not_called()

    def test_device_reuse_requires_all_attached_entities_and_unique_owner(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        function = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "legacy_device_candidate"
        )
        ns = {"DOMAIN": "deltasol"}
        exec(  # noqa: S102
            compile(
                ast.Module(body=[function], type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            ns,
        )
        select = ns["legacy_device_candidate"]
        owner = "physical"
        other = "other"
        device = SimpleNamespace(
            id="old",
            config_entries={"entry"},
            connections=set(),
            identifiers={("deltasol", "historical_transport")},
        )
        row = SimpleNamespace(
            entity_id="sensor.temperature",
            unique_id="exact",
            config_entry_id="entry",
            platform="deltasol",
            disabled_by="user",
        )
        attached = {"old": [row]}
        bindings = {("sensor", "exact"): {owner}}
        self.assertIs(select([device], attached.get, "entry", owner, bindings), device)
        unknown = SimpleNamespace(
            entity_id="sensor.unknown",
            unique_id="unknown",
            config_entry_id="entry",
            platform="deltasol",
        )
        attached["old"].append(unknown)
        self.assertIsNone(select([device], attached.get, "entry", owner, bindings))
        bindings[("sensor", "unknown")] = {other}
        self.assertIsNone(select([device], attached.get, "entry", owner, bindings))
        bindings[("sensor", "unknown")] = {owner}
        self.assertIs(select([device], attached.get, "entry", owner, bindings), device)
        unknown.config_entry_id = "foreign"
        self.assertIsNone(select([device], attached.get, "entry", owner, bindings))
        unknown.config_entry_id = "entry"
        duplicate = SimpleNamespace(**{**vars(device), "id": "second"})
        attached["second"] = [row]
        self.assertIsNone(
            select([device, duplicate], attached.get, "entry", owner, bindings)
        )
        device.config_entries.add("foreign")
        self.assertIsNone(select([device], attached.get, "entry", owner, bindings))
        device.config_entries.remove("foreign")
        device.identifiers.add(("deltasol", "vbus:another"))
        self.assertIsNone(select([device], attached.get, "entry", owner, bindings))

    def test_physical_telemetry_reconciliation_uses_exact_native_registry_owner(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        function = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "reconcile_native_sensor_owners"
        )
        ns = {"DOMAIN": "deltasol"}
        exec(  # noqa: S102
            compile(
                ast.Module(body=[function], type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            ns,
        )
        owner = configuration.DeviceIdentity(0, 0x6651, "Module", "gateway")
        old = SimpleNamespace(id="old", identifiers={("deltasol", "gateway_Packet")})
        target = SimpleNamespace(
            id="native", identifiers={("deltasol", "vbus:gateway/00/6651")}
        )
        row = SimpleNamespace(
            entity_id="sensor.original",
            unique_id="uid",
            platform="deltasol",
            config_entry_id="entry",
            device_id="old",
            options={},
            name=None,
        )
        registry = SimpleNamespace(
            async_get_entity_id=lambda platform, domain, uid: row.entity_id,
            async_get=lambda entity_id: row,
            async_update_entity=Mock(),
        )
        reconcile = ns["reconcile_native_sensor_owners"]
        bindings = {("sensor", "uid"): {owner}}
        reconcile(registry, [old, target], "entry", bindings, {"uid"})
        registry.async_update_entity.assert_called_once_with(
            row.entity_id, device_id="native"
        )
        registry.async_update_entity.reset_mock()
        row.options = {"deltasol": {"canonical_alias_of": "primary"}}
        for name in (None, "Historical input"):
            row.name = name
            reconcile(registry, [old, target], "entry", bindings, {"uid"})
        registry.async_update_entity.assert_not_called()
        row.options = {}
        row.name = None
        old.name_by_user = "User device"
        reconcile(registry, [old, target], "entry", bindings, {"uid"})
        old.name_by_user = None
        target.area_id = "room"
        reconcile(registry, [old, target], "entry", bindings, {"uid"})
        target.area_id = None
        duplicate = SimpleNamespace(id="duplicate", identifiers=target.identifiers)
        reconcile(registry, [old, target, duplicate], "entry", bindings, {"uid"})
        row.config_entry_id = "foreign"
        reconcile(registry, [old, target], "entry", bindings, {"uid"})
        registry.async_update_entity.assert_not_called()
        row.config_entry_id = "entry"
        row.device_id = "foreign-device"
        reconcile(registry, [old, target], "entry", bindings, {"uid"})
        registry.async_update_entity.assert_not_called()
        row.device_id = None
        reconcile(registry, [old, target, duplicate], "entry", bindings, {"uid"})
        registry.async_update_entity.assert_not_called()
        reconcile(registry, [old, target], "entry", bindings, {"uid"})
        registry.async_update_entity.assert_called_once_with(
            row.entity_id, device_id="native"
        )
        registry.async_update_entity.reset_mock()
        row.device_id = "native"
        reconcile(registry, [old, target], "entry", bindings, {"uid"})
        registry.async_update_entity.assert_not_called()

    def test_physical_registry_claims_are_entry_scoped(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        function = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "physical_registry_claim_available"
        )
        namespace = {}
        exec(  # noqa: S102
            compile(
                ast.Module(body=[function], type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            namespace,
        )
        available = namespace["physical_registry_claim_available"]
        native = ("deltasol", "vbus:gateway/00/6651")
        legacy = ("deltasol", "gateway_Module")
        devices = SimpleNamespace(async_get_device=Mock())
        for identifier in (native, legacy):
            for entries, expected in (
                (None, True),
                ({"entry"}, True),
                ({"foreign"}, False),
                ({"entry", "foreign"}, False),
            ):
                with self.subTest(identifier=identifier, entries=entries):
                    devices.async_get_device.return_value = (
                        None
                        if entries is None
                        else SimpleNamespace(config_entries=entries)
                    )
                    self.assertEqual(available(devices, "entry", identifier), expected)
                    devices.async_get_device.assert_called_with(
                        identifiers={identifier}
                    )

    def test_sensor_device_binding_preserves_historical_owner_and_name(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        function = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "sensor_device_binding"
        )
        ns = {
            "DOMAIN": "deltasol",
            "physical_identifier": Mock(),
            "physical_registry_identifiers": configuration.physical_registry_identifiers,
        }
        exec(  # noqa: S102
            compile(
                ast.Module(body=[function], type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            ns,
        )
        source = SimpleNamespace(
            native_key="gateway/00/7E61", serial="gateway", source="Packet"
        )
        owner = SimpleNamespace(
            native_key="gateway/00/6651", serial="gateway", source="Module"
        )
        old = SimpleNamespace(
            id="old", identifiers={("deltasol", "gateway_Packet")}, name="Old device"
        )
        native = SimpleNamespace(
            id="native",
            identifiers={("deltasol", "vbus:gateway/00/6651")},
            name="Module",
        )
        registry = SimpleNamespace(
            async_get_entity_id=lambda platform, domain, uid: (
                uid if uid == "old" else None
            ),
            async_get=lambda uid: SimpleNamespace(
                config_entry_id="entry", device_id="old"
            ),
        )
        resolve = ns["sensor_device_binding"]
        inventory = {"old": old, "native": native}
        self.assertEqual(
            resolve(None, registry, inventory, "entry", "old", source, owner),
            (("deltasol", "gateway_Packet"), "Old device"),
        )
        self.assertEqual(
            resolve(None, registry, inventory, "entry", "new", source, owner),
            (("deltasol", "vbus:gateway/00/6651"), "Module"),
        )
        ns["physical_identifier"].assert_not_called()

    def test_registered_route_alias_reuses_only_exact_native_owner(self):
        tree = ast.parse(SENSOR_SOURCE.with_name("__init__.py").read_text())
        nodes = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "registered_route_aliases"
        ]
        ns = {
            "DOMAIN": "deltasol",
            "http_field_identity": configuration.http_field_identity,
            "http_route_alias": parameters.http_route_alias,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=nodes, type_ignores=[]), "<routes>", "exec"),
            ns,
        )
        alias = ns["registered_route_aliases"]
        old = "00_0010_7112_0100__000_2_0"
        new = "00_0010_7112_10_0100__000_2_0"
        endpoint = SimpleNamespace(
            product_details={"serial": "serial"}, bus_src="Controller"
        )
        rows = {
            old: SimpleNamespace(config_entry_id="entry", device_id="device"),
        }
        registry = SimpleNamespace(
            async_get_entity_id=lambda platform, domain, uid: (
                uid if uid in rows else None
            ),
            async_get=rows.get,
        )
        physical = SimpleNamespace(identifiers={("deltasol", "vbus:serial/00/7112")})
        devices = SimpleNamespace(async_get=lambda _: physical)
        self.assertEqual(
            alias(registry, devices, "entry", {new: endpoint}, {}), {new: old}
        )
        self.assertEqual(alias(registry, devices, "other", {new: endpoint}, {}), {})
        self.assertEqual(
            alias(registry, devices, "entry", {new: endpoint, old: endpoint}, {}), {}
        )
        physical.identifiers = {("deltasol", "vbus:serial/00/6651")}
        self.assertEqual(alias(registry, devices, "entry", {new: endpoint}, {}), {})
        physical.identifiers = {("deltasol", "vbus:serial/00/7112")}
        rows[new] = rows[old]
        self.assertEqual(alias(registry, devices, "entry", {new: endpoint}, {}), {})

    def test_physical_identifier_preserves_existing_legacy_device(self):
        path = SENSOR_SOURCE.with_name("__init__.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        function = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "physical_identifier"
        )
        legacy = ("deltasol", "gateway_EM #1")
        native = ("deltasol", "vbus:gateway/00/6651")
        devices = SimpleNamespace(
            async_get=lambda _id: SimpleNamespace(identifiers={legacy}),
            async_get_device=lambda **_kwargs: SimpleNamespace(identifiers={native}),
        )
        entities = SimpleNamespace(
            async_get_entity_id=lambda *_args: "sensor.old",
            async_get=lambda _id: SimpleNamespace(device_id="old"),
        )
        namespace = {
            "DOMAIN": "deltasol",
            "physical_registry_identifiers": configuration.physical_registry_identifiers,
            "dr": SimpleNamespace(async_get=lambda _hass: devices),
            "er": SimpleNamespace(async_get=lambda _hass: entities),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[function], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        resolve = namespace["physical_identifier"]
        device = SimpleNamespace(
            serial="gateway", source="EM #1", native_key="gateway/00/6651"
        )
        self.assertEqual(resolve(None, device), native)
        self.assertEqual(resolve(None, device, "sensor", "existing"), legacy)

    def test_offline_gateway_identity_requires_live_redetection(self):
        path = SENSOR_SOURCE.with_name("deltasolapi.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        api_class = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "DeltasolApi"
        )
        methods = {
            "__init__",
            "_http_request",
            "_reset_http_connection",
            "_detect_product",
            "_fetch_data",
            "gateway_checkpoint",
            "restore_gateway",
            "detect_product",
            "fetch_data",
            "supports_parameter_access",
            "dedicated_passive_stream",
        }
        api_class.body = [
            node
            for node in api_class.body
            if isinstance(node, ast.FunctionDef) and node.name in methods
        ]
        request = Mock()
        ns = {
            "re": re,
            "requests": SimpleNamespace(
                Session=Mock(
                    return_value=SimpleNamespace(request=request, close=Mock())
                )
            ),
            "RLock": RLock,
            "HTTP_TIMEOUT": (5, 15),
            "IntegrationError": ValueError,
            "RequestException": OSError,
            "DeltasolEndpoint": object,
            "_LOGGER": logging.getLogger(__name__),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[api_class], type_ignores=[]), str(path), "exec"),
            ns,
        )
        api = ns["DeltasolApi"]("gateway", 80)
        api._parameters = SimpleNamespace(fresh_grants=False)
        details = {
            "vendor": "RESOL",
            "serial": "known",
            "version": "2.0",
            "build": "test",
            "name": "KM2",
            "features": "VBus",
        }
        stored = {
            "host": "gateway",
            "port": 80,
            "product": "km2",
            "details": details,
        }
        self.assertFalse(api.restore_gateway({**stored, "port": 81}))
        self.assertFalse(
            api.restore_gateway({**stored, "details": {"serial": "known"}})
        )
        self.assertTrue(api.restore_gateway(stored))
        self.assertIsNone(api.product)
        self.assertIsNone(api.gateway_checkpoint())
        self.assertTrue(api.supports_parameter_access)
        self.assertFalse(api.dedicated_passive_stream)

        def response(serial):
            return SimpleNamespace(
                status_code=200,
                text='product = "KM2"\n'
                + "\n".join(
                    f'{key} = "{value}"'
                    for key, value in {**details, "serial": serial}.items()
                ),
            )

        request.return_value = response("replacement")
        with self.assertRaisesRegex(ValueError, "identity changed"):
            api.detect_product()
        self.assertIsNone(api.product)
        self.assertEqual(api.product_details["serial"], "known")
        request.return_value = response("known")
        self.assertEqual(api.detect_product(), "km2")
        self.assertFalse(api.dedicated_passive_stream)
        self.assertEqual(api.gateway_checkpoint(), stored)
        self.assertEqual(request.call_count, 2)
        api.fetch_data_km2 = Mock(side_effect=[42, 43, OSError("offline"), 44])
        api._DeltasolApi__parse_data = Mock(
            side_effect=lambda value: (api.product_details["serial"], value)
        )
        self.assertEqual(api.fetch_data(), ("known", 42))
        self.assertEqual(api.fetch_data(), ("known", 43))
        self.assertEqual(request.call_count, 2)
        with self.assertRaisesRegex(ValueError, "HTTP telemetry request failed"):
            api.fetch_data()
        self.assertIsNone(api.product)
        request.return_value = response("replacement")
        with self.assertRaisesRegex(ValueError, "identity changed"):
            api.fetch_data()
        self.assertEqual(api.fetch_data_km2.call_count, 3)
        request.return_value = response("known")
        self.assertEqual(api.fetch_data(), ("known", 44))
        self.assertEqual(request.call_count, 4)
        self.assertEqual(api.gateway_checkpoint(), stored)

        # A live detection of the field-observed firmware enables the new policy.
        api.product = None
        details["version"] = "2.0.8"
        request.return_value = response("known")
        self.assertEqual(api.detect_product(), "km2")
        self.assertTrue(api.dedicated_passive_stream)
        api.product = None
        request.return_value = response("replacement")
        with self.assertRaisesRegex(ValueError, "identity changed"):
            api.detect_product()
        self.assertFalse(api.dedicated_passive_stream)
        self.assertIsNone(api.product)
        request.return_value = response("known")
        self.assertEqual(api.detect_product(), "km2")
        self.assertTrue(api.dedicated_passive_stream)

    def test_checkpoint_roundtrip_preserves_identity_and_timestamp(self):
        path = SENSOR_SOURCE.with_name("__init__.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        functions = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name
            in ("telemetry_checkpoint", "restore_telemetry", "reserved_temperature")
        ]
        endpoint = namedtuple(
            "Endpoint",
            "name value unit description bus_dest bus_src product_details packet_at",
            defaults=(None,),
        )
        ns = {"datetime": datetime, "isfinite": isfinite, "DeltasolEndpoint": endpoint}
        exec(  # noqa: S102
            compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"),
            ns,
        )
        product = {"serial": "gateway"}
        observations = {
            "packet__field": (
                endpoint(
                    "temperature",
                    0,
                    "°C",
                    "source",
                    "dest",
                    "controller",
                    product,
                    INITIAL_TIME,
                ),
                INITIAL_TIME,
            ),
            "packet__date": (
                endpoint(
                    "date", UPDATE_TIME, "", "source", "dest", "controller", product
                ),
                INITIAL_TIME,
            ),
        }
        stored = ns["telemetry_checkpoint"](observations, "gateway")
        self.assertEqual(ns["restore_telemetry"](stored, product), observations)
        self.assertEqual(ns["restore_telemetry"](stored, {"serial": "other"}), {})
        for fault in (888.8, 999.9, -888.8, -999.9):
            stored["fields"]["packet__field"]["value"] = fault
            restored = ns["restore_telemetry"](stored, product)
            self.assertIsNone(restored["packet__field"][0].value)
            self.assertEqual(restored["packet__field"][1], INITIAL_TIME)
        stored["fields"]["packet__field"]["observed_at"] = "invalid"
        self.assertEqual(
            set(ns["restore_telemetry"](stored, product)), {"packet__date"}
        )

    def test_unobserved_module_commands_do_not_drive_http_recovery(self):
        _, reconcile = load_sensor_properties()
        ns = reconcile.__globals__
        excluded = ns["unobserved_module_routes"]
        recovery = ns["http_recovery_reason"]

        def endpoint(source, destination, unit):
            return SimpleNamespace(
                product_details={"serial": "gateway"},
                bus_src=source,
                bus_dest=destination,
                unit=unit,
                value=0,
            )

        controller = "00_0010_7112_10_0100__000_2_0"
        module = "00_7112_6651_10_0100__000_4_0"
        data = {
            controller: endpoint("Controller", "Broadcast", "°C"),
            module: endpoint("EM1", "Controller", "Ω"),
        }
        absent = set()
        for address in range(0x6651, 0x6656):
            target = f"{address:04X}"
            for relay in range(5):
                for channel in range(2):
                    offset = 8 * relay + 4 * channel
                    for field, unit in (
                        (f"{offset:03d}_1_0", "%"),
                        (f"{offset + 1:03d}_3_0", "s"),
                    ):
                        key = f"00_{target}_7112_10_0200__{field}"
                        data[key] = endpoint("Controller", target, unit)
                        if address != 0x6651:
                            absent.add(key)
            for number in range(6):
                key = f"00_{target}_7112_10_0200__{40 + number:03d}_1_0"
                data[key] = endpoint("Controller", target, "")
                if address != 0x6651:
                    absent.add(key)
        self.assertEqual(len(absent), 104)
        self.assertEqual(excluded(data), absent)
        self.assertIsNone(recovery(data))
        self.assertEqual(recovery({}), "empty_snapshot")
        # A newly observed physical source enters normal monitoring without
        # any active probe; when it disappears commands no longer imply presence.
        new_module = "00_7112_6652_10_0100__000_4_0"
        data[new_module] = endpoint("EM2", "Controller", "Ω")
        self.assertEqual(len(excluded(data)), 78)
        data.pop(new_module)
        self.assertEqual(excluded(data), absent)
        generic = {"00_0010_1234_10_0100__000_2_0": data[controller]}
        self.assertFalse(excluded(generic))

    def test_module_presence_separates_retained_commands_aggregate_and_real_loss(self):
        _, reconcile = load_sensor_properties()
        ns = reconcile.__globals__
        classify = ns["module_route_presence"]
        excluded = ns["unobserved_module_routes"]

        def endpoint(source, destination, unit):
            return SimpleNamespace(
                product_details={"serial": "gateway"},
                bus_src=source,
                bus_dest=destination,
                unit=unit,
                value=999.9 if unit == "°C" else 0,
            )

        controller = "00_0010_7112_10_0100__000_2_0"
        module = "00_7112_6652_10_0100__000_4_0"
        aggregate = "00_0010_7113_10_0100__012_2_0"
        command = "00_6652_7112_10_0200__000_1_0"
        live = {
            controller: endpoint("Controller", "Broadcast", "°C"),
            aggregate: endpoint("Aggregate", "Broadcast", "°C"),
        }
        historical = {command: endpoint("Controller", "EM2", "%")}
        self.assertEqual(
            classify(live, historical),
            {command: "not_observed", aggregate: "not_observed"},
        )
        self.assertEqual(excluded(live), {aggregate})
        historical[module] = endpoint("EM2", "Controller", "Ω")
        self.assertEqual(
            classify(live, historical),
            {
                command: "previously_observed_unavailable",
                aggregate: "previously_observed_unavailable",
            },
        )
        self.assertFalse(classify({}, historical))
        live[module] = historical[module]
        self.assertEqual(
            classify(live, historical),
            {command: "source_observed", aggregate: "source_observed"},
        )
        self.assertFalse(excluded(live))

    def test_http_renewal_counts_packets_not_fields_or_outbound_commands(self):
        _, reconcile = load_sensor_properties()
        renewal = reconcile.__globals__["http_renewal_evidence"]
        endpoint = SimpleNamespace(
            product_details={"serial": "gateway"},
            bus_src="Controller",
            bus_dest="Broadcast",
        )
        keys = (
            "00_0010_7112_10_0100__000_2_0",
            "00_0010_7112_10_0100__002_2_0",
            "00_6652_7112_10_0200__000_1_0",
        )
        current = dict.fromkeys(keys, endpoint)
        previous = dict.fromkeys(keys, (INITIAL_TIME, INITIAL_TIME))
        now = INITIAL_TIME + timedelta(seconds=60)
        evidence = renewal(
            previous, current, dict.fromkeys(keys, (now, now)), {keys[2]}
        )
        self.assertEqual(evidence["compared_packets"], 1)
        self.assertEqual(evidence["renewed_packets"], 1)
        self.assertEqual(evidence["minimum_advance_seconds"], 60)
        self.assertEqual(evidence["maximum_advance_seconds"], 60)
        unchanged = renewal(
            previous, current, dict.fromkeys(keys, (INITIAL_TIME, now)), {keys[2]}
        )
        self.assertEqual(unchanged["compared_packets"], 1)
        self.assertEqual(unchanged["renewed_packets"], 0)

    def test_inflight_http_fetch_preserves_completed_mutation_baseline(self):
        tree = ast.parse(SENSOR_SOURCE.with_name("__init__.py").read_text())
        methods = [
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in ("_async_fetch_snapshot", "post_write_packet_baseline")
        ]
        _, reconcile = load_sensor_properties()
        namespace = {
            **reconcile.__globals__,
            "asyncio": asyncio,
            "datetime": datetime,
            "UTC": UTC,
            "DEFAULT_TIMEOUT": 2,
            "IntegrationError": ValueError,
            "UpdateFailed": RuntimeError,
        }
        exec(  # noqa: S102
            compile(
                ast.Module(body=methods, type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            namespace,
        )
        fetch = namespace["_async_fetch_snapshot"]
        baseline = namespace["post_write_packet_baseline"]
        key = "00_0010_7112_10_0100__000_2_0"
        endpoint = SimpleNamespace(
            product_details={"serial": "gateway"},
            bus_src="Controller",
            packet_at=None,
            snapshot_at=None,
        )
        identity = namespace["http_field_identity"](key, endpoint)[0]
        capability = SimpleNamespace(controller=identity, device=identity)

        async def scenario(cancel):
            entered = asyncio.Event()
            release = asyncio.Event()

            async def pending(_):
                entered.set()
                await release.wait()
                raise ValueError("offline")

            owner = SimpleNamespace(
                http_revision=0,
                data={key: endpoint},
                http_packet_times={key: (INITIAL_TIME, INITIAL_TIME)},
                http_poll_evidence={"started_at": INITIAL_TIME.isoformat()},
                unobserved_module_keys=set(),
                stale_http_keys=set(),
                fallback_keys=set(),
                packet_clock_candidates={},
                _update_http_cadence=Mock(),
                hass=SimpleNamespace(async_add_executor_job=pending),
                api=SimpleNamespace(
                    fetch_data=Mock(), parameter_transport_health=Mock(return_value={})
                ),
            )
            task = asyncio.create_task(fetch(owner))
            try:
                await entered.wait()
                self.assertEqual(
                    baseline(owner, capability),
                    {identity: {key: (INITIAL_TIME, INITIAL_TIME)}},
                )
                self.assertEqual(
                    owner.http_poll_evidence,
                    {"started_at": INITIAL_TIME.isoformat()},
                )
            finally:
                if cancel:
                    task.cancel()
                else:
                    release.set()
                with self.assertRaises(
                    asyncio.CancelledError if cancel else RuntimeError
                ):
                    await task
            self.assertEqual(owner.http_packet_times, {})
            self.assertIsNone(owner.http_poll_evidence)
            self.assertEqual(baseline(owner, capability), {})

        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                asyncio.run(scenario(cancel))

    def test_post_write_renewal_requires_new_relevant_packets_after_release(self):
        _, reconcile = load_sensor_properties()
        namespace = reconcile.__globals__
        tree = ast.parse(SENSOR_SOURCE.with_name("__init__.py").read_text())
        methods = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name in ("post_write_packet_baseline", "post_write_renewed")
        ]
        namespace["datetime"] = datetime
        exec(  # noqa: S102
            compile(
                ast.Module(body=methods, type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            namespace,
        )
        controller = "00_0010_7112_10_0100__000_2_0"
        controller_extra = "00_0010_7112_10_0101__000_2_0"
        module = "00_0010_6651_10_0100__000_2_0"
        module_extra = "00_7112_6651_10_0100__000_2_0"
        module_alias = "00_0010_6651_0100__000_2_0"
        outbound = "00_6651_7112_10_0200__000_1_0"
        live = {
            key: SimpleNamespace(
                product_details={"serial": "gateway"},
                bus_src=source,
                packet_at=INITIAL_TIME,
                snapshot_at=INITIAL_TIME,
            )
            for key, source in (
                (controller, "Controller"),
                (controller_extra, "Controller"),
                (module, "EM1"),
                (module_extra, "EM1"),
                (module_alias, "EM1"),
                (outbound, "Controller"),
            )
        }
        identity = namespace["http_field_identity"]
        capability = SimpleNamespace(
            controller=identity(controller, live[controller])[0],
            device=identity(module, live[module])[0],
        )
        released = INITIAL_TIME + timedelta(seconds=2)
        owner = SimpleNamespace(
            data=live,
            action_telemetry=live,
            http_packet_times=dict.fromkeys(live, (INITIAL_TIME, INITIAL_TIME)),
            unobserved_module_keys=set(),
            http_poll_evidence={"started_at": INITIAL_TIME.isoformat()},
            has_action_identity=Mock(return_value=True),
        )
        baseline = namespace["post_write_packet_baseline"](owner, capability)
        self.assertEqual(len(baseline), 2)
        self.assertNotIn(outbound, baseline[capability.controller])
        renewed = namespace["post_write_renewed"]
        now = released + timedelta(seconds=3)
        owner.http_packet_times = dict.fromkeys(live, (now, now))
        self.assertFalse(renewed(owner, capability, baseline, released))
        owner.http_poll_evidence = {"started_at": now.isoformat()}
        owner.http_packet_times[module] = (INITIAL_TIME, now)
        owner.http_packet_times[module_alias] = (INITIAL_TIME, now)
        self.assertFalse(renewed(owner, capability, baseline, released))
        self.assertTrue(
            renewed(owner, capability, baseline, released, controller_only=True)
        )
        # Untimed controller evidence must not masquerade as renewal when
        # only a module had a timed baseline or no timed packets were known.
        for missing_controller in (
            {},
            {capability.device: baseline[capability.device]},
            {capability.controller: {}},
        ):
            self.assertFalse(
                renewed(
                    owner,
                    capability,
                    missing_controller,
                    released,
                    controller_only=True,
                )
            )
        owner.http_packet_times[controller] = (INITIAL_TIME, now)
        self.assertFalse(
            renewed(owner, capability, baseline, released, controller_only=True)
        )
        owner.http_packet_times[controller] = (now, now)
        owner.http_packet_times[module] = (now, now)
        owner.http_packet_times[module_alias] = (now, now)
        # Another timed route of the same device remains cached or absent.
        owner.http_packet_times[module_extra] = (INITIAL_TIME, now)
        self.assertFalse(renewed(owner, capability, baseline, released))
        owner.http_packet_times[module_extra] = (now, now)
        owner.action_telemetry = {
            key: row for key, row in live.items() if key != module_extra
        }
        self.assertFalse(renewed(owner, capability, baseline, released))
        owner.action_telemetry = {
            **live,
            module_extra: SimpleNamespace(
                product_details={"serial": "other"}, bus_src="EM1"
            ),
        }
        self.assertFalse(renewed(owner, capability, baseline, released))
        owner.action_telemetry = live
        owner.http_packet_times[module_alias] = (INITIAL_TIME, now)
        self.assertFalse(renewed(owner, capability, baseline, released))
        owner.http_packet_times[module_alias] = (now, now)
        self.assertTrue(renewed(owner, capability, baseline, released))
        # One missing field alias is not a missing packet route.
        owner.action_telemetry = {
            key: row for key, row in live.items() if key != module_alias
        }
        self.assertTrue(renewed(owner, capability, baseline, released))
        owner.action_telemetry = live
        owner.http_packet_times[controller_extra] = (INITIAL_TIME, now)
        self.assertFalse(
            renewed(owner, capability, baseline, released, controller_only=True)
        )
        self.assertFalse(renewed(owner, capability, baseline, released))
        owner.http_packet_times[controller_extra] = (now, now)
        self.assertTrue(renewed(owner, capability, baseline, released))
        owner.has_action_identity.return_value = False
        self.assertFalse(renewed(owner, capability, baseline, released))
        self.assertFalse(renewed(owner, capability, {}, released))
        owner.has_action_identity.return_value = True
        self.assertTrue(renewed(owner, capability, {}, released))

    def test_same_gateway_packet_does_not_renew_observation_or_accept_older(self):
        _, reconcile = load_sensor_properties()
        current = reconcile.__globals__["current_telemetry"]
        endpoint = namedtuple(
            "Endpoint", "product_details value unit bus_src bus_dest packet_at"
        )
        first = endpoint(
            {"serial": "gateway"}, 20, "°C", "controller", "gateway", INITIAL_TIME
        )
        previous = reconcile({}, {"a": first}, "gateway", INITIAL_TIME)
        self.assertEqual(
            reconcile(previous, {"a": first}, "gateway", UPDATE_TIME), previous
        )
        self.assertEqual(current(previous, {"a": first}), {"a": first})
        conflict = first._replace(value=21)
        self.assertEqual(current(previous, {"a": conflict}), {})
        older = conflict._replace(packet_at=datetime(2025, 1, 1, tzinfo=UTC))
        self.assertEqual(current(previous, {"a": older}), {})
        newer = conflict._replace(packet_at=UPDATE_TIME)
        self.assertEqual(current(previous, {"a": newer}), {"a": newer})
        self.assertEqual(
            reconcile(previous, {"a": newer}, "gateway", UPDATE_TIME),
            {"a": (newer, UPDATE_TIME)},
        )
        unknown = conflict._replace(packet_at=None)
        self.assertEqual(current(previous, {"a": unknown}), {"a": unknown})

    def test_cached_http_does_not_replace_verified_vbus_history(self):
        _, reconcile = load_sensor_properties()
        endpoint = namedtuple(
            "Endpoint",
            "product_details value unit bus_src bus_dest packet_at "
            "parameter_mapping http_packet_at",
        )
        vbus = endpoint(
            {"serial": "gateway"},
            23.4,
            "°C",
            "controller",
            "gateway",
            None,
            "7112/2734DABC/Sensor_Regler_S1_Wert_C/225",
            INITIAL_TIME,
        )
        previous = {"a": (vbus, INITIAL_TIME)}
        current = reconcile.__globals__["current_telemetry"]
        stale = reconcile.__globals__["stale_packet_keys"]
        repeated = vbus._replace(
            value=20, packet_at=INITIAL_TIME, parameter_mapping=None
        )
        # An unchanged native HTTP packet is identity evidence, not a new
        # measurement after an exact VBus read. Repeated polls must retain it
        # without replacing the VBus value or refreshing its timestamp.
        for offset in (12, 24, 36):
            received = INITIAL_TIME + timedelta(seconds=offset)
            raw = current(previous, {"a": repeated})
            self.assertEqual(raw, {"a": repeated})
            cached = stale(previous, raw, received)
            self.assertEqual(cached, {"a"})
            self.assertEqual(
                reconcile(previous, raw, "gateway", received, stale=cached),
                previous,
            )
        http = vbus._replace(
            value=20, packet_at=UPDATE_TIME, parameter_mapping=None, http_packet_at=None
        )
        self.assertEqual(
            reconcile(previous, {"a": http}, "gateway", UPDATE_TIME, stale={"a"}),
            previous,
        )
        self.assertEqual(
            reconcile(previous, {"a": http}, "gateway", UPDATE_TIME),
            {"a": (http, UPDATE_TIME)},
        )
        foreign = http._replace(product_details={"serial": "different"})
        self.assertEqual(
            reconcile(previous, {"a": foreign}, "different", UPDATE_TIME, stale={"a"}),
            {"a": (foreign, UPDATE_TIME)},
        )

    def test_cached_packet_age_uses_gateway_delta_or_original_receipt(self):
        _, reconcile = load_sensor_properties()
        stale = reconcile.__globals__["stale_packet_keys"]
        endpoint = namedtuple(
            "Endpoint",
            "product_details value unit bus_src bus_dest packet_at snapshot_at",
        )
        first = endpoint(
            {"serial": "gateway"},
            20,
            "°C",
            "controller",
            "gateway",
            INITIAL_TIME,
            INITIAL_TIME,
        )
        prior = {"a": (first, UPDATE_TIME)}
        received = UPDATE_TIME + timedelta(seconds=11)
        self.assertEqual(stale(prior, {"a": first}, received), {"a"})
        self.assertFalse(stale(prior, {"a": first}, UPDATE_TIME))
        delayed = first._replace(snapshot_at=INITIAL_TIME + timedelta(seconds=11))
        self.assertEqual(stale({}, {"a": delayed}, UPDATE_TIME), {"a"})
        advanced = first._replace(
            packet_at=INITIAL_TIME + timedelta(seconds=1),
            snapshot_at=INITIAL_TIME + timedelta(seconds=1),
        )
        self.assertFalse(stale(prior, {"a": advanced}, received))
        self.assertFalse(stale(prior, {"a": first._replace(packet_at=None)}, received))
        # A newly observed packet within a verified 17-second source window
        # is not stale simply because it exceeds the startup fallback.
        self.assertFalse(stale({}, {"a": delayed}, UPDATE_TIME, verified_interval=17))
        self.assertEqual(
            stale(
                {},
                {"a": first._replace(snapshot_at=INITIAL_TIME + timedelta(seconds=18))},
                UPDATE_TIME,
                verified_interval=17,
            ),
            {"a"},
        )
        # Explicit measurement age is independent of the verified action bound.
        self.assertFalse(stale({}, {"a": delayed}, UPDATE_TIME, maximum_age_seconds=60))
        self.assertEqual(stale({}, {"a": delayed}, UPDATE_TIME), {"a"})
        self.assertFalse(stale(prior, {"a": first}, received, maximum_age_seconds=60))
        self.assertEqual(
            stale(
                prior,
                {"a": first},
                UPDATE_TIME + timedelta(seconds=61),
                maximum_age_seconds=60,
            ),
            {"a"},
        )
        # Repeated packets still retain their original receipt and expire.
        self.assertEqual(
            stale(
                prior,
                {"a": first},
                UPDATE_TIME + timedelta(seconds=18),
                verified_interval=17,
            ),
            {"a"},
        )

    def test_configured_http_age_does_not_extend_action_authority(self):
        _, reconcile = load_sensor_properties()
        tree = ast.parse(
            SENSOR_SOURCE.with_name("__init__.py").read_text(encoding="utf-8")
        )
        nodes = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name in ("http_freshness_limits", "_stale_packet_keys")
        ]
        namespace = reconcile.__globals__.copy()
        exec(  # noqa: S102
            compile(
                ast.Module(body=nodes, type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            namespace,
        )
        owner = SimpleNamespace(
            http_packet_freshness_seconds=60,
            http_timing_evidence=lambda _: ("cohort", 1, 0),
            http_timing=SimpleNamespace(
                latest={"context": "cohort", "route_count": 1, "interval_seconds": 17}
            ),
        )
        owner.http_freshness_limits = lambda data: namespace["http_freshness_limits"](
            owner, data
        )
        self.assertEqual(owner.http_freshness_limits({}), (60, 17))
        endpoint = SimpleNamespace(
            packet_at=INITIAL_TIME,
            snapshot_at=INITIAL_TIME + timedelta(seconds=30),
        )
        stale = namespace["_stale_packet_keys"]
        self.assertFalse(stale(owner, {}, {"a": endpoint}, UPDATE_TIME))
        self.assertEqual(
            stale(owner, {}, {"a": endpoint}, UPDATE_TIME, action=True), {"a"}
        )
        owner.http_packet_freshness_seconds = 0
        self.assertEqual(owner.http_freshness_limits({}), (17, 17))
        owner.http_timing.latest["context"] = "other"
        self.assertEqual(owner.http_freshness_limits({}), (10, 10))

    def test_lower_packet_epoch_recovers_only_after_consecutive_progress(self):
        _, reconcile = load_sensor_properties()
        current = reconcile.__globals__["current_telemetry"]
        endpoint = namedtuple(
            "Endpoint",
            "product_details value unit bus_src bus_dest packet_at snapshot_at",
        )
        first = endpoint(
            {"serial": "gateway"},
            20,
            "°C",
            "controller",
            "gateway",
            UPDATE_TIME,
            UPDATE_TIME,
        )
        previous = {"a": (first, UPDATE_TIME)}
        candidates = {}
        rebased = set()

        def poll(data):
            rebased.clear()
            return current(previous, data, clock_candidates=candidates, rebased=rebased)

        old_time = datetime(2025, 1, 1, tzinfo=UTC)
        lower = first._replace(packet_at=old_time, snapshot_at=old_time, value=21)
        advanced = lower._replace(
            packet_at=INITIAL_TIME, snapshot_at=INITIAL_TIME, value=22
        )
        self.assertEqual(poll({"a": lower._replace(snapshot_at=UPDATE_TIME)}), {})
        self.assertFalse(candidates)
        self.assertEqual(poll({"a": lower._replace(snapshot_at=None)}), {})
        self.assertFalse(candidates)
        self.assertEqual(poll({"a": lower}), {})
        self.assertEqual(poll({"a": lower}), {})
        self.assertEqual(poll({}), {})
        self.assertEqual(poll({"a": advanced}), {})
        self.assertEqual(poll({"a": lower}), {})
        self.assertEqual(poll({"a": advanced}), {"a": advanced})
        self.assertEqual(rebased, {"a"})
        self.assertEqual(
            reconcile(
                previous, {"a": advanced}, "gateway", UPDATE_TIME, rebased=rebased
            ),
            {"a": (advanced, UPDATE_TIME)},
        )
        self.assertFalse(candidates)

    def test_partial_empty_and_recovered_snapshots_preserve_evidence(self):
        _, reconcile = load_sensor_properties()
        endpoint = namedtuple("Endpoint", "product_details value unit bus_src bus_dest")
        first = endpoint({"serial": "first"}, 0, "°C", "controller", "gateway")
        second = first._replace(value=42)
        initial = reconcile({}, {"a": first, "b": second}, "first", INITIAL_TIME)
        current = {"b": second}
        partial = reconcile(initial, current, "first", UPDATE_TIME)
        self.assertEqual(set(current), {"b"})
        self.assertEqual(partial["a"], (first, INITIAL_TIME))
        self.assertEqual(partial["b"], (second, UPDATE_TIME))
        self.assertEqual(reconcile(partial, {}, "first", UPDATE_TIME), partial)
        self.assertEqual(initial["b"], (second, INITIAL_TIME))
        recovered = reconcile(partial, {"a": first}, "first", UPDATE_TIME)
        self.assertEqual(recovered["a"], (first, UPDATE_TIME))
        self.assertEqual(reconcile(recovered, {}, "replacement", UPDATE_TIME), {})
        wrong_destination = second._replace(bus_dest="other")
        self.assertEqual(
            reconcile(initial, {"b": wrong_destination}, "first", UPDATE_TIME), initial
        )
        bad = second._replace(unit="bar")
        self.assertEqual(reconcile(initial, {"b": bad}, "first", UPDATE_TIME), initial)
        self.assertEqual(
            reconcile(initial, {"b": second._replace(value="")}, "first", UPDATE_TIME),
            initial,
        )
        converted = reconcile(
            initial, {"b": second._replace(value=122, unit="°F")}, "first", UPDATE_TIME
        )
        self.assertEqual(converted["b"], (second._replace(value=50), UPDATE_TIME))


class TelemetryNamingTests(unittest.TestCase):
    def test_exact_labels_and_units_only(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        function = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "telemetry_name_translation"
        )
        ns = {"re": re}
        exec(  # noqa: S102
            compile(
                ast.Module(body=[function], type_ignores=[]),
                str(SENSOR_SOURCE),
                "exec",
            ),
            ns,
        )
        translate = ns["telemetry_name_translation"]
        self.assertEqual(
            translate("Außentemperatur", "°C"), ("outdoor_temperature", {})
        )
        self.assertEqual(
            translate("Temperatur_12", "°F"), ("temperature_channel", {"number": "12"})
        )
        for label in ("Temperature S1", "Temperatur_S1", "Température S1"):
            self.assertEqual(
                translate(label, "°C"), ("temperature_channel", {"number": "1"})
            )
            self.assertEqual(translate(label, "bar"), (None, {}))
        self.assertEqual(translate("Temperature S1 return", "°C"), (None, {}))
        self.assertEqual(translate("Relais_3", "%"), ("relay_output", {"number": "3"}))
        self.assertEqual(translate("Relais_3", "°C"), (None, {}))
        self.assertEqual(translate("CV-haard temperatuur", "°C"), (None, {}))
        self.assertEqual(translate("Wärmemenge", "kWh"), ("heat_energy", {}))


class ConfigurationPresentationTests(unittest.TestCase):
    def test_exclusive_devices_support_single_and_shared_registry_models(self):
        path = SENSOR_SOURCE.with_name("configuration_entity.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        method = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "exclusive_entry_devices"
        )

        class SingleOwner:
            config_entry_id = "entry"
            is_composite_device = False

            @property
            def config_entries(self):
                raise AssertionError("Deprecated property must not be accessed")

        modern = SingleOwner()
        foreign = SimpleNamespace(config_entry_id="other", is_composite_device=False)
        legacy = SimpleNamespace(config_entries={"entry"})
        shared = SimpleNamespace(config_entries={"entry", "other"})
        composite = SimpleNamespace(
            config_entry_id="entry",
            is_composite_device=True,
            config_entries={"entry", "other"},
        )
        composite_exclusive = SimpleNamespace(
            config_entry_id="entry",
            is_composite_device=True,
            config_entries={"entry"},
        )
        namespace = {
            "dr": SimpleNamespace(
                async_entries_for_config_entry=lambda *_: (
                    modern,
                    foreign,
                    legacy,
                    shared,
                    composite,
                    composite_exclusive,
                )
            )
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        self.assertEqual(
            namespace["exclusive_entry_devices"](object(), "entry"),
            [modern, legacy, composite_exclusive],
        )

    def test_native_function_publication_reconciles_only_changed_property_owners(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        method = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "register_native_function_entities"
        )
        callbacks = {}
        registry_callbacks = {}
        mapper = Mock(return_value={})
        controller = SimpleNamespace(serial="gateway", channel=0, address=0x7112)
        profile = SimpleNamespace(groups=(), native_function_alias=None)
        configured = {
            "status": "configured",
            "family": "heat_meter",
            "type": "Wmz",
            "number": 1,
            "type_value": 1,
            "type_index": 100,
        }
        catalog = object()

        def snapshot(configuration, functions=None):
            return SimpleNamespace(
                controller=controller,
                profile=profile,
                changeset=123,
                configuration=configuration,
                native_functions=lambda _catalog: functions or {},
                native_readable_function_settings=lambda *_args: {},
                native_readable_hardware_settings=lambda *_args: {},
                native_function_relationship_report=lambda *_args: {},
            )

        def capability(setting, raw):
            return SimpleNamespace(setting=setting, controller=controller, raw=raw)

        original = capability("setting", 1)
        telemetry = SimpleNamespace(
            observed_inventory=(controller,),
            structure_revision=1,
            last_update_success=True,
            async_add_listener=lambda callback: callbacks.setdefault(
                "telemetry", callback
            ),
        )
        relay = SimpleNamespace(
            telemetry=telemetry,
            data=snapshot({"existing": original}),
            last_update_success=True,
            defer_inventory_projection=False,
            _native_function_device_registration={"stale": "registry"},
            _configuration_catalog=lambda: catalog,
            async_add_listener=lambda callback: callbacks.setdefault("relay", callback),
            hass=SimpleNamespace(
                bus=SimpleNamespace(
                    async_listen=lambda event, callback: registry_callbacks.setdefault(
                        event, callback
                    )
                )
            ),
        )
        registry = SimpleNamespace(async_get_entity_id=Mock(return_value=None))
        namespace = {
            "callback": lambda fn: fn,
            "DOMAIN": "deltasol",
            "find_profile": lambda inventory: (profile, controller),
            "native_function_devices": mapper,
            "exclusive_entry_devices": lambda *_args: (),
            "dr": SimpleNamespace(
                async_get=lambda hass: registry,
                EVENT_DEVICE_REGISTRY_UPDATED="device_registry_updated",
            ),
            "er": SimpleNamespace(
                async_get=lambda hass: registry,
                EVENT_ENTITY_REGISTRY_UPDATED="entity_registry_updated",
            ),
        }
        entity_source = SENSOR_SOURCE.with_name("configuration_entity.py")
        eligibility = next(
            node
            for node in ast.parse(entity_source.read_text(encoding="utf-8")).body
            if isinstance(node, ast.FunctionDef)
            and node.name == "native_function_publishable"
        )
        exec(  # noqa: S102
            compile(
                ast.Module(body=[eligibility, method], type_ignores=[]),
                str(SENSOR_SOURCE),
                "exec",
            ),
            namespace,
        )
        entry = SimpleNamespace(
            entry_id="entry",
            runtime_data=SimpleNamespace(vbus_coordinator=relay),
            async_on_unload=Mock(),
        )
        add = Mock()
        namespace["register_native_function_entities"](entry, add)
        self.assertEqual(mapper.call_args.args[-1], {"existing": original})
        self.assertEqual(relay._native_function_device_registration, {})

        renewed = capability("setting", 2)
        relay.data = snapshot({"existing": renewed})
        mapper.reset_mock()
        callbacks["relay"]()
        mapper.assert_not_called()

        changed = capability("different contract", 2)
        added = capability("new setting", 1)
        relay.data = snapshot({"existing": changed, "new": added})
        callbacks["relay"]()
        self.assertEqual(mapper.call_args.args[-1], {"existing": changed, "new": added})
        self.assertEqual(mapper.call_args.kwargs["current_owners"], {})

        # A late registry association or device change restores the complete
        # reconciliation scope even without a new parameter snapshot.
        for event in ("entity_registry_updated", "device_registry_updated"):
            relay._native_function_device_registration["stale"] = "registry"
            registry_callbacks[event](None)
            self.assertEqual(relay._native_function_device_registration, {})
            callbacks["relay"]()
            self.assertEqual(
                mapper.call_args.args[-1], {"existing": changed, "new": added}
            )

        # An interrupted same-snapshot registry reconciliation must not
        # establish an incremental baseline or suppress the next callback.
        registry_callbacks["entity_registry_updated"](None)
        mapper.side_effect = RuntimeError("interrupted registry publication")
        with self.assertRaises(RuntimeError):
            callbacks["relay"]()
        mapper.side_effect = None
        mapper.reset_mock()
        callbacks["relay"]()
        mapper.assert_called_once()
        self.assertEqual(mapper.call_args.args[-1], {"existing": changed, "new": added})

        # A changed function can alter every setting's native owner.
        relay.data = snapshot(
            {"existing": changed, "new": added},
            {"Wmz1": configured},
        )
        callbacks["relay"]()
        self.assertEqual(mapper.call_args.args[-1], {"existing": changed, "new": added})
        relay.last_update_success = False
        mapper.reset_mock()
        callbacks["relay"]()
        mapper.assert_not_called()
        relay.last_update_success = True
        callbacks["relay"]()
        self.assertEqual(mapper.call_args.args[-1], {"existing": changed, "new": added})

        # A failed handoff must not reserve an entity that HA never accepted.
        # The next publication retries the same native identity exactly once.
        meter = SimpleNamespace(identifiers={("deltasol", "meter")})
        mapper.return_value = {"Wmz1": meter}
        native = Mock(
            return_value=SimpleNamespace(
                slot="Wmz1",
                unique_id="gateway_00_7112_function_Wmz1_inventory",
                update_function=Mock(),
            )
        )
        namespace["NativeFunctionSensor"] = native
        namespace["DeviceInfo"] = dict
        registry_callbacks["device_registry_updated"](None)
        add.side_effect = RuntimeError("interrupted entity handoff")
        with self.assertRaises(RuntimeError):
            callbacks["relay"]()
        add.side_effect = None
        add.reset_mock()
        callbacks["relay"]()
        self.assertEqual(native.call_count, 2)
        add.assert_called_once_with([native.return_value])
        callbacks["relay"]()
        add.assert_called_once()

        # Scalar-only renewal retains the same admitted owner but still
        # publishes the current read-only function values.
        mapper.reset_mock()
        native.return_value.update_function.reset_mock()
        relay.data = snapshot(
            {"existing": capability("different contract", 3), "new": added},
            {"Wmz1": configured},
        )
        callbacks["relay"]()
        mapper.assert_not_called()
        native.return_value.update_function.assert_called_once()
        # Activity is current presentation, not a registry identity. Every
        # mode transition must reach the native sensor without remapping.
        configuration = relay.data.configuration
        for mode in ("enabled", "disabled", "switch_controlled", None):
            with self.subTest(activity=mode):
                function = {**configured, "activity_mode": mode}
                relay.data = snapshot(configuration, {"Wmz1": function})
                native.return_value.update_function.reset_mock()
                callbacks["relay"]()
                mapper.assert_not_called()
                native.return_value.update_function.assert_called_once_with(
                    function, {}, []
                )
        # Unconfigured catalogue slots do not claim a native registry owner.
        # Exercise 40 successive first observations in the same live inventory;
        # the configured meter keeps publishing without a full registry plan.
        mapper.reset_mock()
        optional = {}
        for slot in range(40):
            optional[f"Wf{slot}"] = {"status": "free", "family": "arrangement"}
            relay.data = snapshot(configuration, {"Wmz1": function, **optional})
            callbacks["relay"]()
        mapper.assert_not_called()
        # Every other *admitted* function evidence change retains fresh admission.
        for key, value in (
            ("type_value", 2),
            ("type_index", 101),
            ("number", 2),
            ("native_alias", "Other"),
            ("identity_conflict", True),
            ("initialized", False),
            ("status", "unknown"),
        ):
            with self.subTest(identity=key):
                # Each case changes an independently confirmed owner, not
                # the already unpublishable outcome from the preceding case.
                relay.data = snapshot(configuration, {"Wmz1": configured})
                callbacks["relay"]()
                changed_function = {**configured, key: value}
                relay.data = snapshot(configuration, {"Wmz1": changed_function})
                mapper.reset_mock()
                callbacks["relay"]()
                mapper.assert_called_once()
                self.assertEqual(mapper.call_args.args[-1], configuration)
        mapper.reset_mock()
        # A changed structure or registry claim must not reuse admission.
        telemetry.structure_revision += 1
        callbacks["telemetry"]()
        mapper.assert_called_once()
        registry_callbacks["device_registry_updated"](None)
        mapper.return_value = {}
        callbacks["relay"]()
        self.assertEqual(mapper.call_count, 2)
        self.assertEqual(
            native.return_value.update_function.call_args.args, (None, {}, [])
        )

    def test_native_function_device_registration_and_legacy_control_ownership(self):
        path = SENSOR_SOURCE.with_name("configuration_entity.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        methods = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "exclusive_entry_devices",
                "native_setting_root",
                "native_registry_matches",
                "native_physical_matches",
                "native_read_only_owner",
                "native_function_publishable",
                "current_function_matches",
                "logical_function_device_info",
                "native_function_device_plan",
                "current_function_device",
                "configuration_owner_admitted",
                "native_function_devices",
                "configuration_device_info",
            )
        ]
        controller = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        parent = SimpleNamespace(
            id="controller",
            identifiers={("deltasol", "vbus:gateway/00/7112")},
            via_device_id=None,
            config_entry_id="entry",
        )
        devices = [parent]
        foreign = SimpleNamespace(
            id="foreign",
            identifiers={("deltasol", "gateway_00_7112_function_Anlage_Wf5")},
            via_device_id=None,
            config_entry_id="foreign",
        )

        def lookup(*, identifiers):
            return next(
                (
                    device
                    for device in [*devices, foreign]
                    if identifiers & device.identifiers
                ),
                None,
            )

        def create(**kwargs):
            self.assertEqual(kwargs["config_entry_id"], "entry")
            self.assertIn(kwargs["via_device"], parent.identifiers)
            target = SimpleNamespace(
                id=f"new{len(devices)}",
                identifiers=kwargs["identifiers"],
                via_device_id=parent.id,
                config_entry_id="entry",
                name=kwargs["name"],
                name_by_user=None,
            )
            devices.append(target)
            return target

        def update_device(device_id, **kwargs):
            target = next(device for device in devices if device.id == device_id)
            self.assertNotIn("name_by_user", kwargs)
            for key, value in kwargs.items():
                setattr(target, key, value)
            return target

        registry = SimpleNamespace(
            async_get_device=Mock(side_effect=lookup),
            async_get=Mock(
                side_effect=lambda device_id: next(
                    (device for device in devices if device.id == device_id), None
                )
            ),
            async_get_or_create=Mock(side_effect=create),
            async_update_device=Mock(side_effect=update_device),
        )
        entry = SimpleNamespace(
            entity_id="number.threshold",
            unique_id="threshold",
            config_entry_id="entry",
            platform="deltasol",
            device_id=parent.id,
        )

        def update(entity_id, *, device_id):
            self.assertEqual(entity_id, entry.entity_id)
            entry.device_id = device_id

        entities = SimpleNamespace(
            async_get_entity_id=Mock(return_value=entry.entity_id),
            async_get=Mock(return_value=entry),
            async_update_entity=Mock(side_effect=update),
        )
        namespace = {
            "DOMAIN": "deltasol",
            "physical_registry_identifiers": configuration.physical_registry_identifiers,
            "DeviceInfo": dict,
            "find_profile": lambda inventory: (parameters.PROFILES[0], controller),
            "physical_identifier": lambda hass, device, *_: (
                "deltasol",
                f"vbus:{device.native_key}",
            ),
            "dr": SimpleNamespace(
                async_get=lambda hass: registry,
                async_entries_for_config_entry=lambda registry, entry_id: list(devices),
            ),
            "er": SimpleNamespace(async_get=lambda hass: entities),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        mapper = namespace["native_function_devices"]
        fn = {
            "slot": 1,
            "family": "arrangement",
            "type": "Funktionsblock",
            "number": 1,
            "type_index": 6559,
            "type_value": 9,
            "status": "configured",
            "activity_mode": "switch_controlled",
        }
        functions = {
            "Anlage_Wf1": fn,
            "Anlage_Wf2": {**fn, "slot": 2, "number": 2},
            "Anlage_Wf3": {**fn, "status": "unused"},
            "Anlage_Wf4": {**fn, "identity_conflict": True},
            "Anlage_Wf5": {**fn, "slot": 5, "number": 5},
            "Anlage_Wf6": {**fn, "slot": 6, "number": None},
            "Solar_Wf1": {
                **fn,
                "family": "solar_optional",
                "type": "Bypass",
                "number": None,
            },
        }
        setting = SimpleNamespace(
            native_slot=("Anlage_Wf1", "Anlage_Wf", 1),
            weekly_slot=None,
            kind="number",
            installed_by=configuration.Dependency("Anlage_Wf1_Type", 6559, (9,)),
        )
        cap = SimpleNamespace(
            setting=setting, controller=controller, unique_id=entry.unique_id
        )
        config = {entry.unique_id: cap}
        profile = parameters.PROFILES[0]
        # Legacy alias reconciliation must not assign one HA device to two
        # distinct current native functions, or move a control to that owner.
        collision = SimpleNamespace(
            id="collision",
            identifiers={
                ("deltasol", "gateway_00_7112_function_Anlage_Wf1"),
                ("deltasol", "gateway_00_7112_function_Anlage_Wf2"),
            },
            via_device_id=parent.id,
            config_entry_id="entry",
        )
        devices.append(collision)
        competing = {name: functions[name] for name in ("Anlage_Wf1", "Anlage_Wf2")}
        self.assertEqual(
            mapper(
                None, "entry", controller, profile, (controller,), competing, config
            ),
            {},
        )
        registry.async_get_or_create.assert_not_called()
        entities.async_update_entity.assert_not_called()
        collision_coordinator = SimpleNamespace(
            hass=None,
            last_update_success=True,
            telemetry=SimpleNamespace(
                entry_id="entry",
                last_update_success=True,
                observed_inventory=(controller,),
            ),
            data=SimpleNamespace(
                controller=controller,
                configuration=config,
                native_functions=lambda catalog: competing,
            ),
            _configuration_catalog=lambda: None,
        )
        self.assertIsNone(
            namespace["current_function_device"](collision_coordinator, cap)[0]
        )
        fallback = namespace["configuration_device_info"]
        self.assertEqual(
            fallback(collision_coordinator, cap),
            {"identifiers": parent.identifiers},
        )
        entry.device_id = collision.id
        self.assertEqual(
            fallback(collision_coordinator, cap),
            {"identifiers": {min(collision.identifiers)}},
        )
        entry.device_id = parent.id
        entities.async_get.return_value = None
        self.assertEqual(
            fallback(collision_coordinator, cap),
            {"identifiers": parent.identifiers},
        )
        entities.async_get.return_value = entry
        # A slot with two conflicting existing aliases must still prevent
        # a second slot from claiming either of those devices.
        alias = SimpleNamespace(
            id="alias",
            identifiers={("deltasol", "gateway_00_7112_function_Dedicated")},
            via_device_id=parent.id,
            config_entry_id="entry",
        )
        devices.append(alias)
        competing["Anlage_Wf1"] = {
            **competing["Anlage_Wf1"],
            "native_alias": "Dedicated",
        }
        self.assertEqual(
            mapper(
                None, "entry", controller, profile, (controller,), competing, config
            ),
            {},
        )
        devices.remove(alias)
        devices.remove(collision)
        result = mapper(
            None, "entry", controller, profile, (controller,), functions, config
        )
        self.assertEqual(set(result), {"Anlage_Wf1", "Anlage_Wf2", "Anlage_Wf6"})
        self.assertEqual(registry.async_get_or_create.call_count, 3)
        self.assertEqual(
            registry.async_get_or_create.call_args.kwargs["name"],
            "Function block (slot 6)",
        )
        self.assertEqual(entry.device_id, result["Anlage_Wf1"].id)
        entities.async_update_entity.assert_called_once_with(
            entry.entity_id, device_id=result["Anlage_Wf1"].id
        )
        # The second function has no setting at all and still has a native device.
        self.assertNotEqual(result["Anlage_Wf1"].id, result["Anlage_Wf2"].id)
        existing = result["Anlage_Wf1"]
        existing.name = "RESOL Arrangement function 1"
        existing.name_by_user = "Fireplace pump"
        again = mapper(
            None, "entry", controller, profile, (controller,), functions, config
        )
        self.assertEqual(again, result)
        self.assertEqual(existing.name, "Function block 1")
        self.assertEqual(existing.name_by_user, "Fireplace pump")
        registry.async_update_device.assert_called_once_with(
            existing.id, name="Function block 1"
        )
        self.assertEqual(registry.async_get_or_create.call_count, 3)
        entities.async_update_entity.assert_called_once()
        # Partial instance recovery must neither rename nor replace the
        # established native device. A later exact instance can rename it.
        registry.async_update_device.reset_mock()
        partial = {
            **functions,
            "Anlage_Wf1": {**fn, "number": None},
        }
        during = mapper(
            None, "entry", controller, profile, (controller,), partial, config
        )
        self.assertIs(during["Anlage_Wf1"], existing)
        self.assertEqual(existing.name, "Function block 1")
        self.assertEqual(existing.name_by_user, "Fireplace pump")
        registry.async_update_device.assert_not_called()
        self.assertEqual(registry.async_get_or_create.call_count, 3)
        recovered = {
            **functions,
            "Anlage_Wf1": {**fn, "number": 7},
        }
        after = mapper(
            None, "entry", controller, profile, (controller,), recovered, config
        )
        self.assertIs(after["Anlage_Wf1"], existing)
        self.assertEqual(existing.name, "Function block 7")
        registry.async_update_device.assert_called_once_with(
            existing.id, name="Function block 7"
        )
        # A control registering later must reuse that same native owner.
        owner = SimpleNamespace(
            hass=None,
            last_update_success=True,
            telemetry=SimpleNamespace(
                entry_id="entry",
                last_update_success=True,
                observed_inventory=(controller,),
            ),
            data=SimpleNamespace(
                controller=controller,
                configuration=config,
                native_functions=lambda catalog: functions,
            ),
            _configuration_catalog=lambda: None,
        )
        self.assertEqual(
            namespace["current_function_device"](owner, cap)[0],
            {"identifiers": result["Anlage_Wf1"].identifiers},
        )
        owner.last_update_success = False
        self.assertIsNone(namespace["current_function_device"](owner, cap)[0])
        owner.last_update_success = True
        # A foreign row or a mismatched native type cannot be relocated.
        entry.device_id = parent.id
        entry.config_entry_id = "foreign"
        mapper(None, "entry", controller, profile, (controller,), functions, config)
        self.assertEqual(entry.device_id, parent.id)
        entry.config_entry_id = "entry"
        setting.installed_by = configuration.Dependency("Anlage_Wf1_Type", 6559, (2,))
        mapper(None, "entry", controller, profile, (controller,), functions, config)
        self.assertEqual(entry.device_id, parent.id)
        entities.async_update_entity.assert_called_once()
        setting.installed_by = configuration.Dependency("Anlage_Wf1_Type", 6559, (9,))
        for device_id in ("foreign", result["Anlage_Wf2"].id):
            entry.device_id = device_id
            self.assertEqual(
                namespace["current_function_device"](owner, cap), (None, None)
            )
            mapper(None, "entry", controller, profile, (controller,), functions, config)
            self.assertEqual(entry.device_id, device_id)
        entry.device_id = None
        self.assertEqual(
            namespace["current_function_device"](owner, cap)[1],
            result["Anlage_Wf1"],
        )
        mapper(None, "entry", controller, profile, (controller,), functions, config)
        self.assertEqual(entry.device_id, result["Anlage_Wf1"].id)
        self.assertEqual(entities.async_update_entity.call_count, 2)
        entry.device_id = parent.id
        entities.async_update_entity.reset_mock()
        with patch.dict(
            namespace,
            native_function_device_plan=Mock(
                side_effect=AssertionError("stable ownership must reuse its plan")
            ),
        ):
            reused = mapper(
                None,
                "entry",
                controller,
                profile,
                (controller,),
                functions,
                config,
                current_owners=result,
            )
        self.assertIs(reused, result)
        self.assertEqual(entry.device_id, result["Anlage_Wf1"].id)
        entities.async_update_entity.assert_called_once_with(
            entry.entity_id, device_id=result["Anlage_Wf1"].id
        )

    def test_native_switch_registration_uses_existing_owner_and_retains_identity(self):
        path = SENSOR_SOURCE.with_name("configuration_entity.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        method = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "native_switch_registration_plan"
        )
        physical = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        owner = SimpleNamespace(id="owner")
        registry = Mock()
        registry.async_get_entity_id.return_value = None
        devices = object()
        local_owner = Mock(return_value=(owner, ("deltasol", "owner")))
        namespace = {
            "DOMAIN": "deltasol",
            "er": SimpleNamespace(async_get=lambda hass: registry),
            "dr": SimpleNamespace(async_get=lambda hass: devices),
            "exclusive_entry_devices": lambda registry, entry_id: [owner],
            "native_read_only_owner": local_owner,
            "find_device": lambda inventory, address: next(
                (device for device in inventory if device.address == address), None
            ),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        plan = namespace["native_switch_registration_plan"]
        evidence = {
            "address": 0x7112,
            "port": "input/S1",
            "enum_verified": True,
            "configured": True,
            "source_observed": True,
            "status": "read",
            "value": False,
        }
        snapshot = SimpleNamespace(
            native_switch_observations=lambda *_: {"state": evidence}
        )

        def resolve():
            return plan(None, "entry", physical, (physical,), snapshot, "catalog")

        uid = "gateway_00_7112_input_S1_switch_state"
        self.assertEqual(
            resolve(), ({uid: (owner, ("deltasol", "owner"), evidence)}, set())
        )
        evidence["configured"] = False
        evidence["value"] = None
        evidence["status"] = "inactive"
        self.assertEqual(resolve(), ({}, set()))
        registry.async_get_entity_id.return_value = "binary_sensor.retained"
        registry.async_get.return_value = SimpleNamespace(
            config_entry_id="entry",
            platform="deltasol",
            unique_id=uid,
            device_id="owner",
        )
        self.assertIn(uid, resolve()[0])
        evidence.update(configured=True, status="read", value=True)
        registry.async_get.return_value.config_entry_id = "foreign"
        self.assertEqual(resolve(), ({}, {uid}))
        registry.async_get.return_value.config_entry_id = "entry"
        local_owner.return_value = None
        self.assertEqual(resolve(), ({}, {uid}))
        local_owner.return_value = (owner, ("deltasol", "owner"))
        registry.async_get.return_value.device_id = None
        self.assertIn(uid, resolve()[0])
        evidence.update(configured=False, status="inactive", value=None)
        self.assertEqual(resolve(), ({}, {uid}))
        evidence.update(configured=True, status="read", value=True)
        registry.async_get.return_value.device_id = "foreign"
        self.assertEqual(resolve(), ({}, {uid}))
        other = SimpleNamespace(id="other")
        namespace["exclusive_entry_devices"] = lambda *_: [owner, other]
        registry.async_get.return_value.device_id = other.id
        self.assertEqual(resolve(), ({}, {uid}))
        registry.async_get.return_value.device_id = owner.id
        snapshot.native_switch_observations = lambda *_: {
            "first": evidence,
            "second": {**evidence},
        }
        self.assertEqual(resolve(), ({}, {uid}))

    def test_native_switch_entity_reports_off_not_unknown_and_never_acts(self):
        path = SENSOR_SOURCE.with_name("binary_sensor.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        entity = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "NativeSwitchSensor"
        )
        namespace = {
            "BinarySensorEntity": object,
            "callback": lambda fn: fn,
            "DeviceInfo": lambda **kwargs: kwargs,
            "semantic_publication_projection": load_semantic_publication_projection(),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[entity], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        sensor = namespace["NativeSwitchSensor"](
            "uid", ("deltasol", "owner"), "input/S1"
        )
        sensor.async_write_ha_state = Mock()
        evidence = {
            "parameter": "SensorSchalter_Regler_S1_Wert",
            "slot": "controller/S1",
            "status": "read",
            "observed_at": "2026-12-13T00:00:00+00:00",
            "value": False,
        }
        sensor.update_observation(evidence)
        self.assertTrue(sensor._attr_available)
        self.assertIs(sensor._attr_is_on, False)
        sensor.async_write_ha_state.assert_not_called()
        sensor._added = True
        sensor.update_observation({**evidence, "value": True})
        self.assertIs(sensor._attr_is_on, True)
        sensor.async_write_ha_state.assert_called_once()
        sensor.update_observation(
            {**evidence, "value": True, "observed_at": "2026-12-14T00:00:00+00:00"}
        )
        sensor.async_write_ha_state.assert_called_once()
        sensor.update_observation({**evidence, "value": True, "status": "stale"})
        self.assertEqual(sensor.async_write_ha_state.call_count, 2)
        sensor.update_observation(None)
        self.assertFalse(sensor._attr_available)
        self.assertIsNone(sensor._attr_is_on)
        self.assertEqual(sensor._attr_unique_id, "uid")
        self.assertEqual(sensor.async_write_ha_state.call_count, 3)

    def test_native_read_only_owner_requires_unique_exclusive_physical_alias(self):
        path = SENSOR_SOURCE.with_name("configuration_entity.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        method = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "native_read_only_owner"
        )
        physical_matches = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "native_physical_matches"
        )
        registry_matches = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "native_registry_matches"
        )
        namespace = {
            "DOMAIN": "deltasol",
            "physical_registry_identifiers": configuration.physical_registry_identifiers,
        }
        exec(  # noqa: S102
            compile(
                ast.Module(
                    body=[registry_matches, physical_matches, method], type_ignores=[]
                ),
                str(path),
                "exec",
            ),
            namespace,
        )
        resolve = namespace["native_read_only_owner"]
        physical = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        native = ("deltasol", f"vbus:{physical.native_key}")
        legacy = ("deltasol", f"{physical.serial}_{physical.source}")
        owner = SimpleNamespace(id="local", identifiers={legacy})
        devices = [owner]
        registry = SimpleNamespace(
            async_get_device=lambda *, identifiers: next(
                (device for device in devices if identifiers & device.identifiers),
                None,
            )
        )
        self.assertEqual(resolve(registry, {"local"}, physical), (owner, legacy))
        owner.identifiers.add(native)
        self.assertEqual(resolve(registry, {"local"}, physical), (owner, native))
        self.assertIsNone(resolve(registry, set(), physical))
        owner.identifiers.remove(legacy)
        foreign = SimpleNamespace(id="foreign", identifiers={legacy})
        devices.append(foreign)
        self.assertIsNone(resolve(registry, {"local"}, physical))
        self.assertIsNone(resolve(registry, {"local", "foreign"}, physical))
        devices.clear()
        self.assertIsNone(resolve(registry, {"local"}, physical))

        owner.identifiers = {native, legacy}
        devices.append(owner)
        modern = SimpleNamespace(
            async_get_devices=lambda *, identifiers: [
                device for device in devices if identifiers & device.identifiers
            ],
            async_get_device=Mock(side_effect=AssertionError("ambiguous lookup")),
        )
        self.assertEqual(resolve(modern, {"local"}, physical), (owner, native))
        foreign.identifiers = {native}
        devices.append(foreign)
        self.assertIsNone(resolve(modern, {"local"}, physical))
        self.assertIsNone(resolve(modern, {"local", "foreign"}, physical))
        modern.async_get_device.assert_not_called()

    def test_modern_registry_rejects_duplicate_logical_function_claims(self):
        path = SENSOR_SOURCE.with_name("configuration_entity.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        methods = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name in ("native_registry_matches", "logical_function_device_info")
        ]
        namespace = {"DOMAIN": "deltasol", "DeviceInfo": dict}
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        controller = SimpleNamespace(serial="gateway", channel=0, address=0x7112)
        function = {
            "family": "function",
            "slot": 1,
            "number": 1,
            "type": "Funktionsblock",
        }
        identifier = ("deltasol", "gateway_00_7112_function_Anlage_Wf1")
        owner = SimpleNamespace(id="owner", identifiers={identifier})
        foreign = SimpleNamespace(id="foreign", identifiers={identifier})
        devices = [owner]
        registry = SimpleNamespace(
            async_get_devices=lambda *, identifiers: [
                device for device in devices if identifiers & device.identifiers
            ]
        )
        resolve = namespace["logical_function_device_info"]
        info, target, _ = resolve(
            registry, {"owner"}, controller, "Anlage_Wf1", function
        )
        self.assertIs(target, owner)
        self.assertEqual(info["identifiers"], {identifier})
        devices.append(foreign)
        info, target, claims = resolve(
            registry, {"owner", "foreign"}, controller, "Anlage_Wf1", function
        )
        self.assertIsNone(info)
        self.assertIsNone(target)
        self.assertIn(("device", "foreign"), claims)

    def test_native_function_sensor_keeps_configuration_and_runtime_distinct(self):
        tree = ast.parse(SENSOR_SOURCE.read_text(encoding="utf-8"))
        entity = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "NativeFunctionSensor"
        )
        entity.bases = []
        entity.body = [
            node for node in entity.body if not isinstance(node, ast.AsyncFunctionDef)
        ]
        namespace = {
            "callback": lambda fn: fn,
            "DeviceInfo": dict,
            "semantic_publication_projection": load_semantic_publication_projection(),
        }
        exec(  # noqa: S102
            compile(
                ast.Module(body=[entity], type_ignores=[]), str(SENSOR_SOURCE), "exec"
            ),
            namespace,
        )
        sensor = namespace["NativeFunctionSensor"](
            "uid", ("deltasol", "native"), "Anlage_Wf1"
        )
        sensor.async_write_ha_state = Mock()
        function = {
            "status": "configured",
            "type": "Funktionsblock",
            "family": "arrangement",
            "number": 2,
            "activity_mode": "switch_controlled",
        }
        sensor.update_function(function)
        self.assertTrue(sensor._attr_available)
        self.assertEqual(sensor._attr_native_value, "switch_controlled")
        self.assertEqual(
            sensor._attr_extra_state_attributes["native_function_status"], "configured"
        )
        sensor.async_write_ha_state.assert_not_called()
        sensor._added = True
        sensor.update_function(function)
        sensor.async_write_ha_state.assert_not_called()
        sensor.update_function(
            function, {"setting": {"value": 1, "observed_at": "original"}}
        )
        self.assertEqual(sensor.async_write_ha_state.call_count, 1)
        sensor.update_function(
            function, {"setting": {"value": 1, "observed_at": "renewed"}}
        )
        self.assertEqual(sensor.async_write_ha_state.call_count, 1)
        sensor.update_function(
            function, {"setting": {"value": 2, "observed_at": "renewed"}}
        )
        self.assertEqual(sensor.async_write_ha_state.call_count, 2)
        sensor.update_function({**function, "activity_mode": None})
        self.assertEqual(sensor._attr_native_value, "configured")
        sensor.update_function(
            {**function, "status": "unused", "activity_mode": "disabled"}
        )
        self.assertEqual(sensor._attr_native_value, "unused")
        sensor.update_function(None)
        self.assertFalse(sensor._attr_available)
        self.assertIsNone(sensor._attr_native_value)
        self.assertEqual(
            sensor._attr_extra_state_attributes, {"native_function_slot": "Anlage_Wf1"}
        )
        self.assertEqual(sensor.async_write_ha_state.call_count, 5)
        historical = {"type": "Funktionsblock", "number": 2}
        sensor.update_function(
            {
                **function,
                "status": "unknown",
                "type": None,
                "number": None,
                "retained_identity": historical,
            },
            {"old": {"value": 1}},
            [{"role": "old"}],
        )
        self.assertTrue(sensor._attr_available)
        self.assertEqual(sensor._attr_native_value, "unknown")
        attributes = sensor._attr_extra_state_attributes
        self.assertEqual(attributes["retained_identity"], historical)
        self.assertIsNone(attributes["configured_activity"])
        self.assertNotIn("rpt_settings", attributes)
        self.assertNotIn("native_relationships", attributes)
        sensor.update_function(
            {**function, "identity_conflict": True},
            {"old": {"value": 1}},
            [{"role": "old"}],
        )
        self.assertEqual(sensor._attr_native_value, "unknown")
        attributes = sensor._attr_extra_state_attributes
        self.assertTrue(attributes["identity_conflict"])
        self.assertIsNone(attributes["native_function_number"])
        self.assertNotIn("retained_identity", attributes)
        self.assertNotIn("native_relationships", attributes)
        sensor.update_function(
            {**function, "ownership_unconfirmed": True},
            {"old": {"value": 1}},
            [{"role": "old"}],
        )
        self.assertEqual(sensor._attr_native_value, "unknown")
        attributes = sensor._attr_extra_state_attributes
        self.assertTrue(attributes["ownership_unconfirmed"])
        self.assertNotIn("identity_conflict", attributes)
        self.assertNotIn("rpt_settings", attributes)
        self.assertNotIn("native_relationships", attributes)
        sensor.update_function(function, {"new": {"value": 2}}, [{"role": "new"}])
        self.assertEqual(sensor._attr_native_value, "switch_controlled")
        self.assertNotIn("ownership_unconfirmed", sensor._attr_extra_state_attributes)
        self.assertEqual(
            sensor._attr_extra_state_attributes["rpt_settings"], {"new": {"value": 2}}
        )
        namespace["EntityCategory"] = SimpleNamespace(DIAGNOSTIC="diagnostic")
        module = namespace["NativeFunctionSensor"](
            "module", ("deltasol", "module"), None
        )
        module.async_write_ha_state = Mock()
        module.update_hardware({"offset": {"value": 0.1}})
        self.assertTrue(module._attr_available)
        self.assertEqual(module._attr_native_value, 1)
        self.assertNotIn("native_function_slot", module._attr_extra_state_attributes)
        relation = {"kind": "sensor_reference", "parameter": "Solar_VorlaufSensor_Nr"}
        module.update_hardware({"offset": {"value": 0.1}}, [relation])
        self.assertEqual(
            module._attr_extra_state_attributes["native_relationships"], [relation]
        )
        self.assertNotIn("native_function_slot", module._attr_extra_state_attributes)
        module.update_hardware({}, [relation])
        self.assertTrue(module._attr_available)
        self.assertEqual(module._attr_native_value, 0)
        module.update_hardware(None)
        self.assertFalse(module._attr_available)
        self.assertNotIn("native_relationships", module._attr_extra_state_attributes)
        module.async_write_ha_state.assert_not_called()

    def test_native_meter_reconciliation_is_current_entry_scoped(self):
        path = SENSOR_SOURCE.with_name("configuration_entity.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        methods = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "current_function_device",
                "configuration_owner_admitted",
                "native_setting_root",
                "native_function_publishable",
                "current_function_matches",
                "native_function_device_plan",
                "logical_function_device_info",
                "native_registry_matches",
                "native_physical_matches",
                "native_read_only_owner",
                "exclusive_entry_devices",
            )
        ]
        entity = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "ConfigurationEntity"
        )
        methods.extend(
            node
            for node in entity.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "_reconcile_meter_owner"
        )
        profile = parameters.PROFILES[0]
        setting = next(
            setting
            for setting in profile.settings
            if setting.name == "Wmz1_Aktiviert_Modus"
        )
        controller = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        meter = configuration.DeviceIdentity(0, 0x7131, "HQM", "gateway")
        target = SimpleNamespace(
            id="meter",
            identifiers={("deltasol", "vbus:gateway/00/7131")},
            config_entry_id="entry",
        )
        parent = SimpleNamespace(
            id="controller",
            identifiers={("deltasol", "vbus:gateway/00/7112")},
            config_entry_id="entry",
        )
        capability = SimpleNamespace(
            setting=setting,
            unique_id="activity",
            controller=controller,
            device=controller,
        )
        row = SimpleNamespace(
            entity_id="select.activity",
            unique_id="activity",
            platform="deltasol",
            config_entry_id="entry",
            device_id="controller",
        )

        def update(entity_id, *, device_id):
            self.assertEqual(entity_id, row.entity_id)
            row.device_id = device_id

        registry = SimpleNamespace(
            async_get_entity_id=Mock(return_value=row.entity_id),
            async_get=Mock(return_value=row),
            async_update_entity=Mock(side_effect=update),
        )
        devices = Mock(return_value=[parent, target])
        device_registry = SimpleNamespace(
            async_get_device=lambda *, identifiers: next(
                (
                    device
                    for device in devices.return_value
                    if identifiers & device.identifiers
                ),
                None,
            )
        )
        namespace = {
            "DOMAIN": "deltasol",
            "physical_registry_identifiers": configuration.physical_registry_identifiers,
            "callback": lambda fn: fn,
            "DeviceInfo": dict,
            "find_profile": lambda inventory: (profile, controller),
            "er": SimpleNamespace(async_get=lambda hass: registry),
            "dr": SimpleNamespace(
                async_get=lambda hass: device_registry,
                async_entries_for_config_entry=devices,
            ),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        owner = SimpleNamespace(
            hass=None,
            last_update_success=True,
            telemetry=SimpleNamespace(
                entry_id="entry",
                last_update_success=True,
                observed_inventory=(controller, meter),
            ),
            data=SimpleNamespace(
                controller=controller,
                configuration={"activity": capability},
                native_functions=lambda catalog: {
                    "Wmz1": {
                        "family": "heat_meter",
                        "type": "HQM",
                        "status": "configured",
                        "slot": 1,
                        "number": 1,
                        "type_index": setting.installed_by.index,
                        "type_value": setting.installed_by.allowed[0],
                    },
                },
            ),
            _configuration_catalog=lambda: None,
        )
        owner._native_function_device_registration = None
        control = SimpleNamespace(
            hass=None,
            coordinator=owner,
            setting=setting,
            entity_id=row.entity_id,
            unique_id=row.unique_id,
            capability=capability,
        )
        reconcile = namespace["_reconcile_meter_owner"]
        owner.last_update_success = False
        reconcile(control)
        registry.async_update_entity.assert_not_called()
        owner.last_update_success = True
        row.config_entry_id = "foreign"
        reconcile(control)
        registry.async_update_entity.assert_not_called()
        row.config_entry_id = "entry"
        devices.return_value = [
            parent,
            target,
            SimpleNamespace(
                id="duplicate",
                identifiers={("deltasol", "gateway_HQM")},
                config_entry_id="entry",
            ),
        ]
        reconcile(control)
        registry.async_update_entity.assert_not_called()
        devices.return_value = [parent, target]
        target.config_entry_id = "foreign"
        reconcile(control)
        registry.async_update_entity.assert_not_called()
        target.config_entry_id = "entry"
        owner.telemetry.observed_inventory = (controller,)
        reconcile(control)
        registry.async_update_entity.assert_not_called()
        owner.telemetry.observed_inventory = (controller, meter)
        live_functions = owner.data.native_functions
        owner.data.native_functions = lambda catalog: {}
        reconcile(control)
        registry.async_update_entity.assert_not_called()
        owner.data.native_functions = live_functions
        batch_registration = {}
        owner._native_function_device_registration = batch_registration
        with patch.object(
            parameters.ControllerProfile,
            "dependent_settings",
            wraps=profile.dependent_settings,
        ) as indexed:
            reconcile(control)
            indexed.assert_called_once_with(
                profile.configuration_changeset, setting.installed_by.name
            )
        self.assertEqual(batch_registration, {})
        owner._native_function_device_registration = None
        devices.assert_called_with(device_registry, "entry")
        registry.async_update_entity.assert_called_once_with(
            "select.activity", device_id="meter"
        )
        self.assertEqual(control._attr_device_info["identifiers"], target.identifiers)
        self.assertIs(capability.device, controller)
        # One synchronous registration turn derives the same global claim
        # plan once. Individual row admission must still be checked each time.
        registration = {}
        resolve = namespace["current_function_device"]
        with patch.dict(
            namespace,
            native_function_device_plan=Mock(
                wraps=namespace["native_function_device_plan"]
            ),
            native_function_publishable=Mock(
                wraps=namespace["native_function_publishable"]
            ),
            find_profile=Mock(wraps=namespace["find_profile"]),
        ):
            self.assertIs(
                resolve(owner, capability, registration=registration)[1], target
            )
            checked = namespace["native_function_publishable"].call_count
            self.assertGreater(checked, 0)
            self.assertIs(
                resolve(owner, capability, registration=registration)[1], target
            )
            namespace["native_function_device_plan"].assert_called_once()
            namespace["find_profile"].assert_called_once()
            self.assertEqual(
                namespace["native_function_publishable"].call_count, checked
            )
            row.device_id = "foreign-device"
            self.assertEqual(
                resolve(owner, capability, registration=registration), (None, None)
            )
            row.device_id = target.id
            # A separate registration turn must not inherit the plan.
            resolve(owner, capability, registration={})
            self.assertEqual(namespace["native_function_device_plan"].call_count, 2)
        # Repeated value-only callbacks must not rebuild the complete
        # ownership plan for an already attached native meter.
        with patch.dict(
            namespace,
            native_function_device_plan=Mock(
                wraps=namespace["native_function_device_plan"]
            ),
        ):
            for _ in range(10):
                reconcile(control)
            namespace["native_function_device_plan"].assert_not_called()
        registry.async_update_entity.assert_called_once()
        registry.async_update_entity.reset_mock()
        row.device_id = "foreign-device"
        self.assertEqual(
            namespace["current_function_device"](owner, capability), (None, None)
        )
        reconcile(control)
        registry.async_update_entity.assert_not_called()
        row.device_id = None
        reconcile(control)
        registry.async_update_entity.assert_called_once_with(
            "select.activity", device_id="meter"
        )
        # Reattachment to a legacy controller must not reuse the no-op
        # decision; current positive evidence is required again.
        registry.async_update_entity.reset_mock()
        row.device_id = parent.id
        owner.telemetry.observed_inventory = (controller,)
        reconcile(control)
        registry.async_update_entity.assert_not_called()
        owner.telemetry.observed_inventory = (controller, meter)
        reconcile(control)
        registry.async_update_entity.assert_called_once_with(
            "select.activity", device_id="meter"
        )

    def test_daily_names_are_consistent_across_native_languages(self):
        path = SENSOR_SOURCE.with_name("configuration_entity.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        nodes = [
            node
            for node in tree.body
            if (
                isinstance(node, ast.Assign)
                and any(
                    isinstance(target, ast.Name) and target.id == "_CONFIGURATION_NAMES"
                    for target in node.targets
                )
            )
            or (isinstance(node, ast.FunctionDef) and node.name == "configuration_name")
        ]
        ns = {
            "re": re,
            "bx_plus_function_property_name": importlib.import_module(
                f"{package.__name__}.bx_plus"
            ).bx_plus_function_property_name,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"),
            ns,
        )
        cases = (
            (
                "Anlage_Wf6_Funktionsblock_dTEin",
                "number",
                "function_differential_on",
                {},
            ),
            (
                "Anlage_Wf7_Funktionsblock_TTh1Aus",
                "number",
                "function_thermostat_off",
                {"thermostat": "A"},
            ),
            ("Heizung_Heizkreis1_Betriebsart", "select", "coupled_heating_mode", {}),
            ("Heizung_Heizkreis7_Betriebsart", "select", "heating_mode", {}),
            ("Heizung_Heizkreis3_TVorlaufVorgabe", "number", "flow_setpoint", {}),
            ("Solar_Sp1_Tsoll", "number", "store_setpoint", {}),
            (
                "Heizung_Heizkreis7_Raumthermostat5_TRaum",
                "number",
                "room_setpoint",
                {"number": "5"},
            ),
            ("Urlaubsfunktion_Tage", "number", "holiday_remaining_days", {}),
        )
        files = [path.with_name("strings.json")] + [
            path.parent / "translations" / f"{lang}.json"
            for lang in ("en", "nl", "fr", "de", "it")
        ]
        for name, kind, key, placeholders in cases:
            with self.subTest(name=name):
                self.assertEqual(
                    ns["configuration_name"](SimpleNamespace(name=name)),
                    (key, placeholders),
                )
                for file in files:
                    translated = json.loads(file.read_text(encoding="utf-8"))
                    label = translated["entity"][kind][key]["name"]
                    self.assertTrue(label.format(**placeholders))
        self.assertEqual(
            ns["configuration_name"](SimpleNamespace(name="Unknown_Tsoll")),
            (None, {}),
        )

    def test_control_publication_tracks_binding_value_and_evidence(self):
        path = SENSOR_SOURCE.with_name("configuration_entity.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        function = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "control_publication_changed"
        )
        namespace = {
            "semantic_publication_projection": load_semantic_publication_projection()
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[function], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        changed = namespace["control_publication_changed"]
        binding = SimpleNamespace(options=("Auto", "On"))
        coordinator = SimpleNamespace(command_binding=Mock(return_value=binding))
        entity = SimpleNamespace(
            coordinator=coordinator,
            unique_id="control",
            capability=SimpleNamespace(value="Auto"),
            extra_state_attributes={"observed_at": "original", "retry_count": 0},
        )
        entity._control_projection = lambda: (
            coordinator.command_binding(entity.unique_id),
            entity.capability,
            entity.extra_state_attributes,
        )
        self.assertTrue(changed(entity))
        self.assertFalse(changed(entity))
        entity.extra_state_attributes = {
            "observed_at": "renewed",
            "retry_count": 0,
        }
        self.assertFalse(changed(entity))
        self.assertFalse(changed(entity))
        entity.extra_state_attributes = {
            "observed_at": "renewed",
            "retry_count": 1,
        }
        self.assertTrue(changed(entity))
        self.assertFalse(changed(entity))
        coordinator.command_binding.return_value = SimpleNamespace(
            options=("Auto", "Min", "Max")
        )
        self.assertTrue(changed(entity))
        self.assertFalse(changed(entity))
        entity.capability = None
        self.assertTrue(changed(entity))
        self.assertFalse(changed(entity))
        coordinator.command_binding.return_value = None
        self.assertTrue(changed(entity))
        self.assertFalse(changed(entity))
        coordinator.command_binding.return_value = binding
        self.assertTrue(changed(entity))
        entity.capability = SimpleNamespace(value="On")
        self.assertTrue(changed(entity))
        self.assertFalse(changed(entity))

    def test_meter_reconciliation_precedes_changed_only_control_publication(self):
        path = SENSOR_SOURCE.with_name("configuration_entity.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        owner = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "ConfigurationEntity"
        )
        method = next(
            node
            for node in owner.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "_handle_coordinator_update"
        )

        class BaseEntity:
            def _handle_coordinator_update(self):
                self.events.append("publish")

        publication_changed = Mock()
        namespace = {
            "BaseEntity": BaseEntity,
            "callback": lambda fn: fn,
            "control_publication_changed": publication_changed,
        }
        test_class = ast.ClassDef(
            name="TestConfigurationEntity",
            bases=[ast.Name(id="BaseEntity", ctx=ast.Load())],
            keywords=[],
            body=[method],
            decorator_list=[],
        )
        exec(  # noqa: S102
            compile(
                ast.fix_missing_locations(
                    ast.Module(body=[test_class], type_ignores=[])
                ),
                str(path),
                "exec",
            ),
            namespace,
        )
        entity = namespace["TestConfigurationEntity"]()
        entity.events = []
        entity._control_projection = Mock(return_value=None)
        entity._reconcile_meter_owner = Mock(
            side_effect=lambda: entity.events.append("reconcile")
        )

        entity._handle_coordinator_update()
        entity._reconcile_meter_owner.assert_called_once_with()
        publication_changed.assert_not_called()
        self.assertEqual(entity.events, ["reconcile"])

        projection = (object(), object(), {})
        entity._control_projection.return_value = projection
        publication_changed.return_value = False
        entity._handle_coordinator_update()
        self.assertEqual(entity._reconcile_meter_owner.call_count, 2)
        publication_changed.assert_called_once_with(entity, projection=projection)
        self.assertEqual(entity.events, ["reconcile", "reconcile"])

        publication_changed.reset_mock()
        publication_changed.return_value = True
        entity._control_projection.return_value = (object(), object(), {})
        entity._handle_coordinator_update()
        self.assertEqual(
            entity.events, ["reconcile", "reconcile", "reconcile", "publish"]
        )
        self.assertEqual(entity._reconcile_meter_owner.call_count, 3)

    def test_coordinator_listener_batch_shares_fresh_owner_registration(self):
        path = SENSOR_SOURCE.with_name("__init__.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        coordinator = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "DeltasolVBusCoordinator"
        )
        method = next(
            node
            for node in coordinator.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "async_update_listeners"
        )

        class BaseCoordinator:
            def async_update_listeners(self):
                for listener in self.listeners:
                    listener()

        test_class = ast.ClassDef(
            name="TestCoordinator",
            bases=[ast.Name(id="BaseCoordinator", ctx=ast.Load())],
            keywords=[],
            body=[method],
            decorator_list=[],
        )
        namespace = {
            "BaseCoordinator": BaseCoordinator,
            "callback": lambda fn: fn,
        }
        exec(  # noqa: S102
            compile(
                ast.fix_missing_locations(
                    ast.Module(body=[test_class], type_ignores=[])
                ),
                str(path),
                "exec",
            ),
            namespace,
        )
        coordinator = namespace["TestCoordinator"]()
        coordinator._native_function_device_registration = None
        registrations = []
        coordinator.listeners = [
            lambda: registrations.append(
                coordinator._native_function_device_registration
            ),
            lambda: registrations.append(
                coordinator._native_function_device_registration
            ),
        ]

        coordinator.async_update_listeners()
        self.assertIs(registrations[0], registrations[1])
        self.assertIsNotNone(registrations[0])
        self.assertIsNone(coordinator._native_function_device_registration)

        previous = {"prior": "batch"}
        coordinator._native_function_device_registration = previous
        coordinator.async_update_listeners()
        self.assertIsNot(registrations[0], registrations[2])
        self.assertIs(registrations[2], registrations[3])
        self.assertIs(coordinator._native_function_device_registration, previous)

        def fail():
            raise RuntimeError("listener")

        coordinator.listeners = [fail]
        with self.assertRaisesRegex(RuntimeError, "listener"):
            coordinator.async_update_listeners()
        self.assertIs(coordinator._native_function_device_registration, previous)

    def test_native_control_projection_resolves_binding_once(self):
        for filename, cls in (
            ("configuration_entity.py", "ConfigurationEntity"),
            ("select.py", "DeltasolRelaySelect"),
        ):
            with self.subTest(cls=cls):
                path = SENSOR_SOURCE.with_name(filename)
                tree = ast.parse(path.read_text(encoding="utf-8"))
                owner = next(
                    node
                    for node in tree.body
                    if isinstance(node, ast.ClassDef) and node.name == cls
                )
                method = next(
                    node
                    for node in owner.body
                    if isinstance(node, ast.FunctionDef)
                    and node.name == "_control_projection"
                )
                profile = Mock(return_value=(None, "controller"))
                activity = Mock(return_value=None)
                ns = {
                    "OBSERVED_MODES": {},
                    "find_profile": profile,
                    "configured_activity": activity,
                }
                exec(  # noqa: S102
                    compile(
                        ast.Module(body=[method], type_ignores=[]), str(path), "exec"
                    ),
                    ns,
                )
                project = ns["_control_projection"]
                setting = SimpleNamespace(
                    name="setting",
                    native_slot=None,
                    save=True,
                    timer_reference=False,
                    weekly_slot=None,
                )
                snapshot = SimpleNamespace(
                    controller="controller",
                    configuration={},
                    capabilities={},
                    last_observation=Mock(return_value=(None, None)),
                    source_attributes=Mock(return_value={}),
                    property_quality=Mock(return_value="unknown"),
                    retry_counts={},
                    property_reasons={},
                )
                coordinator = SimpleNamespace(
                    command_binding=Mock(return_value=None),
                    data=snapshot,
                    last_update_success=True,
                    telemetry=SimpleNamespace(
                        last_update_success=True, observed_inventory={}
                    ),
                    relay_recovery_observation=Mock(return_value=None),
                )
                entity = SimpleNamespace(
                    coordinator=coordinator, unique_id="control", setting=setting
                )
                binding, capability, attributes = project(entity)
                coordinator.command_binding.assert_called_once_with("control")
                self.assertIsNone(binding)
                self.assertIsNone(capability)
                self.assertFalse(attributes["command_identity_current"])
                self.assertNotIn("configured_activity", attributes)
                profile.assert_not_called()
                if cls == "ConfigurationEntity":
                    activity.return_value = "active"
                    coordinator.command_binding.reset_mock()
                    coordinator.command_binding.return_value = SimpleNamespace(
                        setting=setting
                    )
                    snapshot.configuration["control"] = SimpleNamespace(changeset=1)
                    binding, capability, attributes = project(entity)
                    coordinator.command_binding.assert_called_once_with("control")
                    self.assertIs(capability, snapshot.configuration["control"])
                    self.assertEqual(attributes["configured_activity"], "active")
                    profile.assert_called_once()
                    profile.return_value = (None, "different")
                    self.assertNotIn("configured_activity", project(entity)[2])
                    # An unrelated update must not rebuild native attributes.
                    snapshot.source_attributes.reset_mock()
                    self.assertIsNotNone(project(entity, changed_only=True))
                    self.assertIsNone(project(entity, changed_only=True))
                    snapshot.source_attributes.assert_called_once()
                    # Observation, retry and actual controller changes must
                    # still produce a new projection immediately.
                    known = SimpleNamespace(value=1, setting=setting)
                    snapshot.last_observation.return_value = (known, None)
                    self.assertIsNotNone(project(entity, changed_only=True))
                    self.assertIsNone(project(entity, changed_only=True))
                    snapshot.retry_counts[setting.name] = 1
                    self.assertIsNotNone(project(entity, changed_only=True))
                    snapshot.property_reasons[setting.name] = "inactive"
                    self.assertIsNotNone(project(entity, changed_only=True))
                    profile.return_value = (None, "controller")
                    self.assertEqual(
                        project(entity, changed_only=True)[2]["configured_activity"],
                        "active",
                    )
                    coordinator.command_binding.return_value = None
                    self.assertFalse(
                        project(entity, changed_only=True)[2][
                            "command_identity_current"
                        ]
                    )

    def test_select_metadata_follows_current_verified_contract(self):
        path = SENSOR_SOURCE.with_name("configuration_entity.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        entity = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "ConfigurationEntity"
        )
        metadata = next(
            node
            for node in entity.body
            if isinstance(node, ast.FunctionDef) and node.name == "_native_setting"
        )
        select_path = path.with_name("select.py")
        select_tree = ast.parse(select_path.read_text(encoding="utf-8"))
        selection = next(
            node
            for node in select_tree.body
            if isinstance(node, ast.ClassDef) and node.name == "ConfigurationSelect"
        )
        options = next(
            node
            for node in selection.body
            if isinstance(node, ast.FunctionDef) and node.name == "options"
        )
        entity.bases = []
        entity.body = [metadata, options]
        ns = {}
        exec(  # noqa: S102
            compile(ast.Module(body=[entity], type_ignores=[]), str(path), "exec"),
            ns,
        )
        control = ns["ConfigurationEntity"]()
        control.setting = SimpleNamespace(options=(("Old", 0),))
        binding = SimpleNamespace(setting=SimpleNamespace(options=(("Current", 1),)))
        control.unique_id = "setting"
        control.capability = binding
        control.coordinator = SimpleNamespace(command_binding=lambda _: binding)
        self.assertEqual(control.options, ["Current"])
        control.capability = None
        self.assertEqual(control.options, ["Current"])
        binding = None
        self.assertEqual(control.options, ["Old"])


class DeltasolSensorRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sensor_type, reconcile = load_sensor_properties()
        cls.reconcile = staticmethod(reconcile)

    def make_sensor(
        self,
        data,
        *,
        success=True,
        initial_value: int | date = 14,
        unit="",
        attr_name="test_sensor",
    ):
        sensor = self.sensor_type()
        sensor.unique_id = "gateway_vbus-field-1"
        sensor.data_key = "vbus-field-1"
        sensor.name = "test_sensor"
        sensor._attr_name = attr_name
        select_routes = self.reconcile.__globals__["select_equivalent_sensor_routes"]

        class Telemetry(SimpleNamespace):
            @property
            def equivalent_sensor_routes(self):
                return select_routes(
                    self.data or {} if self.last_update_success else {},
                    getattr(self, "equivalent_sensor_groups", {}),
                    getattr(self, "stale_http_keys", ()),
                    getattr(self, "fallback_keys", ()),
                    allow_cached=True,
                )

            @property
            def equivalent_sensor_history_routes(self):
                history = {
                    key: endpoint
                    for key, (endpoint, _) in self.telemetry_observations.items()
                }
                return select_routes(
                    history,
                    getattr(self, "history_groups", {}),
                    (),
                    history=self.telemetry_observations,
                )

        sensor.coordinator = Telemetry(
            last_update_success=success,
            data=data,
            capability_identities={},
        )
        sensor._last_published_projection = None
        endpoint_type = namedtuple(
            "Endpoint", "value unit product_details bus_src bus_dest"
        )
        product = {"serial": "gateway"}
        sensor._endpoint = endpoint_type(
            initial_value, unit, product, "controller", "gateway"
        )
        sensor._unit = unit
        sensor.coordinator.telemetry_observations = {
            sensor.data_key: (sensor._endpoint, INITIAL_TIME)
        }
        sensor.state_writes = []

        def update():
            if sensor.coordinator.last_update_success:
                sensor.coordinator.telemetry_observations = self.reconcile(
                    sensor.coordinator.telemetry_observations,
                    sensor.coordinator.data or {},
                    "gateway",
                    UPDATE_TIME,
                )
            sensor.state_writes.append(True)

        # The actual source reconciliation precedes HA's entity notification.
        # Wrap assignments in the same endpoint type used by production.
        def endpoints(values):
            if not values:
                return values
            return {
                key: endpoint_type(
                    item.value,
                    getattr(item, "unit", unit),
                    product,
                    "controller",
                    getattr(item, "bus_dest", "gateway"),
                )
                for key, item in values.items()
            }

        sensor.coordinator.data = endpoints(data)

        def notify():
            sensor.coordinator.data = endpoints(sensor.coordinator.data)
            update()

        sensor._handle_coordinator_update = notify
        return sensor

    def test_wrong_packet_destination_cannot_replace_retained_value(self):
        sensor = self.make_sensor(
            {"vbus-field-1": SimpleNamespace(value=42, bus_dest="other")}
        )
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 14)
        self.assertEqual(sensor.extra_state_attributes["freshness"], "stale_last_known")

    def test_unconfirmed_equivalent_inputs_do_not_report_source_conflict(self):
        sensor = self.make_sensor({}, unit="°C", initial_value=999.9)
        direct = "module"
        aggregate = "controller"
        groups = dict.fromkeys((direct, aggregate), (direct, aggregate))
        sensor.data_key = direct
        owner = sensor.coordinator
        owner.equivalent_sensor_groups = groups
        owner.equivalent_sensor_identity_groups = groups
        owner.history_groups = groups
        owner.telemetry_observations = {}
        owner.data = {key: SimpleNamespace(value=999.9, unit="°C") for key in groups}
        self.assertIsNone(sensor.native_value)
        self.assertEqual(
            sensor.extra_state_attributes["Measurement status"], "input_unconfirmed"
        )
        owner.data[direct].value = 47.6
        owner.data[aggregate].value = 47.7
        self.assertEqual(
            sensor.extra_state_attributes["Measurement status"],
            "equivalent_source_unavailable",
        )
        owner.data.clear()
        owner.telemetry_observations = {
            direct: (SimpleNamespace(value=47.6, unit="°C"), UPDATE_TIME),
            aggregate: (SimpleNamespace(value=47.7, unit="°C"), UPDATE_TIME),
        }
        self.assertEqual(
            sensor.extra_state_attributes["Measurement status"],
            "equivalent_source_unavailable",
        )
        owner.module_route_presence = {direct: "previously_observed_unavailable"}
        self.assertEqual(
            sensor.extra_state_attributes["Measurement status"],
            "previously_observed_unavailable",
        )

    def test_module_temperature_alias_keeps_historical_entity_and_provenance(self):
        sensor = self.make_sensor({}, unit="°C")
        original = "00_0010_7E61_0100__000_2_0"
        alternate = "00_0010_7113_0100__000_2_0"
        sensor.data_key = original
        live = SimpleNamespace(
            value=39.6,
            unit="°C",
            product_details={"serial": "gateway"},
            bus_src="Modules",
            bus_dest="Broadcast",
            packet_at=UPDATE_TIME,
        )
        sensor._endpoint = SimpleNamespace(**{**vars(live), "bus_src": "Module1"})
        coordinator = sensor.coordinator
        coordinator.equivalent_sensor_groups = {
            original: (original, alternate),
            alternate: (original, alternate),
        }
        coordinator.capability_identities = dict.fromkeys(
            (original, alternate), "gateway/00/6651/input/S1/temperature"
        )
        coordinator.data = {alternate: live}
        coordinator.telemetry_observations[alternate] = (live, UPDATE_TIME)
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 39.6)
        self.assertEqual(sensor.extra_state_attributes["source_mapping"], alternate)
        self.assertEqual(sensor._last_updated, UPDATE_TIME)
        self.assertEqual(
            sensor.extra_state_attributes["capability_identity"],
            "gateway/00/6651/input/S1/temperature",
        )
        other = self.make_sensor({}, unit="°F")
        other.coordinator = coordinator
        other.data_key = alternate
        other._endpoint = live
        self.assertAlmostEqual(other.native_value, 103.28)
        self.assertEqual(other._live_key, sensor._live_key)
        self.assertEqual(
            other.extra_state_attributes["capability_identity"],
            sensor.extra_state_attributes["capability_identity"],
        )
        coordinator.stale_http_keys = {alternate}
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 39.6)
        self.assertEqual(sensor.extra_state_attributes["freshness"], "cached")
        coordinator.stale_http_keys.clear()
        coordinator.data[original] = SimpleNamespace(
            **{**vars(sensor._endpoint), "value": 41}
        )
        self.assertTrue(sensor.available)
        self.assertFalse(sensor._live_available)
        coordinator.data[original] = SimpleNamespace(
            **{**vars(sensor._endpoint), "value": 103.28, "unit": "°F"}
        )
        self.assertTrue(sensor.available)
        self.assertEqual(other._live_key, sensor._live_key)
        coordinator.data[original] = SimpleNamespace(
            **{**vars(sensor._endpoint), "value": 41, "packet_at": None}
        )
        self.assertTrue(sensor.available)
        self.assertTrue(other.available)
        self.assertFalse(sensor._live_available)
        self.assertFalse(other._live_available)
        coordinator.data.pop(original)
        coordinator.data.clear()
        fallback = SimpleNamespace(
            **{
                **vars(sensor._endpoint),
                "parameter_mapping": "7112/2734DABC/Sensor_Modul1_S1_Wert_C/920",
            }
        )
        coordinator.telemetry_observations[original] = (fallback, UPDATE_TIME)
        coordinator.fallback_keys = {original}
        self.assertTrue(sensor.available)
        self.assertTrue(other.available)
        self.assertEqual(sensor._live_key, other._live_key)
        self.assertEqual(other.extra_state_attributes["source"], "vbus")
        coordinator.fallback_keys.clear()
        coordinator.data[alternate] = live
        coordinator.telemetry_observations.pop(original)
        coordinator.history_groups = dict(coordinator.equivalent_sensor_groups)
        coordinator.equivalent_sensor_groups.clear()
        coordinator.equivalent_sensor_identity_groups = coordinator.history_groups
        # An aggregate packet alone cannot make a retained module live.
        self.assertFalse(sensor._live_available)
        self.assertFalse(other._live_available)
        coordinator.last_update_success = False
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 39.6)
        self.assertEqual(sensor._last_updated, UPDATE_TIME)
        self.assertEqual(sensor._last_observed_value, 39.6)
        attrs = sensor.extra_state_attributes
        self.assertEqual(attrs["source_mapping"], alternate)
        self.assertEqual(attrs["observed_at"], UPDATE_TIME.isoformat())
        self.assertEqual(attrs["freshness"], "stale_last_known")
        self.assertAlmostEqual(other._last_observed_value, 103.28)
        self.assertEqual(other._last_updated, sensor._last_updated)

    def test_module_loss_retains_later_untimed_http_after_parameter_read(self):
        sensor = self.make_sensor({}, unit="°C")
        direct = "00_0010_7E61_0100__000_2_0"
        aggregate = "00_0010_7113_0100__000_2_0"
        sensor.data_key = direct
        parameter = SimpleNamespace(
            value=38.1,
            unit="°C",
            product_details={"serial": "gateway"},
            bus_src="Module1",
            bus_dest="Broadcast",
            packet_at=None,
            parameter_mapping="7112/2734DABC/Sensor_Modul1_S1_Wert_C/920",
        )
        http = SimpleNamespace(
            **{
                **vars(parameter),
                "value": 40.0,
                "bus_src": "Modules",
                "parameter_mapping": None,
            }
        )
        sensor._endpoint = parameter
        owner = sensor.coordinator
        groups = dict.fromkeys((direct, aggregate), (direct, aggregate))
        owner.equivalent_sensor_groups = groups
        owner.history_groups = groups
        owner.equivalent_sensor_identity_groups = groups
        owner.telemetry_observations = {
            direct: (parameter, INITIAL_TIME),
            aggregate: (http, UPDATE_TIME),
        }
        owner.data = {aggregate: http}
        alias = self.make_sensor({}, unit="°C")
        alias.coordinator = owner
        alias.data_key = aggregate
        alias._endpoint = http
        self.assertEqual(sensor.native_value, 40)
        self.assertEqual(alias.native_value, 40)

        # Loss of the actual physical module withdraws live eligibility,
        # not the accepted aggregate observation or its original timestamp.
        owner.data = {}
        owner.equivalent_sensor_groups = {}
        for entity in (sensor, alias):
            self.assertFalse(entity._live_available)
            self.assertEqual(entity.native_value, 40)
            self.assertEqual(entity._last_updated, UPDATE_TIME)
            self.assertEqual(entity.extra_state_attributes["source"], "http")
            self.assertEqual(entity.extra_state_attributes["source_mapping"], aggregate)
            self.assertEqual(
                entity.extra_state_attributes["freshness"], "stale_last_known"
            )

        select = self.reconcile.__globals__["select_equivalent_sensor_routes"]
        candidates = {direct: parameter, aggregate: http}
        # Current conflicts and equal historical receipts remain unresolved.
        self.assertIsNone(select(candidates, groups, ())[direct])
        tied = dict.fromkeys((direct, aggregate), UPDATE_TIME)
        history = {key: (row, tied[key]) for key, row in candidates.items()}
        self.assertIsNone(select(candidates, groups, (), history=history)[direct])
        # A subsequently verified parameter read is the last-known receipt.
        history[direct] = (parameter, UPDATE_TIME + timedelta(seconds=1))
        self.assertEqual(
            select(candidates, groups, (), history=history)[direct], direct
        )
        # Mixed clocks cannot resolve live conflicts. Accepted local receipts
        # still support one retained observation for both aliases.
        http.packet_at = INITIAL_TIME
        history[aggregate] = (http, UPDATE_TIME + timedelta(seconds=2))
        self.assertIsNone(select(candidates, groups, ())[direct])
        self.assertEqual(
            select(candidates, groups, (), history=history)[direct], aggregate
        )
        owner.telemetry_observations = history
        for entity in (sensor, alias):
            self.assertFalse(entity._live_available)
            self.assertEqual(entity.native_value, 40)
            self.assertEqual(entity._last_updated, history[aggregate][1])
            self.assertEqual(
                entity.extra_state_attributes["freshness"], "stale_last_known"
            )
        history[direct] = (parameter, UPDATE_TIME + timedelta(seconds=3))
        self.assertEqual(
            select(candidates, groups, (), history=history)[direct], direct
        )
        history[aggregate] = (http, history[direct][1])
        self.assertIsNone(select(candidates, groups, (), history=history)[direct])

        # HTTP-to-HTTP and verified passive-to-HTTP switches use the same
        # retained receipt ordering, not a special active-parameter exception.
        http.packet_at = None
        for mapping in (None, "broadcast/7112/0100"):
            with self.subTest(mapping=mapping):
                parameter.parameter_mapping = mapping
                owner.telemetry_observations = {
                    direct: (parameter, INITIAL_TIME),
                    aggregate: (http, UPDATE_TIME),
                }
                for entity in (sensor, alias):
                    self.assertEqual(entity.native_value, 40)
                    self.assertEqual(entity._last_updated, UPDATE_TIME)
                    self.assertEqual(entity.extra_state_attributes["source"], "http")
                self.assertIsNone(select(candidates, groups, ())[direct])

        # The unresolved common selection must not fall through to two
        # different per-route values. Raw historical evidence remains intact.
        owner.telemetry_observations = {
            direct: (parameter, UPDATE_TIME),
            aggregate: (http, UPDATE_TIME),
        }
        for entity in (sensor, alias):
            self.assertIsNone(entity.native_value)
            self.assertIsNone(entity._last_updated)
            self.assertEqual(
                entity.extra_state_attributes["Measurement status"],
                "equivalent_source_unavailable",
            )
        self.assertEqual(owner.telemetry_observations[direct][0].value, 38.1)
        self.assertEqual(owner.telemetry_observations[aggregate][0].value, 40)

    def test_asynchronous_equivalent_passive_receipts_preserve_live_value(self):
        select = self.reconcile.__globals__["select_equivalent_sensor_routes"]
        direct = "module"
        aggregate = "controller"
        groups = dict.fromkeys((direct, aggregate), (direct, aggregate))
        current = {
            direct: SimpleNamespace(value=47.7, unit="°C", packet_at=None),
            aggregate: SimpleNamespace(value=47.6, unit="°C", packet_at=None),
        }
        receipts = {direct: (10.0, INITIAL_TIME), aggregate: (13.0, UPDATE_TIME)}
        self.assertIsNone(select(current, groups, ())[direct])
        self.assertEqual(
            select(current, groups, (), passive_receipts=receipts),
            dict.fromkeys(groups, aggregate),
        )
        # Expiration removes live passive authority. A remaining exact wire
        # observation can coexist with a different asynchronous HTTP sample.
        receipts.pop(aggregate)
        current[aggregate].packet_at = UPDATE_TIME
        self.assertEqual(
            select(current, groups, (), passive_receipts=receipts),
            dict.fromkeys(groups, direct),
        )
        self.assertIsNone(select(current, groups, ())[direct])
        receipts[aggregate] = receipts[direct]
        current[aggregate].packet_at = None
        self.assertIsNone(
            select(current, groups, (), passive_receipts=receipts)[direct]
        )
        # Invalid data never outranks another admitted valid observation.
        current[direct].value = None
        self.assertEqual(
            select(current, groups, (), passive_receipts=receipts)[direct], aggregate
        )

    def test_exact_packet_spellings_share_observation_not_destination(self):
        ns = self.reconcile.__globals__
        short = "00_6651_7112_0200__000_1_0"
        full = "00_6651_7112_10_0200__000_1_0"
        distinct = "00_6654_7112_0200__000_1_0"
        endpoint = SimpleNamespace(
            name="Pump speed",
            unit="%",
            value=40,
            product_details={"serial": "gateway"},
            bus_src="Controller",
            bus_dest="EM1",
            packet_at=INITIAL_TIME,
        )
        other = SimpleNamespace(**{**vars(endpoint), "bus_dest": "EM4"})
        current = {short: endpoint, full: endpoint, distinct: other}
        identity, live = ns["telemetry_equivalence_groups"](current, {})
        self.assertEqual(set(identity[short]), {short, full})
        self.assertNotIn(distinct, identity)
        select = ns["select_equivalent_sensor_routes"]
        selected = select(current, live, ())
        self.assertEqual(selected[short], selected[full])
        current[full] = SimpleNamespace(**{**vars(endpoint), "value": 55})
        self.assertIsNone(select(current, live, ())[short])
        current[full].packet_at = UPDATE_TIME
        self.assertEqual(select(current, live, ())[short], full)
        self.assertEqual(select(current, live, {full})[short], short)
        # Invalid data cannot outrank a valid cached equivalent observation.
        current[full].value = None
        self.assertEqual(
            select(current, live, {short}, allow_cached=True)[short], short
        )
        # An actually verified fallback still takes precedence over cached data.
        self.assertEqual(
            select(current, live, {short}, {full}, allow_cached=True)[short], full
        )
        current[full].value = 55
        current[full].unit = "W"
        self.assertNotIn(short, ns["telemetry_equivalence_groups"](current, {})[0])

    def test_exact_temperature_spellings_request_one_fallback(self):
        ns = self.reconcile.__globals__
        short = "00_0010_7112_0100__000_2_0"
        full = "00_0010_7112_10_0100__000_2_0"
        endpoint = SimpleNamespace(
            name="Temperature S1",
            unit="°C",
            value=42,
            product_details={"serial": "gateway"},
            bus_src="Controller",
            bus_dest="Broadcast",
        )
        controller = ns["http_field_identity"](short, endpoint)[0]
        previous = dict.fromkeys((short, full), (endpoint, INITIAL_TIME))
        plan = ns["temperature_fallback_candidates"]
        self.assertEqual(plan(previous, {full: endpoint}, set(), controller), ())
        self.assertEqual(plan(previous, {}, set(), controller), (short,))
        self.assertEqual(plan(previous, {full: endpoint}, {full}, controller), ())
        conflict = SimpleNamespace(**{**vars(endpoint), "unit": "W"})
        self.assertEqual(plan(previous, {full: conflict}, set(), controller), ())
        # Both preserved identities see the same VBus observation even if
        # the HTTP service is down.
        identity, live = ns["telemetry_equivalence_groups"](
            {}, dict.fromkeys((short, full), endpoint)
        )
        self.assertEqual(
            ns["select_equivalent_sensor_routes"]({}, live, (), (short,)),
            {short: short, full: short},
        )
        self.assertEqual(identity[short], identity[full])

    def test_verified_fallback_uses_original_sensor_and_source_mapping(self):
        sensor = self.make_sensor({}, unit="°C")
        original_identity = (sensor.unique_id, sensor.data_key, sensor._unit)
        endpoint = SimpleNamespace(
            value=23.4,
            unit="°C",
            product_details={"serial": "gateway"},
            bus_src="controller",
            bus_dest="gateway",
            parameter_mapping="7112/2734DABC/Sensor_Regler_S1_Wert_C/225",
        )
        sensor.coordinator.telemetry_observations[sensor.data_key] = (
            endpoint,
            UPDATE_TIME,
        )
        sensor.coordinator.fallback_keys = {sensor.data_key}
        sensor.coordinator.data = {sensor.data_key: sensor._endpoint}
        sensor.coordinator.stale_http_keys = {sensor.data_key}
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 23.4)
        self.assertEqual(sensor.extra_state_attributes["source"], "vbus")
        self.assertEqual(
            sensor.extra_state_attributes["source_mapping"], endpoint.parameter_mapping
        )
        sensor.coordinator.last_update_success = False
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 23.4)
        sensor.coordinator.last_update_success = True
        sensor.coordinator.fallback_keys.clear()
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 23.4)
        attrs = sensor.extra_state_attributes
        self.assertEqual(attrs["source"], "vbus")
        self.assertEqual(attrs["freshness"], "stale_last_known")
        self.assertEqual(attrs["observed_at"], UPDATE_TIME.isoformat())
        self.assertEqual(attrs["source_mapping"], endpoint.parameter_mapping)
        self.assertEqual(attrs["Measurement status"], "packet_stale")
        # Historical restoration alone must not grant live fallback authority.
        sensor.coordinator.last_update_success = False
        self.assertTrue(sensor.available)
        self.assertFalse(sensor._live_available)
        self.assertEqual(sensor.native_value, 23.4)
        attrs = sensor.extra_state_attributes
        self.assertEqual(attrs["source"], "vbus")
        self.assertEqual(attrs["observed_at"], UPDATE_TIME.isoformat())
        self.assertEqual(attrs["last_observed_value"], 23.4)
        # A new compatible HTTP observation renews value and metadata together.
        sensor.coordinator.last_update_success = True
        sensor.coordinator.stale_http_keys.clear()
        received = UPDATE_TIME + timedelta(seconds=1)
        sensor.coordinator.telemetry_observations = self.reconcile(
            sensor.coordinator.telemetry_observations,
            sensor.coordinator.data,
            "gateway",
            received,
        )
        attrs = sensor.extra_state_attributes
        self.assertEqual(sensor.native_value, 14)
        self.assertEqual(attrs["source"], "http")
        self.assertEqual(attrs["observed_at"], received.isoformat())
        self.assertNotIn("last_observed_source", attrs)
        self.assertEqual(
            (sensor.unique_id, sensor.data_key, sensor._unit), original_identity
        )

    def test_alternative_route_requires_missing_or_invalid_exact_temperature(self):
        namespace = self.reconcile.__globals__
        needs_fallback = namespace["temperature_route_needs_fallback"]
        route_of = namespace["http_field_identity"]
        key = "00_0010_7112_0100__000_2_0"
        endpoint = SimpleNamespace(
            value=42,
            unit="°C",
            product_details={"serial": "gateway"},
            bus_src="controller",
            bus_dest="gateway",
        )
        route = route_of(key, endpoint)
        self.assertTrue(needs_fallback(key, endpoint, {}, {}))
        self.assertFalse(needs_fallback(key, endpoint, {key: endpoint}, {route: [key]}))
        for value in (None, "", "42", False, float("inf")):
            invalid = SimpleNamespace(**{**vars(endpoint), "value": value})
            self.assertTrue(
                needs_fallback(key, endpoint, {key: invalid}, {route: [key]})
            )
        wrong_unit = SimpleNamespace(**{**vars(endpoint), "unit": "bar"})
        self.assertFalse(
            needs_fallback(key, endpoint, {key: wrong_unit}, {route: [key]})
        )
        wrong_destination = SimpleNamespace(
            **{**vars(endpoint), "bus_dest": "different"}
        )
        self.assertFalse(
            needs_fallback(key, endpoint, {key: wrong_destination}, {route: [key]})
        )
        other = SimpleNamespace(**{**vars(endpoint), "bus_src": "different"})
        self.assertFalse(
            needs_fallback(key, endpoint, {key: other}, {route_of(key, other): [key]})
        )
        self.assertFalse(
            needs_fallback(key, endpoint, {key: endpoint}, {route: [key, "alias"]})
        )
        self.assertFalse(
            needs_fallback(key, endpoint, {"alias": endpoint}, {route: ["alias"]})
        )

    def test_reserved_history_does_not_schedule_temperature_fallback(self):
        ns = self.reconcile.__globals__
        key = "00_0010_7112_0100__000_2_0"
        endpoint = SimpleNamespace(
            value=999.9,
            unit="°C",
            product_details={"serial": "gateway"},
            bus_src="Controller",
            bus_dest="Broadcast",
        )
        controller = ns["http_field_identity"](key, endpoint)[0]
        prior = {key: (endpoint, INITIAL_TIME)}
        plan = ns["temperature_fallback_candidates"]
        self.assertEqual(plan(prior, {key: endpoint}, set(), controller), ())
        valid = SimpleNamespace(**{**vars(endpoint), "value": 42.7})
        self.assertEqual(
            plan({key: (valid, INITIAL_TIME)}, {key: endpoint}, set(), controller),
            (key,),
        )

    def test_module_fallback_plan_suppresses_duplicate_reads_and_conflicts(self):
        ns = self.reconcile.__globals__
        plan = ns["temperature_fallback_candidates"]

        def endpoint(source, destination="Broadcast", unit="°C", value=40):
            return SimpleNamespace(
                product_details={"serial": "gateway"},
                bus_src=source,
                bus_dest=destination,
                unit=unit,
                value=value,
            )

        controller_key = "00_0010_7112_0100__040_1_0"
        module_key = "00_7112_6651_0100__000_4_0"
        direct = "00_0010_7E61_0100__000_2_0"
        aggregate = "00_0010_7113_0100__000_2_0"
        core = {
            controller_key: endpoint("Controller", unit="%", value=100),
            module_key: endpoint("Module", "Controller", "Ω", 1200),
        }
        prior = {
            direct: (endpoint("Module local"), INITIAL_TIME),
            aggregate: (endpoint("Aggregate"), INITIAL_TIME),
            controller_key: (core[controller_key], INITIAL_TIME),
        }
        controller = ns["http_field_identity"](controller_key, core[controller_key])[0]
        self.assertEqual(plan(prior, core, set(), controller), (direct,))
        self.assertEqual(plan(prior, {}, set(), controller), ())
        self.assertEqual(plan(prior, core, {controller_key}, controller), (direct,))
        self.assertEqual(plan(prior, core, {module_key}, controller), ())
        self.assertEqual(
            plan(prior, {**core, aggregate: prior[aggregate][0]}, set(), controller),
            (),
        )
        self.assertEqual(
            plan(
                prior,
                {**core, aggregate: endpoint("Aggregate", unit="bar")},
                set(),
                controller,
            ),
            (),
        )
        self.assertEqual(
            plan(
                prior,
                {**core, aggregate: endpoint("Aggregate", value=None)},
                set(),
                controller,
            ),
            (direct,),
        )
        self.assertEqual(
            plan(
                prior,
                {**core, aggregate: prior[aggregate][0]},
                {aggregate},
                controller,
            ),
            (),
        )

    def test_hqm_fallback_uses_current_meter_and_one_exact_property(self):
        ns = self.reconcile.__globals__
        controller_key = "00_0010_7112_0100__000_2_0"
        power = "00_0010_7131_0100__004_4_0"
        energy = "00_0010_7131_0100__000_4_0"

        def endpoint(name, unit, value, source):
            return SimpleNamespace(
                name=name,
                unit=unit,
                value=value,
                product_details={"serial": "gateway"},
                bus_src=source,
                bus_dest="Broadcast",
            )

        controller_endpoint = endpoint("S1", "°C", 42, "Controller")
        power_endpoint = endpoint("Power", "W", 1000, "HQM")
        energy_endpoint = endpoint("Energy", "Wh", 2000, "HQM")
        controller = ns["http_field_identity"](controller_key, controller_endpoint)[0]
        previous = {
            power: (power_endpoint, INITIAL_TIME),
            energy: (energy_endpoint, INITIAL_TIME),
        }
        live = {controller_key: controller_endpoint, energy: energy_endpoint}
        plan = ns["telemetry_fallback_candidates"]
        self.assertEqual(plan(previous, live, set(), controller), (power,))
        self.assertEqual(
            plan(previous, {**live, power: power_endpoint}, set(), controller), ()
        )
        self.assertEqual(plan(previous, live, {energy}, controller), ())
        self.assertEqual(
            plan(previous, {**live, power: power_endpoint}, {power}, controller),
            (),
        )
        self.assertEqual(plan(previous, {}, set(), controller), ())
        invalid = endpoint("Power", "W", "invalid", "HQM")
        self.assertEqual(
            plan(previous, {**live, power: invalid}, set(), controller), (power,)
        )
        conflict = endpoint("Power", "bar", 1, "HQM")
        self.assertEqual(
            plan(previous, {**live, power: conflict}, set(), controller), ()
        )
        alternate = "00_0010_7131_10_0100__004_4_0"
        self.assertEqual(
            plan(previous, {**live, alternate: conflict}, set(), controller), ()
        )

    def test_specialized_input_fallback_preserves_fresh_source_and_pressure_conflict(
        self,
    ):
        ns = self.reconcile.__globals__

        def endpoint(unit, value):
            return SimpleNamespace(
                name="Controller input",
                unit=unit,
                value=value,
                product_details={"serial": "gateway"},
                bus_src="Controller",
                bus_dest="Broadcast",
            )

        controller_key = "00_0010_7112_0100__000_2_0"
        live = {controller_key: endpoint("°C", 42)}
        _, controller = parameters.find_profile(parameters.device_inventory(live))
        previous = {
            f"00_0010_7112_0100__{field}": (endpoint(unit, value), INITIAL_TIME)
            for field, unit, value in (
                ("018_2_0", "W/m²", 300),
                ("024_4_0", "l/h", 100),
                ("028_4_0", "L/h", 200),
                ("032_4_0", "l/h", 300),
                ("036_2_0", "bar", 1.25),
                ("020_2_0", "°C", 40),
                ("022_2_0", "°F", 100),
                ("038_2_0", "bar", 2.5),
            )
        }
        plan = ns["telemetry_fallback_candidates"]
        actual = set(previous) - {"00_0010_7112_0100__038_2_0"}
        self.assertEqual(set(plan(previous, live, set(), controller)), actual)
        for key in actual:
            with self.subTest(key=key):
                prior = previous[key][0]
                self.assertEqual(
                    set(plan(previous, live | {key: prior}, set(), controller)),
                    actual - {key},
                )
                self.assertEqual(
                    set(plan(previous, live | {key: prior}, {key}, controller)), actual
                )
                invalid = endpoint(prior.unit, "invalid")
                self.assertEqual(
                    set(plan(previous, live | {key: invalid}, set(), controller)),
                    actual,
                )
                if prior.unit in ("°C", "°F"):
                    for sentinel in (888.8, -999.9):
                        self.assertEqual(
                            set(
                                plan(
                                    previous,
                                    live | {key: endpoint(prior.unit, sentinel)},
                                    set(),
                                    controller,
                                )
                            ),
                            actual,
                        )
                conflict = endpoint("W", 1)
                self.assertEqual(
                    set(plan(previous, live | {key: conflict}, set(), controller)),
                    actual - {key},
                )

    def test_heating_circuit_fallback_requires_fresh_exact_circuit_and_numeric_reason(
        self,
    ):
        ns = self.reconcile.__globals__

        def endpoint(source, unit, value, serial="gateway"):
            return SimpleNamespace(
                name="Heating telemetry",
                unit=unit,
                value=value,
                product_details={"serial": serial},
                bus_src=source,
                bus_dest="Broadcast",
            )

        controller_key = "00_0010_7112_0100__000_2_0"
        live = {controller_key: endpoint("Controller", "°C", 42)}
        _, controller = parameters.find_profile(parameters.device_inventory(live))
        previous = {}
        for address in range(0x7121, 0x7128):
            prefix = f"00_0010_{address:04X}_0100__"
            target = prefix + "000_2_0"
            reason = prefix + "002_1_0"
            previous[target] = (endpoint(f"Heating {address}", "°C", 44), INITIAL_TIME)
            previous[reason] = (endpoint(f"Heating {address}", "", 8), INITIAL_TIME)
        plan = ns["telemetry_fallback_candidates"]
        self.assertEqual(plan(previous, live, set(), controller), ())
        for address in range(0x7121, 0x7128):
            prefix = f"00_0010_{address:04X}_0100__"
            target, reason = prefix + "000_2_0", prefix + "002_1_0"
            target_ep, reason_ep = previous[target][0], previous[reason][0]
            self.assertEqual(
                plan(previous, live | {target: target_ep}, set(), controller), (reason,)
            )
            self.assertEqual(
                plan(previous, live | {reason: reason_ep}, set(), controller), (target,)
            )
            self.assertEqual(
                plan(
                    previous,
                    live | {target: target_ep, reason: reason_ep},
                    set(),
                    controller,
                ),
                (),
            )
            self.assertEqual(
                plan(
                    previous,
                    live | {target: target_ep, reason: reason_ep},
                    {target},
                    controller,
                ),
                (target,),
            )
            self.assertEqual(
                plan(previous, live | {target: target_ep}, {target}, controller), ()
            )
            self.assertEqual(
                plan(
                    previous,
                    live | {target: endpoint(target_ep.bus_src, "°C", 44, "foreign")},
                    set(),
                    controller,
                ),
                (),
            )
            self.assertEqual(
                plan(
                    previous,
                    live
                    | {
                        reason: reason_ep,
                        target: endpoint(target_ep.bus_src, "°C", 888.8),
                    },
                    set(),
                    controller,
                ),
                (target,),
            )
            self.assertEqual(
                plan(
                    previous,
                    live
                    | {target: target_ep, reason: endpoint(reason_ep.bus_src, "", 22)},
                    set(),
                    controller,
                ),
                (reason,),
            )
            self.assertEqual(
                plan(
                    previous,
                    live
                    | {
                        target: target_ep,
                        reason: endpoint(reason_ep.bus_src, "", "Operating"),
                    },
                    set(),
                    controller,
                ),
                (),
            )
            text_history = previous | {
                reason: (endpoint(reason_ep.bus_src, "", "Operating"), INITIAL_TIME)
            }
            self.assertEqual(
                plan(text_history, live | {target: target_ep}, set(), controller), ()
            )

    def test_actual_output_fallback_requires_independent_fresh_owner(self):
        ns = self.reconcile.__globals__

        def endpoint(source, unit="%", value=42, serial="gateway"):
            return SimpleNamespace(
                name="Actual output",
                unit=unit,
                value=value,
                product_details={"serial": serial},
                bus_src=source,
                bus_dest="Broadcast",
            )

        controller_key = "00_0010_7112_0100__000_2_0"
        first = "00_7112_6651_0100__000_4_0"
        second = "00_7112_6652_0100__000_4_0"
        live = {
            controller_key: endpoint("Controller", "°C"),
            first: endpoint("EM1", "Ohm"),
            second: endpoint("EM2", "Ohm"),
        }
        _, controller = parameters.find_profile(parameters.device_inventory(live))
        previous = {
            f"00_0010_{address:04X}_0100__{offset + number:03d}_1_0": (
                endpoint(source),
                INITIAL_TIME,
            )
            for address, offset, source in (
                (0x7112, 39, "Controller"),
                (0x7E61, 11, "EM1 telemetry"),
                (0x7E62, 11, "EM2 telemetry"),
            )
            for number in range(1, 6)
        }
        for field in ("064_1_0", "065_1_0"):
            previous[f"00_0010_7112_0100__{field}"] = (
                endpoint("Controller"),
                INITIAL_TIME,
            )
        command = "00_6651_7112_0200__000_1_0"
        previous[command] = (endpoint("Controller"), INITIAL_TIME)
        plan = ns["telemetry_fallback_candidates"]
        actual = set(previous) - {command}
        self.assertEqual(len(actual), 17)
        self.assertEqual(set(plan(previous, live, set(), controller)), actual)
        without_module = {key for key in actual if "7E61" not in key}
        self.assertEqual(set(plan(previous, live, {first}, controller)), without_module)
        self.assertEqual(
            set(
                plan(
                    previous,
                    {k: v for k, v in live.items() if k != first},
                    set(),
                    controller,
                )
            ),
            without_module,
        )
        self.assertEqual(
            set(
                plan(
                    previous,
                    {**live, first: endpoint("EM1", "Ohm", serial="foreign")},
                    set(),
                    controller,
                )
            ),
            without_module,
        )
        self.assertEqual(plan(previous, {}, set(), controller), ())
        for key in actual:
            with self.subTest(key=key):
                self.assertEqual(
                    set(
                        plan(
                            previous, {**live, key: previous[key][0]}, set(), controller
                        )
                    ),
                    actual - {key},
                )
                self.assertEqual(
                    set(
                        plan(
                            previous, {**live, key: previous[key][0]}, {key}, controller
                        )
                    ),
                    actual,
                )
                invalid = endpoint(previous[key][0].bus_src, value="invalid")
                self.assertEqual(
                    set(plan(previous, {**live, key: invalid}, set(), controller)),
                    actual,
                )
                conflict = endpoint(previous[key][0].bus_src, unit="W")
                self.assertEqual(
                    set(plan(previous, {**live, key: conflict}, set(), controller)),
                    actual - {key},
                )

    def test_hqm_fallback_resolves_known_bindings_once_per_planning_turn(self):
        ns = self.reconcile.__globals__
        controller_key = "00_0010_7112_0100__000_2_0"
        energy = "00_0010_7131_0100__000_4_0"
        power = "00_0010_7131_0100__004_4_0"
        volume = "00_0010_7131_0100__016_4_0"

        def endpoint(name, unit, value, source):
            return SimpleNamespace(
                name=name,
                unit=unit,
                value=value,
                product_details={"serial": "gateway"},
                bus_src=source,
                bus_dest="Broadcast",
            )

        live = {
            controller_key: endpoint("S1", "°C", 42, "Controller"),
            energy: endpoint("Energy", "Wh", 2000, "HQM"),
        }
        previous = {
            energy: (live[energy], INITIAL_TIME),
            power: (endpoint("Power", "W", 1000, "HQM"), INITIAL_TIME),
            volume: (endpoint("Volume", "L", 10, "HQM"), INITIAL_TIME),
        }
        profile, controller = parameters.find_profile(parameters.device_inventory(live))
        binding = Mock(wraps=profile.telemetry_binding)
        measured = SimpleNamespace(
            telemetry_binding=binding,
            telemetry_route_role=profile.telemetry_route_role,
        )
        with patch.dict(ns, {"find_profile": lambda _: (measured, controller)}):
            plan = ns["telemetry_fallback_candidates"]
            self.assertEqual(plan(previous, live, set(), controller), (power, volume))
            self.assertEqual(binding.call_count, len(previous) + len(previous | live))
            binding.reset_mock()
            alternate = "00_0010_7131_10_0100__004_4_0"
            conflict = endpoint("Power", "bar", 1, "HQM")
            self.assertEqual(
                plan(previous, {**live, alternate: conflict}, set(), controller),
                (volume,),
            )
            self.assertEqual(
                binding.call_count,
                len(previous) + len(previous | live | {alternate: conflict}),
            )

    def test_disabled_temperature_demand_respects_all_native_aliases(self):
        suppress = self.reconcile.__globals__["disabled_temperature_routes"]
        direct = "00_0010_7E61_0100__000_2_0"
        aggregate = "00_0010_7113_0100__000_2_0"
        unrelated = "00_0010_7112_0100__002_2_0"
        groups = dict.fromkeys((direct, aggregate), (direct, aggregate))
        devices = SimpleNamespace(
            async_get={
                "disabled-device": SimpleNamespace(disabled_by="user"),
                "enabled-device": SimpleNamespace(disabled_by=None),
            }.get
        )

        def row(uid, **kwargs):
            return SimpleNamespace(
                **{
                    "config_entry_id": "entry",
                    "platform": "deltasol",
                    "entity_id": "sensor.fixture",
                    "unique_id": uid,
                    "device_id": "enabled-device",
                    "disabled_by": None,
                    **kwargs,
                }
            )

        def result(rows):
            return suppress(
                rows, devices, "entry", "gateway", (direct, unrelated), groups
            )

        self.assertEqual(result([]), set())
        disabled = row(f"gateway_{direct}", disabled_by="user")
        self.assertEqual(result([disabled]), {direct})
        self.assertEqual(result([disabled, row(aggregate)]), set())
        self.assertEqual(result([disabled, row(direct)]), set())
        self.assertEqual(
            result([disabled, row(aggregate, device_id="disabled-device")]),
            {direct},
        )
        self.assertEqual(result([row(direct, device_id="disabled-device")]), {direct})
        self.assertEqual(
            result([row(direct, disabled_by="user", config_entry_id="other")]),
            set(),
        )
        disabled.disabled_by = None
        self.assertEqual(result([disabled]), set())

    def test_disabled_static_monitoring_keeps_operating_and_dependency_reads(self):
        suppress = self.reconcile.__globals__["disabled_static_setting_names"]

        def setting(name, **kwargs):
            return SimpleNamespace(
                **{
                    "name": name,
                    "kind": "switch",
                    "save": True,
                    "weekly_slot": None,
                    "owner_relay": None,
                    "timer_reference": None,
                    "actor_references": lambda: iter(()),
                    "weekly_references": lambda: iter(()),
                    "function_selections": lambda: iter(()),
                    "requested_conditions": (),
                    **kwargs,
                }
            )

        settings = [
            setting("Optional"),
            setting("Dependency"),
            setting("HC1_Betriebsart"),
            setting("Weekly", weekly_slot=1),
            setting("Relay", owner_relay=1),
            setting("ActorReference", actor_references=lambda: iter((object(),))),
            setting("WeeklyReference", weekly_references=lambda: iter((object(),))),
            setting("FunctionReference", function_selections=lambda: iter((object(),))),
            setting("RequestedCondition", requested_conditions=(object(),)),
            setting("MissingRegistry"),
        ]
        snapshot = SimpleNamespace(
            profile=True,
            controller=True,
            known_settings={
                item.name: SimpleNamespace(setting=item, assignment_observations=())
                for item in settings
            },
            affected_configuration=lambda name: (
                ({"Other"}, set(), set())
                if name == "Dependency"
                else (set(), set(), set())
            ),
        )
        rows = [
            SimpleNamespace(
                config_entry_id="entry",
                platform="deltasol",
                unique_id=item.name,
                device_id="disabled",
                disabled_by=None,
            )
            for item in settings[:-1]
        ]
        devices = SimpleNamespace(
            async_get=lambda _: SimpleNamespace(disabled_by="user")
        )
        self.assertEqual(suppress(snapshot, rows, devices, "entry"), {"Optional"})
        rows[0].device_id = None
        self.assertEqual(suppress(snapshot, rows, devices, "entry"), set())

    def test_missing_field_without_observation_is_unknown(self):
        sensor = self.make_sensor({})
        sensor.coordinator.telemetry_observations.clear()
        self.assertTrue(sensor.available)
        self.assertIsNone(sensor.native_value)
        self.assertIsNone(sensor.device_class)

    def test_zero_and_false_values_are_preserved(self):
        for value in (0, False):
            with self.subTest(value=value):
                sensor = self.make_sensor(
                    {"vbus-field-1": SimpleNamespace(value=value)}
                )
                self.assertTrue(sensor.available)
                self.assertEqual(sensor.native_value, value)
                self.assertEqual(type(sensor.native_value), type(value))

    def test_empty_string_returns_none(self):
        sensor = self.make_sensor({"vbus-field-1": SimpleNamespace(value="")})
        sensor.coordinator.telemetry_observations.clear()
        self.assertTrue(sensor.available)
        self.assertIsNone(sensor.native_value)

    def test_time_minutes_are_formatted_as_hh_mm(self):
        for attr_name in ("system_time", "heure"):
            for minutes, expected in (
                (61, "01:01"),
                (9, "00:09"),
                (1440, "24:00"),
            ):
                with self.subTest(attr_name=attr_name, minutes=minutes):
                    sensor = self.make_sensor(
                        {"vbus-field-1": SimpleNamespace(value=minutes)},
                        attr_name=attr_name,
                    )
                    self.assertEqual(sensor.native_value, expected)

    def test_datetime_class_is_stable_while_field_missing(self):
        timestamp = datetime(2026, 1, 1, tzinfo=UTC)
        sensor = self.make_sensor({}, initial_value=timestamp)
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.device_class, SensorDeviceClass.DATE)

    def test_missing_update_preserves_last_seen_and_recovers(self):
        sensor = self.make_sensor({})
        sensor._handle_coordinator_update()
        self.assertEqual(sensor._last_updated, INITIAL_TIME)
        self.assertEqual(len(sensor.state_writes), 1)
        sensor.coordinator.data = {"vbus-field-1": SimpleNamespace(value=22.5, unit="")}
        sensor._handle_coordinator_update()
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 22.5)
        self.assertEqual(sensor._last_updated, UPDATE_TIME)
        self.assertEqual(len(sensor.state_writes), 2)

    def test_last_observed_value_remains_readable_without_live_authority(self):
        sensor = self.make_sensor(
            {"vbus-field-1": SimpleNamespace(value=0, unit="°C")}, unit="°C"
        )
        sensor._handle_coordinator_update()
        self.assertEqual(sensor.native_value, 0)
        sensor.coordinator.data = {}
        sensor._handle_coordinator_update()
        self.assertTrue(sensor.available)
        self.assertFalse(sensor._live_available)
        self.assertEqual(sensor.native_value, 0)
        attrs = sensor.extra_state_attributes
        self.assertEqual(attrs["last_observed_value"], 0)
        self.assertNotIn("last_observed_at", attrs)
        self.assertEqual(attrs["Measurement status"], "field_missing")
        sensor.coordinator.last_update_success = False
        sensor._handle_coordinator_update()
        self.assertEqual(sensor.extra_state_attributes["last_observed_value"], 0)
        self.assertEqual(
            sensor.extra_state_attributes["Measurement status"], "telemetry_unavailable"
        )
        sensor.coordinator.last_update_success = True
        sensor.coordinator.data = {
            "vbus-field-1": SimpleNamespace(value=122, unit="°F")
        }
        sensor._handle_coordinator_update()
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 50)
        self.assertEqual(sensor._last_observed_value, 50)
        self.assertNotIn("last_observed_value", sensor.extra_state_attributes)
        self.assertEqual(sensor.unique_id, "gateway_vbus-field-1")

    def test_http_source_provenance_does_not_claim_controller_capture(self):
        sensor = self.make_sensor(
            {"vbus-field-1": SimpleNamespace(value=0, unit="°C")}, unit="°C"
        )
        sensor._handle_coordinator_update()
        attrs = sensor.extra_state_attributes
        self.assertEqual(attrs["source"], "http")
        self.assertEqual(attrs["source_mapping"], sensor.data_key)
        self.assertTrue(
            {"captured_at", "packet_age_seconds", "Last Updated"}.isdisjoint(attrs)
        )
        self.assertEqual(attrs["observed_at"], UPDATE_TIME.isoformat())
        self.assertIsNone(attrs["packet_at"])
        self.assertNotIn("observation_age_seconds", attrs)
        self.assertEqual(attrs["freshness"], "unknown")
        self.assertEqual(sensor.native_value, 0)
        sensor.coordinator.data = {}
        sensor._handle_coordinator_update()
        attrs = sensor.extra_state_attributes
        self.assertEqual(attrs["freshness"], "stale_last_known")
        self.assertEqual(attrs["observed_at"], UPDATE_TIME.isoformat())
        self.assertEqual(sensor.native_value, 0)
        sensor.coordinator.telemetry_observations.clear()
        attrs = sensor.extra_state_attributes
        self.assertEqual(attrs["freshness"], "unknown")
        self.assertIsNone(attrs["observed_at"])
        self.assertNotIn("observation_age_seconds", attrs)

    def test_measurement_projection_ignores_poll_timestamps_but_keeps_quality(self):
        sensor = self.make_sensor(
            {"vbus-field-1": SimpleNamespace(value=42, unit="W")}, unit="W"
        )
        endpoint = SimpleNamespace(
            value=42,
            unit="W",
            product_details={"serial": "gateway"},
            bus_src="controller",
            bus_dest="gateway",
            packet_at=INITIAL_TIME,
            snapshot_at=INITIAL_TIME,
        )
        coordinator = sensor.coordinator
        coordinator.data = {sensor.data_key: endpoint}
        coordinator.telemetry_observations = {sensor.data_key: (endpoint, INITIAL_TIME)}
        coordinator.http_packet_times = {sensor.data_key: (INITIAL_TIME, INITIAL_TIME)}
        initial = sensor._measurement_projection()
        sensor.async_write_ha_state = Mock()
        del sensor._handle_coordinator_update
        sensor._last_published_projection = initial
        sensor._handle_coordinator_update()
        sensor.async_write_ha_state.assert_not_called()

        updated = SimpleNamespace(
            **{
                **vars(endpoint),
                "packet_at": UPDATE_TIME,
                "snapshot_at": UPDATE_TIME,
            }
        )
        coordinator.data = {sensor.data_key: updated}
        coordinator.telemetry_observations = {sensor.data_key: (updated, UPDATE_TIME)}
        coordinator.http_packet_times = {sensor.data_key: (UPDATE_TIME, UPDATE_TIME)}
        sensor._handle_coordinator_update()
        sensor.async_write_ha_state.assert_not_called()
        self.assertEqual(sensor._measurement_projection(), initial)
        self.assertEqual(
            coordinator.http_packet_times[sensor.data_key],
            (UPDATE_TIME, UPDATE_TIME),
        )

        changed = SimpleNamespace(**{**vars(updated), "value": 43})
        coordinator.data = {sensor.data_key: changed}
        coordinator.telemetry_observations = {sensor.data_key: (changed, UPDATE_TIME)}
        sensor._handle_coordinator_update()
        sensor.async_write_ha_state.assert_called_once()
        self.assertNotEqual(sensor.native_value, initial[0])

        coordinator.stale_http_keys = {sensor.data_key}
        self.assertEqual(sensor.extra_state_attributes["freshness"], "cached")
        sensor._handle_coordinator_update()
        self.assertEqual(sensor.async_write_ha_state.call_count, 2)

    def test_failed_poll_retains_last_valid_value(self):
        sensor = self.make_sensor(
            {"vbus-field-1": SimpleNamespace(value=7)}, success=False
        )
        self.assertTrue(sensor.available)
        self.assertFalse(sensor._live_available)
        self.assertEqual(sensor.native_value, 14)
        sensor._handle_coordinator_update()
        self.assertEqual(sensor._last_updated, INITIAL_TIME)

    def test_date_class_is_stable_while_field_missing(self):
        sensor = self.make_sensor({}, initial_value=date(2026, 1, 1))
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.device_class, SensorDeviceClass.DATE)

    def test_temperature_class_is_stable_while_field_missing(self):
        sensor = self.make_sensor({}, initial_value=20, unit="°C")
        self.assertEqual(sensor.device_class, SensorDeviceClass.TEMPERATURE)

    def test_compatible_unit_change_preserves_identity_and_native_unit(self):
        sensor = self.make_sensor(
            {"vbus-field-1": SimpleNamespace(value=122, unit="°F")}, unit="°C"
        )
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 50)
        self.assertEqual(sensor.native_unit_of_measurement, "°C")
        self.assertEqual(sensor.unique_id, "gateway_vbus-field-1")
        self.assertEqual(sensor.extra_state_attributes["Source unit"], "°F")
        self.assertNotIn("Measurement status", sensor.extra_state_attributes)

    def test_native_measurement_metadata_is_unit_consistent(self):
        for unit, device_class, state_class in (
            ("%", None, None),
            ("Wh", SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING),
            ("kWh", SensorDeviceClass.ENERGY, SensorStateClass.TOTAL_INCREASING),
            ("W", SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
            ("kW", SensorDeviceClass.POWER, SensorStateClass.MEASUREMENT),
            ("l/h", SensorDeviceClass.VOLUME_FLOW_RATE, SensorStateClass.MEASUREMENT),
            ("L/h", SensorDeviceClass.VOLUME_FLOW_RATE, SensorStateClass.MEASUREMENT),
        ):
            with self.subTest(unit=unit):
                sensor = self.make_sensor({}, unit=unit)
                self.assertEqual(sensor.device_class, device_class)
                self.assertEqual(sensor.state_class, state_class)
                self.assertEqual(sensor.unique_id, "gateway_vbus-field-1")

    def test_power_unit_change_preserves_native_watts(self):
        sensor = self.make_sensor(
            {"vbus-field-1": SimpleNamespace(value=2, unit="kW")}, unit="W"
        )
        self.assertEqual(sensor.native_value, 2000)
        self.assertEqual(sensor.native_unit_of_measurement, "W")

    def test_invalid_measurement_preserves_last_valid_value_and_recovers(self):
        sensor = self.make_sensor({}, unit="°C")
        for value, unit in (
            (3, "bar"),
            (122, ""),
            ("122", "°F"),
            ("42", "°C"),
            (False, "°C"),
            (float("inf"), "°F"),
        ):
            with self.subTest(value=value, unit=unit):
                sensor.coordinator.data = {
                    "vbus-field-1": SimpleNamespace(value=value, unit=unit)
                }
                sensor._handle_coordinator_update()
                self.assertTrue(sensor.available)
                self.assertFalse(sensor._live_available)
                self.assertEqual(sensor.native_value, 14)
                self.assertEqual(sensor._last_updated, INITIAL_TIME)
                self.assertEqual(
                    sensor.extra_state_attributes["Measurement status"], "unit_mismatch"
                )
        sensor.coordinator.data = {"vbus-field-1": SimpleNamespace(value=43, unit="°C")}
        sensor._handle_coordinator_update()
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 43)
        self.assertEqual(sensor._last_updated, UPDATE_TIME)
        self.assertNotIn("Measurement status", sensor.extra_state_attributes)

    def test_reserved_http_temperature_does_not_replace_valid_history(self):
        sensor = self.make_sensor({}, unit="°C", initial_value=42)
        for value in (888.8, 999.9000000000001, -888.8, -999.9):
            with self.subTest(value=value):
                sensor.coordinator.data = {
                    "vbus-field-1": SimpleNamespace(value=value, unit="°C")
                }
                sensor._handle_coordinator_update()
                self.assertTrue(sensor.available)
                self.assertFalse(sensor._live_available)
                self.assertEqual(sensor.native_value, 42)
                self.assertEqual(sensor._last_observed_value, 42)
                self.assertEqual(sensor._last_updated, INITIAL_TIME)
                self.assertEqual(
                    sensor.extra_state_attributes["Measurement status"], "sensor_fault"
                )
        sensor.coordinator.data = {"vbus-field-1": SimpleNamespace(value=46)}
        sensor._handle_coordinator_update()
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 46)
        self.assertEqual(sensor._last_updated, UPDATE_TIME)

    def test_unconfirmed_input_from_old_checkpoint_recovers_without_false_history(self):
        sensor = self.make_sensor({}, unit="°C", initial_value=999.9)
        sensor.coordinator.data = {
            "vbus-field-1": SimpleNamespace(value=888.8, unit="°C")
        }
        sensor._handle_coordinator_update()
        self.assertTrue(sensor.available)
        self.assertIsNone(sensor.native_value)
        self.assertIsNone(sensor._last_updated)
        self.assertIsNone(sensor._last_observed_value)
        self.assertEqual(
            sensor.extra_state_attributes["Measurement status"], "input_unconfirmed"
        )
        self.assertNotIn("last_observed_at", sensor.extra_state_attributes)
        sensor.coordinator.last_update_success = False
        self.assertEqual(
            sensor.extra_state_attributes["Measurement status"], "input_unconfirmed"
        )
        sensor.coordinator.last_update_success = True
        sensor.coordinator.data = {"vbus-field-1": SimpleNamespace(value=46.9)}
        sensor._handle_coordinator_update()
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 46.9)
        self.assertEqual(sensor._last_updated, UPDATE_TIME)

    def test_temperature_error_codes_do_not_filter_other_quantities(self):
        sensor = self.make_sensor(
            {"vbus-field-1": SimpleNamespace(value=999.9)}, unit="Wh"
        )
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 999.9)

    def test_none_data_is_handled(self):
        sensor = self.make_sensor(None)
        self.assertTrue(sensor.available)
        self.assertEqual(sensor.native_value, 14)


if __name__ == "__main__":
    unittest.main()
