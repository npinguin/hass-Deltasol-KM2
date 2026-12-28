"""Grant-boundary contract tests using the actual transport receipt producer."""

import ast
import asyncio
import importlib
import importlib.util
import itertools
import sys
import types
import unittest
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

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
        physical_identity=None,
        members=None,
        complete=True,
    ):
        if identity is None and self.cycle.shared_wait is not None:
            identity = "shared-test-plan"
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
                plan_identity=(
                    physical_identity if physical_identity is not None else identity,
                    self.transport._cost_context(),
                ),
            )
        recorded_identity = (
            physical_identity if physical_identity is not None else identity
        )
        if recorded_identity is not None:
            recent = list(self.transport._health["recent_sessions"])
            expected = frozenset({"test-member"})
            completed = expected if complete else frozenset()
            recent[-1] = {
                **recent[-1],
                "semantic_completion": protocol.GrantCompletion(
                    recorded_identity, expected, completed
                ).receipt(),
            }
            self.transport._health = {
                **self.transport._health,
                "recent_sessions": tuple(recent),
            }
        after = self.transport.transport_health()
        if members is None:
            wait = self.cycle.shared_wait
            members = wait[1] if wait is not None and wait[0] == kind else ()
        served = self.cycle.observe(kind, before, after, identity, members=members)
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
        for _ in range(16):
            selected = self.cycle.choose(kinds)
            services.append(selected)
            self.assertTrue(self.receipt(selected)[0])
            cursor = self.cycle.phase, self.cycle.positions
            self.assertTrue(self.receipt(None)[0])  # hard operation
            self.assertEqual(cursor, (self.cycle.phase, self.cycle.positions))
        self.assertEqual(set(services), kinds)
        self.assertEqual(
            services[:4], ["operating", "measurement", "static", "promoted_measurement"]
        )

    def test_shared_wait_revalidates_exact_candidate_without_changing_phase(self):
        self.cycle.defer_shared("measurement", {"original"})
        eligible = {"operating", "measurement", "static"}
        self.assertIsNone(self.cycle.choose(eligible))
        self.assertEqual(
            self.cycle.choose(eligible, current_wait=lambda _: {"original"}),
            "measurement",
        )
        self.assertIsNone(self.cycle.projection({}, [(1, 2)], 1, 0.2, (), 0, 0))
        self.assertTrue(self.receipt(None)[0])
        self.assertEqual(
            self.cycle.shared_wait, ("measurement", frozenset({"original"}))
        )
        self.assertFalse(self.receipt("measurement", error=vbus.VBusError("fault"))[0])
        self.assertEqual(
            self.cycle.shared_wait, ("measurement", frozenset({"original"}))
        )
        self.assertEqual(
            self.cycle.choose(
                {"operating", "static"}, current_wait=lambda _: {"replacement"}
            ),
            "operating",
        )
        self.assertIsNone(self.cycle.shared_wait)
        self.cycle.defer_shared("measurement", {"replacement"})
        self.assertTrue(self.receipt("measurement")[0])
        self.assertIsNone(self.cycle.shared_wait)

    def test_new_member_cannot_inherit_an_older_shared_opportunity(self):
        self.cycle.defer_shared("measurement", {"older", "also-older"})
        self.cycle.defer_shared("measurement", {"also-older", "later"})
        self.assertEqual(
            self.cycle.choose(
                {"operating", "measurement"}, current_wait=lambda _: {"also-older"}
            ),
            "measurement",
        )
        self.assertEqual(
            self.cycle.choose(
                {"operating", "measurement"}, current_wait=lambda _: {"later"}
            ),
            "operating",
        )

    def test_shared_wait_is_consumed_only_by_its_correlated_member(self):
        self.cycle.defer_shared("measurement", {"owed"})
        self.assertTrue(self.receipt("operating", members={"other"})[0])
        self.assertEqual(self.cycle.shared_wait, ("measurement", frozenset({"owed"})))
        self.assertTrue(self.receipt("measurement", members={"new"})[0])
        self.assertEqual(self.cycle.shared_wait, ("measurement", frozenset({"owed"})))
        self.assertFalse(
            self.receipt(
                "measurement",
                identity="expected-plan",
                physical_identity="other-plan",
                members={"owed"},
            )[0]
        )
        self.assertEqual(self.cycle.shared_wait, ("measurement", frozenset({"owed"})))
        self.assertTrue(self.receipt("measurement", members={"owed"})[0])
        self.assertIsNone(self.cycle.shared_wait)

    def test_projection_revalidates_shared_wait_without_mutating_live_cursor(self):
        self.cycle.defer_shared("measurement", {"original"})

        def waiting(_):
            return {"original"}

        def invalid(_):
            return set()

        requests = {"measurement": [(1, 1)]}
        self.assertEqual(
            self.cycle.preview({"operating", "measurement"}, current_wait=waiting),
            "measurement",
        )
        self.assertEqual(
            self.cycle.projection(
                requests,
                [(1, 1)],
                1,
                None,
                (),
                0,
                0,
                target_members=({"relay"},),
                current_wait=waiting,
            ),
            {"relay": (3, 3)},
        )
        self.assertEqual(
            self.cycle.projection(
                requests,
                [(1, 1)],
                1,
                None,
                (),
                0,
                0,
                target_members=({"relay"},),
                current_wait=invalid,
            ),
            {"relay": (1, 1)},
        )
        self.assertEqual(
            self.cycle.shared_wait, ("measurement", frozenset({"original"}))
        )
        self.assertEqual(self.cycle.phase, 0)
        self.assertIsNone(
            self.cycle.projection(
                requests,
                [(1, 1)],
                1,
                None,
                (),
                0,
                0,
                mandatory=((1, 1),),
                current_wait=waiting,
            )
        )

    def test_shared_budget_wait_reports_the_actual_candidate(self):
        async def exercise():
            api = types.SimpleNamespace(
                parameter_load_wait=Mock(return_value=4),
                parameter_candidate_cost=Mock(return_value=8),
            )
            callback = Mock()
            async with parameters.parameter_read_slot(
                asyncio.Lock(),
                api,
                budgeted=True,
                defer_budget=True,
                plan_identity=lambda: "physical",
                admission=lambda _: True,
                shared_wait=callback,
            ) as admitted:
                self.assertFalse(admitted)
            callback.assert_called_once_with("physical")
            api.parameter_candidate_cost.assert_called_once_with("physical")

            callback.reset_mock()
            async with parameters.parameter_read_slot(
                asyncio.Lock(),
                api,
                budgeted=True,
                defer_budget=True,
                plan_identity=lambda: "physical",
                admission=lambda _: False,
                shared_wait=callback,
            ) as admitted:
                self.assertFalse(admitted)
            callback.assert_not_called()

        asyncio.run(exercise())

    def test_coordinator_revalidates_measurement_generation_after_wait(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "_measurement_member_identities",
            "_protected_measurement_plans",
            "_measurement_wait_identity",
            "_ordinary_kind",
            "_ordinary_plan_identity",
            "_ordinary_wait_members",
            "bounded_measurement_plan",
            "measurement_plan_identity",
        }
        nodes = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef) and node.name in names
        ]
        namespace = {
            "plan_identity": protocol.plan_identity,
            "transport_requires_control_recovery": protocol.transport_requires_control_recovery,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        snapshot = types.SimpleNamespace(controller="controller", changeset=1)
        telemetry = types.SimpleNamespace(
            last_update_success=True,
            data={},
            telemetry_observations={"sensor": ("value", 1), "other": ("value", 1)},
        )
        plans = {
            "sensor": ("temperature", (("name", 1),)),
            "other": ("temperature", (("other", 2),)),
        }
        owner = types.SimpleNamespace(
            data=snapshot,
            telemetry=telemetry,
            api=types.SimpleNamespace(parameter_transport_health=Mock(return_value={})),
            has_priority_control_work=Mock(return_value=False),
            _configuration_catalog=Mock(return_value=None),
            _measurement_retries={},
            _measurement_first_due={},
            _due_measurement_plans=Mock(return_value=(None, plans, None)),
            _promoted_measurements=Mock(return_value=set()),
            _grant_cycle=self.cycle,
        )
        owner._measurement_wait_identity = types.MethodType(
            namespace["_measurement_wait_identity"], owner
        )
        for name in ("_measurement_member_identities", "_protected_measurement_plans"):
            setattr(owner, name, types.MethodType(namespace[name], owner))
        owner._ordinary_plan_identity = types.MethodType(
            namespace["_ordinary_plan_identity"], owner
        )
        owner._ordinary_wait_members = types.MethodType(
            namespace["_ordinary_wait_members"], owner
        )
        physical, generation, _ = owner._measurement_wait_identity(
            snapshot, "measurement"
        )
        self.assertIsNotNone(physical)
        self.cycle.defer_shared("measurement", generation)
        requests = {"operating": None, "measurement": None, "static": None}
        choose = namespace["_ordinary_kind"]
        self.assertEqual(choose(owner, snapshot, requests=requests), "measurement")
        telemetry.telemetry_observations["sensor"] = ("new observation", 2)
        plans.pop("sensor")
        self.assertEqual(choose(owner, snapshot, requests=requests), "measurement")
        plans.pop("other")
        self.assertEqual(choose(owner, snapshot, requests=requests), "operating")
        self.assertIsNone(self.cycle.shared_wait)

    def test_measurement_shared_wait_limits_the_next_plan_to_protected_members(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "_measurement_member_identities",
            "_protected_measurement_plans",
            "_measurement_wait_identity",
            "bounded_measurement_plan",
            "measurement_plan_identity",
        }
        nodes = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef) and node.name in names
        ]
        namespace = {"plan_identity": protocol.plan_identity}
        exec(  # noqa: S102
            compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        snapshot = types.SimpleNamespace(controller="controller", changeset=1)
        telemetry = types.SimpleNamespace(
            last_update_success=True,
            data={},
            telemetry_observations={"owed": 1, "new": 1},
        )
        owed = ("temperature", (("owed", 1),))
        new = ("temperature", (("new", 2),))
        plans = {"owed": owed}
        owner = types.SimpleNamespace(
            data=snapshot,
            telemetry=telemetry,
            _configuration_catalog=Mock(return_value=None),
            _measurement_retries={},
            _measurement_first_due={},
            _due_measurement_plans=Mock(
                side_effect=lambda *_, **__: (None, plans, None)
            ),
            _promoted_measurements=Mock(side_effect=lambda missing, **_: set(missing)),
            _grant_cycle=self.cycle,
        )
        for name in (
            "_measurement_member_identities",
            "_protected_measurement_plans",
            "_measurement_wait_identity",
        ):
            setattr(owner, name, types.MethodType(namespace[name], owner))
        _, selected, _ = owner._measurement_wait_identity(
            snapshot, "promoted_measurement"
        )
        self.cycle.defer_shared("promoted_measurement", selected)
        plans = {"new": new, "owed": owed}
        physical, current, eligible = owner._measurement_wait_identity(
            snapshot, "promoted_measurement"
        )
        self.assertEqual(current, selected)
        self.assertEqual(len(eligible), 2)
        self.assertEqual(
            physical,
            namespace["measurement_plan_identity"](
                "controller", 1, None, {"owed": owed}, False
            ),
        )
        telemetry.telemetry_observations["owed"] = 2
        _, current, _ = owner._measurement_wait_identity(
            snapshot, "promoted_measurement"
        )
        self.assertFalse(current & selected)

    def test_waiting_measurement_reaches_independent_tcp_peer(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "_async_read_ordinary",
            "_async_refresh_missing_measurements",
            "_measurement_member_identities",
            "_protected_measurement_plans",
            "_measurement_wait_identity",
            "_ordinary_kind",
            "_ordinary_plan_identity",
            "_ordinary_wait_members",
            "bounded_measurement_plan",
            "measurement_plan_identity",
        }
        nodes = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in names
        ]
        namespace = {
            "asyncio": asyncio,
            "partial": partial,
            "parameter_read_slot": parameters.parameter_read_slot,
            "plan_identity": protocol.plan_identity,
            "GrantCompletion": protocol.GrantCompletion,
            "GrantNotReady": protocol.GrantNotReady,
            "VBusError": vbus.VBusError,
            "VBusTransientError": vbus.VBusTransientError,
            "transport_requires_control_recovery": protocol.transport_requires_control_recovery,
            "find_profile": lambda inventory: (None, inventory),
            "telemetry_read_guards": lambda _: {},
            "telemetry_read_observation": lambda *_: "decoded",
        }
        exec(  # noqa: S102
            compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        spec = importlib.util.spec_from_file_location(
            "_grant_protocol_budget_peer", Path(__file__).with_name("qualify_ha.py")
        )
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        with fixture.VBusServer(("127.0.0.1", 0), fixture.VBusHandler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            transport = parameters.RelayParameters(
                "127.0.0.1", "local-test", maximum_load=20
            )
            transport.bind_grant_owner(self.coordinator)
            try:
                with patch.object(vbus, "VBUS_PORT", server.server_address[1]):
                    asyncio.run(
                        self._exercise_waiting_peer(namespace, fixture, transport)
                    )
            finally:
                transport.close()
                server.shutdown()
                thread.join(2)

    def test_discovery_wait_revalidates_exact_remaining_setting(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        nodes = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "_discovery_member_identities",
                "_discovery_wait_identity",
                "_protected_discovery_scope",
                "_ordinary_kind",
                "_ordinary_plan_identity",
                "_ordinary_wait_members",
            )
        ]
        namespace = {
            "plan_identity": protocol.plan_identity,
            "replace": replace,
            "transport_requires_control_recovery": protocol.transport_requires_control_recovery,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        first = types.SimpleNamespace(name="first", observation_contract="a")
        second = types.SimpleNamespace(name="second", observation_contract="b")

        def capability(setting):
            return types.SimpleNamespace(
                setting=setting,
                controller="controller",
                device="device",
                owners=(),
                active_owners=(),
                program_reference=None,
                reference_context=None,
                assignment_observations=(),
            )

        settings = {"first": capability(first), "second": capability(second)}
        snapshot = types.SimpleNamespace(
            controller="controller",
            changeset=1,
            known_settings=settings,
            configuration=settings,
            retained_settings={},
            observation_times={"first": 1, "second": 1},
        )
        scope = types.SimpleNamespace(
            names={"first", "second"}, relays=False, relay_members=frozenset()
        )
        requests = {"static": scope}
        api = types.SimpleNamespace(
            parameter_transport_health=Mock(return_value={}),
            planned_relay_discovery_grants=Mock(
                side_effect=lambda *_, scope, **__: [
                    ("physical", tuple(settings[name].setting for name in scope.names))
                ]
            ),
        )
        owner = types.SimpleNamespace(
            data=snapshot,
            telemetry=types.SimpleNamespace(data={}, last_update_success=True),
            api=api,
            has_priority_control_work=Mock(return_value=False),
            _configuration_catalog=Mock(return_value=None),
            _configuration_hints=Mock(return_value={}),
            _grant_cycle=self.cycle,
        )
        owner._discovery_wait_identity = types.MethodType(
            namespace["_discovery_wait_identity"], owner
        )
        owner._discovery_member_identities = types.MethodType(
            namespace["_discovery_member_identities"], owner
        )
        owner._protected_discovery_scope = types.MethodType(
            namespace["_protected_discovery_scope"], owner
        )
        owner._ordinary_plan_identity = types.MethodType(
            namespace["_ordinary_plan_identity"], owner
        )
        owner._ordinary_wait_members = types.MethodType(
            namespace["_ordinary_wait_members"], owner
        )
        physical, selected, _ = owner._discovery_wait_identity(
            snapshot, "static", requests
        )
        self.assertEqual(physical, "physical")
        self.cycle.defer_shared("static", selected)
        requests["operating"] = None
        choose = namespace["_ordinary_kind"]
        self.assertEqual(choose(owner, snapshot, requests=requests), "static")
        scope.names.remove("first")
        self.assertEqual(choose(owner, snapshot, requests=requests), "static")
        scope.names.clear()
        self.assertEqual(choose(owner, snapshot, requests=requests), "operating")

    def test_discovery_shared_wait_limits_the_next_plan_to_protected_members(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "_discovery_member_identities",
            "_discovery_wait_identity",
            "_protected_discovery_scope",
        }
        nodes = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef) and node.name in names
        ]
        namespace = {"plan_identity": protocol.plan_identity, "replace": replace}
        exec(  # noqa: S102
            compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"),
            namespace,
        )

        def capability(name):
            return types.SimpleNamespace(
                setting=types.SimpleNamespace(name=name, observation_contract=name),
                controller="controller",
                device="device",
                owners=(),
                active_owners=(),
                program_reference=None,
                reference_context=None,
                assignment_observations=(),
            )

        settings = {name: capability(name) for name in ("owed", "new")}
        snapshot = types.SimpleNamespace(
            controller="controller",
            changeset=1,
            known_settings=settings,
            configuration=settings,
            retained_settings={},
            observation_times={"owed": 1, "new": 1},
        )
        owner = types.SimpleNamespace(
            data=snapshot,
            telemetry=types.SimpleNamespace(data={}, last_update_success=True),
            api=types.SimpleNamespace(
                planned_relay_discovery_grants=Mock(
                    side_effect=lambda *_, scope, **__: [
                        ("physical", (settings[min(scope.names)].setting,))
                    ]
                )
            ),
            _configuration_catalog=Mock(return_value=None),
            _configuration_hints=Mock(return_value={}),
            _grant_cycle=self.cycle,
        )
        for name in names:
            setattr(owner, name, types.MethodType(namespace[name], owner))
        first = parameters.RefreshScope(names=frozenset({"owed"}), routine=True)
        _, selected, _ = owner._discovery_wait_identity(
            snapshot, "static", {"static": first}
        )
        self.cycle.defer_shared("static", selected)
        expanded = replace(first, names=frozenset({"owed", "new"}))
        unprotected = owner._discovery_wait_identity(
            snapshot, "static", {"static": expanded}
        )
        self.assertFalse(selected & unprotected[1])
        protected = owner._protected_discovery_scope(snapshot, "static", expanded)
        self.assertEqual(protected.names, {"owed"})
        replanned = owner._discovery_wait_identity(
            snapshot, "static", {"static": protected}
        )
        self.assertEqual(replanned[1], selected)
        snapshot.observation_times["owed"] = 2
        self.assertEqual(
            owner._protected_discovery_scope(snapshot, "static", expanded), expanded
        )

    def test_calibration_wait_revalidates_the_owner_generation(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        nodes = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "_calibration_wait_identity",
                "_ordinary_kind",
                "_ordinary_plan_identity",
                "_ordinary_wait_members",
            )
        ]
        namespace = {
            "datetime": datetime,
            "UTC": UTC,
            "plan_identity": protocol.plan_identity,
            "transport_requires_control_recovery": protocol.transport_requires_control_recovery,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        snapshot = types.SimpleNamespace(controller="controller", changeset=1)
        test = types.SimpleNamespace(
            due=Mock(return_value=True),
            peek_plan=Mock(return_value={"name": 1}),
            peek_probe_candidate=Mock(return_value=0.5),
            probe_candidate=Mock(),
            request_generation=1,
            started_at=None,
            active_profile_context=None,
            recovery_at=None,
            samples=[],
        )
        owner = types.SimpleNamespace(
            data=snapshot,
            telemetry=types.SimpleNamespace(
                last_update_success=True, observed_inventory={}
            ),
            runtime=types.SimpleNamespace(performance_test=test),
            api=types.SimpleNamespace(
                parameter_transport_health=Mock(return_value={}),
                parameter_timing=Mock(
                    return_value={
                        "minimum_cooldown_seconds": 0,
                        "default_idle_seconds": 10,
                    }
                ),
            ),
            has_priority_control_work=Mock(return_value=False),
            _calibration_block_reason=Mock(return_value=None),
            _grant_cycle=self.cycle,
        )
        owner._calibration_wait_identity = types.MethodType(
            namespace["_calibration_wait_identity"], owner
        )
        owner._ordinary_plan_identity = types.MethodType(
            namespace["_ordinary_plan_identity"], owner
        )
        owner._ordinary_wait_members = types.MethodType(
            namespace["_ordinary_wait_members"], owner
        )
        physical, members, _ = owner._calibration_wait_identity(snapshot)
        self.assertIsNotNone(physical)
        test.probe_candidate.assert_not_called()
        self.cycle.defer_shared("calibration", members)
        requests = {"operating": None, "calibration": None}
        choose = namespace["_ordinary_kind"]
        self.assertEqual(choose(owner, snapshot, requests=requests), "calibration")
        test.request_generation += 1
        self.assertEqual(choose(owner, snapshot, requests=requests), "operating")

    def test_capture_wait_revalidates_the_existing_owner_batch(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        nodes = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "capture_read_plan",
                "_capture_wait_identity",
                "_ordinary_kind",
                "_ordinary_plan_identity",
                "_ordinary_wait_members",
            )
        ]
        namespace = {
            "plan_identity": protocol.plan_identity,
            "transport_requires_control_recovery": protocol.transport_requires_control_recovery,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        snapshot = types.SimpleNamespace(controller="controller", changeset=1)
        capture = types.SimpleNamespace(
            controller="controller",
            changeset=1,
            catalog=None,
            packed_days={},
            offset=0,
            next_batch=Mock(return_value=[types.SimpleNamespace(name="name", index=1)]),
        )
        owner = types.SimpleNamespace(
            data=snapshot,
            telemetry=types.SimpleNamespace(last_update_success=True),
            runtime=types.SimpleNamespace(
                capture=capture,
                capture_task=types.SimpleNamespace(done=Mock(return_value=False)),
                capture_foreground=False,
                stop_capture=False,
            ),
            api=types.SimpleNamespace(parameter_transport_health=Mock(return_value={})),
            _capture_waiting=1,
            has_priority_control_work=Mock(return_value=False),
            _grant_cycle=self.cycle,
        )
        owner._capture_wait_identity = types.MethodType(
            namespace["_capture_wait_identity"], owner
        )
        owner._ordinary_plan_identity = types.MethodType(
            namespace["_ordinary_plan_identity"], owner
        )
        owner._ordinary_wait_members = types.MethodType(
            namespace["_ordinary_wait_members"], owner
        )
        physical, members, _ = owner._capture_wait_identity(snapshot, "capture")
        expected, _ = namespace["capture_read_plan"](capture, {"name": 1})
        self.assertEqual(physical, expected)
        self.cycle.defer_shared("capture", members)
        requests = {"operating": None, "capture": None}
        choose = namespace["_ordinary_kind"]
        self.assertEqual(choose(owner, snapshot, requests=requests), "capture")
        capture.offset += 1
        self.assertEqual(choose(owner, snapshot, requests=requests), "operating")
        capture.offset -= 1
        self.cycle.defer_shared("capture", members)
        owner.runtime.capture_task.done.return_value = True
        self.assertEqual(choose(owner, snapshot, requests=requests), "operating")

    async def _exercise_waiting_peer(self, namespace, fixture, transport):
        now = monotonic()
        transport._load_observation = (((now - 59.7, now - 58.7),), 1)
        self.assertGreater(transport.load_wait(candidate_cost=60), 0)
        self.assertEqual(transport.load_wait(candidate_cost=1), 0)
        snapshot = types.SimpleNamespace(controller="controller", changeset=1)
        plans = {"sensor": ("temperature_scalar", (("name", fixture.RELAY),))}
        telemetry = types.SimpleNamespace(
            last_update_success=True,
            http_revision=1,
            data={},
            observed_inventory="controller",
            fallback_keys=set(),
            telemetry_observations={"sensor": (types.SimpleNamespace(unit="C"), 1)},
            withdraw_parameter_fallbacks=Mock(),
            publish_parameter_fallbacks=Mock(),
        )
        requests = {"measurement": None}
        cycle = protocol.GrantCycle(coordinator=self.coordinator)
        api = types.SimpleNamespace(
            parameter_cooldown_remaining=transport.cooldown_remaining,
            parameter_candidate_cost=Mock(return_value=60),
            parameter_load_wait=transport.load_wait,
            parameter_transport_health=transport.transport_health,
            read_configuration_batch=Mock(),
        )
        owner = types.SimpleNamespace(
            runtime=types.SimpleNamespace(closing=False),
            data=snapshot,
            telemetry=telemetry,
            api=api,
            _lock=asyncio.Lock(),
            _grant_cycle=cycle,
            _measurement_retries={},
            _measurement_first_due={},
            _ordinary_requests=Mock(side_effect=lambda _: requests),
            _configuration_catalog=Mock(return_value=None),
            _due_measurement_plans=Mock(return_value=(plans, plans, None)),
            _measurement_plans=Mock(return_value=plans),
            _promoted_measurements=Mock(return_value=set()),
            _background_read_gap=Mock(return_value=0),
            has_priority_control_work=Mock(return_value=False),
        )
        for name in (
            "_async_read_ordinary",
            "_async_refresh_missing_measurements",
            "_measurement_member_identities",
            "_protected_measurement_plans",
            "_measurement_wait_identity",
            "_ordinary_kind",
            "_ordinary_plan_identity",
            "_ordinary_wait_members",
        ):
            setattr(owner, name, types.MethodType(namespace[name], owner))

        wire_indices = []

        async def physical(kind, _operation, *_args, **_kwargs):
            identity = _kwargs["plan_identity"]
            permit = self.permit(
                transport, "owed-peer", kind=kind, plan_identity=identity
            )
            before = transport.transport_health()
            names = _args[2]
            selected = owner._measurement_wait_identity(snapshot, kind)

            def read(session):
                result = {}
                for name, index in names.items():
                    wire_indices.append(index)
                    result[name] = session.read(0x7112, index)
                return result

            value = transport.execute_permitted(
                permit,
                lambda: transport._read_only_session(0x7112, read, probe_gap=0),
            )
            self.assertTrue(
                cycle.observe(
                    kind,
                    before,
                    transport.transport_health(),
                    identity,
                    permit=permit,
                    members=selected[1],
                )
            )
            return value

        owner._async_physical_grant = physical
        grants = fixture.Peer.grants
        self.assertEqual(
            await owner._async_refresh_missing_measurements("controller"), {}
        )
        self.assertIsNotNone(cycle.shared_wait)
        owed = plans.pop("sensor")
        plans["new"] = (
            "temperature_scalar",
            tuple((f"new_{index}", 225 + index) for index in range(16)),
        )
        plans["sensor"] = owed
        telemetry.telemetry_observations["new"] = (types.SimpleNamespace(unit="C"), 1)
        requests["operating"] = None
        self.assertEqual(owner._ordinary_kind(snapshot), "measurement")
        self.assertEqual(fixture.Peer.grants, grants)
        await asyncio.sleep(transport.load_wait(candidate_cost=60) + 0.05)
        await owner._async_refresh_missing_measurements("controller")
        self.assertEqual(fixture.Peer.grants, grants + 1)
        self.assertEqual(wire_indices, [fixture.RELAY])
        self.assertIsNone(cycle.shared_wait)
        self.assertEqual(owner._ordinary_kind(snapshot), "operating")

    def test_fair_cursor_is_work_conserving_and_has_no_starvation_cycle(self):
        phases = (
            ("operating", "promoted_measurement", "foreground"),
            ("measurement", "promoted_static"),
            ("static", "inventory", "capture", "calibration"),
        )
        kinds = tuple(kind for phase in phases for kind in phase)
        states = tuple(
            itertools.product(
                range(len(phases)),
                *(range(len(group)) for group in phases),
            )
        )
        masks = tuple(
            frozenset(kind for bit, kind in enumerate(kinds) if mask & (1 << bit))
            for mask in range(1 << len(kinds))
        )
        transitions = {}
        cursor = protocol.GrantCycle()
        for state in states:
            phase, *positions = state
            positions = tuple(positions)
            for mask, eligible in enumerate(masks):
                cursor.phase, cursor.positions = phase, positions
                expected = next(
                    (
                        group[(positions[index] + step) % len(group)]
                        for offset in range(len(phases))
                        for index in ((phase + offset) % len(phases),)
                        for group in (phases[index],)
                        for step in range(len(group))
                        if group[(positions[index] + step) % len(group)] in eligible
                    ),
                    None,
                )
                selected = cursor.choose(eligible)
                self.assertEqual(selected, expected)
                if selected is not None:
                    cursor._advance(selected)
                    transitions[(state, mask)] = (
                        selected,
                        (cursor.phase, *cursor.positions),
                    )

        def maximum_bound(graph, target):
            visiting = set()
            lengths = {}

            def bound(state):
                if state in lengths:
                    return lengths[state]
                self.assertNotIn(state, visiting, f"starvation cycle for {target}")
                visiting.add(state)
                lengths[state] = 1 + max(
                    (bound(following) for following in graph[state]), default=0
                )
                visiting.remove(state)
                return lengths[state]

            return max(bound(state) for state in states)

        for target in kinds:
            bit = 1 << kinds.index(target)
            graph = {
                state: {
                    following
                    for mask in range(len(masks))
                    if mask & bit
                    for selected, following in (transitions[(state, mask)],)
                    if selected != target
                }
                for state in states
            }
            phase = next(index for index, group in enumerate(phases) if target in group)
            self.assertLessEqual(
                maximum_bound(graph, target),
                (9, 6, 12)[phase],
            )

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
        self.assertIsNone(self.transport.qualified_cost("A"))
        self.receipt("operating", identity="A")
        self.receipt("operating", identity="B")
        self.assertEqual(self.transport.candidate_cost("A"), 60)
        self.assertIsNone(self.transport.qualified_cost("A"))
        self.receipt("operating", identity="A", intervals=((97, 99),))
        self.assertEqual(self.transport.candidate_cost("A"), 2)
        self.assertEqual(self.transport.qualified_cost("A"), (2, 2))
        old_context = ("A", self.transport._cost_context())
        self.assertEqual(self.cycle.cost("operating", old_context), (2, 2))
        self.assertEqual(self.transport.candidate_cost("B"), 60)
        self.transport.configure_timing(
            {"report": "changed", "gap": 1.5, "idle": 2, "load_fraction": 0.5}
        )
        self.assertEqual(self.transport.candidate_cost("A"), 60)
        self.assertIsNone(self.transport.qualified_cost("A"))
        new_context = ("A", self.transport._cost_context())
        self.assertIsNone(self.cycle.cost("operating", new_context))
        self.receipt("operating", identity="A")
        self.assertIsNone(self.cycle.cost("operating", new_context))
        self.receipt("operating", identity="A")
        self.assertEqual(self.cycle.cost("operating", new_context), (1, 2))

    def test_partial_completion_does_not_qualify_or_erase_other_plan_cost(self):
        self.receipt("operating", identity="B")
        self.receipt("operating", identity="B")
        self.receipt("operating", identity="A", complete=False)
        self.assertIsNone(self.transport.qualified_cost("A"))
        self.assertEqual(self.transport.qualified_cost("B"), (1, 2))

        self.receipt("operating", identity="A")
        self.assertIsNone(self.transport.qualified_cost("A"))
        self.receipt("operating", identity="A")
        self.assertEqual(self.transport.qualified_cost("A"), (1, 2))
        self.assertEqual(self.transport.qualified_cost("B"), (1, 2))

    def test_owner_completion_is_correlated_after_real_peer_receipt(self):
        spec = importlib.util.spec_from_file_location(
            "_grant_protocol_completion_peer", Path(__file__).with_name("qualify_ha.py")
        )
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        with fixture.VBusServer(("127.0.0.1", 0), fixture.VBusHandler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            transport = parameters.RelayParameters("127.0.0.1", "local-test")
            transport.bind_grant_owner(self.coordinator)
            cycle = protocol.GrantCycle(coordinator=self.coordinator)
            plan = "complete-plan"
            attempts = (
                (False, frozenset({"first"})),
                (True, frozenset()),
                (False, frozenset({"first", "second"})),
                (False, frozenset({"first", "second"})),
            )
            try:
                with patch.object(vbus, "VBUS_PORT", server.server_address[1]):
                    for attempt, (refused, completed) in enumerate(attempts):
                        fixture.Peer.temperature_refused = refused
                        sleep(transport.cooldown_remaining(probe_gap=0))
                        permit = protocol.GrantPermit(
                            protocol.GrantAuthority(
                                attempt_id=f"completion-{attempt}",
                                coordinator=self.coordinator,
                                transport=transport,
                                controller="test-controller",
                                changeset=1,
                                scope=("temperature",),
                                kind="measurement",
                                base_priority="P2",
                                effective_priority="P2",
                                generation=1,
                                plan_identity=plan,
                            )
                        )

                        def read(session):
                            try:
                                return session.read(fixture.ADDRESS, 225)
                            except vbus.VBusReadRefused:
                                return None

                        read.semantic_completion = lambda value, completed=completed: (
                            protocol.GrantCompletion(
                                plan, frozenset({"first", "second"}), completed
                            )
                        )
                        before = transport.transport_health()
                        with protocol.permit_execution(permit):
                            value = transport._read_only_session(
                                fixture.ADDRESS, read, probe_gap=0
                            )
                        after = transport.transport_health()
                        receipt = after["recent_sessions"][-1]
                        self.assertEqual(value is None, refused)
                        self.assertTrue(receipt["healthy_grant"])
                        self.assertTrue(permit.disposition is receipt)
                        self.assertEqual(
                            receipt["semantic_completion"]["complete"],
                            completed == frozenset({"first", "second"}),
                        )
                        self.assertTrue(
                            cycle.observe(
                                "measurement", before, after, plan, permit=permit
                            )
                        )
                        self.assertEqual(
                            transport.qualified_cost(plan) is not None,
                            attempt == 3,
                        )
            finally:
                fixture.Peer.temperature_refused = False
                transport.close()
                server.shutdown()
                thread.join(2)

    def test_transport_failure_charges_physical_use_without_completion_credit(self):
        spec = importlib.util.spec_from_file_location(
            "_grant_protocol_failed_completion_peer",
            Path(__file__).with_name("qualify_ha.py"),
        )
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        with fixture.VBusServer(("127.0.0.1", 0), fixture.VBusHandler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            transport = parameters.RelayParameters("127.0.0.1", "local-test")
            transport.bind_grant_owner(self.coordinator)
            cycle = protocol.GrantCycle(coordinator=self.coordinator)
            plan = "failed-release-plan"
            completion_called = False
            permit = protocol.GrantPermit(
                protocol.GrantAuthority(
                    attempt_id="failed-release",
                    coordinator=self.coordinator,
                    transport=transport,
                    controller="test-controller",
                    changeset=1,
                    scope=("temperature",),
                    kind="measurement",
                    base_priority="P2",
                    effective_priority="P2",
                    generation=1,
                    plan_identity=plan,
                )
            )
            try:
                with patch.object(vbus, "VBUS_PORT", server.server_address[1]):
                    fixture.Peer.failed_release_sessions = 1

                    def read(session):
                        return session.read(fixture.ADDRESS, 225)

                    def confirm(value):
                        nonlocal completion_called
                        completion_called = True
                        return protocol.GrantCompletion(
                            plan, frozenset({"temperature"}), frozenset({"temperature"})
                        )

                    read.semantic_completion = confirm
                    before = transport.transport_health()
                    with (
                        protocol.permit_execution(permit),
                        self.assertRaises(vbus.VBusTransientError),
                    ):
                        transport._read_only_session(fixture.ADDRESS, read, probe_gap=0)
                    after = transport.transport_health()
                receipt = after["recent_sessions"][-1]
                self.assertFalse(completion_called)
                self.assertIsNone(permit.completion)
                self.assertIs(permit.disposition, receipt)
                self.assertEqual(receipt["physical_grants"], 1)
                self.assertFalse(receipt["healthy_grant"])
                self.assertGreater(receipt["occupied_seconds"], 0)
                self.assertFalse(
                    cycle.observe("measurement", before, after, plan, permit=permit)
                )
                self.assertIsNone(transport.qualified_cost(plan))
            finally:
                fixture.Peer.failed_release_sessions = 0
                transport.close()
                server.shutdown()
                thread.join(2)

    def test_superseded_owner_cannot_qualify_old_plan_cost(self):
        spec = importlib.util.spec_from_file_location(
            "_grant_protocol_superseded_completion_peer",
            Path(__file__).with_name("qualify_ha.py"),
        )
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        with fixture.VBusServer(("127.0.0.1", 0), fixture.VBusHandler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            transport = parameters.RelayParameters("127.0.0.1", "local-test")
            transport.bind_grant_owner(self.coordinator)
            cycle = protocol.GrantCycle(coordinator=self.coordinator)
            old_plan = "old-owner-plan"
            permit = protocol.GrantPermit(
                protocol.GrantAuthority(
                    attempt_id="superseded-owner",
                    coordinator=self.coordinator,
                    transport=transport,
                    controller="test-controller",
                    changeset=1,
                    scope=("temperature",),
                    kind="measurement",
                    base_priority="P2",
                    effective_priority="P2",
                    generation=1,
                    plan_identity=old_plan,
                )
            )
            try:
                with patch.object(vbus, "VBUS_PORT", server.server_address[1]):

                    def read(session):
                        return session.read(fixture.ADDRESS, 225)

                    read.semantic_completion = lambda _: protocol.GrantCompletion(
                        "new-owner-plan",
                        frozenset({"temperature"}),
                        frozenset({"temperature"}),
                    )
                    before = transport.transport_health()
                    with (
                        protocol.permit_execution(permit),
                        self.assertRaises(protocol.GrantPermitViolation),
                    ):
                        transport._read_only_session(fixture.ADDRESS, read, probe_gap=0)
                    after = transport.transport_health()
                receipt = after["recent_sessions"][-1]
                self.assertTrue(receipt["healthy_grant"])
                self.assertIsNone(receipt["semantic_completion"])
                self.assertTrue(
                    cycle.observe("measurement", before, after, old_plan, permit=permit)
                )
                self.assertIsNone(transport.qualified_cost(old_plan))
                self.assertIsNone(transport.qualified_cost("new-owner-plan"))
            finally:
                transport.close()
                server.shutdown()
                thread.join(2)

    def test_large_candidate_does_not_borrow_preceding_small_cost(self):
        self.transport._load_observation = (((90, 99),), 0.1)
        with patch.object(parameters, "monotonic", return_value=100):
            self.assertEqual(self.transport.load_wait(), 0)
            self.assertGreater(self.transport.load_wait(candidate_cost=5), 0)
            self.assertAlmostEqual(
                self.transport.load_wait(candidate_cost=60), 59, places=3
            )

    def test_impossible_occupancy_cannot_qualify_timing(self):
        self.receipt("operating", identity="A", intervals=((96, 99),))
        self.receipt("operating", identity="A")
        context = ("A", self.transport._cost_context())
        self.assertIsNone(self.transport.qualified_cost("A"))
        self.assertEqual(self.transport.candidate_cost("A"), 60)
        self.assertIsNone(self.cycle.cost("operating", context))

    def test_budget_wait_does_not_add_a_minimum_delay(self):
        wait = protocol.rolling_wait(((40, 40.005),), 100, 0.5, 30)
        self.assertGreater(wait, 0.004)
        self.assertLess(wait, 0.006)

    def test_uncertain_entry_is_not_a_physical_grant_or_qualified_history(self):
        session = vbus.VBusSession(Mock())
        session.acquisition_stats = {"master_address": 0x7112, "confirmed_grants": 0}
        session.acquisition_uncertain = True
        session.acquisition_dispatched_at = 90
        with patch.object(parameters, "monotonic", return_value=100):
            self.transport._record_session(
                session,
                vbus.VBusTransientError("VBus bus acquisition failed", "acquire"),
                10,
                0,
                0,
            )
            health = self.transport.transport_health()
            receipt = health["recent_sessions"][-1]
            self.assertTrue(receipt["entry_uncertain"])
            self.assertEqual(receipt["physical_grants"], 0)
            self.assertEqual(receipt["occupied_seconds"], 0)
            self.assertTrue(health["physical_recovery_pending"])
            self.assertIsNone(self.transport.load_history())
            self.transport._confirm_physical_recovery(0x7112)
            self.assertFalse(
                self.transport.transport_health()["physical_recovery_pending"]
            )
            self.assertTrue(self.transport.communication_load()["censored"])
            self.assertIsNone(self.transport.load_history())
            self.assertGreater(self.transport.load_wait(candidate_cost=60), 0)
        with patch.object(parameters, "monotonic", return_value=160):
            self.assertEqual(self.transport.load_history(), ())
            self.assertFalse(self.transport.communication_load()["censored"])
            self.assertEqual(self.transport.load_wait(candidate_cost=60), 0)

    def test_only_proven_ordinary_no_entry_avoids_control_recovery(self):
        permit = self.permit(self.transport, "no-entry", kind="measurement")
        session = vbus.VBusSession(Mock())
        session.acquisition_stats = {"master_address": 0x7112, "confirmed_grants": 0}
        self.transport._failure_streak = 1
        with (
            patch.object(parameters, "monotonic", return_value=100),
            protocol.permit_execution(permit),
        ):
            self.transport._record_session(
                session,
                vbus.VBusTransientError("VBus bus acquisition failed", "acquire"),
                1,
                0,
                0,
            )
        health = self.transport.transport_health()
        self.assertFalse(protocol.transport_requires_control_recovery(health))
        receipt = health["recent_sessions"][-1]
        deferred = {"deferred": True, "failure": None}
        self.assertFalse(
            protocol.transport_requires_control_recovery(
                {**health, "recent_sessions": (receipt, deferred)}
            )
        )
        for field, value in (
            ("physical_grants", 1),
            ("entry_uncertain", True),
            ("acquisition_censored_interval", (90, 100)),
            ("request_kind", None),
            ("operation", "mutation"),
            ("failure", {"phase": "response"}),
        ):
            with self.subTest(field=field):
                changed = {**receipt, field: value}
                self.assertTrue(
                    protocol.transport_requires_control_recovery(
                        {**health, "recent_sessions": (changed,)}
                    )
                )
        self.assertTrue(
            protocol.transport_requires_control_recovery(
                {
                    **health,
                    "recent_sessions": (
                        {
                            key: value
                            for key, value in receipt.items()
                            if key != "acquisition_censored_interval"
                        },
                    ),
                }
            )
        )
        for field in ("physical_recovery_pending", "post_write_recovery"):
            self.assertTrue(
                protocol.transport_requires_control_recovery({**health, field: True})
            )
        self.assertTrue(
            protocol.transport_requires_control_recovery(
                {"consecutive_transport_failures": 1}
            )
        )
        self.assertTrue(
            protocol.transport_requires_control_recovery(
                {**health, "recent_sessions": (deferred,)}
            )
        )

    def test_confirmed_return_after_lost_entry_preserves_censored_budget(self):
        session = vbus.VBusSession(Mock())
        self.transport._failure_streak = 1
        session.acquisition_stats = {
            "master_address": 0x7112,
            "confirmed_grants": 0,
            "recovery_confirmation": "controller_live_packet",
        }
        session.acquisition_dispatched_at = 90
        session.acquisition_censored_interval = (90, 100)
        with patch.object(parameters, "monotonic", return_value=100):
            self.transport._record_session(
                session,
                vbus.VBusTransientError("VBus bus acquisition failed", "acquire"),
                10,
                0,
                0,
            )
            health = self.transport.transport_health()
            receipt = health["recent_sessions"][-1]
            self.assertFalse(health["physical_recovery_pending"])
            self.assertFalse(receipt["entry_uncertain"])
            self.assertEqual(receipt["acquisition_censored_interval"], (90, 100))
            self.assertEqual(receipt["physical_grants"], 0)
            self.assertTrue(protocol.transport_requires_control_recovery(health))
            self.assertEqual(receipt["occupied_seconds"], 0)
            self.assertTrue(self.transport.communication_load()["censored"])
            self.assertIsNone(self.transport.load_history())
            self.assertGreater(self.transport.load_wait(candidate_cost=60), 0)
        with patch.object(parameters, "monotonic", return_value=160):
            self.assertEqual(self.transport.load_history(), ())
            self.assertFalse(self.transport.communication_load()["censored"])

    def test_capacity_projection_cannot_certify_unknown_work(self):
        self.assertEqual(
            self.cycle.projection(
                {"measurement": [None]}, [(1, 2)], 1, None, (), 100, 100
            ),
            (2, 2),
        )
        self.receipt("operating")
        self.assertIsNone(
            self.cycle.projection(
                {"measurement": [None]}, [(1, 2)], 1, None, (), 100, 100
            )
        )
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

    def test_capacity_projection_rejects_invalid_evidence_and_keeps_history(self):
        for cost, gap, load, history in (
            ((float("nan"), 2), 1, None, ()),
            ((2, float("inf")), 1, None, ()),
            ((3, 2), 1, None, ()),
            ((1, 2), -1, None, ()),
            ((1, 2), 1, 0, ()),
            ((1, 2), 1, 0.2, ((99, 101),)),
        ):
            with self.subTest(cost=cost, gap=gap, load=load, history=history):
                self.assertIsNone(
                    self.cycle.projection({}, [cost], gap, load, history, 100, 100)
                )
        self.assertIsNone(
            self.cycle.projection(
                {"unrecognized": [(1, 2)]}, [(1, 2)], 1, None, (), 100, 100
            )
        )
        history = ((90, 99),)
        expected = self.cycle.projection({}, [(5, 5)], 1, 0.2, history, 100, 100)
        self.assertGreater(expected[0], 50)
        self.assertEqual(
            self.cycle.projection({}, [(5, 5)], 1, 0.2, iter(history), 100, 100),
            expected,
        )

    def test_capacity_projection_keeps_each_members_exact_slice_finish(self):
        requests = {"measurement": [(2, 3)], "static": [(2, 3)]}
        operating = [(2, 3), (2, 3)]
        groups = ({"A", "C"}, {"B"})
        self.assertEqual(
            self.cycle.projection(
                requests, operating, 1, 0.2, (), 100, 100, target_members=groups
            ),
            {"A": (3, 10), "C": (3, 10), "B": (15, 40)},
        )
        self.assertEqual(
            self.cycle.projection(
                {"measurement": [None]},
                operating,
                1,
                None,
                (),
                100,
                100,
                target_members=groups,
            ),
            {"A": (3, 3), "C": (3, 3), "B": None},
        )
        self.assertEqual(
            self.cycle.projection(
                {},
                [(1, 2), (1, 2)],
                1,
                None,
                (),
                100,
                100,
                target_members=((), {"A"}),
            ),
            {"A": (5, 5)},
        )
        self.assertIsNone(
            self.cycle.projection(
                {}, operating, 1, None, (), 100, 100, target_members=({"A"}, {"A"})
            )
        )

    def test_capacity_projection_uses_same_cursor_for_nonoperating_target(self):
        self.cycle.phase = 2
        cursor = self.cycle.phase, self.cycle.positions
        requests = {"operating": [(1, 2)], "capture": [(3, 4)]}
        self.assertEqual(
            self.cycle.projection(
                requests,
                [(2, 3)],
                1,
                0.5,
                (),
                100,
                100,
                target_kind="measurement",
                target_members=({"meter"},),
                mandatory=((1, 1),),
            ),
            {"meter": (13, 14)},
        )
        self.assertEqual(cursor, (self.cycle.phase, self.cycle.positions))
        self.assertEqual(
            self.cycle.projection(
                {"operating": [(1, 2)], "capture": [None]},
                [(2, 3)],
                1,
                None,
                (),
                100,
                100,
                target_kind="measurement",
                target_members=({"meter"},),
            ),
            {"meter": None},
        )
        self.cycle.phase = 0
        self.assertEqual(
            self.cycle.projection(
                {"operating": [(1, 2)], "measurement": [(2, 3)]},
                [(3, 4)],
                1,
                0.5,
                (),
                100,
                100,
                target_kind="capture",
                target_members=({"batch"},),
            ),
            {"batch": (11, 12)},
        )
        with self.assertRaisesRegex(ValueError, "Target work"):
            self.cycle.projection(
                {"measurement": [None]},
                [(2, 3)],
                1,
                None,
                (),
                100,
                100,
                target_kind="measurement",
            )

    def test_operating_member_due_latches_until_its_own_new_observation(self):
        from dataclasses import replace
        from datetime import UTC, datetime, timedelta

        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name == "_anchor_operating_targets"
        )
        namespace = {
            "OperatingTarget": parameters.OperatingTarget,
            "replace": replace,
            "datetime": datetime,
            "timedelta": timedelta,
            "UTC": UTC,
            "monotonic": lambda: 100,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"),
            namespace,
        )
        base = datetime.now(UTC)
        first = parameters.Setting("HC1_Betriebsart", 100, "A", "switch", True)
        second = parameters.Setting("HC2_Betriebsart", 200, "B", "switch", True)
        snapshot = parameters.RelayDiscovery(
            None,
            {
                "relay": types.SimpleNamespace(
                    controller="controller",
                    device="controller",
                    group="relay",
                    number=1,
                    index=10,
                    speed_control=False,
                    registration_source="controller",
                )
            },
            {},
            controller="controller",
            changeset=1,
            configuration={
                "first": types.SimpleNamespace(
                    setting=first,
                    controller="controller",
                    device="controller",
                    owners=(),
                    active_owners=(),
                    program_reference=None,
                    reference_context=(),
                    assignment_observations=(),
                ),
                "second": types.SimpleNamespace(
                    setting=second,
                    controller="controller",
                    device="controller",
                    owners=(),
                    active_owners=(),
                    program_reference=None,
                    reference_context=(),
                    assignment_observations=(),
                ),
            },
            observation_times={"first": base, "second": base, "relay": base},
        )
        interval = timedelta(seconds=15)
        lead = timedelta(seconds=3.5)
        owner = types.SimpleNamespace(
            _operational_refresh_interval=Mock(return_value=interval),
            _operational_refresh_lead=Mock(return_value=lead),
            _operating_ids=lambda result: (
                set(result.capabilities)
                | {
                    uid
                    for uid, cap in result.configuration.items()
                    if result.property_reasons.get(cap.setting.name)
                    != "monitoring_disabled"
                }
            ),
            _operating_target_context=None,
            _operating_targets={},
        )

        def anchor(
            owner,
            snapshot,
            *,
            now,
            clock=None,
            interval=None,
            lead=None,
            member_projection=None,
        ):
            return namespace["_anchor_operating_targets"](
                owner,
                snapshot,
                now=now,
                clock=(now - base).total_seconds() if clock is None else clock,
                interval=interval,
                lead=lead,
                member_projection=member_projection,
            )

        targets = anchor(owner, snapshot, now=base)
        self.assertEqual(targets["first"].due_at, base + interval)
        self.assertFalse(targets["first"].latched)
        adaptive_owner = types.SimpleNamespace(
            _operational_refresh_interval=owner._operational_refresh_interval,
            _operational_refresh_lead=owner._operational_refresh_lead,
            _operating_ids=owner._operating_ids,
            _operating_target_context=None,
            _operating_targets={},
        )
        adaptive_targets = anchor(adaptive_owner, snapshot, now=base, clock=100)
        self.assertEqual(
            anchor(
                adaptive_owner,
                snapshot,
                now=base + timedelta(seconds=1),
                clock=101,
                interval=timedelta(seconds=30),
                lead=timedelta(seconds=10),
            )["first"].due_monotonic,
            adaptive_targets["first"].due_monotonic,
        )
        shortened = anchor(
            adaptive_owner,
            snapshot,
            now=base + timedelta(seconds=1),
            clock=101,
            interval=timedelta(seconds=10),
            lead=timedelta(seconds=2),
        )["first"]
        self.assertEqual(shortened.due_monotonic, 110)
        self.assertEqual(shortened.eligible_monotonic, 108)
        projected_owner = types.SimpleNamespace(
            **{
                **vars(adaptive_owner),
                "_operating_target_context": None,
                "_operating_targets": {},
            }
        )
        projected_targets = anchor(
            projected_owner,
            snapshot,
            now=base,
            clock=100,
            member_projection={
                "first": (5, 8),
                "second": (10, 12),
                "relay": (4, 6),
            },
        )
        self.assertEqual(projected_targets["first"].due_monotonic, 108)
        self.assertEqual(projected_targets["first"].eligible_monotonic, 103)
        self.assertEqual(projected_targets["second"].due_monotonic, 112)
        self.assertEqual(projected_targets["second"].eligible_monotonic, 102)
        self.assertEqual(projected_targets["relay"].due_monotonic, 106)
        minimum_owner = types.SimpleNamespace(
            **{
                **vars(adaptive_owner),
                "_operating_target_context": None,
                "_operating_targets": {},
                "operational_minimum_seconds": 15,
            }
        )
        minimum_targets = anchor(
            minimum_owner,
            snapshot,
            now=base,
            clock=100,
            member_projection={"first": (5, 8)},
        )
        self.assertEqual(minimum_targets["first"].due_monotonic, 115)
        self.assertEqual(minimum_targets["first"].eligible_monotonic, 110)
        qualified_owner = types.SimpleNamespace(
            **{
                **vars(adaptive_owner),
                "_operating_target_context": None,
                "_operating_targets": {},
                "_operating_timing_cycles": [(12, 3), (10, 2)],
            }
        )
        qualified_targets = anchor(
            qualified_owner,
            snapshot,
            now=base,
            clock=100,
            member_projection={"first": (5, 8)},
        )
        self.assertEqual(qualified_targets["first"].due_monotonic, 112)
        self.assertEqual(qualified_targets["first"].eligible_monotonic, 107)
        # New capacity evidence may shorten an unlatched target, never move
        # an already formed obligation later.
        retained_owner = types.SimpleNamespace(
            **{
                **vars(adaptive_owner),
                "_operating_target_context": "controller",
                "_operating_targets": {"first": shortened},
            }
        )
        retained = anchor(
            retained_owner,
            snapshot,
            now=base,
            clock=100,
            member_projection={"first": (10, 30)},
        )["first"]
        self.assertEqual(retained.due_monotonic, 110)
        targets = anchor(owner, snapshot, now=base + timedelta(minutes=5), clock=5)
        self.assertFalse(targets["first"].latched)
        forward_scope = snapshot.due_scope(
            base + timedelta(minutes=5),
            interval,
            timedelta(minutes=1),
            lead=lead,
            planned=targets,
            clock=5,
        )
        self.assertEqual(forward_scope.names, frozenset())
        self.assertFalse(forward_scope.relays)
        self.assertEqual(
            snapshot.operational_deadline(
                base + timedelta(minutes=5),
                interval,
                lead=lead,
                planned=targets,
                clock=5,
            ),
            6.5,
        )
        owner._operational_refresh_interval.return_value = timedelta(seconds=30)
        targets = anchor(owner, snapshot, now=base + timedelta(seconds=4))
        self.assertEqual(targets["first"].due_at, base + interval)
        owner._operational_refresh_interval.return_value = interval
        targets = anchor(owner, snapshot, now=base + timedelta(seconds=1), clock=12)
        self.assertTrue(targets["first"].latched)
        self.assertEqual(
            snapshot.operational_deadline(
                base + timedelta(seconds=1),
                interval,
                lead=lead,
                planned=targets,
                clock=12,
            ),
            0,
        )
        due = base + timedelta(seconds=12)
        targets = anchor(owner, snapshot, now=due)
        self.assertTrue(targets["first"].latched)
        self.assertTrue(targets["second"].latched)
        self.assertTrue(targets["relay"].latched)

        snapshot.observation_times["first"] = due
        targets = anchor(owner, snapshot, now=due)
        self.assertFalse(targets["first"].latched)
        self.assertTrue(targets["second"].latched)
        earlier_clock = base + timedelta(seconds=5)
        targets = anchor(owner, snapshot, now=earlier_clock)
        scope = snapshot.due_scope(
            earlier_clock, interval, timedelta(minutes=1), lead=lead, planned=targets
        )
        self.assertEqual(scope.names, {second.name})
        self.assertTrue(scope.relays)
        self.assertEqual(
            snapshot.operational_deadline(
                earlier_clock, interval, lead=lead, planned=targets
            ),
            0,
        )
        snapshot.property_reasons[second.name] = "monitoring_disabled"
        targets = anchor(owner, snapshot, now=earlier_clock)
        self.assertTrue(targets["second"].latched)
        self.assertEqual(
            snapshot.due_scope(
                earlier_clock,
                interval,
                timedelta(minutes=1),
                lead=lead,
                planned=targets,
                excluded_names={second.name},
            ).names,
            frozenset(),
        )
        snapshot.property_reasons.clear()
        targets = anchor(owner, snapshot, now=earlier_clock)
        self.assertTrue(targets["second"].latched)
        suspended = replace(
            snapshot,
            configuration={"first": snapshot.configuration["first"]},
            retained_settings={"second": (snapshot.configuration["second"], base)},
        )
        targets = anchor(owner, suspended, now=earlier_clock)
        self.assertTrue(targets["second"].latched)
        incomplete = replace(suspended, retained_settings={}, incomplete=True)
        targets = anchor(owner, incomplete, now=earlier_clock)
        self.assertTrue(targets["second"].latched)
        targets = anchor(owner, snapshot, now=earlier_clock)
        snapshot.observation_times["second"] = None
        targets = anchor(owner, snapshot, now=earlier_clock)
        self.assertTrue(targets["second"].latched)
        self.assertIn(
            second.name,
            snapshot.due_scope(
                earlier_clock,
                interval,
                timedelta(minutes=1),
                lead=lead,
                planned=targets,
            ).names,
        )
        snapshot.observation_times["second"] = base
        snapshot.observation_times["relay"] = due
        targets = anchor(owner, snapshot, now=earlier_clock)
        self.assertIsNone(targets["relay"].observed_monotonic)
        self.assertEqual(targets["relay"].due_monotonic, 20)
        self.assertFalse(
            snapshot.due_scope(
                earlier_clock,
                interval,
                timedelta(minutes=1),
                lead=lead,
                planned=targets,
            ).relays
        )
        replacement = replace(snapshot, changeset=2)
        targets = anchor(owner, replacement, now=earlier_clock)
        self.assertTrue(targets["second"].latched)
        targets = anchor(owner, replacement, now=base + timedelta(seconds=24))
        self.assertTrue(targets["relay"].latched)
        replacement.capabilities["relay"] = types.SimpleNamespace(
            **{**vars(replacement.capabilities["relay"]), "index": 11}
        )
        targets = anchor(owner, replacement, now=earlier_clock)
        self.assertFalse(targets["relay"].latched)
        self.assertTrue(targets["second"].latched)
        changed_setting = replace(second, index=201)
        replacement.configuration["second"] = types.SimpleNamespace(
            **{
                **vars(replacement.configuration["second"]),
                "setting": changed_setting,
            }
        )
        targets = anchor(owner, replacement, now=earlier_clock)
        self.assertFalse(targets["second"].latched)
        targets = anchor(owner, replacement, now=due)
        self.assertTrue(targets["second"].latched)
        replacement = replace(replacement, controller="another controller")
        targets = anchor(owner, replacement, now=earlier_clock)
        self.assertFalse(targets["second"].latched)
        removed = replace(
            replacement,
            configuration={"first": replacement.configuration["first"]},
            incomplete=False,
        )
        targets = anchor(owner, removed, now=earlier_clock)
        self.assertNotIn("second", targets)

    def test_operating_scope_orders_by_monotonic_observation_age(self):
        from datetime import UTC, datetime, timedelta

        base = datetime.now(UTC)
        older = [
            parameters.Setting(f"HC{index}_Betriebsart", index, "A", "switch", True)
            for index in range(parameters.OPERATING_NAMES_PER_REFRESH)
        ]
        newer = parameters.Setting("HCNew_Betriebsart", 100, "B", "switch", True)
        settings = [*older, newer]
        stamps = {
            setting.name: base if setting is not newer else base - timedelta(minutes=2)
            for setting in settings
        }
        snapshot = parameters.RelayDiscovery(
            None,
            {},
            {},
            configuration={
                setting.name: types.SimpleNamespace(setting=setting)
                for setting in settings
            },
            observation_times=stamps,
        )
        targets = {
            setting.name: types.SimpleNamespace(
                observation_at=stamps[setting.name],
                observed_monotonic=110 if setting is newer else 90,
                eligible_at=base,
                eligible_monotonic=0,
                latched=True,
            )
            for setting in settings
        }
        scope = snapshot.due_scope(
            base - timedelta(minutes=1),
            timedelta(seconds=15),
            timedelta(minutes=1),
            planned=targets,
            clock=130,
        )
        self.assertEqual(scope.names, {setting.name for setting in older})

    def test_next_operating_projection_reuses_the_current_cohort(self):
        from datetime import timedelta

        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        function = next(
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name == "_next_operating_projection_plan"
        )
        namespace = {
            "monotonic": lambda: 100,
            "timedelta": timedelta,
            "disabled_static_setting_names": Mock(return_value=set()),
            "er": types.SimpleNamespace(
                async_get=Mock(), async_entries_for_config_entry=Mock(return_value=())
            ),
            "dr": types.SimpleNamespace(async_get=Mock()),
            "RefreshScope": parameters.RefreshScope,
            "is_operating_control": parameters.is_operating_control,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"),
            namespace,
        )
        now = datetime.now(UTC)
        operating = parameters.Setting("HC1_Betriebsart", 1, "A", "switch", True)
        static = parameters.Setting("HC1_Static", 2, "A", "switch", True)
        snapshot = types.SimpleNamespace(
            configuration={
                "first": types.SimpleNamespace(setting=operating),
                "second": types.SimpleNamespace(setting=static),
            },
            observation_times={"first": now, "second": now, "retired": now},
            due_scope=Mock(
                return_value=types.SimpleNamespace(
                    names=frozenset({operating.name, static.name, "missing"}),
                    relay_members=frozenset(),
                )
            ),
        )
        targets = {
            uid: types.SimpleNamespace(observation_at=now, eligible_monotonic=100)
            for uid in ("first", "second", "retired")
        }
        owner = types.SimpleNamespace(
            _anchor_operating_targets=Mock(return_value=targets),
            _operating_ids=Mock(return_value={"first", "second"}),
            _operating_projection_grants=Mock(
                return_value=(("plan",), {"first"}, targets, None)
            ),
            _operational_refresh_interval=Mock(return_value=timedelta(seconds=15)),
            _operational_refresh_lead=Mock(return_value=timedelta()),
            static_refresh_interval=timedelta(minutes=1),
            telemetry=types.SimpleNamespace(entry_id="entry"),
            hass=object(),
        )
        result = namespace["_next_operating_projection_plan"](owner, snapshot, {}, now)
        self.assertEqual(result, (("plan",), {"first"}, targets))
        owner._operating_ids.assert_called_once_with(snapshot)
        scope = owner._operating_projection_grants.call_args.args[1]
        self.assertEqual(scope.names, {operating.name})

    def test_projection_prices_the_same_exact_measurement_as_dispatch(self):
        from datetime import UTC, datetime, timedelta

        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "bounded_measurement_plan",
            "measurement_plan_identity",
            "_measurement_member_identities",
            "_protected_measurement_plans",
            "_measurement_wait_identity",
            "_ordinary_plan_identity",
            "_ordinary_projection_costs",
            "_operating_projection_grants",
            "_project_next_operating_grant",
            "capture_read_plan",
        }
        methods = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef) and node.name in names
        ]
        namespace = {
            "is_operating_control": parameters.is_operating_control,
            "transport_requires_control_recovery": protocol.transport_requires_control_recovery,
            "plan_identity": protocol.plan_identity,
            "MIN_SCAN_INTERVAL": 5,
            "monotonic": lambda: 100,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        select = namespace["bounded_measurement_plan"]
        identity = namespace["measurement_plan_identity"]
        catalog = object()
        missing = {
            "first": ("temperature", (("first", 1),)),
            "promoted": ("temperature", (("promoted", 2),)),
        }
        plans, remaining = select(missing, {"promoted"}, "measurement")
        self.assertEqual(plans, {"first": missing["first"]})
        self.assertFalse(remaining)
        promoted, remaining = select(missing, {"promoted"}, "promoted_measurement")
        self.assertEqual(promoted, {"promoted": missing["promoted"]})
        self.assertFalse(remaining)
        many = {
            str(index): ("temperature", ((str(index), index),)) for index in range(17)
        }
        bounded, remaining = select(many, set(), "measurement")
        self.assertEqual(len(bounded), 16)
        self.assertTrue(remaining)
        _, remaining = select(many, set(many), "promoted_measurement")
        self.assertTrue(remaining)

        now = datetime.now(UTC)
        setting = parameters.Setting("HC1_Betriebsart", 100, "A", "switch", True)
        controller = object()
        snapshot = types.SimpleNamespace(
            controller=controller,
            changeset=7,
            configuration={"operating-member": types.SimpleNamespace(setting=setting)},
            observation_times={"operating-member": now - timedelta(seconds=30)},
        )
        scope = parameters.RefreshScope(names=frozenset({setting.name}), routine=True)
        physical = identity(controller, 7, catalog, plans, False)
        api = types.SimpleNamespace(
            parameter_transport_health=Mock(return_value={}),
            planned_relay_discovery_grants=Mock(
                return_value=(("operating-plan", (setting,)),)
            ),
            parameter_qualified_cost=Mock(
                side_effect=lambda key: {
                    "operating-plan": (2, 3),
                    physical: (1, 6),
                }.get(key)
            ),
            parameter_load_history=Mock(return_value=()),
            parameter_timing=Mock(
                return_value={
                    "communication_load": {"target_percent": None},
                    "healthy_cooldown_seconds": 1.5,
                }
            ),
            parameter_cooldown_remaining=Mock(return_value=0),
        )
        coordinator = types.SimpleNamespace(
            data=snapshot,
            has_priority_control_work=Mock(return_value=False),
            _mandatory_projection_costs=Mock(return_value=None),
            api=api,
            telemetry=types.SimpleNamespace(
                data={},
                last_update_success=True,
                telemetry_observations={"first": 90, "promoted": 90},
            ),
            _configuration_hints=Mock(return_value={}),
            _configuration_catalog=Mock(return_value=catalog),
            _background_read_gap=Mock(return_value=1.5),
            _due_measurement_plans=Mock(return_value=(missing, missing, None)),
            _promoted_measurements=Mock(return_value={"promoted"}),
            _measurement_retries={"promoted": (1, 2, 3, 1, 5)},
            _measurement_first_due={"first": (("context",), 90)},
            _grant_cycle=protocol.GrantCycle(phase=1),
            runtime=types.SimpleNamespace(capture=None),
            _capture_wait_identity=Mock(return_value=None),
            _operating_targets={
                "operating-member": parameters.OperatingTarget(
                    snapshot.observation_times["operating-member"],
                    now + timedelta(seconds=15),
                    now,
                    ("first",),
                    70,
                    115,
                    100,
                )
            },
        )
        coordinator._measurement_wait_identity = types.MethodType(
            namespace["_measurement_wait_identity"], coordinator
        )
        for name in ("_measurement_member_identities", "_protected_measurement_plans"):
            setattr(coordinator, name, types.MethodType(namespace[name], coordinator))
        coordinator._ordinary_plan_identity = types.MethodType(
            namespace["_ordinary_plan_identity"], coordinator
        )
        coordinator._ordinary_projection_costs = types.MethodType(
            namespace["_ordinary_projection_costs"], coordinator
        )
        coordinator._operating_projection_grants = types.MethodType(
            namespace["_operating_projection_grants"], coordinator
        )
        project = namespace["_project_next_operating_grant"]
        requests = {"operating": scope, "measurement": None}
        result = project(coordinator, snapshot, requests, now)
        self.assertEqual(result["status"], "estimated")
        self.assertEqual(result["projected_finish_seconds"], 15, result)
        self.assertEqual(result["fallback_target_shortfall_seconds"], 0)
        target = coordinator._operating_targets["operating-member"]
        coordinator._operating_targets["operating-member"] = replace(
            target, due_monotonic=110
        )
        self.assertEqual(
            project(coordinator, snapshot, requests, now)[
                "fallback_target_shortfall_seconds"
            ],
            5,
        )
        coordinator._operating_targets["operating-member"] = target
        api.parameter_qualified_cost.assert_any_call(physical)
        planned_state = coordinator._due_measurement_plans.call_args.kwargs
        self.assertIsNot(planned_state["retries"], coordinator._measurement_retries)
        self.assertIsNot(planned_state["first_due"], coordinator._measurement_first_due)
        self.assertIs(
            coordinator._promoted_measurements.call_args.kwargs["retries"],
            planned_state["retries"],
        )
        coordinator._grant_cycle.phase = 0
        coordinator._grant_cycle.defer_shared("measurement", {"owed"})
        coordinator._ordinary_wait_members = Mock(return_value={"owed"})
        self.assertEqual(
            project(coordinator, snapshot, requests, now)["projected_finish_seconds"],
            15,
        )
        coordinator._ordinary_wait_members.return_value = set()
        self.assertEqual(
            project(coordinator, snapshot, requests, now)["projected_finish_seconds"],
            3,
        )
        self.assertIsNotNone(coordinator._grant_cycle.shared_wait)
        coordinator._grant_cycle.shared_wait = None
        promoted_identity = identity(controller, 7, catalog, promoted, False)
        api.parameter_qualified_cost.side_effect = lambda key: {
            "operating-plan": (2, 3),
            physical: (1, 6),
            promoted_identity: (1, 6),
        }.get(key)
        coordinator._grant_cycle.phase = 0
        coordinator._grant_cycle.positions = (1, 0, 0, 0)
        api.parameter_qualified_cost.reset_mock()
        self.assertEqual(
            project(
                coordinator,
                snapshot,
                {
                    "operating": scope,
                    "measurement": None,
                    "promoted_measurement": None,
                },
                now,
            )["status"],
            "estimated",
        )
        self.assertEqual(
            project(
                coordinator,
                snapshot,
                {
                    "operating": scope,
                    "measurement": None,
                    "promoted_measurement": None,
                },
                now,
            )["projected_finish_seconds"],
            27,
        )
        api.parameter_qualified_cost.assert_any_call(promoted_identity)
        api.parameter_qualified_cost.assert_any_call(physical)
        coordinator._grant_cycle.phase = 1
        coordinator._grant_cycle.positions = (0, 0, 0)
        api.parameter_qualified_cost.side_effect = lambda key: (
            (2, 3) if key == "operating-plan" else None
        )
        self.assertEqual(
            project(coordinator, snapshot, requests, now)["reason"],
            "preceding_work_or_invalid_evidence",
        )
        api.parameter_qualified_cost.side_effect = lambda _key: None
        coordinator._due_measurement_plans.reset_mock()
        for phase in range(len(protocol.ORDINARY_KINDS)):
            coordinator._grant_cycle.phase = phase
            unknown = project(coordinator, snapshot, requests, now)
            self.assertEqual(unknown["reason"], "compatible_cost_unknown")
            self.assertEqual(unknown["member_targets"], {})
        coordinator._due_measurement_plans.assert_not_called()
        coordinator._grant_cycle.defer_shared("measurement", {"owed"})
        coordinator._ordinary_wait_members.return_value = {"owed"}
        project(coordinator, snapshot, requests, now)
        coordinator._due_measurement_plans.assert_called()
        self.assertIsNotNone(coordinator._grant_cycle.shared_wait)
        coordinator._grant_cycle.shared_wait = None
        coordinator._due_measurement_plans.reset_mock()
        coordinator.has_priority_control_work.return_value = True
        coordinator._mandatory_projection_costs.return_value = ((1, 2),)
        project(coordinator, snapshot, requests, now)
        coordinator._due_measurement_plans.assert_called()
        coordinator.has_priority_control_work.return_value = False
        api.parameter_load_history.return_value = ((101, 102),)
        self.assertEqual(
            project(coordinator, snapshot, requests, now)["reason"],
            "preceding_work_or_invalid_evidence",
        )
        api.parameter_load_history.return_value = ()
        api.parameter_qualified_cost.side_effect = lambda key: (
            (2, 3) if key == "operating-plan" else None
        )
        coordinator._grant_cycle.phase = 1
        coordinator.data = types.SimpleNamespace(controller=controller, changeset=8)
        api.parameter_qualified_cost.reset_mock()
        self.assertEqual(
            project(coordinator, snapshot, requests, now)["reason"],
            "preceding_work_or_invalid_evidence",
        )
        api.parameter_qualified_cost.assert_any_call("operating-plan")
        many = {
            str(index): ("temperature", ((str(index), index),)) for index in range(17)
        }
        coordinator._measurement_retries = {}
        coordinator._measurement_first_due = {}
        coordinator._due_measurement_plans.return_value = (many, many, None)
        coordinator._promoted_measurements.return_value = set()
        first_batch, _ = select(many, set(), "measurement")
        second_batch = {
            key: value for key, value in many.items() if key not in first_batch
        }
        first_identity = identity(controller, 7, catalog, first_batch, False)
        second_identity = identity(controller, 7, catalog, second_batch, False)
        api.parameter_qualified_cost.side_effect = lambda key: (
            (4, 6) if key == first_identity else None
        )
        self.assertEqual(
            coordinator._ordinary_projection_costs(
                snapshot, {"measurement": None}, "measurement", catalog
            ),
            [(4, 6), None],
        )
        api.parameter_qualified_cost.assert_any_call(first_identity)
        api.parameter_qualified_cost.assert_any_call(second_identity)
        projected = protocol.GrantCycle(phase=1).projection(
            {"measurement": [(4, 6), None]},
            [(2, 3), (2, 3)],
            1.5,
            None,
            (),
            0,
            0,
            target_members=(
                {
                    "first",
                },
                {
                    "second",
                },
            ),
        )
        self.assertIsNotNone(projected["first"])
        self.assertIsNone(projected["second"])
        archive = types.SimpleNamespace(
            controller=controller,
            changeset=7,
            catalog=catalog,
            packed_days={},
            planned_batches=Mock(
                return_value=(
                    (types.SimpleNamespace(name="archive-a", index=10),),
                    (types.SimpleNamespace(name="archive-b", index=11),),
                    (types.SimpleNamespace(name="archive-c", index=12),),
                )
            ),
        )
        archive_batches = tuple(archive.planned_batches.return_value)
        archive_identities = tuple(
            namespace["capture_read_plan"](
                archive, {definition.name: definition.index for definition in batch}
            )[0]
            for batch in archive_batches
        )
        coordinator.runtime.capture = archive
        coordinator._capture_wait_identity.return_value = (
            archive_identities[0],
            frozenset({"archive-member"}),
        )
        api.parameter_qualified_cost.side_effect = {
            archive_identities[0]: (5, 7),
            archive_identities[1]: (4, 6),
            archive_identities[2]: (3, 5),
        }.get
        self.assertEqual(
            coordinator._ordinary_projection_costs(
                snapshot, {"capture": None}, "capture", catalog
            ),
            [(5, 7), (4, 6), (3, 5)],
        )
        api.parameter_qualified_cost.assert_any_call(archive_identities[0])
        api.parameter_qualified_cost.assert_any_call(archive_identities[1])
        api.parameter_qualified_cost.reset_mock()
        api.parameter_qualified_cost.side_effect = {
            archive_identities[0]: (5, 7),
            archive_identities[2]: (3, 5),
        }.get
        prefix = coordinator._ordinary_projection_costs(
            snapshot, {"capture": None}, "capture", catalog
        )
        self.assertEqual(prefix, [(5, 7), None])
        self.assertEqual(api.parameter_qualified_cost.call_count, 2)
        for phase in range(len(protocol.ORDINARY_KINDS)):
            cycle = protocol.GrantCycle(phase=phase)
            args = ([(2, 3)] * 3, 1.5, None, (), 0, 0)
            self.assertEqual(
                cycle.projection({"capture": prefix}, *args),
                cycle.projection({"capture": [*prefix, (3, 5)]}, *args),
            )
        coordinator._measurement_retries = {"promoted": (1, 2, 3, 1, 5)}
        coordinator._measurement_first_due = {"first": (("context",), 90)}
        coordinator._due_measurement_plans.return_value = (missing, missing, None)
        coordinator._promoted_measurements.return_value = {"promoted"}
        api.parameter_qualified_cost.side_effect = {
            "operating-plan": (2, 3),
            physical: (1, 6),
            promoted_identity: (1, 6),
        }.get
        coordinator.data = snapshot
        api.parameter_transport_health.return_value = {
            "consecutive_transport_failures": 1,
            "physical_recovery_pending": False,
            "post_write_recovery": False,
            "recent_sessions": (
                {
                    "request_kind": "measurement",
                    "operation": "read",
                    "physical_grants": 0,
                    "entry_uncertain": False,
                    "acquisition_censored_interval": None,
                    "failure": {"phase": "acquire"},
                },
            ),
        }
        api.parameter_qualified_cost.reset_mock()
        self.assertEqual(
            project(coordinator, snapshot, requests, now)["status"], "estimated"
        )
        api.parameter_qualified_cost.assert_any_call("operating-plan")

    def test_relay_header_wait_revalidates_exact_due_members_and_owners(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name
            in ("_discovery_member_identities", "_discovery_wait_identity")
        ]
        namespace = {
            "plan_identity": protocol.plan_identity,
            "device_inventory": lambda data: data,
            "find_device": lambda inventory, address: inventory.get(address),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        capability = types.SimpleNamespace(
            controller="controller",
            group=types.SimpleNamespace(address=1),
            device="device",
        )
        snapshot = types.SimpleNamespace(
            controller="controller",
            changeset=1,
            capabilities={"first": capability, "second": capability},
            known_settings={},
            observation_times={"first": 1, "second": 1},
        )
        scope = parameters.RefreshScope(
            relays=True, relay_members=frozenset({"first", "second"})
        )
        requests = {"operating": scope}
        coordinator = types.SimpleNamespace(
            data=snapshot,
            telemetry=types.SimpleNamespace(
                last_update_success=True, data={1: "device"}
            ),
            api=types.SimpleNamespace(
                planned_relay_discovery_grants=Mock(return_value=(("header", ()),))
            ),
            _configuration_catalog=Mock(return_value=None),
            _configuration_hints=Mock(return_value={}),
        )
        coordinator._discovery_member_identities = types.MethodType(
            namespace["_discovery_member_identities"], coordinator
        )
        identify = namespace["_discovery_wait_identity"]
        initial = identify(coordinator, snapshot, "operating", requests)
        self.assertEqual(initial[0], "header")
        self.assertEqual(len(initial[1]), 2)
        self.cycle.defer_shared("operating", initial[1])
        snapshot.observation_times["first"] = 2
        current = identify(coordinator, snapshot, "operating", requests)
        self.assertEqual(len(initial[1] & current[2]), 1)
        self.cycle.phase = 2
        self.assertEqual(
            self.cycle.choose(
                {"operating", "static"}, current_wait=lambda _: current[2]
            ),
            "operating",
        )
        snapshot.observation_times["second"] = 2
        current = identify(coordinator, snapshot, "operating", requests)
        self.assertFalse(initial[1] & current[2])
        self.assertEqual(
            self.cycle.choose(
                {"operating", "static"}, current_wait=lambda _: current[2]
            ),
            "static",
        )
        coordinator.telemetry.data = {1: "replacement"}
        self.assertIsNone(identify(coordinator, snapshot, "operating", requests))

    def test_coordinator_projects_only_the_exact_next_operating_slice(self):
        from datetime import UTC, datetime, timedelta

        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "_ordinary_projection_costs",
                "_operating_projection_grants",
                "_discovery_member_identities",
                "_project_next_operating_grant",
                "capture_read_plan",
                "measurement_plan_identity",
                "bounded_measurement_plan",
            )
        ]
        namespace = {
            "is_operating_control": parameters.is_operating_control,
            "transport_requires_control_recovery": protocol.transport_requires_control_recovery,
            "plan_identity": protocol.plan_identity,
            "device_inventory": lambda data: data,
            "find_device": lambda inventory, address: inventory.get(address),
            "MIN_SCAN_INTERVAL": 5,
            "monotonic": lambda: 100,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        first = parameters.Setting("HC1_Betriebsart", 100, "A", "switch", True)
        second = parameters.Setting("HC2_Betriebsart", 200, "B", "switch", True)
        controller = object()
        now = datetime.now(UTC)
        snapshot = types.SimpleNamespace(
            controller=controller,
            configuration={
                "first": types.SimpleNamespace(setting=first),
                "second": types.SimpleNamespace(setting=second),
            },
            observation_times={
                "first": now - timedelta(seconds=30),
                "second": now - timedelta(seconds=10),
            },
        )
        scope = parameters.RefreshScope(
            names=frozenset({first.name, second.name}), routine=True
        )
        requests = {"operating": scope}
        api = types.SimpleNamespace(
            parameter_transport_health=Mock(return_value={}),
            planned_relay_discovery_grants=Mock(
                return_value=(("first-plan", (first,)), ("second-plan", (second,)))
            ),
            parameter_qualified_cost=Mock(return_value=(2, 3)),
            parameter_load_history=Mock(return_value=((90, 95),)),
            parameter_timing=Mock(
                return_value={
                    "communication_load": {"target_percent": 20},
                    "healthy_cooldown_seconds": 1.5,
                }
            ),
            parameter_cooldown_remaining=Mock(return_value=2),
        )
        coordinator = types.SimpleNamespace(
            has_priority_control_work=Mock(return_value=False),
            _mandatory_projection_costs=Mock(return_value=None),
            api=api,
            telemetry=types.SimpleNamespace(data={"live": True}),
            _configuration_hints=Mock(return_value={}),
            _configuration_catalog=Mock(return_value=None),
            _background_read_gap=Mock(return_value=1),
            _grant_cycle=protocol.GrantCycle(),
            _ordinary_projection_costs=Mock(return_value=None),
            _ordinary_plan_identity=Mock(return_value=None),
            _capture_wait_identity=Mock(return_value=None),
            runtime=types.SimpleNamespace(capture=None),
            _operating_targets={
                "first": parameters.OperatingTarget(
                    snapshot.observation_times["first"],
                    now + timedelta(seconds=2),
                    now,
                    ("first",),
                    70,
                    102,
                    100,
                ),
                "second": parameters.OperatingTarget(
                    snapshot.observation_times["second"],
                    now + timedelta(seconds=20),
                    now,
                    ("second",),
                    90,
                    120,
                    100,
                ),
            },
        )
        coordinator._operating_projection_grants = types.MethodType(
            namespace["_operating_projection_grants"], coordinator
        )
        coordinator._discovery_member_identities = types.MethodType(
            namespace["_discovery_member_identities"], coordinator
        )
        project = namespace["_project_next_operating_grant"]
        result = project(coordinator, snapshot, requests, now)
        self.assertEqual(result["status"], "estimated")
        self.assertEqual(result["scope"], "next_exact_operating_slice")
        self.assertFalse(result["guarantee"])
        self.assertEqual(result["assumption"], "currently_known_demand_only")
        self.assertEqual(result["members"], 2)
        self.assertEqual(result["remaining_members"], 0)
        self.assertEqual(result["plan_count"], 2)
        self.assertEqual(result["projected_finish_seconds"], 9.5)
        self.assertEqual(result["resource_floor_seconds"], 20)
        self.assertEqual(result["oldest_observation_age_seconds"], 30)
        self.assertEqual(result["fallback_target_shortfall_seconds"], 3)
        api.parameter_qualified_cost.assert_any_call("first-plan")
        api.parameter_qualified_cost.assert_any_call("second-plan")
        forward = project(coordinator, snapshot, requests, now + timedelta(minutes=5))
        self.assertEqual(forward["fallback_target_shortfall_seconds"], 3)
        self.assertEqual(forward["oldest_observation_age_seconds"], 30)
        coordinator._operating_targets["first"] = parameters.OperatingTarget(
            snapshot.observation_times["first"],
            now + timedelta(seconds=2),
            now,
            ("first",),
            None,
            102,
            100,
        )
        uncertain_age = project(coordinator, snapshot, requests, now)
        self.assertIsNone(uncertain_age["oldest_observation_age_seconds"])
        self.assertIsNone(uncertain_age["fallback_target_shortfall_seconds"])

        coordinator._operating_targets["first"] = parameters.OperatingTarget(
            snapshot.observation_times["first"],
            now + timedelta(seconds=10),
            now,
            ("first",),
            70,
            110,
            100,
        )
        self.assertEqual(
            project(coordinator, snapshot, requests, now)[
                "fallback_target_shortfall_seconds"
            ],
            0,
        )
        api.planned_relay_discovery_grants.return_value = (("both", (first, second)),)
        coordinator._operating_targets["second"] = parameters.OperatingTarget(
            snapshot.observation_times["second"],
            now - timedelta(seconds=2),
            now,
            ("second",),
            90,
            98,
            100,
        )
        self.assertEqual(
            project(coordinator, snapshot, requests, now)[
                "fallback_target_shortfall_seconds"
            ],
            7,
        )
        api.planned_relay_discovery_grants.return_value = (
            ("first-plan", (first,)),
            ("second-plan", (second,)),
        )
        coordinator._grant_cycle.phase = 2
        result = project(coordinator, snapshot, {**requests, "capture": None}, now)
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["reason"], "preceding_work_or_invalid_evidence")
        coordinator._grant_cycle.phase = 0
        api.parameter_qualified_cost.return_value = None
        unknown = project(coordinator, snapshot, requests, now)
        self.assertEqual(unknown["reason"], "compatible_cost_unknown")
        self.assertEqual(unknown["oldest_observation_age_seconds"], 30)
        self.assertIsNone(unknown["fallback_target_shortfall_seconds"])
        api.parameter_qualified_cost.side_effect = lambda identity: (
            (2, 3) if identity == "first-plan" else None
        )
        partial = project(coordinator, snapshot, requests, now)
        self.assertEqual(partial["reason"], "compatible_cost_unknown")
        self.assertEqual(partial["member_targets"], {"first": (5, 10)})
        api.parameter_qualified_cost.side_effect = None
        api.parameter_qualified_cost.return_value = None
        del snapshot.observation_times["first"]
        self.assertIsNone(
            project(coordinator, snapshot, requests, now)[
                "oldest_observation_age_seconds"
            ]
        )
        api.parameter_qualified_cost.return_value = (2, 3)
        self.assertIsNone(
            project(coordinator, snapshot, requests, now)[
                "fallback_target_shortfall_seconds"
            ]
        )
        api.parameter_load_history.return_value = None
        self.assertEqual(
            project(coordinator, snapshot, requests, now)["reason"],
            "load_history_unknown",
        )
        api.parameter_load_history.return_value = ((90, 95),)
        api.planned_relay_discovery_grants.return_value = None
        self.assertEqual(
            project(coordinator, snapshot, requests, now)["reason"],
            "exact_plan_unknown",
        )
        coordinator.has_priority_control_work.return_value = True
        self.assertEqual(
            project(coordinator, snapshot, requests, now)["reason"],
            "hard_work_pending",
        )
        api.planned_relay_discovery_grants.return_value = (
            ("first-plan", (first,)),
            ("second-plan", (second,)),
        )
        coordinator.has_priority_control_work.return_value = False
        baseline = project(coordinator, snapshot, requests, now)
        coordinator.has_priority_control_work.return_value = True
        coordinator._mandatory_projection_costs.return_value = [(1, 2)]
        with_hard_work = project(coordinator, snapshot, requests, now)
        self.assertEqual(with_hard_work["status"], "estimated")
        self.assertGreater(
            with_hard_work["projected_finish_seconds"],
            baseline["projected_finish_seconds"],
        )

        relay = types.SimpleNamespace(
            controller=controller,
            group=types.SimpleNamespace(address="relay-address"),
            device="relay-device",
            capabilities=(),
        )
        snapshot.capabilities = {"relay": relay}
        snapshot.known_settings = {}
        snapshot.observation_times["relay"] = now - timedelta(seconds=25)
        coordinator.telemetry.data = {"relay-address": "relay-device"}
        coordinator._operating_targets["relay"] = parameters.OperatingTarget(
            snapshot.observation_times["relay"],
            now + timedelta(seconds=15),
            now,
            ("relay",),
            70,
            115,
            100,
        )
        api.planned_relay_discovery_grants.return_value = (("relay-header", ()),)
        relay_scope = parameters.RefreshScope(
            names=frozenset({first.name}),
            relays=True,
            relay_members=frozenset({"relay"}),
            routine=True,
        )
        relay_result = project(coordinator, snapshot, {"operating": relay_scope}, now)
        self.assertEqual(relay_result["status"], "estimated")
        self.assertEqual(relay_result["members"], 1)
        self.assertEqual(relay_result["remaining_members"], 1)
        self.assertFalse(relay_result["projection_complete"])
        self.assertEqual(set(relay_result["member_targets"]), {"relay"})
        api.parameter_qualified_cost.assert_any_call("relay-header")

        relay_only = replace(relay_scope, names=frozenset())
        complete_relay = project(coordinator, snapshot, {"operating": relay_only}, now)
        self.assertTrue(complete_relay["projection_complete"])
        self.assertEqual(complete_relay["remaining_members"], 0)

        coordinator.telemetry.data = {"relay-address": "replacement"}
        invalid_owner = project(coordinator, snapshot, {"operating": relay_only}, now)
        self.assertEqual(invalid_owner["reason"], "member_scope_unknown")

    def test_operating_capacity_projection_drives_the_existing_request_planner(self):
        from datetime import UTC, datetime, timedelta

        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef) and node.name == "_ordinary_requests"
        )
        namespace = {"datetime": datetime, "UTC": UTC, "timedelta": timedelta}
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"),
            namespace,
        )
        now = datetime.now(UTC)
        preview = {"measurement": None}
        final = {"operating": object()}
        plan = Mock(side_effect=(preview, final))
        projection = {
            "status": "estimated",
            "projected_finish_seconds": 20,
            "resource_floor_seconds": 30,
            "member_targets": {"member": (20, 30)},
        }
        project = Mock(return_value=projection)
        coordinator = types.SimpleNamespace(
            _operational_refresh_interval=Mock(return_value=timedelta(seconds=15)),
            _operational_refresh_lead=Mock(return_value=timedelta(seconds=3)),
            _ordinary_requests_for_interval=plan,
            _project_next_operating_grant=project,
            _next_operating_projection=None,
        )

        self.assertIs(
            namespace["_ordinary_requests"](coordinator, "snapshot", now=now), final
        )
        first_call, second_call = plan.call_args_list
        self.assertIs(first_call.args[0], "snapshot")
        self.assertEqual(first_call.kwargs["interval"], timedelta(seconds=15))
        self.assertEqual(first_call.kwargs["lead"], timedelta(seconds=3))
        self.assertFalse(first_call.kwargs["persist_targets"])
        self.assertEqual(second_call.kwargs["interval"], timedelta(seconds=15))
        self.assertEqual(second_call.kwargs["lead"], timedelta(seconds=3))
        self.assertEqual(second_call.kwargs["member_projection"], {"member": (20, 30)})
        self.assertIs(
            first_call.kwargs["preparation"], second_call.kwargs["preparation"]
        )
        self.assertIs(project.call_args.args[0], "snapshot")
        self.assertEqual(project.call_args.args[1], preview)
        self.assertEqual(
            coordinator._next_operating_projection,
            {
                key: value
                for key, value in projection.items()
                if key != "member_targets"
            },
        )

    def test_inventory_rotation_keeps_its_existing_cohort_boundary(self):
        from datetime import UTC, datetime, timedelta

        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name == "_ordinary_requests_for_interval"
        )
        namespace = {
            "RefreshScope": parameters.RefreshScope,
            "datetime": datetime,
            "UTC": UTC,
            "timedelta": timedelta,
            "monotonic": lambda: 100,
            "disabled_static_setting_names": Mock(return_value=set()),
            "er": types.SimpleNamespace(
                async_get=Mock(),
                async_entries_for_config_entry=Mock(return_value=()),
            ),
            "dr": types.SimpleNamespace(async_get=Mock()),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"),
            namespace,
        )
        now = datetime(2026, 1, 1, tzinfo=UTC)

        failed_object = ("device", 0x7112)

        def inventory_request(saved_boundary, *, pending, completed=False):
            snapshot = types.SimpleNamespace(
                controller=object(),
                property_reasons={},
                retry_counts={},
                configuration={},
                capabilities={},
                inventory_cursor=None,
                inventory_pending=None,
                cached_selectors=frozenset(),
                selector_coverage={"pending": 0},
                hardware_pending=False,
                hardware_refresh_after=saved_boundary,
                restoration_read_names=Mock(return_value=frozenset()),
                due_scope=Mock(
                    return_value=types.SimpleNamespace(
                        names=frozenset(),
                        static_names=frozenset(),
                        relays=False,
                    )
                ),
                failed_recovery_scope=Mock(return_value=({failed_object}, set())),
                inventory_rotation_pending=Mock(return_value=pending),
            )
            coordinator = types.SimpleNamespace(
                telemetry=types.SimpleNamespace(
                    last_update_success=True,
                    observed_inventory=(),
                    entry_id="entry",
                    data={},
                ),
                runtime=types.SimpleNamespace(command_only=False),
                hass=object(),
                static_refresh_interval=timedelta(minutes=5),
                structural_refresh_interval=timedelta(minutes=15),
                _last_full_attempt=100 if completed else None,
                _hardware_refresh_after=None,
                _capture_waiting=False,
                _grant_cycle=types.SimpleNamespace(shared_wait=None),
                _configuration_catalog=Mock(return_value=None),
                _anchor_operating_targets=Mock(return_value={}),
                _operational_refresh_interval=Mock(return_value=timedelta(seconds=15)),
                _operational_refresh_lead=Mock(return_value=timedelta(seconds=3)),
                _due_measurement_plans=Mock(return_value=(None, {}, None)),
                _promoted_measurements=Mock(return_value=set()),
                _calibration_block_reason=Mock(return_value=None),
            )
            coordinator.runtime.performance_test = types.SimpleNamespace(
                due=Mock(return_value=True),
                peek_plan=Mock(return_value={"Schema": 86}),
            )
            preparation = {}
            requests = namespace["_ordinary_requests_for_interval"](
                coordinator,
                snapshot,
                now=now,
                interval=timedelta(seconds=15),
                lead=timedelta(seconds=3),
                preparation=preparation,
            )
            repeated = namespace["_ordinary_requests_for_interval"](
                coordinator,
                snapshot,
                now=now,
                interval=timedelta(seconds=15),
                lead=timedelta(seconds=3),
                preparation=preparation,
                member_projection={"member": (20, 30)},
            )
            self.assertEqual(repeated, requests)
            snapshot.restoration_read_names.assert_called_once()
            snapshot.failed_recovery_scope.assert_called_once()
            self.assertEqual(snapshot.due_scope.call_count, 2)
            self.assertEqual(coordinator._anchor_operating_targets.call_count, 2)
            coordinator._due_measurement_plans.assert_called_once()
            coordinator._promoted_measurements.assert_called_once()
            coordinator.runtime.performance_test.peek_plan.assert_called_once()
            return requests["inventory"]

        saved_boundary = now - timedelta(seconds=30)
        ongoing = inventory_request(saved_boundary, pending=True)
        self.assertEqual(ongoing.hardware_refresh_after, saved_boundary)
        self.assertEqual(ongoing.selector_renew_after, saved_boundary)
        self.assertFalse(ongoing.objects)

        next_cycle = inventory_request(saved_boundary, pending=False)
        self.assertEqual(next_cycle.hardware_refresh_after, now)
        self.assertEqual(next_cycle.selector_renew_after, now)
        retry = inventory_request(None, pending=False, completed=True)
        self.assertFalse(retry.rotate_inventory)
        self.assertEqual(retry.objects, {failed_object})

    def test_capacity_projection_counts_hard_grants_without_resetting_cursor(self):
        self.receipt("operating")
        cursor = self.cycle.phase, self.cycle.positions
        self.assertEqual(
            self.cycle.projection(
                {"measurement": [(2, 3)]},
                [(1, 2)],
                1,
                0.2,
                (),
                100,
                100,
                target_members=({"A"},),
                mandatory=((2, 3),),
            ),
            {"A": (10, 25)},
        )
        self.assertEqual(cursor, (self.cycle.phase, self.cycle.positions))
        self.assertEqual(
            self.cycle.projection(
                {"measurement": [(2, 3)]},
                [(1, 2)],
                1,
                0.2,
                (),
                100,
                100,
                target_members=({"A"},),
                mandatory=((2, 3),),
                gap_after=lambda kind, _occupied, _service: 0.5 if kind is None else 2,
            ),
            {"A": (10.5, 25)},
        )
        self.assertEqual(
            self.cycle.projection(
                {},
                [(1, 2)],
                1,
                None,
                (),
                100,
                100,
                target_members=({"A"},),
                mandatory=(None,),
            ),
            {"A": None},
        )

    def permit(
        self,
        owner,
        attempt,
        *,
        continuation=None,
        generation=1,
        kind="operating",
        entry_guard=None,
        plan_identity=None,
    ):
        base, effective = {
            "operating": ("P1", "P1"),
            "foreground": ("P1", "P1"),
            "promoted_measurement": ("P2", "P1"),
            "measurement": ("P2", "P2"),
            "promoted_static": ("P3", "P2"),
            "static": ("P3", "P3"),
            "inventory": ("P3", "P3"),
            "capture": ("P3", "P3"),
            "calibration": ("P3", "P3"),
            None: ("P0", "P0"),
        }[kind]
        return protocol.GrantPermit(
            protocol.GrantAuthority(
                attempt_id=attempt,
                coordinator=self.coordinator,
                transport=owner,
                controller="test-controller",
                changeset=123,
                scope=("relay",),
                kind=kind,
                base_priority=base,
                effective_priority=effective,
                generation=generation,
                continuation=continuation,
                entry_guard=entry_guard,
                plan_identity=plan_identity,
            )
        )

    def test_action_arriving_before_entry_preempts_the_unentered_grant(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name
            in (
                "_ordinary_entry_guard",
                "_hard_entry_guard",
                "_prioritize_control_recovery",
                "async_telemetry_updated",
                "async_unload_entry",
            )
        ]
        namespace = {
            "GrantNotReady": protocol.GrantNotReady,
            "callback": lambda method: method,
            "HomeAssistant": object,
            "DeltasolConfigEntry": object,
            "asyncio": asyncio,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        self.coordinator = types.SimpleNamespace(
            closing=False,
            runtime=types.SimpleNamespace(closing=False),
            _queued_actions=0,
            _control_recovery=False,
            _pending_relay_recovery=set(),
            _known_manual_relays=Mock(return_value=set()),
            _recovery_interval=Mock(return_value=None),
            last_update_success=True,
            telemetry=types.SimpleNamespace(last_update_success=True),
            data=None,
            _post_write_ready=Mock(),
            async_update_listeners=Mock(),
            stop_protocol_test=Mock(),
        )
        self.coordinator._hard_entry_guard = types.MethodType(
            namespace["_hard_entry_guard"], self.coordinator
        )
        guard = types.MethodType(namespace["_ordinary_entry_guard"], self.coordinator)
        prioritize = types.MethodType(
            namespace["_prioritize_control_recovery"], self.coordinator
        )
        telemetry_updated = types.MethodType(
            namespace["async_telemetry_updated"], self.coordinator
        )
        spec = importlib.util.spec_from_file_location(
            "_grant_preemption_peer", Path(__file__).with_name("qualify_ha.py")
        )
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        with fixture.VBusServer(("127.0.0.1", 0), fixture.VBusHandler) as server:
            server_thread = Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            owner = parameters.RelayParameters("127.0.0.1", "local-test")
            owner.bind_grant_owner(self.coordinator)
            self.coordinator.api = types.SimpleNamespace(
                wake_parameter_offer=Mock(wraps=owner.wake_offer_wait)
            )
            peer = fixture.Peer
            outcome = {}

            def read():
                return owner._read_only_session(
                    0x7112,
                    lambda session: session.read(0x7112, fixture.RELAY),
                    probe_gap=0,
                )

            prior = self.permit(owner, "prior")
            continuation = protocol.ReadResyncContinuation(prior.authority)
            permit = self.permit(
                owner, "ordinary-wait", continuation=continuation, entry_guard=guard
            )
            awaiting_offer = Event()
            claim_attempt = permit.claim_attempt

            def observe_attempt():
                claim_attempt()
                awaiting_offer.set()

            permit.claim_attempt = observe_attempt

            def run(current, result):
                try:
                    result["value"] = owner.execute_permitted(current, read)
                except (protocol.GrantNotReady, vbus.VBusError, OSError) as error:
                    result["error"] = error

            try:
                with patch.object(vbus, "VBUS_PORT", server.server_address[1]):
                    peer.offer_waiting.clear()
                    peer.offer_release.clear()
                    peer.hold_next_offer = True
                    grants_before = peer.grants
                    health_before = owner.transport_health()
                    worker = Thread(target=run, args=(permit, outcome))
                    worker.start()
                    try:
                        self.assertTrue(peer.offer_waiting.wait(5))
                        self.assertTrue(awaiting_offer.wait(5))
                        self.coordinator._queued_actions = 1
                        owner.wake_offer_wait()
                        worker.join(2)
                        self.assertFalse(worker.is_alive())
                    finally:
                        peer.offer_release.set()
                        worker.join(10)
                    self.assertFalse(worker.is_alive())
                    self.assertIsInstance(outcome.get("error"), protocol.GrantNotReady)
                    self.assertEqual(peer.grants, grants_before)
                    self.assertTrue(permit.disposition["deferred"])
                    self.assertEqual(permit.disposition["physical_grants"], 0)
                    self.assertFalse(permit.disposition["healthy_grant"])
                    self.assertFalse(continuation.attempted)
                    cycle = protocol.GrantCycle(coordinator=self.coordinator)
                    self.assertFalse(
                        cycle.observe(
                            "operating",
                            health_before,
                            owner.transport_health(),
                            permit=permit,
                        )
                    )
                    self.assertEqual(cycle.phase, 0)
                    sleep(owner.cooldown_remaining(probe_gap=0))
                    hard = self.permit(owner, "hard-next", kind=None)
                    self.assertEqual(owner.execute_permitted(hard, read), peer.mode)
                    self.assertEqual(peer.grants, grants_before + 1)
                    self.assertTrue(hard.disposition["healthy_grant"])
                    self.coordinator._queued_actions = 0
                    sleep(owner.cooldown_remaining(probe_gap=0))
                    resumed = self.permit(
                        owner,
                        "ordinary-resumed",
                        continuation=continuation,
                        entry_guard=guard,
                    )
                    self.assertEqual(owner.execute_permitted(resumed, read), peer.mode)
                    self.assertTrue(continuation.attempted)
                    self.assertEqual(peer.grants, grants_before + 2)

                    sleep(owner.cooldown_remaining(probe_gap=0))
                    peer.offer_waiting.clear()
                    peer.offer_release.clear()
                    peer.hold_next_offer = True
                    recovery_continuation = protocol.ReadResyncContinuation(
                        self.permit(owner, "recovery-prior").authority
                    )
                    recovery_wait = self.permit(
                        owner,
                        "recovery-wait",
                        continuation=recovery_continuation,
                        entry_guard=guard,
                    )
                    recovery_attempt = Event()
                    claim_recovery = recovery_wait.claim_attempt

                    def observe_recovery_attempt():
                        claim_recovery()
                        recovery_attempt.set()

                    recovery_wait.claim_attempt = observe_recovery_attempt
                    recovery_outcome = {}
                    health_before_recovery = owner.transport_health()
                    worker = Thread(target=run, args=(recovery_wait, recovery_outcome))
                    worker.start()
                    try:
                        self.assertTrue(peer.offer_waiting.wait(5))
                        self.assertTrue(recovery_attempt.wait(5))
                        prioritize(request_telemetry=False)
                        worker.join(2)
                        self.assertFalse(worker.is_alive())
                    finally:
                        peer.offer_release.set()
                        worker.join(10)
                    self.assertIsInstance(
                        recovery_outcome.get("error"), protocol.GrantNotReady
                    )
                    self.assertEqual(recovery_wait.disposition["physical_grants"], 0)
                    self.assertFalse(recovery_continuation.attempted)
                    self.assertFalse(
                        cycle.observe(
                            "operating",
                            health_before_recovery,
                            owner.transport_health(),
                            permit=recovery_wait,
                        )
                    )
                    self.assertEqual(peer.grants, grants_before + 2)
                    self.coordinator.telemetry.last_update_success = False
                    sleep(owner.cooldown_remaining(probe_gap=0))
                    peer.offer_waiting.clear()
                    peer.offer_release.clear()
                    peer.hold_next_offer = True
                    source_wait = self.permit(owner, "source-wait", entry_guard=guard)
                    source_attempt = Event()
                    claim_source = source_wait.claim_attempt

                    def observe_source_attempt():
                        claim_source()
                        source_attempt.set()

                    source_wait.claim_attempt = observe_source_attempt
                    source_outcome = {}
                    worker = Thread(target=run, args=(source_wait, source_outcome))
                    worker.start()
                    try:
                        self.assertTrue(peer.offer_waiting.wait(5))
                        self.assertTrue(source_attempt.wait(5))
                        self.coordinator.telemetry.last_update_success = True
                        wake_count = (
                            self.coordinator.api.wake_parameter_offer.call_count
                        )
                        telemetry_updated()
                        self.assertEqual(
                            self.coordinator.api.wake_parameter_offer.call_count,
                            wake_count + 1,
                        )
                        worker.join(2)
                        self.assertFalse(worker.is_alive())
                    finally:
                        peer.offer_release.set()
                        worker.join(10)
                    self.assertIsInstance(
                        source_outcome.get("error"), protocol.GrantNotReady
                    )
                    self.assertEqual(source_wait.disposition["physical_grants"], 0)
                    self.assertEqual(peer.grants, grants_before + 2)
                    self.coordinator.telemetry.last_update_success = False
                    sleep(owner.cooldown_remaining(probe_gap=0))
                    fallback = self.permit(owner, "outage-fallback", entry_guard=guard)
                    self.assertEqual(owner.execute_permitted(fallback, read), peer.mode)
                    self.assertTrue(fallback.disposition["healthy_grant"])
                    self.assertEqual(peer.grants, grants_before + 3)
                    self.coordinator.telemetry.last_update_success = True
                    self.coordinator._control_recovery = False

                    sleep(owner.cooldown_remaining(probe_gap=0))
                    peer.offer_waiting.clear()
                    peer.offer_release.clear()
                    peer.hold_next_offer = True
                    unload_wait = self.permit(owner, "unload-wait", entry_guard=guard)
                    unload_attempt = Event()
                    claim_unload = unload_wait.claim_attempt

                    def observe_unload_attempt():
                        claim_unload()
                        unload_attempt.set()

                    unload_wait.claim_attempt = observe_unload_attempt
                    unload_outcome = {}
                    worker = Thread(target=run, args=(unload_wait, unload_outcome))
                    worker.start()
                    try:
                        self.assertTrue(peer.offer_waiting.wait(5))
                        self.assertTrue(unload_attempt.wait(5))

                        async def unload_while_held():
                            runtime = self.coordinator.runtime
                            runtime.coordinator = types.SimpleNamespace(
                                stop_passive_publication=Mock()
                            )
                            runtime.vbus_coordinator = self.coordinator
                            runtime.passive_catalog_task = None
                            runtime.capture_task = None
                            runtime.parameter_start_task = (
                                asyncio.get_running_loop().create_future()
                            )
                            entry = types.SimpleNamespace(runtime_data=runtime)
                            wake_count = (
                                self.coordinator.api.wake_parameter_offer.call_count
                            )
                            task = asyncio.create_task(
                                namespace["async_unload_entry"](None, entry)
                            )
                            try:
                                await asyncio.sleep(0)
                                self.assertTrue(runtime.closing)
                                self.assertEqual(
                                    self.coordinator.api.wake_parameter_offer.call_count,
                                    wake_count + 1,
                                )
                                await asyncio.to_thread(worker.join, 2)
                                self.assertFalse(worker.is_alive())
                            finally:
                                task.cancel()
                                await asyncio.gather(task, return_exceptions=True)

                        asyncio.run(unload_while_held())
                    finally:
                        peer.offer_release.set()
                        worker.join(10)
                    self.assertIsInstance(
                        unload_outcome.get("error"), protocol.GrantNotReady
                    )
                    self.assertEqual(unload_wait.disposition["physical_grants"], 0)
                    self.assertEqual(peer.grants, grants_before + 3)
                    self.coordinator.runtime.closing = False
                    self.coordinator.closing = False

                    sleep(owner.cooldown_remaining(probe_gap=0))
                    peer.offer_waiting.clear()
                    peer.offer_release.clear()
                    peer.hold_next_offer = True
                    hard_wait = self.permit(
                        owner,
                        "hard-unload-wait",
                        kind=None,
                        entry_guard=self.coordinator._hard_entry_guard,
                    )
                    hard_attempt = Event()
                    claim_hard = hard_wait.claim_attempt

                    def observe_hard_attempt():
                        claim_hard()
                        hard_attempt.set()

                    hard_wait.claim_attempt = observe_hard_attempt
                    hard_outcome = {}
                    worker = Thread(target=run, args=(hard_wait, hard_outcome))
                    worker.start()
                    try:
                        self.assertTrue(peer.offer_waiting.wait(5))
                        self.assertTrue(hard_attempt.wait(5))
                        asyncio.run(unload_while_held())
                    finally:
                        peer.offer_release.set()
                        worker.join(10)
                    self.assertIsInstance(
                        hard_outcome.get("error"), protocol.GrantNotReady
                    )
                    self.assertTrue(hard_wait.disposition["deferred"])
                    self.assertEqual(hard_wait.disposition["physical_grants"], 0)
                    self.assertEqual(peer.grants, grants_before + 3)
                    self.coordinator.runtime.closing = False
                    self.coordinator.closing = False

                    sleep(owner.cooldown_remaining(probe_gap=0))
                    confirm_recovery = owner._confirm_physical_recovery

                    def queue_at_offer(master):
                        confirm_recovery(master)
                        self.coordinator._queued_actions = 1

                    last_boundary = self.permit(
                        owner, "queued-at-offer", entry_guard=guard
                    )
                    with (
                        patch.object(
                            owner,
                            "_confirm_physical_recovery",
                            side_effect=queue_at_offer,
                        ),
                        self.assertRaises(protocol.GrantNotReady),
                    ):
                        owner.execute_permitted(last_boundary, read)
                    self.assertTrue(last_boundary.disposition["deferred"])
                    self.assertEqual(last_boundary.disposition["physical_grants"], 0)
                    self.assertEqual(peer.grants, grants_before + 3)
                    self.coordinator._queued_actions = 0
                    sleep(owner.cooldown_remaining(probe_gap=0))
                    peer.offer_waiting.clear()
                    peer.offer_release.clear()
                    peer.hold_next_grant = True
                    entered = self.permit(owner, "already-entered", entry_guard=guard)
                    entered_outcome = {}
                    worker = Thread(target=run, args=(entered, entered_outcome))
                    worker.start()
                    try:
                        self.assertTrue(peer.offer_waiting.wait(5))
                        self.coordinator._queued_actions = 1
                        self.coordinator.runtime.closing = True
                        self.coordinator.closing = True
                        owner.wake_offer_wait()
                        worker.join(0.1)
                        self.assertTrue(worker.is_alive())
                    finally:
                        peer.offer_release.set()
                        worker.join(10)
                    self.assertFalse(worker.is_alive())
                    self.assertEqual(entered_outcome.get("value"), peer.mode)
                    self.assertTrue(entered.disposition["healthy_grant"])
                    self.assertEqual(peer.grants, grants_before + 4)
                    self.coordinator.runtime.closing = False
                    self.coordinator.closing = False
                    sleep(owner.cooldown_remaining(probe_gap=0))
                    hard = self.permit(owner, "hard-after-entry", kind=None)
                    self.assertEqual(owner.execute_permitted(hard, read), peer.mode)
                    self.assertEqual(peer.grants, grants_before + 5)
            finally:
                peer.offer_release.set()
                owner.close()
                server.shutdown()
                server_thread.join(2)

    def test_direct_owner_close_wakes_before_draining(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "async_close"
        )
        events = []

        async def run_job(*_args):
            events.append("drain")

        namespace = {"asyncio": asyncio, "run_parameter_job": run_job}
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"),
            namespace,
        )
        coordinator = types.SimpleNamespace(
            closing=False,
            api=types.SimpleNamespace(
                wake_parameter_offer=Mock(side_effect=lambda: events.append("wake")),
                close_parameter_connection=Mock(),
                parameter_cooldown_remaining=Mock(return_value=0),
            ),
            stop_protocol_test=Mock(),
            _protocol_test_task=None,
            _lock=asyncio.Lock(),
            hass=object(),
        )
        asyncio.run(namespace["async_close"](coordinator))
        self.assertTrue(coordinator.closing)
        self.assertEqual(events, ["wake", "drain"])

    def test_coordinator_binds_shutdown_guard_to_hard_grants(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name
            in ("_ordinary_entry_guard", "_hard_entry_guard", "_async_physical_grant")
        ]

        async def execute(*_args):
            return "result"

        namespace = {
            "asyncio": asyncio,
            "GrantNotReady": protocol.GrantNotReady,
            "VBusError": vbus.VBusError,
            "run_parameter_job": execute,
            "uuid4": uuid4,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        scheduled_refreshes = []

        async def refresh():
            return None

        def create_task(coroutine):
            scheduled_refreshes.append(coroutine)
            coroutine.close()

        api = types.SimpleNamespace(
            parameter_permit=Mock(side_effect=lambda **authority: authority),
            parameter_transport_health=Mock(return_value={}),
            execute_parameter_grant=Mock(),
        )
        coordinator = types.SimpleNamespace(
            _check_open=Mock(),
            runtime=types.SimpleNamespace(closing=False),
            closing=False,
            async_refresh=refresh,
            _queued_actions=0,
            _control_recovery=False,
            telemetry=types.SimpleNamespace(last_update_success=True),
            data=types.SimpleNamespace(controller="owner", changeset=123),
            api=api,
            hass=types.SimpleNamespace(async_create_task=create_task),
            _grant_cycle=types.SimpleNamespace(
                observe=Mock(return_value=False), shared_wait=None
            ),
            _ordinary_requests=Mock(return_value={"operating": object()}),
            _ordinary_plan_identity=Mock(
                return_value=("physical", frozenset({"owed"}), frozenset({"owed"}))
            ),
            _capture_waiting=False,
            _capture_turn=asyncio.Event(),
            has_priority_control_work=Mock(return_value=False),
            _ordinary_kind=Mock(return_value="operating"),
        )
        coordinator._ordinary_entry_guard = types.MethodType(
            namespace["_ordinary_entry_guard"], coordinator
        )
        coordinator._hard_entry_guard = types.MethodType(
            namespace["_hard_entry_guard"], coordinator
        )
        grant = types.MethodType(namespace["_async_physical_grant"], coordinator)
        self.assertEqual(asyncio.run(grant("operating", object())), "result")
        self.assertFalse(scheduled_refreshes)
        guard = api.parameter_permit.call_args.kwargs["entry_guard"]
        guard()
        coordinator._capture_waiting = True
        coordinator._grant_cycle.observe.return_value = True
        asyncio.run(grant("operating", object()))
        self.assertEqual(len(scheduled_refreshes), 1)
        self.assertTrue(coordinator._capture_turn.is_set())
        coordinator._capture_waiting = False
        asyncio.run(grant("operating", object()))
        self.assertEqual(len(scheduled_refreshes), 2)
        coordinator._ordinary_kind.return_value = None
        asyncio.run(grant("operating", object()))
        self.assertEqual(len(scheduled_refreshes), 2)
        coordinator.has_priority_control_work.return_value = True
        asyncio.run(grant("operating", object()))
        self.assertEqual(len(scheduled_refreshes), 3)
        coordinator.has_priority_control_work.return_value = False
        coordinator._ordinary_kind.return_value = "operating"
        coordinator._grant_cycle.shared_wait = ("operating", frozenset({"owed"}))
        asyncio.run(grant("operating", object(), plan_identity="physical"))
        self.assertEqual(
            coordinator._grant_cycle.observe.call_args.kwargs["members"], {"owed"}
        )
        asyncio.run(grant("operating", object(), plan_identity="different"))
        self.assertFalse(coordinator._grant_cycle.observe.call_args.kwargs["members"])
        coordinator._queued_actions = 1
        with self.assertRaises(protocol.GrantNotReady):
            guard()
        asyncio.run(grant(None, object(), hard_reason="action"))
        hard_guard = api.parameter_permit.call_args.kwargs["entry_guard"]
        self.assertIsNotNone(hard_guard)
        hard_guard()
        scope = parameters.RefreshScope(
            names=frozenset({"Required"}), owners=frozenset({"Timer"})
        )
        for reason, priority in (
            ("control_recovery", "P1"),
            ("dependency", "P1"),
            ("action_dependency", "P0"),
            ("uncertain_write", "P0"),
        ):
            asyncio.run(
                grant(
                    None,
                    object(),
                    scope=scope,
                    hard_reason=reason,
                    plan_identity="exact-plan",
                )
            )
            authority = api.parameter_permit.call_args.kwargs
            self.assertEqual(authority["base_priority"], priority)
            self.assertEqual(authority["effective_priority"], priority)
            self.assertIs(authority["scope"], scope)
            self.assertEqual(authority["plan_identity"], "exact-plan")
        coordinator.closing = True
        with self.assertRaises(protocol.GrantNotReady):
            hard_guard()

    def test_required_recovery_projection_uses_dispatch_scope_and_intent(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name in ("_required_read_scope", "_mandatory_projection_costs")
        ]
        namespace = {"RefreshScope": parameters.RefreshScope}
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        snapshot = types.SimpleNamespace(
            controller="controller",
            changeset=123,
            returning_relay_recovery=Mock(return_value=set()),
            recovery_setting_names=Mock(return_value={"operating"}),
            recovery_relay_batch=Mock(side_effect=lambda relays, _: relays),
        )
        owner = types.SimpleNamespace(
            _queued_actions=0,
            _observations_restored=True,
            _pending_relay_recovery={"manual"},
            _pending_names={"base"},
            _pending_weekly_owners=set(),
            _control_recovery=True,
            _post_write_transport_cap=None,
            last_update_success=True,
            telemetry=types.SimpleNamespace(observed_inventory=(), data={}),
            api=types.SimpleNamespace(
                parameter_transport_health=Mock(return_value={}),
                planned_relay_discovery_grants=Mock(return_value=(("exact", ()),)),
                parameter_qualified_cost=Mock(return_value=(1, 2)),
            ),
            _configuration_hints=Mock(return_value={}),
        )
        owner._required_read_scope = types.MethodType(
            namespace["_required_read_scope"], owner
        )
        project = types.MethodType(namespace["_mandatory_projection_costs"], owner)
        for uncertain, relays in (
            (False, {"manual"}),
            (False, set()),
            (True, {"manual"}),
        ):
            with self.subTest(uncertain=uncertain, relays=relays):
                owner._pending_relay_recovery = relays
                owner.api.parameter_transport_health.return_value = {
                    "post_write_recovery": uncertain
                }
                owner._post_write_transport_cap = (
                    types.SimpleNamespace(
                        controller="controller",
                        changeset=123,
                        setting=types.SimpleNamespace(name="target"),
                    )
                    if uncertain
                    else None
                )
                project(snapshot, None)
                projected = owner.api.planned_relay_discovery_grants.call_args.kwargs[
                    "scope"
                ]
                dispatched = owner._required_read_scope(
                    snapshot, relays=relays, names={"base", "operating"}
                )
                self.assertEqual(projected, dispatched)
                self.assertEqual(
                    projected.intent,
                    "uncertain_write" if uncertain else "control_recovery",
                )
                if uncertain:
                    self.assertEqual(projected.names, {"target"})
                    self.assertFalse(projected.relays)
                    self.assertFalse(projected.recovery_relays)
                elif not relays:
                    self.assertTrue(projected.relays)
                    self.assertEqual(projected.names, {"base", "operating"})

    def test_native_actions_wake_the_existing_offer_wait(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name in ("async_set_configuration", "async_set_mode")
        ]
        from datetime import UTC, datetime
        from time import monotonic

        namespace = {
            "asyncio": asyncio,
            "datetime": datetime,
            "UTC": UTC,
            "monotonic": monotonic,
            "VBusError": vbus.VBusError,
            "HomeAssistantError": RuntimeError,
            "ERROR_CODES": {},
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(source), "exec"),
            namespace,
        )
        coordinator = types.SimpleNamespace(
            _local_refusal_scope=None,
            _queued_actions=0,
            api=types.SimpleNamespace(wake_parameter_offer=Mock()),
            data=None,
            command_binding=Mock(return_value=None),
            _async_set_configuration=AsyncMock(),
            _async_set_mode=AsyncMock(),
            recent_relay_actions=(),
        )

        def verify_queued():
            self.assertEqual(coordinator._queued_actions, 1)

        coordinator.api.wake_parameter_offer.side_effect = verify_queued
        asyncio.run(namespace["async_set_configuration"](coordinator, "property", 1))
        asyncio.run(namespace["async_set_mode"](coordinator, "relay", "Auto"))
        self.assertEqual(coordinator.api.wake_parameter_offer.call_count, 2)
        coordinator.command_binding.assert_called_once_with("relay")
        self.assertEqual(coordinator._queued_actions, 0)
        coordinator.api.wake_parameter_offer.side_effect = RuntimeError("wake failure")
        with self.assertRaisesRegex(RuntimeError, "wake failure"):
            asyncio.run(
                namespace["async_set_configuration"](coordinator, "property", 1)
            )
        self.assertEqual(coordinator._queued_actions, 0)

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

    def test_nine_eligible_kinds_use_actual_peer_grants(self):
        self.cycle = protocol.GrantCycle(coordinator=self.coordinator)
        spec = importlib.util.spec_from_file_location(
            "_grant_protocol_fair_peer", Path(__file__).with_name("qualify_ha.py")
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

                    eligible = set().union(*protocol.ORDINARY_KINDS)
                    served = []
                    for sequence in range(16):
                        if sequence == 3:
                            cursor = self.cycle.phase, self.cycle.positions
                            hard = self.permit(owner, "hard", kind=None)
                            sleep(owner.cooldown_remaining(probe_gap=0))
                            before = owner.transport_health()
                            grants = peer.grants
                            self.assertEqual(
                                owner.execute_permitted(hard, read), peer.mode
                            )
                            self.assertEqual(peer.grants, grants + 1)
                            self.assertTrue(
                                self.cycle.observe(
                                    None, before, owner.transport_health(), permit=hard
                                )
                            )
                            self.assertEqual(
                                cursor, (self.cycle.phase, self.cycle.positions)
                            )
                        selected = self.cycle.choose(eligible)
                        permit = self.permit(owner, f"fair-{sequence}", kind=selected)
                        sleep(owner.cooldown_remaining(probe_gap=0))
                        before = owner.transport_health()
                        grants = peer.grants
                        self.assertEqual(
                            owner.execute_permitted(permit, read), peer.mode
                        )
                        self.assertEqual(peer.grants, grants + 1)
                        after = owner.transport_health()
                        self.assertTrue(
                            self.cycle.observe(selected, before, after, permit=permit)
                        )
                        self.assertFalse(
                            self.cycle.observe(selected, before, after, permit=permit)
                        )
                        served.append(selected)
                    self.assertEqual(set(served), eligible)
                    self.assertEqual(
                        served[:4],
                        ["operating", "measurement", "static", "promoted_measurement"],
                    )
                    for kinds, bound in zip(
                        protocol.ORDINARY_KINDS,
                        (9, 6, 12),
                        strict=True,
                    ):
                        for kind in kinds:
                            self.assertLess(served.index(kind), bound)
            finally:
                owner.close()
                server.shutdown()
                thread.join(2)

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
                    self.assertIs(
                        permit.disposition, owner._health["recent_sessions"][-1]
                    )
                    unrelated = dict(permit.disposition)
                    self.assertFalse(
                        self.cycle.observe(
                            "operating",
                            {"sessions": 0},
                            {"recent_sessions": [unrelated]},
                            permit=permit,
                        )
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
                    self.assertEqual(
                        owner.transport_health()["sessions"], lost["sessions"]
                    )
                    self.assertEqual(deferred.disposition["permit_id"], "deferred")
                    self.assertFalse(deferred.disposition["acquisition_attempted"])
                    self.assertEqual(deferred.disposition["physical_grants"], 0)
                    self.assertEqual(deferred.disposition["occupied_seconds"], 0)
                    self.assertFalse(deferred.disposition["healthy_grant"])
                    self.assertEqual(deferred.disposition["failure"], "grant_not_ready")
                    self.assertFalse(
                        self.cycle.observe(
                            "operating", lost, owner.transport_health(), permit=deferred
                        )
                    )

                    preflight = self.permit(owner, "preflight")

                    def reject_before_session():
                        raise vbus.VBusError("preflight rejected")

                    with self.assertRaisesRegex(vbus.VBusError, "preflight rejected"):
                        owner.execute_permitted(preflight, reject_before_session)
                    self.assertFalse(preflight.attempted)
                    self.assertEqual(
                        preflight.disposition["failure"], "pre_entry_exception"
                    )
                    self.assertIsNone(preflight.disposition["operation"])
                    self.assertEqual(
                        owner.transport_health()["sessions"], lost["sessions"]
                    )

                    stopped = self.permit(owner, "stopped")
                    stop = Event()
                    stop.set()

                    def stopped_read():
                        with owner._session(
                            0x7112, reuse=True, probe_gap=0, test_stop=stop
                        ):
                            self.fail("A stopped test must not enter")

                    with (
                        patch.object(owner, "cooldown_remaining", return_value=0),
                        self.assertRaises(vbus.VBusError),
                    ):
                        owner.execute_permitted(stopped, stopped_read)
                    self.assertFalse(stopped.attempted)
                    self.assertEqual(
                        stopped.disposition["failure"], "protocol_test_stopped"
                    )
                    self.assertEqual(
                        owner.transport_health()["sessions"], lost["sessions"]
                    )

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

    def test_unconfirmed_release_requires_recovery_before_next_grant(self):
        spec = importlib.util.spec_from_file_location(
            "_grant_recovery_peer", Path(__file__).with_name("qualify_ha.py")
        )
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        with fixture.VBusServer(("127.0.0.1", 0), fixture.VBusHandler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            owner = parameters.RelayParameters(
                "127.0.0.1", "local-test", maximum_load=20
            )
            owner.bind_grant_owner(self.coordinator)
            peer = fixture.Peer
            try:
                with (
                    patch.object(vbus, "VBUS_PORT", server.server_address[1]),
                    patch.object(peer, "keep_connected", True),
                    patch.object(peer, "failed_release_sessions", 1),
                ):

                    def read():
                        return owner._read_only_session(
                            0x7112,
                            lambda session: session.read(0x7112, fixture.RELAY),
                            probe_gap=0,
                        )

                    failed = self.permit(owner, "release-failed")
                    with self.assertRaises(vbus.VBusTransientError):
                        owner.execute_permitted(failed, read)
                    receipt = failed.disposition
                    self.assertTrue(receipt["occupied_censored"])
                    self.assertTrue(receipt["observed_occupied_intervals"])
                    self.assertEqual(receipt["grant_intervals"], ())
                    self.assertTrue(
                        owner.transport_health()["physical_recovery_pending"]
                    )
                    self.assertIsNone(owner.load_history())
                    with self.assertRaises(vbus.VBusError):
                        owner._confirm_physical_recovery(0x7113)
                    self.assertTrue(
                        owner.transport_health()["physical_recovery_pending"]
                    )

                    sleep(owner.cooldown_remaining())
                    before = peer.grants
                    prior_health = owner.transport_health()
                    deferred = self.permit(owner, "ordinary-after-fault")
                    with self.assertRaises(protocol.GrantNotReady):
                        owner.execute_permitted(deferred, read)
                    self.assertEqual(peer.grants, before)
                    self.assertFalse(
                        owner.transport_health()["physical_recovery_pending"]
                    )
                    self.assertEqual(deferred.disposition["physical_grants"], 0)
                    self.assertTrue(deferred.disposition["deferred"])
                    self.assertIsNone(deferred.disposition["failure"])
                    self.assertEqual(
                        owner.transport_health()["failed_sessions"],
                        prior_health["failed_sessions"],
                    )
                    self.assertEqual(
                        owner.transport_health()["failure_counts"],
                        prior_health["failure_counts"],
                    )
                    self.assertTrue(owner.communication_load()["censored"])
                    self.assertIsNone(owner.load_history())
                    self.assertGreater(owner.load_wait(candidate_cost=60), 0)

                    sleep(owner.cooldown_remaining())
                    hard = self.permit(owner, "hard-after-recovery", kind=None)
                    self.assertEqual(owner.execute_permitted(hard, read), peer.mode)
                    self.assertEqual(peer.grants, before + 1)
                    self.assertTrue(hard.disposition["healthy_grant"])
            finally:
                owner.close()
                server.shutdown()
                thread.join(2)
