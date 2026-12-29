"""Regression tests for decoding DeltaSol VBus API date fields."""

import ast
import datetime
import logging
import re
import unittest
from collections import namedtuple
from pathlib import Path
from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock

API_SOURCE = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "deltasol"
    / "deltasolapi.py"
)

DeltasolEndpoint = namedtuple(
    "DeltasolEndpoint",
    "name, value, unit, description, bus_dest, bus_src, product_details, "
    "packet_at, snapshot_at",
    defaults=(None, None),
)


def load_api_parser():
    """Execute the actual production parser, without HA or requests imports."""
    tree = ast.parse(API_SOURCE.read_text(encoding="utf-8"))
    api = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "DeltasolApi"
    )
    api.bases = []
    api.keywords = []
    api.body = [
        node
        for node in api.body
        if isinstance(node, ast.FunctionDef) and node.name == "__parse_data"
    ]
    namespace = {
        "datetime": datetime,
        "DeltasolEndpoint": DeltasolEndpoint,
        "_LOGGER": logging.getLogger(__name__),
    }
    # Only the parser from our checked-in production module is executed.
    exec(  # noqa: S102
        compile(
            ast.fix_missing_locations(ast.Module(body=[api], type_ignores=[])),
            str(API_SOURCE),
            "exec",
        ),
        namespace,
    )
    parser = namespace["DeltasolApi"]()
    parser.product_details = {"serial": "test-device"}
    return parser


def make_payload(epoch_seconds):
    """Construct a minimal realistic Resol live VBus headerset."""
    return {
        "headers": [
            {
                "id": "00_6653_7112_10_0200",
                "description": "Controller",
                "destination_name": "DFA",
                "source_name": "DeltaSol",
                "fields": [
                    {
                        "id": "001_3_0",
                        "name": "System date",
                        "unit": "",
                    },
                    {
                        "id": "004_2_0",
                        "name": "Collector temperature",
                        "unit": " °C ",
                    },
                    {
                        "id": "006_1_0",
                        "name": "Pump active",
                        "unit": "",
                    },
                ],
            }
        ],
        "headersets": [
            {
                "packets": [
                    {
                        "field_values": [
                            {"raw_value": epoch_seconds},
                            {"raw_value": 21.235},
                            {"raw_value": 0},
                        ]
                    }
                ]
            }
        ],
    }


class DeltasolDateParsingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = load_api_parser()

    def test_explicit_indices_allow_reordered_and_partial_packets(self):
        payload = make_payload(0)
        header = payload["headers"][0]
        second = {**header, "id": "00_0010_6651_0100"}
        payload["headers"].append(second)
        payload["headersets"][0]["packets"] = [
            {
                "header_index": 1,
                "field_values": [{"field_index": 1, "raw_value": 31.5}],
            },
            {
                "header_index": 0,
                "field_values": [
                    {"field_index": 2, "raw_value": 0},
                    {"field_index": 1, "raw_value": 21.5},
                ],
            },
        ]
        parsed = self.parser._DeltasolApi__parse_data(payload)
        self.assertEqual(parsed["00_0010_6651_0100__004_2_0"].value, 31.5)
        self.assertEqual(parsed["00_6653_7112_10_0200__004_2_0"].value, 21.5)
        self.assertEqual(len(parsed), 3)

    def test_ambiguous_indices_and_truncated_positional_rows_are_rejected(self):
        for fields in (
            [{"field_index": 1, "raw_value": 5}] * 2,
            [{"field_index": 1, "raw_value": 5}, {"raw_value": 6}],
            [{"raw_value": 5}],
            [{"field_index": 3, "raw_value": 5}],
        ):
            with self.subTest(fields=fields):
                payload = make_payload(0)
                payload["headersets"][0]["packets"][0]["field_values"] = fields
                with self.assertRaises(ValueError):
                    self.parser._DeltasolApi__parse_data(payload)

    def test_packet_time_is_optional_and_not_a_physical_capture_time(self):
        payload = make_payload(0)
        packet = payload["headersets"][0]["packets"][0]
        for value in (None, 0, -1, True, "1767225600", float("inf")):
            packet["timestamp"] = value
            data = self.parser._DeltasolApi__parse_data(payload)
            self.assertTrue(all(row.packet_at is None for row in data.values()))
        packet["timestamp"] = 1767225600
        payload["headersets"][0]["timestamp"] = 1767225601
        data = self.parser._DeltasolApi__parse_data(payload)
        self.assertEqual(
            {row.snapshot_at for row in data.values()},
            {datetime.datetime(2026, 1, 1, 0, 0, 1, tzinfo=datetime.UTC)},
        )
        self.assertEqual(
            {row.packet_at for row in data.values()},
            {datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)},
        )

    def test_date_epoch_uses_real_utc_timezone(self):
        data = self.parser._DeltasolApi__parse_data(make_payload(0))
        value = data["00_6653_7112_10_0200__001_3_0"].value
        self.assertEqual(value, datetime.datetime(2001, 1, 1, tzinfo=datetime.UTC))
        self.assertEqual(value.utcoffset(), datetime.timedelta(0))

    def test_date_offset_and_other_sensor_values(self):
        data = self.parser._DeltasolApi__parse_data(make_payload(3661))
        self.assertEqual(
            data["00_6653_7112_10_0200__001_3_0"].value,
            datetime.datetime(2001, 1, 1, 1, 1, 1, tzinfo=datetime.UTC),
        )
        temperature = data["00_6653_7112_10_0200__004_2_0"]
        self.assertEqual(temperature.value, 21.23)
        self.assertEqual(temperature.unit, "°C")
        self.assertEqual(temperature.name, "collector_temperature")
        self.assertEqual(temperature.product_details["serial"], "test-device")
        self.assertEqual(data["00_6653_7112_10_0200__006_1_0"].value, 0)


