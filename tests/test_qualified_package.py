"""Regression for exact source-to-HACS artifact verification."""

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
import unittest
import warnings
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from textwrap import dedent
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from zipfile import ZipFile

from qualify_ha import (
    DEVELOPER_CONTINUATIONS,
    QUALIFICATION_PEER_FIELDS,
    UPGRADE_CONTINUATIONS,
    InventoryRefreshTimeout,
    Peer,
    await_native_control_recovery,
    await_relay_response_fault,
    inventory_refresh_pending,
    paired_performance,
    qualification_peer_state,
    recorder_archive_observations,
    refresh_external_inventory,
    restore_qualification_peer,
    verify_durable_native_inventory,
)
from verify_qualified_package import ROOT, verify, verify_developer_proof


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


class DeveloperAcceptanceTests(unittest.TestCase):
    def test_exact_developer_receipt_rejects_stale_incomplete_or_wrong_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "deltasol.zip"
            package.write_bytes(b"exact tested bytes")
            path = root / "proof.json"
            args = (
                "owner/repo",
                "head",
                "base",
                "tree",
                "59",
                "123",
                "2",
                "full",
                "full_packaged_lifecycle",
            )
            proof = {
                "kind": "developer_acceptance",
                "level": "full_packaged_lifecycle",
                "mode": "full",
                "repository": "owner/repo",
                "head": "head",
                "base": "base",
                "tree": "tree",
                "pr": 59,
                "run_id": 123,
                "attempt": 2,
                "sha256": hashlib.sha256(package.read_bytes()).hexdigest(),
                "archive_comparison": "complete",
            }
            path.write_text(json.dumps(proof), encoding="utf-8")
            verify_developer_proof(package, path, *args)
            for key, wrong in (
                ("kind", "developer_source_only"),
                ("level", "basic_source_regression"),
                ("mode", "existing"),
                ("repository", "another/repo"),
                ("head", "old-head"),
                ("base", "old-base"),
                ("tree", "old-tree"),
                ("pr", 60),
                ("run_id", 122),
                ("attempt", 1),
                ("sha256", "0" * 64),
                ("archive_comparison", "partial"),
            ):
                with self.subTest(key=key):
                    path.write_text(json.dumps({**proof, key: wrong}), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, key):
                        verify_developer_proof(package, path, *args)
            path.write_text(json.dumps(proof), encoding="utf-8")
            package.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "sha256"):
                verify_developer_proof(package, path, *args)


