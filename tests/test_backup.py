"""Native SET integrity, exact coverage and sensitive-data backup regressions."""

import ast
import base64
import importlib
import os
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

PACKAGE = "_deltasol_backup_tests"
package = types.ModuleType(PACKAGE)
package.__path__ = [
    str(Path(__file__).resolve().parents[1] / "custom_components/deltasol")
]
sys.modules[PACKAGE] = package
backup = importlib.import_module(f"{PACKAGE}.backup")
catalog = importlib.import_module(f"{PACKAGE}.catalog")
vbus = importlib.import_module(f"{PACKAGE}.vbus")


def fixture_catalog():
    """A synthetic complete storage layout, not actual controller evidence."""
    source = catalog.CATALOG_SOURCES[0]
    rows = [
        catalog.Definition(
            "Bedienercode",
            55,
            "unspecified",
            None,
            {"rpt_storage": "preferences"},
            "sensitive",
        )
    ]
    rows.extend(
        catalog.Definition(
            f"Setting{i}", i + 100, "unspecified", None, {"rpt_storage": "preferences"}
        )
        for i in range(7133)
    )
    rows.extend(
        catalog.Definition(
            f"Day{i}",
            i + 10000,
            "unspecified",
            "Blob",
            {"rpt_storage": "preferences", "type_chain": ("Blob",), "size_bytes": 12},
        )
        for i in range(357)
    )
    rows.append(
        catalog.Definition(
            "FirmwareSignature",
            19068,
            "unspecified",
            "Blob",
            {"rpt_storage": "preferences", "type_chain": ("Blob",), "size_bytes": 32},
        )
    )
    return catalog.Catalog(source.digest, tuple(rows), source)