if __name__ == "__main__":
    unittest.main()


class ParameterCaptureRoutingTests(unittest.TestCase):
    def test_capture_catalogue_reaches_existing_parameter_owner(self):
        tree = ast.parse(API_SOURCE.read_text(encoding="utf-8"))
        method = next(
            node
            for cls in tree.body
            if isinstance(cls, ast.ClassDef) and cls.name == "DeltasolApi"
            for node in cls.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "read_configuration_batch"
        )
        error = type("VBusError", (Exception,), {})
        namespace = {"VBusError": error}
        exec(  # noqa: S102
            compile(
                ast.Module(body=[method], type_ignores=[]), str(API_SOURCE), "exec"
            ),
            namespace,
        )
        owner = Mock()
        api = SimpleNamespace(supports_parameter_access=True, _parameters=owner)
        read = namespace["read_configuration_batch"]
        telemetry, controller, catalog = object(), object(), object()
        names, changeset = {"Schema": 86}, 0x2734DABC
        self.assertIs(
            read(api, telemetry, controller, names, changeset, catalog=catalog),
            owner.read_configuration_batch.return_value,
        )
        owner.read_configuration_batch.assert_called_once_with(
            telemetry, controller, names, changeset, None, catalog=catalog
        )
        owner.reset_mock()
        read(
            api,
            telemetry,
            controller,
            names,
            changeset,
            catalog=catalog,
            semantic_names={"Schema"},
        )
        owner.read_configuration_batch.assert_called_once_with(
            telemetry,
            controller,
            names,
            changeset,
            None,
            catalog=catalog,
            semantic_names={"Schema"},
        )
        owner.reset_mock()
        read(api, telemetry, controller, names, changeset)
        owner.read_configuration_batch.assert_called_once_with(
            telemetry, controller, names, changeset, None
        )
        owner.reset_mock()
        api.supports_parameter_access = False
        with self.assertRaises(error):
            read(api, telemetry, controller, names, changeset, catalog=catalog)
        owner.read_configuration_batch.assert_not_called()