class PipelineOrchestrationTests(unittest.TestCase):
    def test_explicit_code_complete_is_not_a_draft_push_or_description_edit(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github/workflows/publish-validated.yml").read_text(
            encoding="utf-8"
        )
        script = dedent(
            workflow.split(
                "      - name: Select developer phase from explicit PR title transition",
                1,
            )[1]
            .split("        run: |\n", 1)[1]
            .split("      - name:", 1)[0]
        )
        version = json.loads(
            (root / "custom_components/deltasol/manifest.json").read_text()
        )["version"]
        dev = f"dev: DeltaSol {version}"
        release = f"release: DeltaSol {version} TEST"
        target = f"test: DeltaSol {version} ARCHIVE"
        upgrade = f"test: DeltaSol {version} UPGRADE-ARCHIVE"
        existing = f"qualify: DeltaSol {version}"
        repo = "owner/repo"
        cases = (
            ("opened", dev, None, True, repo, "source"),
            ("opened", release, None, True, repo, "source"),
            ("synchronize", release, None, True, repo, "source"),
            ("converted_to_draft", release, None, True, repo, "source"),
            ("edited", release, None, True, repo, "source"),
            ("edited", release, release, True, repo, "source"),
            ("edited", release, dev, True, repo, "full"),
            ("edited", target, dev, True, repo, "archive"),
            ("synchronize", target, None, True, repo, "source"),
            ("edited", upgrade, dev, True, repo, "upgrade_archive"),
            ("synchronize", upgrade, None, True, repo, "source"),
            ("edited", upgrade, None, True, repo, "source"),
            ("edited", upgrade, dev, False, repo, "source"),
            ("edited", upgrade, dev, True, "fork/repo", "source"),
            ("edited", release, dev, False, repo, "source"),
            ("edited", release, dev, True, "fork/repo", "source"),
            ("edited", "release: DeltaSol 0.0.0 TEST", dev, True, repo, "source"),
            ("opened", existing, None, True, repo, "full"),
        )
        with tempfile.TemporaryDirectory() as directory:
            event = Path(directory) / "event.json"
            output = Path(directory) / "output"
            summary = Path(directory) / "summary"
            for action, title, old, draft, head_repo, expected in cases:
                with self.subTest(
                    action=action, title=title, old=old, draft=draft, repo=head_repo
                ):
                    event.write_text(
                        json.dumps(
                            {
                                "action": action,
                                "pull_request": {
                                    "title": title,
                                    "draft": draft,
                                    "head": {
                                        "ref": "work",
                                        "repo": {"full_name": head_repo},
                                    },
                                    "base": {"ref": "dev"},
                                },
                                "changes": {"title": {"from": old}}
                                if old
                                else {"body": {"from": "old"}},
                            }
                        )
                    )
                    output.write_text("")
                    result = subprocess.run(
                        ["bash", "-c", script],
                        cwd=root,
                        check=False,
                        env={
                            **os.environ,
                            "GITHUB_EVENT_PATH": str(event),
                            "GITHUB_REPOSITORY": repo,
                            "GITHUB_OUTPUT": str(output),
                            "GITHUB_STEP_SUMMARY": str(summary),
                        },
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(output.read_text().strip(), f"phase={expected}")
        # A targeted packaged test needs the exact input build, but neither
        # targeted phase can seal acceptance or authorize release.
        package = workflow.split("  qualify-package:\n", 1)[1].split("    runs-on:", 1)[
            0
        ]
        self.assertIn("developer_phase == 'full'", package)
        self.assertIn("developer_phase == 'upgrade_archive'", package)
        # Restoration intent also controls the readiness of automatic/untimed
        # calibration. Reuse its exact packaged developer lane before full
        # acceptance; neither targeted lane may authorize a release.
        communication = workflow.split("  qualify-communication:\n", 1)[1].split(
            "  qualify-lifecycle:", 1
        )[0]
        self.assertIn("developer_phase == 'full'", communication)
        self.assertIn("developer_phase == 'upgrade_archive'", communication)
        self.assertIn("bash tests/qualify_phase.sh communication", communication)
        for job in (
            "qualify-predecessor-performance",
            "qualify-ha",
        ):
            section = workflow.split(f"  {job}:\n", 1)[1].split("    runs-on:", 1)[0]
            self.assertIn("needs.reuse.outputs.developer_phase == 'full'", section)
            self.assertNotIn("developer_phase == 'upgrade_archive'", section)
        lifecycle = workflow.split("  qualify-lifecycle:\n", 1)[1].split(
            "  qualify-predecessor-performance:", 1
        )[0]
        self.assertIn("developer_phase == 'upgrade_archive'", lifecycle)
        # Exact prefix is unchanged, with all downstream lifecycle steps
        # restricted to the explicit full developer acceptance.
        prefix, remainder = lifecycle.split(
            "      - name: Upgrade — native numerical control", 1
        )
        self.assertIn("bash tests/qualify_phase.sh upgrade-native\n", prefix)
        self.assertNotIn("        if: needs.reuse.outputs.developer_phase", prefix)
        downstream = remainder.split("      - name: Stop isolated browser", 1)[0]
        for step in downstream.split("      - name:"):
            self.assertIn("if: needs.reuse.outputs.developer_phase == 'full'", step)
        targeted = workflow.split("      - name: Current HA — exact archive", 1)[
            1
        ].split("      - name:", 1)[0]
        self.assertIn("developer_phase == 'archive'", targeted)
        full_only = workflow.split(
            "      - name: Current HA — persisted archive, arrangement", 1
        )[1].split("      - name:", 1)[0]
        self.assertNotIn("developer_phase == 'archive'", full_only)

    def test_independent_gate_join_reports_all_and_fails_each_missing_lane(self):
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github"
            / "workflows"
            / "publish-validated.yml"
        ).read_text(encoding="utf-8")
        script = dedent(
            workflow.split(
                "      - name: Require every exact qualification gate to pass", 1
            )[1]
            .split("        run: |\n", 1)[1]
            .split("      - uses:", 1)[0]
        )
        gates = (
            "PACKAGE",
            "NATIVE",
            "COMMUNICATION",
            "LIFECYCLE",
            "PREDECESSOR",
            "CANDIDATE",
        )
        with tempfile.TemporaryDirectory() as directory:
            summary = Path(directory) / "summary"
            for failed in (None, *gates):
                with self.subTest(failed=failed):
                    summary.write_text("")
                    env = {
                        **os.environ,
                        **{
                            gate: "failure" if gate == failed else "success"
                            for gate in gates
                        },
                        "NATIVE_REUSED": "false",
                        "GITHUB_STEP_SUMMARY": str(summary),
                    }
                    result = subprocess.run(
                        ["bash", "-c", script],
                        check=False,
                        env=env,
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode, int(failed is not None))
                    for gate in gates:
                        self.assertIn(f"| {gate} |", summary.read_text())
                    if failed:
                        self.assertIn(f"{failed}: failure", result.stdout)

    def test_all_stored_developer_phases_have_bounded_runner_and_failure_evidence(self):
        script = Path(__file__).with_name("qualify_phase.sh")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            docker = root / "docker"
            docker.write_text(
                "#!/bin/bash\n"
                "case $1 in\n"
                "  run) exit ${FAKE_EXIT:-0} ;;\n"
                "  inspect) echo 'HA_CONTAINER_STATE status=exited exit=137 oom=true' ;;\n"
                "  rm) exit 0 ;;\n"
                "  *) exit 88 ;;\n"
                "esac\n"
            )
            docker.chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{root}:{os.environ['PATH']}",
                "RUNNER_TEMP": str(root),
                "GITHUB_WORKSPACE": str(script.resolve().parents[1]),
                "HA_IMAGE": "test-fixture",
            }
            for phase in DEVELOPER_CONTINUATIONS:
                with self.subTest(phase=phase):
                    result = subprocess.run(
                        ["bash", str(script), "developer-run", phase],
                        check=False,
                        env=env,
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(f"HA_PROCESS_RESULT scenario={phase}", result.stdout)
            result = subprocess.run(
                ["bash", str(script), "developer-run", "smoke-arrangement-stored"],
                check=False,
                env={**env, "FAKE_EXIT": "137"},
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 137)
            self.assertIn("HA process failed:", result.stdout)
            self.assertNotIn("deadline reached", result.stdout)
            self.assertIn("oom=true", result.stdout)

    def test_communication_phase_order_and_aggregate_watchdog(self):
        script = Path(__file__).with_name("qualify_phase.sh")
        workflow = (
            script.resolve().parents[1]
            / ".github"
            / "workflows"
            / "publish-validated.yml"
        ).read_text(encoding="utf-8")
        communication = workflow.split("  qualify-communication:\n", 1)[1].split(
            "  qualify-lifecycle:", 1
        )[0]
        job_budget = int(re.search(r"timeout-minutes: (\d+)", communication)[1]) * 60
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            docker = root / "docker"
            docker.write_text(
                "#!/bin/bash\ncase $1 in run|rm) exit 0 ;; *) exit 88 ;; esac\n"
            )
            docker.chmod(0o755)
            package_root = root / "deltasol-qualification"
            package_root.mkdir()
            with ZipFile(package_root / "deltasol.zip", "w") as archive:
                archive.writestr("manifest.json", b"candidate")
            env = {
                **os.environ,
                "PATH": f"{root}:{os.environ['PATH']}",
                "RUNNER_TEMP": str(root),
                "GITHUB_WORKSPACE": str(script.resolve().parents[1]),
                "HA_IMAGE": "test-fixture",
            }
            result = subprocess.run(
                ["bash", str(script), "communication"],
                check=False,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            measurements = re.findall(
                r"HA_PROCESS_RESULT scenario=(\S+) elapsed=\d+s budget=(\d+)s exit=0",
                result.stdout,
            )
            self.assertEqual(
                measurements,
                [
                    ("smoke-restoration-prepare", "360"),
                    ("smoke-restoration-stored", "180"),
                    ("smoke-communication-prepare", "180"),
                    ("smoke-communication", "900"),
                ],
            )
            self.assertGreaterEqual(
                job_budget,
                sum(int(budget) for _, budget in measurements) + 15 * 4 + 300,
            )

    def test_exact_packaged_lifecycle_phase_order_and_aggregate_watchdog(self):
        script = Path(__file__).with_name("qualify_phase.sh")
        workflow = (
            script.resolve().parents[1]
            / ".github"
            / "workflows"
            / "publish-validated.yml"
        ).read_text(encoding="utf-8")
        lifecycle = workflow.split("  qualify-lifecycle:\n", 1)[1].split(
            "  qualify-predecessor-performance:", 1
        )[0]
        phases = ("baseline", "upgrade", *UPGRADE_CONTINUATIONS, "restart", "rollback")
        self.assertEqual(
            tuple(re.findall(r"run: bash tests/qualify_phase.sh (\S+)", lifecycle)),
            ("prepare", *phases),
        )
        self.assertIn("for phase in " + " ".join(phases) + "; do", lifecycle)
        job_budget = int(re.search(r"timeout-minutes: (\d+)", lifecycle)[1]) * 60
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            docker = root / "docker"
            docker.write_text(
                "#!/bin/bash\ncase $1 in run|rm) exit 0 ;; *) exit 88 ;; esac\n"
            )
            docker.chmod(0o755)
            package_root = root / "deltasol-qualification"
            (package_root / "rollback").mkdir(parents=True)
            for relative, content in (
                ("deltasol.zip", b"candidate"),
                ("rollback/deltasol.zip", b"predecessor"),
            ):
                with ZipFile(package_root / relative, "w") as archive:
                    archive.writestr("manifest.json", content)
            env = {
                **os.environ,
                "PATH": f"{root}:{os.environ['PATH']}",
                "RUNNER_TEMP": str(root),
                "GITHUB_WORKSPACE": str(script.resolve().parents[1]),
                "HA_IMAGE": "test-fixture",
            }
            total_budget = 0
            installed = package_root / "config/custom_components/deltasol/manifest.json"
            for phase in phases:
                with self.subTest(phase=phase):
                    result = subprocess.run(
                        ["bash", str(script), phase],
                        check=False,
                        env=env,
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    measurement = re.search(
                        rf"HA_PROCESS_RESULT scenario={phase} elapsed=\d+s budget=(\d+)s exit=0",
                        result.stdout,
                    )
                    self.assertIsNotNone(measurement, result.stdout)
                    total_budget += int(measurement[1])
                    self.assertEqual(
                        installed.read_bytes(),
                        b"predecessor"
                        if phase in ("baseline", "rollback")
                        else b"candidate",
                    )
            # No outer job deadline may preempt the sum of its explicit
            # process envelopes, termination grace, and preparation/cleanup.
            self.assertGreaterEqual(job_budget, total_budget + 15 * len(phases) + 300)

    def test_checkpoint_requires_actual_durable_native_cohort(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            storage = root / ".storage"
            storage.mkdir()
            boundary = {
                "entry_id": "entry",
                "cohort": ["isolated-gateway_7112_Test_configuration"],
            }
            path = storage / "deltasol.entry.discovery"
            data = {
                "data": {
                    "native_observations": {
                        "controller": ["00", 0x7112, "changeset", "isolated-gateway"],
                        "inventory": {"settings": [{"name": "Test"}]},
                    }
                }
            }
            path.write_text(json.dumps(data))
            verify_durable_native_inventory(root, boundary)
            data["data"]["native_observations"]["inventory"]["settings"] = []
            path.write_text(json.dumps(data))
            with self.assertRaises(AssertionError):
                verify_durable_native_inventory(root, boundary)


class RelayFaultJourneyTests(unittest.IsolatedAsyncioTestCase):
    async def test_recovery_requires_exact_live_binding_not_historical_capability(self):
        capability = object()
        relay = SimpleNamespace(
            last_update_success=True,
            _pending_relay_recovery=set(),
            _pending_names={"unrelated"},
            _pending_weekly_owners=set(),
            data=SimpleNamespace(
                capabilities={"expected": capability}, configuration={}
            ),
            command_binding=Mock(return_value=None),
        )

        async def recover(_delay):
            relay.command_binding.return_value = capability

        with patch(
            "qualify_ha.asyncio.sleep", new=AsyncMock(side_effect=recover)
        ) as wait:
            await await_native_control_recovery(relay, {"expected"})
        wait.assert_awaited_once()
        self.assertEqual(relay._pending_names, {"unrelated"})

        with patch("qualify_ha.asyncio.sleep", new=AsyncMock()) as wait:
            await await_native_control_recovery(relay, {"expected"})
        wait.assert_not_awaited()

    async def test_unrelated_refresh_does_not_count_as_fault_consumption(self):
        health = {"read_resync_successes": 4}
        relay = SimpleNamespace(
            api=SimpleNamespace(parameter_transport_health=lambda: health),
            async_refresh=AsyncMock(),
        )

        async def autonomous_target(_delay):
            self.assertTrue(Peer.silence_relay_response)
            Peer.silence_relay_response = False
            health["read_resync_successes"] += 1

        with (
            patch.object(Peer, "silence_relay_response", False),
            patch("qualify_ha.make_relay_observations_due") as due,
            patch("qualify_ha.asyncio.sleep", side_effect=autonomous_target),
            patch(
                "qualify_ha.await_native_control_recovery", new_callable=AsyncMock
            ) as recovered,
        ):
            await await_relay_response_fault(
                relay, "silence_relay_response", expected_resync=5
            )
            due.assert_called_once_with(relay)
            relay.async_refresh.assert_awaited_once()
            recovered.assert_awaited_once_with(relay)
            self.assertFalse(Peer.silence_relay_response)


class InventoryContinuationTests(unittest.IsolatedAsyncioTestCase):
    """Developer orchestration checks; the native HA journey is still required."""

    def owner(self):
        data = SimpleNamespace(
            inventory_cursor=None,
            inventory_pending=None,
            selector_coverage={"pending": 0},
            cached_selectors=set(),
            hardware_pending=False,
            configuration={"control": object()},
        )
        return SimpleNamespace(
            data=data,
            api=SimpleNamespace(
                parameter_transport_health=Mock(return_value={}),
                parameter_cooldown_remaining=Mock(return_value=0),
                parameter_load_wait=Mock(return_value=0),
            ),
            last_update_success=True,
            _last_full_attempt=1,
            _control_recovery=False,
            _pending_relay_recovery=set(),
            _pending_names=set(),
            _pending_weekly_owners=set(),
            async_refresh=AsyncMock(),
            invalidate_inventory_refresh=Mock(),
        )

    async def test_converged_continuation_does_not_invalidate_or_require_new_grant(
        self,
    ):
        relay = self.owner()
        await refresh_external_inventory(relay, continue_inventory=True)
        relay.invalidate_inventory_refresh.assert_not_called()
        relay.async_refresh.assert_awaited_once()

    async def test_continuation_drains_each_outstanding_inventory_and_control_cohort(
        self,
    ):
        for scope, field, pending in (
            ("data", "inventory_cursor", "next"),
            ("data", "inventory_pending", ({"property"}, None)),
            ("data", "selector_coverage", {"pending": 1}),
            ("data", "cached_selectors", {"selector"}),
            ("data", "hardware_pending", True),
            ("owner", "_last_full_attempt", None),
            ("owner", "_control_recovery", True),
            ("owner", "_pending_relay_recovery", {"relay"}),
            ("owner", "_pending_names", {"property"}),
            ("owner", "_pending_weekly_owners", {"weekly"}),
        ):
            with self.subTest(field=field):
                relay = self.owner()
                target = relay.data if scope == "data" else relay
                settled = getattr(target, field)
                setattr(target, field, pending)

                async def autonomous_continuation(
                    _delay, target=target, field=field, settled=settled, relay=relay
                ):
                    self.assertEqual(relay.async_refresh.await_count, 1)
                    setattr(target, field, settled)
                    Peer.sessions += 1

                with (
                    patch.object(Peer, "sessions", 0),
                    patch(
                        "qualify_ha.asyncio.sleep",
                        new_callable=AsyncMock,
                        side_effect=autonomous_continuation,
                    ),
                ):
                    await refresh_external_inventory(relay, continue_inventory=True)
                    self.assertEqual(Peer.sessions, 1)
                relay.invalidate_inventory_refresh.assert_not_called()
                relay.async_refresh.assert_awaited_once()

    async def test_continuation_obeys_live_structural_boundary(self):
        relay = self.owner()
        # Every visible cursor/coverage field is settled, but the native
        # planner still owes dated structural renewal for this exact cycle.
        relay._hardware_refresh_after = object()
        relay.data.inventory_rotation_pending = Mock(side_effect=[True, False])
        with patch("qualify_ha.asyncio.sleep", new_callable=AsyncMock):
            await refresh_external_inventory(relay, continue_inventory=True)
        relay.async_refresh.assert_awaited_once()
        relay.data.inventory_rotation_pending.assert_called_with(
            relay._hardware_refresh_after
        )
        relay.invalidate_inventory_refresh.assert_not_called()
        # A later HTTP route transition can interrupt another cycle.
        # The same predicate must detect the new debt without a forced scan.
        relay.data.inventory_rotation_pending = Mock(return_value=True)
        self.assertTrue(inventory_refresh_pending(relay, include_controls=True))

    async def test_explicit_full_inventory_still_invalidates_and_requires_wire(self):
        relay = self.owner()
        with self.assertRaisesRegex(AssertionError, "real VBus inventory observation"):
            await refresh_external_inventory(relay)
        relay.invalidate_inventory_refresh.assert_called_once()
        relay.async_refresh.assert_awaited_once()

    async def test_scoped_refresh_cannot_be_mislabeled_as_continuation(self):
        relay = self.owner()
        with self.assertRaises(AssertionError):
            await refresh_external_inventory(relay, 10, continue_inventory=True)
        relay.async_refresh.assert_not_awaited()
        relay.invalidate_inventory_refresh.assert_not_called()

    async def test_continuation_rejects_failed_refresh(self):
        relay = self.owner()
        relay.last_update_success = False
        with self.assertRaises(AssertionError):
            await refresh_external_inventory(relay, continue_inventory=True)
        relay.invalidate_inventory_refresh.assert_not_called()


class PackageProofTests(unittest.TestCase):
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
    async def test_complete_archive_is_required_even_with_old_waiver_environment(self):
        for timeout in (False, True):
            with (
                self.subTest(timeout=timeout),
                tempfile.TemporaryDirectory() as directory,
                patch.dict(
                    os.environ,
                    {"DELTASOL_ACCEPT_PREDECESSOR_INVENTORY_TIMEOUT": "true"},
                ),
            ):
                evidence = predecessor_timeout_evidence()
                controls = {f"control-{index}": None for index in range(184)}
                relay = SimpleNamespace(
                    data=SimpleNamespace(capabilities={}, configuration=controls),
                    last_update_success=True,
                    _configuration_catalog=Mock(),
                    _lock=asyncio.Lock(),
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
                registry = Mock()
                observations = {"status": "measured", "state_rows": 1}
                recorder = AsyncMock(return_value=observations)
                refresh = AsyncMock(
                    side_effect=InventoryRefreshTimeout("deadline", evidence)
                    if timeout
                    else None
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
                    patch("qualify_ha.native_archive_recorder", recorder),
                    patch(
                        "qualify_ha.await_native_control_recovery", AsyncMock()
                    ) as recovery,
                    patch("qualify_ha.performance_counters", return_value=counters),
                    patch("qualify_ha.operational_ids", return_value=set(controls)),
                    patch.multiple(
                        Peer, writes=0, saves=0, bulk_saves=0, cadence_trace=None
                    ),
                ):
                    if timeout:
                        with self.assertRaises(InventoryRefreshTimeout) as raised:
                            await paired_performance(
                                hass,
                                entry,
                                Path(directory),
                                "cold",
                                0,
                                counters,
                                0,
                                registry=registry,
                            )
                        self.assertEqual(raised.exception.args[1], evidence)
                    else:
                        await paired_performance(
                            hass,
                            entry,
                            Path(directory),
                            "cold",
                            0,
                            counters,
                            0,
                            registry=registry,
                        )
                    recovery.assert_not_awaited()
                    self.assertIsNone(Peer.cadence_trace)
                refresh.assert_awaited_once_with(relay)
                self.assertEqual(output.exists(), not timeout)
                if timeout:
                    recorder.assert_not_awaited()
                else:
                    recorder.assert_awaited_once()
                    args = recorder.await_args.args
                    self.assertEqual(args[:4], (hass, entry, registry, Path(directory)))
                    self.assertLessEqual(args[4], args[5])
                if output.exists():
                    proof = json.loads(output.read_text(encoding="utf-8"))
                    self.assertEqual(proof["archive_status"], "complete")
                    self.assertEqual(len(proof["controls"]), 184)
                    self.assertEqual(proof["archive_recorder"], observations)


class RecorderArchiveTests(unittest.TestCase):
    def test_scoped_rows_and_linked_attribute_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "recorder.db"
            payload = '{"note":"é"}'
            with closing(sqlite3.connect(path)) as db:
                db.executescript(
                    """
                    CREATE TABLE states_meta (metadata_id INTEGER, entity_id TEXT);
                    CREATE TABLE state_attributes (attributes_id INTEGER,
                                                   shared_attrs TEXT);
                    CREATE TABLE states (metadata_id INTEGER, attributes_id INTEGER,
                                         last_updated_ts REAL);
                    INSERT INTO states_meta VALUES (1, 'sensor.resol'),
                                                   (2, 'sensor.other'),
                                                   (3, 'sensor.resol_second');
                    INSERT INTO states VALUES (1, 10, 1), (1, 10, 2), (1, NULL, 3),
                                              (1, 10, 4), (2, 10, 2),
                                              (3, 10, 2), (3, 11, 2);
                    """
                )
                db.execute("INSERT INTO state_attributes VALUES (10, ?)", (payload,))
                db.execute("INSERT INTO state_attributes VALUES (11, ?)", ("{}",))
                db.commit()
            observed = recorder_archive_observations(
                path, {"sensor.resol", "sensor.resol_second", "sensor.unrecorded"}, 1, 3
            )
            self.assertEqual(
                observed,
                {
                    "status": "measured",
                    "registered_entities": 3,
                    "state_rows": 5,
                    "linked_attribute_bytes": 3 * len(payload.encode()) + 2,
                    "distinct_attribute_ids": 2,
                    "unique_attribute_payload_bytes": len(payload.encode()) + 2,
                    "entities": {
                        "sensor.resol": {
                            "state_rows": 3,
                            "distinct_attribute_ids": 1,
                            "linked_attribute_bytes": 2 * len(payload.encode()),
                            "unique_attribute_payload_bytes": len(payload.encode()),
                        },
                        "sensor.resol_second": {
                            "state_rows": 2,
                            "distinct_attribute_ids": 2,
                            "linked_attribute_bytes": len(payload.encode()) + 2,
                            "unique_attribute_payload_bytes": len(payload.encode()) + 2,
                        },
                    },
                    "diagnostic_keys": {},
                },
            )
            # Count actual persisted keys only on the requested entity and
            # time window, including rows with no attributes.
            diagnostics = recorder_archive_observations(
                path,
                {"sensor.resol", "sensor.resol_second"},
                1,
                3,
                {
                    "sensor.resol": "note",
                    "sensor.resol_second": "hardware_discovery",
                },
            )["diagnostic_keys"]
            self.assertEqual(
                diagnostics,
                {
                    "note": {"state_rows": 3, "rows_with_excluded_key": 2},
                    "hardware_discovery": {
                        "state_rows": 2,
                        "rows_with_excluded_key": 0,
                    },
                },
            )

    def test_missing_database_and_schema_are_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "recorder.db"
            self.assertEqual(
                recorder_archive_observations(path, set(), 1, 2),
                {"status": "unavailable", "reason": "sqlite_database_missing"},
            )
            with closing(sqlite3.connect(path)):
                pass
            self.assertEqual(
                recorder_archive_observations(path, set(), 1, 2),
                {"status": "unavailable", "reason": "OperationalError"},
            )