class BackupTests(unittest.TestCase):
    def test_native_codec_multiple_pages_signed_and_packed(self):
        records = {key: key - 100 for key in range(1, 200)}
        records[200] = bytes(range(12))
        records[201] = bytes(range(32))
        records[202] = 0xFFFFFFFF
        data = backup.encode_set(records)
        self.assertGreater(len(data), 512)
        self.assertEqual(len(data) % 512, 0)
        self.assertEqual(data[:9].hex(), "0000010003005cc1bf")
        self.assertEqual(backup.parse_set(data), records)
        self.assertEqual(backup.encode_set(backup.parse_set(data)), data)

    def test_invalid_files_rejected(self):
        good = backup.encode_set({1: -200, 2: bytes(range(12))})
        cases = (
            b"",
            good[:-1],
            bytes([good[0] ^ 1]) + good[1:],
            good[:-1] + b"\0",
            good + good,
            good[:9] + b"\x00" + good[10:],
            good[:14] + b"\x9f" + good[15:],
        )
        for data in cases:
            with self.subTest(length=len(data)), self.assertRaises(backup.BackupError):
                backup.parse_set(data)

    def test_complete_recovery_file_requires_exact_shape_and_coverage(self):
        schema = backup.storage_schema(fixture_catalog())
        self.assertEqual(len(schema), 7493)
        self.assertEqual(sum((row.size or 4) // 4 for row in schema.values()), 8214)
        values = {
            key: bytes(row.size) if row.size else 0 for key, row in schema.items()
        }
        file = backup.complete_set(values, schema)
        self.assertEqual(backup.parse_set(file), values)
        missing = dict(values)
        missing.pop(next(iter(schema)))
        with self.assertRaises(backup.BackupError):
            backup.complete_set(missing, schema)
        wrong = dict(values)
        key = next(key for key, row in schema.items() if row.size == 12)
        wrong[key] = bytes(4)
        with self.assertRaises(backup.BackupError):
            backup.complete_set(wrong, schema)

    def test_capture_comparison_protects_values_and_reports_missing_words(self):
        cat = fixture_catalog()
        schema = backup.storage_schema(cat)
        values = {
            key: bytes(row.size) if row.size else 0 for key, row in schema.items()
        }
        values[vbus.parameter_hash("Bedienercode")] = 4321
        values[vbus.parameter_hash("FirmwareSignature")] = bytes(range(32))
        capture = SimpleNamespace(
            catalog=cat,
            controller=SimpleNamespace(address=0x7112),
            changeset=catalog.BX_PLUS_CHANGESET,
            started_at="2026-01-01T00:00:00+00:00",
            finished_at="2026-01-01T00:01:00+00:00",
            status="complete",
            results={
                "Setting0": vbus.ParameterObservation(100, 1, "read"),
                "Setting1": vbus.ParameterObservation(101, 0, "read"),
                "Setting2": vbus.ParameterObservation(100, 55, "read"),
                "Day0": vbus.ParameterObservation(10000, -1, "read", (-1, 0, 0)),
                "Day1": vbus.ParameterObservation(10001, 0, "read", (0, None, 0)),
                "Bedienercode": vbus.ParameterObservation(55, 4321, "read"),
                "FirmwareSignature": vbus.ParameterObservation(19068, 0, "read"),
            },
        )
        native = backup.complete_set(values, schema)
        report = backup.backup_report(capture, True, native)
        self.assertFalse(report["recovery_set_complete"])
        self.assertEqual(report["required_words"], 8214)
        self.assertEqual(report["observed_words"], 7)
        self.assertEqual(report["counts"]["protected"], 2)
        self.assertNotIn("Bedienercode", report["parameters"])
        self.assertNotIn("FirmwareSignature", report["parameters"])
        self.assertEqual(report["parameters"]["Setting0"]["comparison"], "changed")
        self.assertEqual(report["parameters"]["Setting1"]["comparison"], "equal")
        self.assertEqual(report["parameters"]["Setting2"]["status"], "layout_mismatch")
        self.assertEqual(report["parameters"]["Day1"]["status"], "incomplete_blob")
        self.assertNotIn("raw_value", report["parameters"]["Day1"])
        self.assertEqual(report["parameters"]["Day1"]["raw_words"], [0, None, 0])
        self.assertEqual(
            report["parameters"]["Day0"]["raw_value"], "ffffffff0000000000000000"
        )
        self.assertEqual(report["comparison"]["counts"]["changed"], 2)
        self.assertEqual(
            backup.backup_report(capture, False)["identity_status"], "historical"
        )

    @unittest.skipUnless(os.environ.get("RPT_ARCHIVE"), "real catalogue not provided")
    def test_exact_registered_catalogue(self):
        cat = catalog.load_catalog(os.environ["RPT_ARCHIVE"])
        schema = backup.storage_schema(cat)
        self.assertEqual(len(schema), 7493)
        self.assertEqual(sum((row.size or 4) // 4 for row in schema.values()), 8214)
        self.assertEqual(schema[vbus.parameter_hash("Language")].index, 54)

    @unittest.skipUnless(os.environ.get("RESOL_NATIVE_SET"), "private SET not provided")
    def test_owner_set_exact_roundtrip(self):
        data = Path(os.environ["RESOL_NATIVE_SET"]).read_bytes()
        records = backup.parse_set(data)
        self.assertEqual(len(records), 7493)
        self.assertEqual(backup.encode_set(records), data)


class BackupEndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / "custom_components/deltasol"
        tree = ast.parse((path / "dashboard.py").read_text())
        node = next(
            row
            for row in tree.body
            if isinstance(row, ast.AsyncFunctionDef) and row.name == "ws_backup"
        )
        self.assertTrue(
            any(
                isinstance(decorator, ast.Attribute)
                and decorator.attr == "require_admin"
                for decorator in node.decorator_list
            )
        )
        node.decorator_list = []
        tree.body = [node]
        self.report = MagicMock(return_value={"format": "backup"})
        ns = {
            "engineering_enabled": lambda entry, user: bool(
                entry and user.is_admin and entry.allowed
            ),
            "snapshot_capture": lambda capture: capture,
            "capture_identity_current": lambda *_: True,
            "find_profile": lambda _: (None, "controller"),
            "device_inventory": lambda data: data,
            "backup_report": self.report,
            "pack_engineering_report": lambda data: data,
            "base64": base64,
            "HomeAssistantError": RuntimeError,
        }
        exec(compile(tree, str(path / "dashboard.py"), "exec"), ns)  # noqa: S102
        self.endpoint = ns["ws_backup"]
        self.entry = SimpleNamespace(
            allowed=True,
            runtime_data=SimpleNamespace(
                capture=object(),
                vbus_coordinator=SimpleNamespace(data={}),
                coordinator=SimpleNamespace(data={}),
            ),
        )
        self.hass = SimpleNamespace(
            config_entries=SimpleNamespace(async_get_entry=lambda _: self.entry),
            async_add_executor_job=AsyncMock(side_effect=lambda job: job()),
        )
        self.connection = MagicMock()
        self.connection.user.is_admin = True

    async def test_admin_snapshot_and_native_upload_are_read_only(self):
        await self.endpoint(
            self.hass, self.connection, {"id": 1, "entry_id": "entry"}
        )
        self.report.assert_called_once_with(self.entry.runtime_data.capture, True, None)
        self.connection.send_result.assert_called_once_with(1, {"format": "backup"})
        self.report.reset_mock()
        await self.endpoint(
            self.hass,
            self.connection,
            {"id": 2, "entry_id": "entry", "native_set": "YWJj"},
        )
        self.report.assert_called_once_with(
            self.entry.runtime_data.capture, True, b"abc"
        )

    async def test_denial_and_malformed_upload_never_run_report(self):
        self.connection.user.is_admin = False
        await self.endpoint(
            self.hass, self.connection, {"id": 1, "entry_id": "entry"}
        )
        self.connection.send_error.assert_called_once()
        self.report.assert_not_called()
        self.connection.reset_mock()
        self.connection.user.is_admin = True
        await self.endpoint(
            self.hass,
            self.connection,
            {"id": 2, "entry_id": "entry", "native_set": "!!!"},
        )
        self.connection.send_error.assert_called_once()
        self.report.assert_not_called()