class HttpConnectionReuseTests(unittest.TestCase):
    def test_pool_reused_and_close_prevents_reconnect(self):
        tree = ast.parse(API_SOURCE.read_text(encoding="utf-8"))
        api = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "DeltasolApi"
        )
        api.body = [
            node
            for node in api.body
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "__init__",
                "_http_request",
                "_reset_http_connection",
                "close_http_connection",
                "close_passive_connection",
                "fetch_data",
            )
        ]
        session_factory = Mock()
        namespace = {
            "RLock": RLock,
            "requests": SimpleNamespace(Session=session_factory),
            "IntegrationError": RuntimeError,
            "DeltasolEndpoint": DeltasolEndpoint,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[api], type_ignores=[]), str(API_SOURCE), "exec"),
            namespace,
        )
        client = namespace["DeltasolApi"]("test", 80)
        client._http_request("GET", "http://test")
        client._http_request("POST", "http://test")
        session_factory.assert_called_once_with()
        session_factory.return_value.request.assert_called()
        self.assertEqual(session_factory.return_value.request.call_count, 2)
        client._fetch_data = Mock(side_effect=RuntimeError("offline"))
        with self.assertRaisesRegex(RuntimeError, "offline"):
            client.fetch_data()
        session_factory.return_value.close.assert_called_once_with()
        client._http_request("GET", "http://test")
        self.assertEqual(session_factory.call_count, 2)
        client._parameters = SimpleNamespace(close_passive=Mock())
        client.close_http_connection()
        client._parameters.close_passive.assert_called_once_with()
        with self.assertRaisesRegex(RuntimeError, "closed"):
            client._http_request("GET", "http://test")
        self.assertEqual(session_factory.call_count, 2)


