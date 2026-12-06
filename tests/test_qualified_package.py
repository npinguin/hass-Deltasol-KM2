"""Regression for exact source-to-HACS artifact verification."""

import json
import os
import subprocess
import tempfile
import unittest
import warnings
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from zipfile import ZipFile

from qualify_ha import (
    QUALIFICATION_PEER_FIELDS,
    InventoryRefreshTimeout,
    Peer,
    accepted_predecessor_timeout,
    paired_performance,
    qualification_peer_state,
    restore_qualification_peer,
)
from verify_qualified_package import ROOT, verify


def predecessor_timeout_evidence():
    return {
        "changed_indices": (),
        "sessions_since_request": 359,
        "live_controls": 184,
        "known_controls": 184,
        "inventory_cursor": "pending",
        "last_full_attempt": 1,
        "selectors": {"pending": 0},
        "failed_objects": (),
        "pending_names": [],
        "pending_weekly_owners": [],
        "transport": {
            "failed_sessions": 0,
            "release_failures": 0,
            "consecutive_transport_failures": 0,
        },
    }


class PackageProofTests(unittest.TestCase):
    def test_predecessor_timeout_exception_is_narrow_and_explicit(self):
        evidence = predecessor_timeout_evidence()
        self.assertTrue(accepted_predecessor_timeout(evidence, True))
        self.assertFalse(accepted_predecessor_timeout(evidence, False))
        for field, value in (
            ("changed_indices", (1,)),
            ("sessions_since_request", 0),
            ("live_controls", 183),
            ("known_controls", 185),
            ("inventory_cursor", None),
            ("last_full_attempt", None),
            ("selectors", {"pending": 1}),
            ("failed_objects", ("object",)),
            ("pending_names", ["control"]),
            ("pending_weekly_owners", ["weekly"]),
        ):
            with self.subTest(field=field):
                self.assertFalse(
                    accepted_predecessor_timeout({**evidence, field: value}, True)
                )
        for field in evidence["transport"]:
            failed = deepcopy(evidence)
            failed["transport"][field] = 1
            self.assertFalse(accepted_predecessor_timeout(failed, True))

    def test_upgrade_boundary_preserves_observed_peer_and_rejects_wrong_phase(self):
        original = {
            name: deepcopy(getattr(Peer, name)) for name in QUALIFICATION_PEER_FIELDS
        }
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.multiple(Peer, **original),
        ):
            root = Path(directory)
            Peer.mode = 2
            Peer.settings[60] = 1
            Peer.extra_values[1977] = 1
            Peer.weekly_words[18419] = [0x50482822, -1, -1]
            Peer.temperature = (41.5, "°C")
            Peer.module_temperature_packets["7E61"] = (31.0, "°C")
            Peer.writes, Peer.saves, Peer.bulk_saves = 7, 4, 3
            expected = deepcopy(qualification_peer_state())
            (root / "qualification-upgrade-boundary.json").write_text(
                json.dumps({"next_phase": "upgrade-native", "peer": expected}),
                encoding="utf-8",
            )
            Peer.mode = 4
            Peer.settings[60] = 0
            Peer.extra_values.clear()
            Peer.weekly_words.clear()
            Peer.temperature = (42.0, "°C")
            Peer.module_temperature_packets.clear()
            Peer.writes = Peer.saves = Peer.bulk_saves = 0
            with self.assertRaises(AssertionError):
                restore_qualification_peer(root, "upgrade-recovery")
            self.assertEqual(Peer.mode, 4)
            restore_qualification_peer(root, "upgrade-native")
            self.assertEqual(qualification_peer_state(), expected)
            with (
                patch.object(Peer, "drop_next_offer", True),
                self.assertRaises(AssertionError),
            ):
                qualification_peer_state()
            self.assertFalse((root / ".storage").exists())

    def test_native_proof_depends_on_actual_execution_inputs(self):
        script = Path(__file__).with_name("qualify_phase.sh").resolve()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            names = (
                "README.md",
                "docs/RESOL_BX_PLUS_RESEARCH.md",
                "custom_components/deltasol/__init__.py",
                "tests/test_parameters.py",
                "tests/qualification-inputs.json",
                ".github/workflows/publish-validated.yml",
                "hacs.json",
            )
            for name in names:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("original", encoding="utf-8")

            def fingerprint():
                subprocess.run(["git", "add", "."], cwd=root, check=True)
                tree = subprocess.check_output(
                    ["git", "write-tree"], cwd=root, text=True
                ).strip()
                return subprocess.check_output(
                    ["bash", str(script), "native-inputs", tree],
                    cwd=root,
                    text=True,
                ).strip()

            baseline = fingerprint()
            self.assertRegex(baseline, r"^[0-9a-f]{64}$")
            for name in names[:2]:
                (root / name).write_text("documentation changed", encoding="utf-8")
                self.assertEqual(fingerprint(), baseline)
            for name in names[2:]:
                with self.subTest(input=name):
                    path = root / name
                    path.write_text("input changed", encoding="utf-8")
                    self.assertNotEqual(fingerprint(), baseline)
                    path.write_text("original", encoding="utf-8")
                    self.assertEqual(fingerprint(), baseline)

    def test_exact_and_rejected_archive_members(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / ROOT
            source.mkdir(parents=True)
            (source / "manifest.json").write_text('{"version":"1.2.20"}')
            (root / "LICENSE").write_text("license")
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            correct = [
                ("manifest.json", b'{"version":"1.2.20"}'),
                ("LICENSE", b"license"),
            ]
            package = root / "candidate.zip"

            def build(members):
                with ZipFile(package, "w") as archive:
                    for name, content in members:
                        archive.writestr(name, content)

            build(correct)
            verify(package, root)
            for members in (
                correct[:-1],
                [("manifest.json", b"changed"), correct[1]],
                [*correct, ("unexpected", b"extra")],
                [*correct, correct[0]],
            ):
                with self.subTest(members=members), warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    build(members)
                    with self.assertRaises(ValueError):
                        verify(package, root)


class PairedPerformanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_timeout_preserves_failure_and_requires_independent_recovery(self):
        async def observe_recovery(owner, _expected):
            owner.last_update_success = True

        for authorized, recovered in ((False, False), (True, False), (True, True)):
            with (
                self.subTest(authorized=authorized, recovered=recovered),
                tempfile.TemporaryDirectory() as directory,
                patch.dict(
                    os.environ,
                    {
                        "DELTASOL_ACCEPT_PREDECESSOR_INVENTORY_TIMEOUT": str(
                            authorized
                        ).lower()
                    },
                ),
            ):
                evidence = predecessor_timeout_evidence()
                controls = {f"control-{index}": None for index in range(184)}
                snapshot = SimpleNamespace(
                    capabilities={},
                    configuration=controls,
                    controller="controller",
                    changeset=1,
                )
                relay = SimpleNamespace(
                    data=snapshot,
                    last_update_success=False,
                    _configuration_catalog=Mock(),
                    api=SimpleNamespace(
                        parameter_transport_health=Mock(
                            return_value=evidence["transport"]
                        )
                    ),
                )
                runtime = SimpleNamespace(
                    auto_start_task=None,
                    capture_task=None,
                    capture=SimpleNamespace(
                        status="complete",
                        offset=1,
                        catalog=SimpleNamespace(definitions=range(15680)),
                    ),
                )
                entry = SimpleNamespace(entry_id="entry", runtime_data=runtime)
                hass = SimpleNamespace(async_block_till_done=AsyncMock())
                refresh = AsyncMock(
                    side_effect=InventoryRefreshTimeout("deadline", evidence)
                )

                recovery = AsyncMock(
                    side_effect=(
                        observe_recovery
                        if recovered
                        else AssertionError("Native recovery failed")
                    )
                )
                counters = {"grants": 0}
                output = Path(directory) / "performance-cold.json"
                with (
                    patch("qualify_ha.vbus_owner", return_value=relay),
                    patch(
                        "qualify_ha.qualification_fixture_names",
                        return_value=["Schema"],
                    ),
                    patch("qualify_ha.refresh_external_inventory", refresh),
                    patch("qualify_ha.await_native_control_recovery", recovery),
                    patch("qualify_ha.performance_counters", return_value=counters),
                    patch("qualify_ha.operational_ids", return_value=set(controls)),
                    patch.multiple(
                        Peer, writes=0, saves=0, bulk_saves=0, cadence_trace=None
                    ),
                ):
                    if not authorized:
                        with self.assertRaises(InventoryRefreshTimeout):
                            await paired_performance(
                                hass, entry, Path(directory), "cold", 0, counters, 0
                            )
                    elif not recovered:
                        with self.assertRaisesRegex(
                            AssertionError, "Native recovery failed"
                        ):
                            await paired_performance(
                                hass, entry, Path(directory), "cold", 0, counters, 0
                            )
                    else:
                        await paired_performance(
                            hass, entry, Path(directory), "cold", 0, counters, 0
                        )
                refresh.assert_awaited_once_with(relay)
                self.assertEqual(recovery.await_count, int(authorized))
                if authorized:
                    recovery.assert_awaited_once_with(relay, set(controls))
                self.assertEqual(output.exists(), authorized and recovered)
                if output.exists():
                    proof = json.loads(output.read_text(encoding="utf-8"))
                    self.assertEqual(proof["archive_status"], "deadline_exceeded")
                    self.assertEqual(proof["archive_timeout"]["live_controls"], 184)
                    self.assertEqual(proof["post_timeout_recovery"]["controls"], 184)
