"""Regression tests for decoding DeltaSol VBus API date fields."""

import ast
import datetime
import logging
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
            if isinstance(node, ast.FunctionDef) and node.name == "fetch_data_km2"
        ]
        namespace = {
            "IntegrationError": RuntimeError,
            "RequestException": OSError,
            "HTTP_TIMEOUT": (5, 15),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[api], type_ignores=[]), str(API_SOURCE), "exec"),
            namespace,
        )
        client = namespace["DeltasolApi"]()
        client.host, client.port = "gateway", 80
        client.username, client.password = "user", "quote'\"\\secret"
        client._http_request = Mock()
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