class GatewayError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class HttpRpcTests(unittest.TestCase):
    def client(self):
        tree = ast.parse(API_SOURCE.read_text(encoding="utf-8"))
        api = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "DeltasolApi"
        )
        api.body = [
            node
            for node in api.body
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "fetch_data_km2",
                "_km2_rpc",
                "_km2_login",
                "supports_gateway_discovery",
                "_gateway_revision",
                "_pending_dl3_channels",
                "gateway_discovery_pending",
                "gateway_discovery",
                "discover_gateway_capabilities",
            )
        ]
        namespace = {
            "IntegrationError": RuntimeError,
            "RequestException": OSError,
            "HTTP_TIMEOUT": (5, 15),
            "re": re,
            "datetime": datetime,
            "VBusError": ValueError,
            "VBusGatewayError": GatewayError,
            "VBusTransientError": type("VBusTransientError", (ValueError,), {}),
            "monotonic": Mock(return_value=100),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[api], type_ignores=[]), str(API_SOURCE), "exec"),
            namespace,
        )
        client = namespace["DeltasolApi"]()
        client.host, client.port = "gateway", 80
        client.username, client.password = "user", "quote'\"\\secret"
        client._http_request = Mock()
        client._http_lock = RLock()
        client._http_closed = False
        client.product = "km2"
        client.product_details = {
            "serial": "gateway-1",
            "version": "2.0.8",
            "build": "one",
        }
        client._gateway_discovery = None
        client._parameters = None
        client.test_transient_error = namespace["VBusTransientError"]
        client.test_clock = namespace["monotonic"]
        return client

    def test_rpc_preserves_credentials_and_auth_id_in_json(self):
        client = self.client()
        login = Mock(status_code=200)
        login.json.return_value = [{"result": {"authId": "token"}}]
        data = Mock(status_code=200)
        data.json.return_value = [{"result": {"headers": [], "headersets": []}}]
        client._http_request.side_effect = [login, data]
        self.assertEqual(client.fetch_data_km2(), {"headers": [], "headersets": []})
        first, second = client._http_request.call_args_list
        self.assertEqual(first.kwargs["json"][0]["params"]["password"], client.password)
        self.assertEqual(second.kwargs["json"][0]["params"], {"authId": "token"})
        self.assertEqual(first.kwargs["json"][0]["method"], "login")
        self.assertEqual(second.kwargs["json"][0]["method"], "dataGetCurrentData")

    def test_http_and_rpc_errors_are_not_reported_as_success(self):
        for status, rows, message in (
            (403, [], "authentication failed"),
            (200, [{"error": {"message": "secret"}}], "authentication failed"),
            (200, [{"id": "wrong", "result": {"authId": "token"}}], "response invalid"),
            (200, [{"result": {}}], "authentication failed"),
        ):
            with self.subTest(status=status, rows=rows):
                client = self.client()
                response = Mock(status_code=status)
                response.json.return_value = rows
                client._http_request.return_value = response
                with self.assertRaisesRegex(RuntimeError, message):
                    client.fetch_data_km2()
                client._http_request.assert_called_once()
        client = self.client()
        login = Mock(status_code=200)
        login.json.return_value = [{"result": {"authId": "token"}}]
        rejected = Mock(status_code=200)
        rejected.json.return_value = [{"error": {"message": "private data"}}]
        client._http_request.side_effect = [login, rejected]
        with self.assertRaisesRegex(RuntimeError, "RPC request rejected"):
            client.fetch_data_km2()

    @staticmethod
    def response(result):
        reply = Mock(status_code=200)
        reply.json.return_value = [{"result": result}]
        return reply

    def discovery_replies(self, *, serial="gateway-1", cache="123", features=None):
        if features is None:
            features = {
                f"de.resol.{name}": name != "vpn"
                for name in ("modbus", "bacnet", "logging", "vpn", "vbus2")
            }
        return [
            self.response({"authId": "token"}),
            self.response({"serial": serial, "vsf1CacheId": cache}),
            self.response(features),
        ]

    def test_gateway_discovery_success_and_no_reprobe(self):
        client = self.client()
        client._http_request.side_effect = self.discovery_replies()
        client.discover_gateway_capabilities()
        evidence = client.gateway_discovery
        self.assertEqual(evidence["status"], "observed")
        self.assertIs(evidence["licensed_features"]["vpn"], False)
        self.assertNotIn("token", repr(evidence))
        client.test_clock.return_value = 9999
        client.discover_gateway_capabilities()
        self.assertEqual(client._http_request.call_count, 3)

    def test_gateway_partial_recovery_uses_existing_bounded_admission(self):
        client = self.client()
        client._http_request.side_effect = (
            self.discovery_replies(features={"de.resol.modbus": True})
            + self.discovery_replies()
        )
        client.discover_gateway_capabilities()
        self.assertEqual(client.gateway_discovery["status"], "partial")
        self.assertIsNone(client.gateway_discovery["licensed_features"]["vpn"])
        client.test_clock.return_value = 159
        client.discover_gateway_capabilities()
        self.assertEqual(client._http_request.call_count, 3)
        client.test_clock.return_value = 160
        client.discover_gateway_capabilities()
        self.assertEqual(client.gateway_discovery["status"], "observed")

    def test_gateway_failure_budget_does_not_change_live_identity(self):
        client = self.client()
        client._http_request.side_effect = OSError()
        for timestamp in (100, 159, 160, 279, 280, 1000):
            client.test_clock.return_value = timestamp
            client.discover_gateway_capabilities()
        self.assertEqual(client._http_request.call_count, 3)
        self.assertEqual(client.gateway_discovery["status"], "unavailable")
        self.assertFalse(client.gateway_discovery_pending)
        self.assertEqual(client.product, "km2")

    def test_gateway_revision_invalidates_previous_evidence(self):
        client = self.client()
        client._http_request.side_effect = (
            self.discovery_replies() + self.discovery_replies()
        )
        client.discover_gateway_capabilities()
        client.product_details["build"] = "two"
        self.assertEqual(client.gateway_discovery["status"], "not_probed")
        client.discover_gateway_capabilities()
        self.assertEqual(client._http_request.call_count, 6)

    def test_gateway_conflicting_identity_never_queries_licenses(self):
        client = self.client()
        client._http_request.side_effect = self.discovery_replies(serial="other")
        client.discover_gateway_capabilities()
        client.test_clock.return_value = 9999
        client.discover_gateway_capabilities()
        self.assertEqual(client._http_request.call_count, 2)
        self.assertEqual(client.gateway_discovery["status"], "identity_unconfirmed")

    def test_gateway_unknown_spec_revision_is_partial(self):
        client = self.client()
        client._http_request.side_effect = self.discovery_replies(cache="bad cache!")
        client.discover_gateway_capabilities()
        self.assertEqual(client.gateway_discovery["status"], "partial")

    def test_dl3_channels_use_only_configured_vbus_owner_and_revision(self):
        client = self.client()
        client.product = "dl3"
        client._parameters = Mock()
        client._parameters.gateway_channels.return_value = (1, 3)
        client.discover_gateway_capabilities()
        evidence = client.gateway_discovery
        self.assertEqual(evidence["channels"], [1, 3])
        self.assertEqual(evidence["channel_evidence"], "dl3_command_list")
        self.assertEqual(evidence["status"], "observed")
        self.assertTrue(evidence["observed_at"])
        client._parameters.gateway_channel.return_value = {
            "status": "traffic_observed",
            "frame_count": 1,
            "routes": [
                {
                    "source_address": "0x7112",
                    "destination_address": "0x0010",
                    "protocol": "0x10",
                    "command": "0x0100",
                }
            ],
        }
        client.test_clock.return_value = 9999
        client.discover_gateway_capabilities()
        client._parameters.gateway_channels.assert_called_once()
        client._parameters.gateway_channel.assert_called_once_with(1)
        client.discover_gateway_capabilities()
        client._parameters.gateway_channel.assert_called_once_with(1)
        client.test_clock.return_value = 10059
        client.discover_gateway_capabilities()
        self.assertEqual(
            [
                call.args[0]
                for call in client._parameters.gateway_channel.call_args_list
            ],
            [1, 3],
        )
        records = client.gateway_discovery["channel_observations"]
        self.assertEqual(set(records), {"1", "3"})
        self.assertEqual(records["1"]["routes"], records["3"]["routes"])
        self.assertFalse(client.gateway_discovery_pending)
        client._http_request.assert_not_called()
        client.product_details["build"] = "other"
        self.assertEqual(client.gateway_discovery["status"], "not_probed")
        client._parameters.gateway_channels.return_value = ()
        client.discover_gateway_capabilities()
        self.assertEqual(client.gateway_discovery["channels"], [])
        client.product_details["version"] = "private nonversion"
        client.discover_gateway_capabilities()
        self.assertIsNone(client.gateway_discovery["firmware"])

    def test_dl3_selected_channel_retries_are_bounded_and_do_not_starve_siblings(self):
        client = self.client()
        client.product = "dl3"
        client._parameters = Mock()
        client._parameters.gateway_channels.return_value = (1, 3)
        client._parameters.gateway_channel.side_effect = [
            TimeoutError(),
            {"status": "selected_no_traffic", "frame_count": 0, "routes": []},
            client.test_transient_error(),
            {"status": "traffic_observed", "frame_count": 1, "routes": []},
            TimeoutError(),
        ]
        client.discover_gateway_capabilities()
        for stamp in (160, 220, 280, 340, 400, 460):
            client.test_clock.return_value = stamp
            client.discover_gateway_capabilities()
        records = client.gateway_discovery["channel_observations"]
        self.assertEqual(records["1"]["attempts"], 3)
        self.assertEqual(records["1"]["status"], "unavailable")
        self.assertEqual(records["3"]["attempts"], 2)
        self.assertEqual(records["3"]["status"], "traffic_observed")
        self.assertFalse(client.gateway_discovery_pending)
        self.assertEqual(
            [
                call.args[0]
                for call in client._parameters.gateway_channel.call_args_list
            ],
            [1, 3, 1, 3, 1],
        )
        client._http_request.assert_not_called()

    def test_dl3_channel_timeout_and_rejection_are_not_empty_success(self):
        client = self.client()
        client.product = "dl3"
        client._parameters = Mock()
        client._parameters.gateway_channels.side_effect = [
            client.test_transient_error(),
            TimeoutError(),
            ValueError(),
        ]
        client.discover_gateway_capabilities()
        self.assertEqual(client.gateway_discovery["status"], "unavailable")
        self.assertIsNone(client.gateway_discovery["channels"])
        client.test_clock.return_value = 159
        client.discover_gateway_capabilities()
        self.assertEqual(client._parameters.gateway_channels.call_count, 1)
        client.test_clock.return_value = 160
        client.discover_gateway_capabilities()
        self.assertEqual(client.gateway_discovery["status"], "unavailable")
        self.assertIsNone(client.gateway_discovery["channels"])
        client.test_clock.return_value = 280
        client.discover_gateway_capabilities()
        self.assertEqual(client.gateway_discovery["status"], "invalid_response")
        self.assertIsNone(client.gateway_discovery["channels"])
        client.test_clock.return_value = 9999
        client.discover_gateway_capabilities()
        self.assertEqual(client._parameters.gateway_channels.call_count, 3)
        client._http_request.assert_not_called()

    def test_dl3_denied_channel_does_not_starve_other_channels(self):
        client = self.client()
        client.product = "dl3"
        client._parameters = Mock()
        client._parameters.gateway_channels.return_value = (1, 3)
        client._parameters.gateway_channel.side_effect = [
            GatewayError("command_rejected", "private response"),
            {"status": "traffic_observed", "frame_count": 1, "routes": []},
        ]
        client.discover_gateway_capabilities()
        for stamp in (160, 220, 280):
            client.test_clock.return_value = stamp
            client.discover_gateway_capabilities()
        records = client.gateway_discovery["channel_observations"]
        self.assertEqual(records["1"]["status"], "command_rejected")
        self.assertEqual(records["3"]["status"], "traffic_observed")
        self.assertNotIn("private response", repr(records))
        self.assertEqual(client._parameters.gateway_channel.call_count, 2)
        self.assertFalse(client.gateway_discovery_pending)

    def test_gateway_denial_and_malformed_rpc_are_distinct_and_recover(self):
        for status, response, expected in (
            (403, [], "authentication_denied"),
            (200, [{"id": "wrong", "result": {}}], "invalid_response"),
        ):
            with self.subTest(expected=expected):
                client = self.client()
                failed = Mock(status_code=status)
                failed.json.return_value = response
                client._http_request.side_effect = [
                    failed,
                    *self.discovery_replies(),
                ]
                client.discover_gateway_capabilities()
                self.assertEqual(client.gateway_discovery["status"], expected)
                self.assertEqual(client.product, "km2")
                self.assertEqual(client.product_details["serial"], "gateway-1")
                self.assertEqual(client._http_request.call_count, 1)
                client.test_clock.return_value = 160
                client.discover_gateway_capabilities()
                self.assertEqual(client.gateway_discovery["status"], "observed")
                self.assertEqual(client._http_request.call_count, 4)

    def test_gateway_legacy_busy_or_closed_skips_optional_requests(self):
        client = self.client()
        client.product = "dl3"
        client.discover_gateway_capabilities()
        self.assertEqual(
            client.gateway_discovery["status"], "unsupported_or_unverified"
        )
        client.product = "km2"
        client._http_closed = True
        client.discover_gateway_capabilities()
        client._http_closed = False
        client._http_lock = Mock()
        client._http_lock.acquire.return_value = False
        client.discover_gateway_capabilities()
        client._http_request.assert_not_called()
        client._http_lock.release.assert_not_called()


class SensorIdentityTests(unittest.TestCase):
    def test_existing_identity_and_new_gateway_are_separate(self):
        path = API_SOURCE.with_name("sensor.py")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        functions = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name in ("sensor_identity", "registered_sensor_ids")
        ]
        namespace = {"DOMAIN": "deltasol"}
        exec(  # noqa: S102
            compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        ids = {"field": "sensor.existing"}
        owners = {"sensor.existing": SimpleNamespace(config_entry_id="old")}
        registry = SimpleNamespace(
            async_get_entity_id=lambda _domain, _platform, key: ids.get(key),
            async_get=lambda entity: owners[entity],
        )
        identity = namespace["sensor_identity"]
        self.assertEqual(identity(registry, "old", "gateway1", "field"), "field")
        self.assertEqual(
            identity(registry, "new", "gateway2", "field"), "gateway2_field"
        )
        ids["gateway2_field"] = "sensor.second"
        owners["sensor.second"] = SimpleNamespace(config_entry_id="new")
        self.assertEqual(identity(registry, "old", "gateway2", "field"), "field")
        self.assertIsNone(identity(registry, "duplicate", "gateway2", "field"))
        del ids["field"]
        self.assertEqual(
            identity(registry, "new", "gateway2", "field"), "gateway2_field"
        )
