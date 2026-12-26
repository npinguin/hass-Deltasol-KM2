"""Source-level dashboard authorization and native action contract regression."""

import ast
import base64
import gzip
import hashlib
import importlib
import json
import re
import sys
import types
import unittest
from dataclasses import replace
from math import isclose, isfinite
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

PATH = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "deltasol"
    / "dashboard.py"
)


# Use the same ordinary module imports as the existing discovery source tests.
# Only HA-bound dashboard functions need the isolated source-level namespace.
package = types.ModuleType("_deltasol_dashboard_tests")
package.__path__ = [str(PATH.parent)]
sys.modules[package.__name__] = package
configuration = importlib.import_module(f"{package.__name__}.configuration")
diagnostics = importlib.import_module(f"{package.__name__}.diagnostics")
parameters = importlib.import_module(f"{package.__name__}.parameters")
bx_plus = importlib.import_module(f"{package.__name__}.bx_plus")


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Execute the actual pure policy functions without loading HA.
        tree = ast.parse(PATH.read_text(encoding="utf-8"))
        functions = {
            "enabled",
            "engineering_enabled",
            "capability_access",
            "relay_auto_recovery",
            "capability_section",
            "capability_role",
            "capability_availability",
            "pending_control_verification",
            "inherit_object_section",
            "engineering_catalogue",
            "pack_engineering_report",
            "object_kind",
            "network_object_status",
            "observed_result",
            "action_error_code",
            "scoped_control",
            "service_request",
            "telemetry_evidence",
            "device_belongs_to_entry",
            "dashboard_device_matches",
            "physical_input_port",
            "dashboard_route_category",
            "visible_native_device",
            "relationship_target_index",
            "weekly_reference_sources",
            "function_reference_sources",
            "relay_output_sources",
            "controller_reference_owner_readable",
            "project_native_inventory",
            "reconcile_native_relationships",
            "scoped_native_reference_evidence",
            "conflicting_function_slots",
            "installation_configuration",
            "dashboard_projection_update",
            "dashboard_registry_scope",
            "dashboard_observation_baseline",
            "dashboard_observation_update",
            "native_sensor_observation",
        }
        cls.ns = {
            "ConfigEntryState": SimpleNamespace(LOADED="loaded"),
            "DOMAIN": "deltasol",
            "DeviceInfo": dict,
            "CONF_DASHBOARD": "enable_dashboard",
            "CONF_ENGINEERING": "show_engineering",
            "CONF_KEEP_CONNECTED": "keep_connected",
            "CONF_SCAN_INTERVAL": "scan_interval",
            "CONF_HOST": "host",
            "CONF_PORT": "port",
            "CONF_PASSWORD": "password",
            "CONF_API_KEY": "api_key",
            "CONF_VBUS_PASSWORD": "vbus_password",
            "CONF_VBUS_COMMAND_ONLY": "vbus_command_only_test",
            "CONF_VBUS_MAX_LOAD": "vbus_maximum_load",
            "CONF_VBUS_PERFORMANCE": "periodic_vbus_performance_test",
            "CONF_HTTP_PACKET_FRESHNESS": "http_packet_freshness_seconds",
            "CONF_VBUS_OPERATIONAL_MINIMUM": "vbus_operational_minimum_seconds",
            "CONF_STATIC_REFRESH": "static_refresh_seconds",
            "CONF_STRUCTURAL_REFRESH": "structural_refresh_seconds",
            "CONF_PERFORMANCE_DAYS": "performance_recalibration_days",
            "timing_option": importlib.import_module(
                f"{package.__name__}.const"
            ).timing_option,
            "DEFAULT_HTTP_MINIMUM_INTERVAL": 0,
            "communication_options": importlib.import_module(
                f"{package.__name__}.const"
            ).communication_options,
            "POLICY_CONTROL": "control",
            "POLICY_READ": "read",
            "OBSERVED_MODES": {0: "Off", 1: "Min", 2: "Auto", 3: "Max", 4: "On"},
            "HomeAssistantError": ValueError,
            "isclose": isclose,
            "isfinite": isfinite,
            "is_operating_control": configuration.is_operating_control,
            "capability_device_key": configuration.capability_device_key,
            "physical_registry_identifiers": configuration.physical_registry_identifiers,
            "http_field_identity": configuration.http_field_identity,
            "Dependency": configuration.Dependency,
            "AnyDependencies": configuration.AnyDependencies,
            "ActorReferences": configuration.ActorReferences,
            "project_assignments": configuration.project_assignments,
            "native_reference_sources": parameters.native_reference_sources,
            "re": re,
            "sha256": hashlib.sha256,
            "base64": base64,
            "gzip": gzip,
            "json": json,
        }
        tree.body = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name in functions
        ]
        exec(compile(tree, str(PATH), "exec"), cls.ns)  # noqa: S102
        mapper = PATH.with_name("configuration_entity.py")
        mapper_tree = ast.parse(mapper.read_text(encoding="utf-8"))
        mapper_tree.body = [
            node
            for node in mapper_tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name
            in (
                "native_function_device_plan",
                "native_registry_matches",
                "native_physical_matches",
                "native_read_only_owner",
                "native_function_publishable",
                "logical_function_device_info",
            )
        ]
        exec(compile(mapper_tree, str(mapper), "exec"), cls.ns)  # noqa: S102

    def test_shared_physical_aliases_preserve_ambiguity_and_legacy_owner(self):
        native = configuration.DeviceIdentity(0, 0x6651, "EM #1", "gateway")
        pair = configuration.physical_registry_identifiers(native, "deltasol")
        self.assertEqual(
            pair,
            (("deltasol", "vbus:gateway/00/6651"), ("deltasol", "gateway_EM #1")),
        )
        other = replace(native, address=0x6652)
        self.assertNotEqual(
            configuration.physical_registry_identifiers(other, "deltasol")[0],
            pair[0],
        )
        self.assertEqual(
            configuration.physical_registry_identifiers(other, "deltasol")[1],
            pair[1],
        )
        legacy_owner = SimpleNamespace(id="legacy", identifiers={pair[1]})
        native_owner = SimpleNamespace(id="native", identifiers={pair[0]})
        visible = self.ns["visible_native_device"]
        legacy_claims = {pair[1]: {"legacy": legacy_owner}}
        self.assertIs(visible(native, legacy_claims), legacy_owner)
        self.assertIsNone(
            visible(
                native,
                {
                    pair[0]: {"native": native_owner},
                    pair[1]: {"legacy": legacy_owner},
                },
            )
        )
        self.assertTrue(self.ns["dashboard_device_matches"](legacy_owner, native))
        self.assertFalse(self.ns["dashboard_device_matches"](native_owner, other))

    def test_relay_projection_indexes_exact_roles_once_and_rejects_ambiguity(self):
        project = self.ns["relay_output_sources"]
        device = SimpleNamespace(
            native_key="gateway/00/7112", serial="gateway", source="BX Plus"
        )
        other = SimpleNamespace(
            native_key="gateway/00/6651", serial="gateway", source="EM1"
        )

        def capability(native, number, role, current=True):
            return SimpleNamespace(
                device=native,
                number=number,
                group=SimpleNamespace(parameter=lambda *_: role),
                matches=MagicMock(return_value=current),
            )

        first = capability(device, 1, "Relais_Regler_R1_AktorFunktion")
        module = capability(other, 1, "Relais_Modul1_R1_AktorFunktion")
        invalid = capability(other, 2, "unknown")
        unavailable = capability(device, 1, "Relais_Regler_R1_AktorFunktion", False)
        visible = {
            "vbus:" + device.native_key: {"controller"},
            "vbus:" + other.native_key: {"module"},
        }
        inventory = object()
        relays = {
            "first": first,
            "module": module,
            "invalid": invalid,
            "old": unavailable,
        }
        self.assertEqual(
            project(relays, inventory, visible),
            {1: ("controller", 1), 15: ("module", 1)},
        )
        first.matches.assert_called_once_with(inventory)
        module.matches.assert_called_once_with(inventory)
        invalid.matches.assert_not_called()
        unavailable.matches.assert_called_once_with(inventory)
        self.assertEqual(
            project({**relays, "duplicate": first}, inventory, visible),
            {15: ("module", 1)},
        )
        self.assertEqual(
            project(relays, inventory, {**visible, "gateway_BX Plus": {"other"}}),
            {15: ("module", 1)},
        )

    def test_physical_terminal_preserves_distinct_semantic_measurements(self):
        port = self.ns["physical_input_port"]
        for measurement in ("temperature", "resistance", "switch_state"):
            self.assertEqual(
                port(f"gateway/00/6651/input/S1/{measurement}"), "input/S1"
            )
        self.assertEqual(port("gateway/00/7112/input/S12/pressure"), "input/S12")
        for identity in (
            "gateway/00/6651/output/R1/actual_speed",
            "gateway/00/6651/input/S0/temperature",
            "gateway/00/6651/input/S1",
            "gateway/00/6651/input/S1/",
        ):
            self.assertIsNone(port(identity))

    def test_conflicting_dedicated_slots_also_withdraw_shared_alias(self):
        conflicts = self.ns["conflicting_function_slots"]
        profile = parameters.PROFILES[0]
        function = {
            "identity_conflict": True,
            "family": "solar_optional",
            "type": "Bypass",
            "number": 2,
        }
        functions = {
            "Solar_Wf1": function,
            "Solar_Wf8": function,
            "Solar_Wf4": {**function, "identity_conflict": False, "number": 1},
        }
        self.assertEqual(
            conflicts(functions, profile),
            {"Solar_Wf1", "Solar_Wf8", "Solar_Wf2_Bypass"},
        )
        self.assertEqual(conflicts({}, profile), set())

    def test_applicable_independent_roles_remain_unresolved_only_for_admin(self):
        scoped = self.ns["scoped_native_reference_evidence"]
        permitted = ("sensor_reference", "permitted", 22)
        required = ("sensor_reference", "required", None)
        output = ("output_reference", "output", None)
        inactive = ("sensor_reference", "inactive", 2)
        uncertain = ("sensor_reference", "uncertain", 3)
        actor = ("actor_reference", "actor", 1)
        evidence = {permitted, required, output, inactive, uncertain, actor}
        snapshot = MagicMock()
        snapshot.native_sensor_role_applicability.side_effect = (
            lambda catalog, slot, function, name: {
                "required": True,
                "output": True,
                "inactive": False,
                "uncertain": None,
                "actor": True,
            }.get(name)
        )
        for engineering, admin, expected in (
            (False, False, {permitted}),
            (False, True, {permitted, required, output}),
            (True, True, evidence),
        ):
            self.assertEqual(
                scoped(
                    evidence,
                    {"permitted"},
                    engineering,
                    admin,
                    snapshot,
                    None,
                    "slot",
                    {},
                ),
                expected,
            )
        # An independently applicable primary actor is a required output
        # role, unlike an unclassified raw actor reference.
        snapshot.profile.native_function_presentation.return_value = {
            "function_role": "function_assigned_output"
        }
        self.assertEqual(
            scoped(evidence, {"permitted"}, False, True, snapshot, None, "slot", {}),
            {permitted, required, output, actor},
        )
        self.assertEqual(
            scoped(evidence, {"permitted"}, False, False, snapshot, None, "slot", {}),
            {permitted},
        )
        projected = configuration.project_assignments(
            (), {}, False, stored={required, output}
        )
        self.assertEqual({row["resolution"] for row in projected}, {"unresolved"})
        self.assertTrue(all(row["source_object"] is None for row in projected))
        self.assertTrue(all("parameter" not in row for row in projected))

    def test_native_relationships_use_one_authority_and_preserve_resident_acl(self):
        reconcile = self.ns["reconcile_native_relationships"]
        sensor = ("sensor_reference", "Heizung_Wf1_Sensor1_Nr", 1)
        old = ("weekly_reference", "Heizung_Wf1_SchaltuhrNr", 3)
        new = ("weekly_reference", "Heizung_Wf1_SchaltuhrNr", 4)
        denied = ("relay_assignment", "Heizung_Wf1_Relais1_Nr", 2)
        for admin in (False, True):
            asset = {
                "id": "function",
                "capabilities": [
                    {"entity_id": "number.target", "linked_program": 3},
                    {"entity_id": "number.other", "linked_program": 4},
                ],
            }
            assignments = {"function": {sensor, old}, "other": {old}}
            retained = {}
            reconcile(asset, assignments, retained, {sensor, new, denied}, admin)
            self.assertEqual(
                assignments["function"], {sensor, new, denied} if admin else {sensor}
            )
            self.assertEqual(assignments["other"], {old})
            self.assertEqual(retained, {"function": {old}})
            self.assertIsNone(asset["capabilities"][0]["linked_program"])
            self.assertEqual(
                asset["capabilities"][1]["linked_program"], 4 if admin else None
            )

    def test_pending_control_is_only_unattempted_retained_binding(self):
        verify = self.ns["pending_control_verification"]
        setting = SimpleNamespace(name="Test", object_key=lambda _: ("function", "A"))
        snapshot = SimpleNamespace(
            unverified_bindings={"uid"},
            configuration={},
            property_reasons={},
            controller=SimpleNamespace(address=0x7112),
            failed_objects=(),
            retained_settings={"uid": object()},
        )
        self.assertTrue(verify(snapshot, "uid", setting))
        snapshot.property_reasons["Test"] = "read_refused"
        self.assertFalse(verify(snapshot, "uid", setting))
        snapshot.property_reasons.clear()
        snapshot.failed_objects = (("function", "A"),)
        self.assertFalse(verify(snapshot, "uid", setting))
        snapshot.failed_objects = ()
        snapshot.configuration["uid"] = object()
        self.assertFalse(verify(snapshot, "uid", setting))

    def test_installation_configuration_uses_native_options_without_credentials(self):
        project = self.ns["installation_configuration"]
        api = SimpleNamespace(
            dedicated_passive_stream=True, product_details={"name": "KM2"}
        )
        entry = SimpleNamespace(
            options={
                "enable_dashboard": True,
                "show_engineering": True,
                "vbus_maximum_load": 20,
                "vbus_password": "not-exposed",
                "keep_connected": False,
            },
            data={
                "scan_interval": 15,
                "password": "not-exposed",
                "host": "gateway.local",
                "port": 80,
            },
            runtime_data=SimpleNamespace(coordinator=SimpleNamespace(api=api)),
        )
        self.assertEqual(
            project(entry),
            {
                "gateway_type": "KM2",
                "gateway_host": "gateway.local",
                "gateway_port": 80,
                "http_credentials": True,
                "vbus_credentials": True,
                "dashboard_option": True,
                "engineering_option": True,
                "http_minimum": 15,
                "http_packet_freshness": 0,
                "vbus_operational_minimum": 15,
                "static_refresh": 60,
                "structural_refresh": 900,
                "performance_recalibration_days": 7,
                "vbus_maximum": 20,
                "performance_option": True,
                "command_only_option": False,
            },
        )
        self.assertNotIn("not-exposed", repr(project(entry)))
        entry.options["http_packet_freshness_seconds"] = 60
        entry.options["structural_refresh_seconds"] = 1200
        self.assertEqual(project(entry)["http_packet_freshness"], 60)
        self.assertEqual(project(entry)["structural_refresh"], 1200)
        entry.options.pop("vbus_password")
        entry.data.pop("password")
        self.assertFalse(project(entry)["vbus_credentials"])
        self.assertFalse(project(entry)["http_credentials"])
        api.dedicated_passive_stream = False
        self.assertFalse(project(entry)["keep_connected_option"])
        entry.options["vbus_maximum_load"] = 999
        self.assertEqual(project(entry)["vbus_maximum"], 0)

    def test_installed_native_slot_without_settings_is_read_only(self):
        project = self.ns["project_native_inventory"]
        controller = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        physical = SimpleNamespace(id="controller")
        visible = {
            ("deltasol", "vbus:" + controller.native_key): {"controller": physical}
        }
        functions = {
            "Anlage_Wf1": {
                "type": "Funktionsblock",
                "family": "arrangement",
                "slot": 1,
                "number": 3,
                "status": "configured",
                "activity_mode": "enabled",
            },
            "Anlage_Wf2": {
                "type": "Frei",
                "family": "arrangement",
                "slot": 2,
                "number": None,
                "status": "unused",
                "activity_mode": None,
            },
        }
        objects = {"controller": {"id": "controller", "category": "physical"}}
        project(objects, functions, controller, visible, {})
        self.assertEqual(len(objects), 1)
        project(objects, functions, controller, visible, {})
        self.assertEqual(len(objects), 1)
        objects["existing"] = {
            "id": "existing",
            "category": "logical",
            "physical_owner": "controller",
            "native_slot": "Anlage_Wf1",
            "name": "Custom name",
            "capabilities": [{"entity_id": "number.setting"}],
        }
        project(objects, functions, controller, visible, {"Anlage_Wf1": "existing"})
        self.assertEqual(len(objects), 2)
        self.assertEqual(objects["existing"]["name"], "Custom name")
        self.assertEqual(objects["existing"]["object_number"], 3)
        self.assertEqual(objects["existing"]["network_status"], "configured")
        # A current configured mode does not disprove unavailable native
        # observations. Preserve both facts on the same canonical object.
        objects["existing"]["network_status"] = "unavailable"
        project(objects, functions, controller, visible, {"Anlage_Wf1": "existing"})
        self.assertEqual(objects["existing"]["network_status"], "unavailable")
        self.assertEqual(
            objects["existing"]["native_function"]["activity_mode"], "enabled"
        )
        self.assertEqual(objects["existing"]["physical_owner"], "controller")
        objects["foreign"] = {
            "id": "foreign",
            "category": "logical",
            "physical_owner": "different-controller",
            "native_slot": "Anlage_Wf1",
            "name": "Different controller",
            "capabilities": [],
        }
        project(objects, functions, controller, visible, {"Anlage_Wf1": "existing"})
        self.assertNotIn("native_function", objects["foreign"])
        self.assertEqual(
            objects["existing"]["native_function"], functions["Anlage_Wf1"]
        )
        functions["Anlage_Wf1"]["number"] = None
        project(objects, functions, controller, visible, {"Anlage_Wf1": "existing"})
        self.assertIsNone(objects["existing"]["object_number"])
        self.assertEqual(objects["existing"]["native_slot"], "Anlage_Wf1")

    def test_native_registry_alias_conflict_never_selects_last_function(self):
        project = self.ns["project_native_inventory"]
        controller = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        physical = SimpleNamespace(id="controller")
        logical = SimpleNamespace(id="shared")
        visible = {
            ("deltasol", "vbus:" + controller.native_key): {"controller": physical},
            ("deltasol", "gateway_00_7112_function_Anlage_Wf1"): {"shared": logical},
            ("deltasol", "gateway_00_7112_function_Anlage_Wf2"): {"shared": logical},
        }
        function = {
            "type": "Funktionsblock",
            "family": "arrangement",
            "slot": 1,
            "number": 1,
            "status": "configured",
            "activity_mode": "enabled",
        }
        functions = {
            "Anlage_Wf1": function,
            "Anlage_Wf2": {**function, "slot": 2, "number": 2},
        }
        control = {"entity_id": "number.existing", "control": True}
        for order in (functions, dict(reversed(tuple(functions.items())))):
            objects = {
                "controller": {"id": "controller", "category": "physical"},
                "shared": {
                    "id": "shared",
                    "category": "logical",
                    "physical_owner": "controller",
                    "native_slot": "Anlage_Wf1",
                    "capabilities": [control],
                },
            }
            self.assertEqual(
                project(objects, order, controller, visible, {}), set(functions)
            )
            self.assertEqual(objects["shared"]["network_status"], "unresolved")
            self.assertNotIn("native_function", objects["shared"])
            self.assertEqual(objects["shared"]["capabilities"], [control])

    def test_hidden_native_owner_does_not_authorize_visible_legacy_alias(self):
        project = self.ns["project_native_inventory"]
        controller = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        physical = SimpleNamespace(id="controller")
        visible = {
            ("deltasol", "vbus:" + controller.native_key): {"controller": physical}
        }
        control = {"entity_id": "number.threshold", "control": True}
        objects = {
            "controller": {"id": "controller", "category": "physical"},
            "legacy": {
                "id": "legacy",
                "category": "logical",
                "physical_owner": "controller",
                "native_slot": "Anlage_Wf1",
                "capabilities": [control],
            },
        }
        function = {
            "type": "Funktionsblock",
            "family": "arrangement",
            "slot": 1,
            "number": 1,
            "status": "configured",
            "activity_mode": "enabled",
        }
        functions = {"Anlage_Wf1": function}
        project(objects, functions, controller, visible, {"Anlage_Wf1": "hidden"})
        self.assertNotIn("native_function", objects["legacy"])
        self.assertTrue(objects["legacy"]["_native_owner_conflict"])
        self.assertEqual(objects["legacy"]["capabilities"], [control])
        # A visible admitted owner, not a local guess, permits projection.
        project(objects, functions, controller, visible, {"Anlage_Wf1": "legacy"})
        self.assertEqual(objects["legacy"]["native_function"], function)
        self.assertNotIn("_native_owner_conflict", objects["legacy"])

    def test_function_projection_never_relocates_native_controls(self):
        project = self.ns["project_native_inventory"]
        controller = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        physical = SimpleNamespace(id="controller")
        logical = SimpleNamespace(id="function")
        root = "Heizung_RelaisPumpe1"
        function = {
            "type": "heating_pump",
            "family": "heating_shared",
            "slot": 1,
            "number": 1,
            "status": "configured",
            "activity_mode": "enabled",
        }
        visible = {
            ("deltasol", "vbus:" + controller.native_key): {"controller": physical},
            ("deltasol", "gateway_00_7112_function_" + root): {"function": logical},
        }
        relay = {"entity_id": "select.pump", "control": True}
        sensor = {"entity_id": "sensor.temperature", "control": False}
        objects = {
            "controller": {
                "id": "controller",
                "category": "physical",
                "capabilities": [sensor, relay],
            },
            "function": {
                "id": "function",
                "category": "logical",
                "physical_owner": "controller",
                "capabilities": [{"entity_id": "sensor.configured_activity"}],
            },
        }
        project(objects, {root: function}, controller, visible, {root: "function"})
        self.assertEqual(objects["controller"]["capabilities"], [sensor, relay])
        self.assertEqual(
            objects["function"]["capabilities"],
            [{"entity_id": "sensor.configured_activity"}],
        )
        self.assertEqual(objects["function"]["native_function"], function)
        # Native mapper, not the dashboard, can move the registered control.
        objects["controller"]["capabilities"].remove(relay)
        objects["function"]["capabilities"].append(relay)
        project(objects, {root: function}, controller, visible, {root: "function"})
        self.assertEqual(objects["controller"]["capabilities"], [sensor])
        self.assertIs(objects["function"]["capabilities"][-1], relay)
        self.assertEqual(set(objects), {"controller", "function"})

    def test_solar_instance_reuses_existing_dedicated_object(self):
        project = self.ns["project_native_inventory"]
        controller = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        physical = SimpleNamespace(id="controller")
        visible = {
            ("deltasol", "vbus:" + controller.native_key): {"controller": physical}
        }
        objects = {
            "controller": {"id": "controller", "category": "physical"},
            "bypass": {
                "id": "bypass",
                "category": "logical",
                "physical_owner": "controller",
                "native_slot": "Solar_Wf2_Bypass",
                "name": "Custom bypass",
                "capabilities": [],
            },
        }
        functions = {
            "Solar_Wf4": {
                "slot": 4,
                "family": "solar_optional",
                "type": "Bypass",
                "status": "configured",
                "number": 2,
                "native_alias": "Solar_Wf2_Bypass",
                "activity_mode": "enabled",
            }
        }
        project(objects, functions, controller, visible, {"Solar_Wf4": "bypass"})
        self.assertEqual(set(objects), {"controller", "bypass"})
        self.assertEqual(objects["bypass"]["name"], "Custom bypass")
        self.assertEqual(objects["bypass"]["native_slot"], "Solar_Wf4")
        self.assertEqual(objects["bypass"]["object_number"], 2)

    def test_weekly_inventory_reuses_exact_registry_identity(self):
        project = self.ns["project_native_inventory"]
        controller = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        physical = SimpleNamespace(id="controller")
        weekly = SimpleNamespace(id="week")
        visible = {
            ("deltasol", "vbus:" + controller.native_key): {"controller": physical},
            ("deltasol", "gateway_00_7112_weekly_1"): {"week": weekly},
        }
        objects = {
            "controller": {"id": "controller", "category": "physical"},
            "week": {
                "id": "week",
                "category": "logical",
                "physical_owner": "controller",
                "name": "Custom week",
                "object_kind": "weekly_program",
                "capabilities": [],
            },
        }
        functions = {
            "Wsu1": {
                "slot": 1,
                "family": "weekly",
                "type": "weekly_program",
                "status": "configured",
                "number": 1,
                "activity_mode": None,
                "initialized": True,
            }
        }
        project(objects, functions, controller, visible, {"Wsu1": "week"})
        self.assertEqual(set(objects), {"controller", "week"})
        self.assertEqual(objects["week"]["name"], "Custom week")
        self.assertEqual(objects["week"]["native_slot"], "Wsu1")
        self.assertEqual(objects["week"]["object_kind"], "weekly_program")
        objects.pop("week")
        project(objects, functions, controller, visible, {"Wsu1": "week"})
        self.assertEqual(set(objects), {"controller"})

    def test_rpt_function_group_uses_native_type_and_role_not_display_name(self):
        group = bx_plus.bx_plus_function_presentation
        slot = "Anlage_Wf6"
        fn = {"type": "Funktionsblock", "family": "arrangement", "status": "configured"}
        for suffix, expected in (
            ("Sensor1_Nr", "function_thermostat_a"),
            ("Funktionsblock_TTh1Ein", "function_thermostat_a"),
            ("Sensor2_Nr", "function_thermostat_b"),
            ("Sensor3_Nr", "function_differential"),
            ("Sensor4_Nr", "function_differential"),
            ("Funktionsblock_dTSoll", "function_differential"),
            ("Aktiviert_SensorSchalter_Nr", "function_activation"),
            ("Funktionsblock_Bezugsrelais1_Nr", "function_reference_logic"),
        ):
            self.assertEqual(
                group(slot, fn, f"{slot}_{suffix}")["function_group"], expected
            )
        self.assertEqual(
            group(slot, fn, slot + "_Funktionsblock_OVolumenstrom")["label"],
            "Flow condition enabled",
        )
        self.assertEqual(
            group(slot, fn, slot + "_Funktionsblock_TTh1Ein")["translation_key"],
            "function_thermostat_on",
        )
        self.assertEqual(group(slot, fn, "Anlage_Wf5_Sensor1_Nr"), {})
        self.assertEqual(
            group(slot, {**fn, "status": "unknown"}, slot + "_Sensor1_Nr"), {}
        )
        relations = configuration.project_assignments(
            [("sensor_reference", slot + "_Sensor1_Nr", 22)],
            {},
            False,
            presentation=lambda name: group(slot, fn, name),
        )
        self.assertEqual(relations[0]["function_group"], "function_thermostat_a")
        self.assertEqual(relations[0]["function_role"], "function_thermostat_sensor")
        self.assertNotIn("parameter", relations[0])
        for suffix, role in (
            ("Sensor3_Nr", "function_differential_source"),
            ("Sensor4_Nr", "function_differential_sink"),
            ("Relais1_Nr", "function_assigned_output"),
            ("Funktionsblock_Bezugsrelais1_Nr", "function_reference_relay"),
        ):
            self.assertEqual(group(slot, fn, f"{slot}_{suffix}")["function_role"], role)
        parallel = {**fn, "type": "Parallelrelais"}
        self.assertEqual(
            group(slot, parallel, slot + "_Relais1_Nr")["function_role"],
            "function_assigned_output",
        )
        self.assertEqual(
            group(slot, parallel, slot + "_Bezugsrelais1_Nr")["function_role"],
            "function_reference_relay",
        )

    def test_hqm_fixed_flow_and_medium_use_native_input_and_condition_groups(self):
        group = bx_plus.bx_plus_function_presentation
        slot = "Wmz7"
        function = {
            "type": "Meter",
            "family": "heat_meter",
            "status": "configured",
            "type_value": 1,
        }
        for suffix, expected_group, label in (
            ("Durchfluss", "function_meter_inputs", "meter_fixed_flow"),
            ("OVolumenstromSensor", "function_meter_inputs", "meter_measured_flow"),
            ("FrostschutzGehalt", "function_conditions", "meter_concentration"),
            ("AlternativAnzeigeEinheit", "function_conditions", "meter_display_unit"),
            ("OBezugsrelais1", "function_reference_logic", "meter_reference_enabled"),
        ):
            result = group(slot, function, f"{slot}_{suffix}")
            self.assertEqual(result["function_group"], expected_group)
            self.assertEqual(result["label"], label)
        self.assertEqual(group(slot, function, "Wmz6_Durchfluss"), {})

    def test_native_arrangement_role_and_threshold_groups(self):
        group = bx_plus.bx_plus_function_presentation
        slot = "Anlage_Wf16"
        for kind, suffix, expected in (
            ("Mischer", "Sensor1_Nr", "function_target"),
            ("Mischer", "Mischer_TZiel", "function_target"),
            ("Boilerladung", "Sensor2_Nr", "function_thermostat_1"),
            ("Boilerladung", "Boilerladung_TBoilerAus", "function_thermostat_1"),
            ("Ruecklaufanhebung", "Sensor1_Nr", "function_differential"),
            ("Ruecklaufanhebung", "Ruecklaufanhebung_dTEin", "function_differential"),
            ("Ruecklaufanhebung", "Sensor3_Nr", "function_target"),
            ("Ruecklaufanhebung", "Ruecklaufanhebung_TSommerAus", "function_target"),
            ("RLBeimischung", "RLBeimischung_Mischerstellzeit", "function_mixer"),
            ("Funktionsblock", "SensorVolumenstrom1_Nr", "function_flow"),
            ("Mischer", "Relais1_Nr", "function_mixer"),
            ("Mischer", "Relais2_Nr", "function_mixer"),
            ("RLBeimischung", "Relais1_Nr", "function_mixer"),
            ("RLBeimischung", "Relais2_Nr", "function_mixer"),
            ("Feststoffkessel", "Relais2_Nr", "function_mixer"),
            ("Feststoffkessel", "Relais3_Nr", "function_mixer"),
        ):
            fn = {"type": kind, "family": "arrangement", "status": "configured"}
            self.assertEqual(
                group(slot, fn, f"{slot}_{suffix}")["function_group"], expected
            )

        for kind, role in (
            ("Boilerladung", "function_pump"),
            ("Waermeaustausch", "function_pump"),
            ("Ruecklaufanhebung", "function_assigned_output"),
            ("Mischer", "function_assigned_output"),
            ("RLBeimischung", "function_assigned_output"),
        ):
            fn = {"type": kind, "family": "arrangement", "status": "configured"}
            self.assertEqual(
                group(slot, fn, slot + "_Relais1_Nr")["function_role"], role
            )

    def test_native_heating_circuit_reuses_existing_function_blocks(self):
        group = bx_plus.bx_plus_function_presentation
        slot = "Heizung_Heizkreis7"
        fn = {
            "type": "Heizkreis",
            "family": "heating_circuit",
            "status": "configured",
        }
        for suffix, expected in (
            ("Sensor1_Nr", "function_target"),
            ("TVorlaufVorgabe", "function_target"),
            ("Sensor2_Nr", "function_conditions"),
            ("Heizkurve", "function_conditions"),
            ("Kuehlung_ExtSchalter_Sensor1_Nr", "function_conditions"),
            ("Sensor4_Nr", "function_differential"),
            ("Nachheizung_dTEin", "function_differential"),
            ("Energiesparbetrieb_Sensor1_Nr", "function_timing"),
            ("Fernzugriff_SensorBAS_Nr", "function_conditions"),
            ("Fernzugriff_SensorFV_Nr", "function_conditions"),
        ):
            self.assertEqual(
                group(slot, fn, f"{slot}_{suffix}")["function_group"], expected
            )

    def test_room_thermostats_keep_exact_instance_and_role_groups(self):
        group = bx_plus.bx_plus_function_presentation
        for circuit in (1, 7):
            slot = f"Heizung_Heizkreis{circuit}"
            fn = {
                "type": "Heizkreis",
                "family": "heating_circuit",
                "status": "configured",
            }
            for room in range(1, 6):
                prefix = f"{slot}_Raumthermostat{room}_"
                expected = f"function_thermostat_{room}"
                for prop, role in (
                    ("Sensor1_Nr", "function_sensor_1"),
                    ("SensorSchalter1_Nr", "function_thermostat_switch"),
                ):
                    self.assertEqual(
                        group(slot, fn, prefix + prop),
                        {"function_group": expected, "function_role": role},
                    )
                for prop in (
                    "Aktiviert",
                    "OSchaltuhr",
                    "TRaum_C",
                    "dTRaum_K",
                    "dTAbsenkung",
                ):
                    self.assertEqual(
                        group(slot, fn, prefix + prop),
                        {"function_group": expected},
                    )
                self.assertEqual(group(slot, fn, prefix + "SchaltuhrNr"), {})
                self.assertEqual(
                    group(slot, {**fn, "status": "unknown"}, prefix + "Sensor1_Nr"),
                    {},
                )
            self.assertEqual(group(slot, fn, f"{slot}_Raumthermostat6_Sensor1_Nr"), {})

    def test_native_solar_and_meter_roles_share_existing_function_blocks(self):
        group = bx_plus.bx_plus_function_presentation
        for kind, suffix, expected in (
            ("Bypass", "Sensor1_Nr", "function_differential"),
            ("Bypass", "dTein", "function_differential"),
            ("ExtWT", "Sensor2_Nr", "function_target"),
            ("ExtWT", "ZieltemperaturSekundaer", "function_target"),
            ("CsBypass", "SensorEinstrahlung_Nr", "function_conditions"),
            ("Zieltemperatur", "Sensor1_Nr", "function_target"),
        ):
            alias = f"Solar_Wf1_{kind}"
            fn = {
                "type": kind,
                "family": "solar_optional",
                "status": "configured",
                "native_alias": alias,
            }
            self.assertEqual(
                group("Solar_Wf8", fn, f"{alias}_{suffix}")["function_group"],
                expected,
            )
        for family, slot, suffix, expected in (
            ("solar_collector", "Solar_Kol3", "Sensor1_Nr", "function_conditions"),
            ("solar_collector", "Solar_Kol3", "Tmin", "function_conditions"),
            ("solar_store", "Solar_Sp4", "Sensor1_Nr", "function_target"),
            ("solar_store", "Solar_Sp4", "Tsoll", "function_target"),
            ("solar_store", "Solar_Sp4", "dTein", "function_differential"),
        ):
            fn = {"type": family, "family": family, "status": "configured"}
            self.assertEqual(
                group(slot, fn, f"{slot}_{suffix}")["function_group"], expected
            )
        meter = {"type": "Meter", "family": "heat_meter", "status": "configured"}
        self.assertEqual(
            group("Wmz1", meter, "Wmz1_Sensor3_Nr"),
            {
                "function_group": "function_meter_inputs",
                "function_role": "function_sensor_3",
            },
        )

    def test_native_heating_roles_group_with_corresponding_conditions(self):
        group = bx_plus.bx_plus_function_presentation
        slot = "Heizung_Wf16"
        for kind, suffix, expected in (
            ("ThBwErwaermung", "Sensor2_Nr", "function_thermostat_1"),
            ("ThBwErwaermung", "ThBwErwaermung_TEin", "function_thermostat_1"),
            ("BwVorerwaermung", "SensorDurchfluss1_Nr", "function_flow"),
            ("BwVorerwaermung", "Sensor3_Nr", "function_differential"),
            ("BwVorerwaermung", "BwVorerwaermung_dTAus", "function_differential"),
            ("BwVorerwaermung", "Sensor1_Nr", "function_target"),
            ("BwVorerwaermung", "BwVorerwaermung_TMax", "function_target"),
            ("Zirkulation", "SensorSchalter1_Nr", "function_timing"),
            ("Zirkulation", "Zirkulation_dtLaufzeit", "function_timing"),
            ("Zirkulation", "Sensor1_Nr", "function_thermostat_1"),
            ("Zirkulation", "Zirkulation_TAus", "function_thermostat_1"),
        ):
            with self.subTest(kind=kind, suffix=suffix):
                fn = {
                    "type": kind,
                    "family": "heating_optional",
                    "status": "configured",
                }
                self.assertEqual(
                    group(slot, fn, f"{slot}_{suffix}")["function_group"], expected
                )
                self.assertEqual(group(slot, fn, f"Heizung_Wf1_{suffix}"), {})
        fn = {
            "type": "ThBwErwaermung",
            "family": "heating_optional",
            "status": "configured",
        }
        for reference, flag, role in (
            (
                "SensorBetriebsartenschalter1_Nr",
                "OBetriebsartenschalterAus",
                "function_operating_switch",
            ),
            (
                "SensorSchalter1_Nr",
                "ThBwErwaermung_OManuelleAufheizung",
                "function_manual_heat_input",
            ),
        ):
            self.assertEqual(
                group(slot, fn, f"{slot}_{reference}"),
                {"function_group": "function_conditions", "function_role": role},
            )
            self.assertEqual(
                group(slot, fn, f"{slot}_{flag}"),
                {"function_group": "function_conditions"},
            )

    def test_native_heating_and_solar_output_roles_are_recognizable(self):
        group = bx_plus.bx_plus_function_presentation
        for family, kind, slot, suffix, role in (
            (
                "heating_circuit",
                "Heizkreis",
                "Heizung_Heizkreis1",
                "Relais1_Nr",
                "function_pump",
            ),
            (
                "heating_circuit",
                "Heizkreis",
                "Heizung_Heizkreis1",
                "Relais2_Nr",
                "function_assigned_output",
            ),
            (
                "heating_circuit",
                "Heizkreis",
                "Heizung_Heizkreis1",
                "Kuehlung_Relais1_Nr",
                "function_assigned_output",
            ),
            (
                "heating_optional",
                "ThBwErwaermung",
                "Heizung_Wf1",
                "NhRelais1_Nr",
                "function_assigned_output",
            ),
            (
                "heating_optional",
                "ThBwErwaermung",
                "Heizung_Wf1",
                "Relais2_Nr",
                "function_pump",
            ),
            (
                "heating_optional",
                "BwVorerwaermung",
                "Heizung_Wf1",
                "Relais1_Nr",
                "function_pump",
            ),
            (
                "heating_optional",
                "Zirkulation",
                "Heizung_Wf1",
                "Relais1_Nr",
                "function_pump",
            ),
            (
                "heating_shared",
                "heating_pump",
                "Heizung_RelaisPumpe1",
                "Relais1_Nr",
                "function_pump",
            ),
            (
                "heating_shared",
                "heating_demand",
                "Heizung_RelaisAnforderung1",
                "ARelais1_Nr",
                "function_assigned_output",
            ),
            (
                "solar_optional",
                "Parallelrelais",
                "Solar_Wf1",
                "Relais1_Nr",
                "function_assigned_output",
            ),
            (
                "heat_meter",
                "Meter",
                "Wmz1",
                "Bezugsrelais1_Nr",
                "function_reference_relay",
            ),
        ):
            fn = {"type": kind, "family": family, "status": "configured"}
            self.assertEqual(group(slot, fn, f"{slot}_{suffix}")["function_role"], role)

    def test_encoded_output_reference_has_one_relation_and_preserves_conflicts(self):
        project = configuration.project_assignments
        name = "Anlage_Wf9_Bezugsrelais1_Nr"
        relation = ("output_reference", name, 257)
        evidence = {
            relation: {"source_object": "controller", "source_port": "output/R1"}
        }
        for engineering in (False, True):
            with self.subTest(engineering=engineering):
                (row,) = project(
                    (relation, relation),
                    {1: ("controller", 1)},
                    engineering,
                    reference_sources=evidence,
                    stored=(relation,),
                )
                self.assertEqual(row["number"], 257)
                self.assertEqual(row["resolution"], "linked")
                self.assertEqual(row["source_output_number"], 1)
                self.assertEqual("parameter" in row, engineering)
                for other in (0, 258):
                    (conflict,) = project(
                        (relation,),
                        {1: ("controller", 1)},
                        engineering,
                        reference_sources=evidence,
                        stored=(("output_reference", name, other),),
                    )
                    self.assertEqual(conflict["resolution"], "ambiguous")
                    self.assertIsNone(conflict["source_object"])
                    self.assertEqual(
                        conflict["candidate_numbers"], sorted((257, other))
                    )
        (stored,) = project((), {1: ("controller", 1)}, True, stored=(relation,))
        self.assertEqual(stored["resolution"], "stored_reference")
        self.assertIsNone(stored["source_object"])
        (analog,) = project(
            (("output_reference", name, 513),), {1: ("controller", 1)}, True
        )
        self.assertEqual(analog["resolution"], "native_reference_only")
        self.assertIsNone(analog["source_object"])

    def test_native_role_requires_confirmed_applicability_for_operational_link(self):
        name = "Heizung_Wf1_Relais2_Nr"
        relation = ("relay_assignment", name, 1)
        evidence = {
            relation: {"source_object": "controller", "source_port": "output/R1"}
        }
        for role, linked in (
            ({}, True),
            ({"function_applicable": True}, True),
            ({"function_applicable": False}, False),
            ({"function_applicable": None}, False),
        ):
            for engineering in (False, True):
                with self.subTest(role=role, engineering=engineering):
                    (row,) = configuration.project_assignments(
                        (relation,),
                        {1: ("controller", 1)},
                        engineering,
                        reference_sources=evidence,
                        presentation=lambda _, role=role: role,
                    )
                    self.assertEqual(
                        row["resolution"], "linked" if linked else "stored_reference"
                    )
                    self.assertEqual(
                        row["source_object"], "controller" if linked else None
                    )
                    self.assertEqual(row["source_output_number"], 1 if linked else None)
                    self.assertEqual(row["source_port"], "output/R1")
                    self.assertEqual("parameter" in row, engineering)
                    self.assertEqual("function_applicable" in row, bool(role))
                    for key, value in role.items():
                        self.assertIs(row[key], value)

    def test_conflicting_native_reference_cannot_link_operational_output(self):
        name = "Anlage_Wf6_Aktor1_Nr"
        for engineering in (False, True):
            with self.subTest(engineering=engineering):
                rows = configuration.project_assignments(
                    [("relay_assignment", name, 6)],
                    {6: ("controller", 6)},
                    engineering,
                    stored=[("actor_reference", name, 0)],
                )
                assignment = next(
                    row for row in rows if row["kind"] == "relay_assignment"
                )
                self.assertEqual(assignment["resolution"], "ambiguous")
                self.assertIsNone(assignment["source_object"])
                self.assertEqual("parameter" in assignment, engineering)

    def test_native_type_and_activity_override_historical_property_hints(self):
        status = self.ns["network_object_status"]

        def asset(native):
            return {
                "category": "logical",
                "_activity": {"active"},
                "capabilities": [],
                "native_function": native,
            }

        self.assertEqual(status(asset({"status": "unused"}), True, True), "inactive")
        # A retained activation preference is not independent operation evidence.
        self.assertEqual(status(asset({}), True, True), "configured")
        for mode, expected in (
            ("disabled", "inactive"),
            ("enabled", "configured"),
            ("switch_controlled", "configured"),
        ):
            self.assertEqual(
                status(
                    asset({"status": "configured", "activity_mode": mode}),
                    True,
                    True,
                ),
                expected,
            )
        self.assertEqual(
            status(
                asset({"status": "configured", "activity_mode": "enabled"}),
                True,
                False,
            ),
            "unavailable",
        )

    def test_native_activity_reuses_positive_slot_contract(self):
        activity = configuration.configured_activity
        collector = bx_plus.BX_PLUS_SOLAR_COLLECTOR_SETTINGS[0]
        store = bx_plus.BX_PLUS_SOLAR_STORE_SETTINGS[0]
        cap = SimpleNamespace(raw=1)
        self.assertEqual(activity(collector, cap, "available", True), "active")
        self.assertEqual(activity(store, cap, "available", True), "active")
        self.assertIsNone(activity(store, cap, "available", False))
        self.assertIsNone(activity(store, None, "requirements_not_confirmed", True))
        root = store.native_slot[0]
        dep = configuration.Dependency(root + "_Aktiviert_Modus", 3604, (1, 2))
        unrelated = configuration.Dependency("Other_Aktiviert_Modus", 99, (1,))
        from dataclasses import replace

        ambiguous = replace(
            store,
            dependencies=(configuration.AnyDependencies(((dep,), (unrelated,))),),
        )
        self.assertIsNone(activity(ambiguous, cap, "available", True))
        required = replace(
            store,
            dependencies=(configuration.AnyDependencies(((dep,), (dep, unrelated))),),
        )
        self.assertEqual(activity(required, cap, "available", True), "active")
        explicit = replace(
            store,
            name=root + "_Aktiviert_Modus",
            options=(("Deactivated", 0), ("Activated", 1)),
            dependencies=(),
        )
        self.assertEqual(
            activity(explicit, SimpleNamespace(raw=0), "available", True), "inactive"
        )
        self.assertIsNone(activity(explicit, None, "unknown", True))

    def test_network_status_distinguishes_configuration_from_loss(self):
        status = self.ns["network_object_status"]

        def asset(category, activity=(), rows=(), present=False):
            return {
                "category": category,
                "_activity": set(activity),
                "capabilities": list(rows),
                "native_present": present,
            }

        self.assertEqual(status(asset("logical", ["active"]), True, True), "configured")
        self.assertEqual(status(asset("logical", ["inactive"]), True, True), "inactive")
        self.assertEqual(
            status(asset("logical", ["active", "inactive"]), True, True),
            "unresolved",
        )
        self.assertEqual(
            status(asset("logical", ["inactive"]), True, False), "unavailable"
        )
        self.assertEqual(status(asset("logical"), True, True), "unresolved")
        row = {
            "depth": "status",
            "availability": "parameter_unavailable",
            "last_observed_at": "previous",
        }
        self.assertEqual(
            status(asset("logical", rows=[row]), True, True), "unavailable"
        )
        self.assertEqual(status(asset("physical", present=True), True, False), "active")
        self.assertEqual(status(asset("physical"), True, False), "unresolved")
        history = {
            "depth": "engineering",
            "role": "module_command",
            "transport_only": True,
            "availability": "available",
            "last_observed_at": "previous",
        }
        self.assertEqual(
            status(asset("physical", rows=[history]), True, True), "unavailable"
        )
        self.assertEqual(
            status(asset("physical", rows=[history], present=True), True, True),
            "active",
        )
        self.assertEqual(status(asset("gateway"), False, False), "unavailable")

    def test_diagnostics_snapshot_retains_coherent_capture_without_copying_catalogue(
        self,
    ):
        capture = SimpleNamespace(
            catalog=object(),
            results={"Schema": (1, 42)},
            status="running",
            last_failure={"phase": "acquire"},
        )
        snapshot = diagnostics.snapshot_capture(capture)
        capture.results["Schema"] = (1, 43)
        capture.results["New"] = (2, 1)
        capture.last_failure["phase"] = "release"
        capture.status = "complete"
        self.assertEqual(snapshot.results, {"Schema": (1, 42)})
        self.assertEqual(snapshot.last_failure, {"phase": "acquire"})
        self.assertEqual(snapshot.status, "running")
        self.assertIs(snapshot.catalog, capture.catalog)

    def test_function_evidence_is_not_functional_completion(self):
        configured = {
            "family": "arrangement",
            "status": "configured",
            "activity_mode": "enabled",
            "type": "Funktionsblock",
            "number": 1,
        }
        functions = {
            "one": configured,
            "two": {**configured, "number": 2, "activity_mode": None},
            "free": {**configured, "status": "unused"},
            "conflict": {**configured, "identity_conflict": True},
            "program": {**configured, "family": "weekly"},
        }
        relationships = {
            "one": [
                {
                    "parameter": "native",
                    "resolution": "native_reference_only",
                    "reference_quality": "read",
                },
                {
                    "parameter": "empty",
                    "resolution": "unassigned",
                    "reference_quality": "read",
                },
                {
                    "parameter": "conflict",
                    "resolution": "ambiguous",
                    "reference_quality": "read",
                },
                {
                    "parameter": "inactive",
                    "resolution": "linked",
                    "function_applicable": False,
                },
                {
                    "parameter": "technical",
                    "resolution": "stored_reference",
                    "function_technical_only": True,
                },
            ]
        }
        readable = {
            "one": {
                "a": {
                    "applicability": "applicable",
                    "quality": "read",
                    "value": 20,
                    "observed_at": "2026-12-17T00:00:00+00:00",
                    "control_review": {"contract": "bound", "reason": "read_refused"},
                },
                "b": {"applicability": "inactive"},
                "c": {"applicability": "not_confirmed"},
                "d": {"applicability": "applicable", "technical_only": True},
            }
        }
        snapshot = SimpleNamespace(
            native_observed_setting_names=lambda _: set(),
            native_functions=lambda _, *, require_dated: functions,
            configuration={},
            native_function_preference_fields=lambda _, slot, __: (
                {
                    name: SimpleNamespace(index=i)
                    for i, name in enumerate(readable[slot])
                }
                if slot in readable
                else {}
            ),
            native_function_reference_fields=lambda _, slot, __: {
                row["parameter"]: None for row in relationships.get(slot, ())
            },
        )
        result = diagnostics.function_evidence_summary(
            snapshot, None, functions, relationships, readable
        )
        self.assertEqual(result["configured_slots"], 2)
        self.assertEqual(result["activity_confirmed"], 1)
        self.assertEqual(result["slot_status"]["identity_conflict"], 1)
        self.assertEqual(
            result["reference_evidence"],
            dict.fromkeys(
                (
                    "admitted_reference",
                    "unassigned",
                    "unresolved",
                    "inapplicable",
                    "technical",
                ),
                1,
            ),
        )
        self.assertEqual(
            result["read_only_applicability"],
            dict.fromkeys(("applicable", "inactive", "not_confirmed", "technical"), 1),
        )
        self.assertEqual(result["by_slot"]["two"]["references"], {})
        self.assertEqual(result["mapping_evidence"], {"native_reference_only": 1})
        self.assertEqual(result["applicable_read_only_quality"], {"read": 1})
        self.assertEqual(result["applicable_control_contracts"], {"bound": 1})
        self.assertEqual(result["applicable_control_reasons"], {"read_refused": 1})
        self.assertEqual(
            result["by_slot"]["one"]["applicable_control_reasons"], {"read_refused": 1}
        )
        self.assertEqual(
            result["by_slot"]["one"]["applicable_read_only_quality"], {"read": 1}
        )
        self.assertEqual(result["fully_understood"], 0)
        completion = result["by_slot"]["one"]["completion_evidence"]
        self.assertEqual(
            completion["unresolved_properties"],
            {"a": "read_refused", "c": "applicability_not_confirmed"},
        )
        self.assertEqual(
            completion["unresolved_references"],
            {"conflict": "ambiguous", "empty": "unassigned"},
        )
        self.assertFalse(result["by_slot"]["two"]["fully_understood"])
        unknown = diagnostics.function_evidence_summary(None, None, {}, {}, {})
        self.assertIsNone(unknown["configured_slots"])
        self.assertIsNone(unknown["activity_confirmed"])

    def test_eight_configured_function_slots_report_completion_independently(self):
        slots = [f"Anlage_Wf{i}" for i in range(1, 9)]
        functions = {
            slot: {
                "family": "arrangement",
                "status": "configured",
                "type": "Funktionsblock",
                "number": i,
                "activity_mode": "enabled",
            }
            for i, slot in enumerate(slots, 1)
        }
        stamp = "2026-12-19T10:00:00+00:00"
        readable = {
            slot: {
                "p": {
                    "applicability": "applicable",
                    "quality": "read",
                    "value": 20,
                    "observed_at": stamp,
                }
            }
            for slot in slots
        }
        references = {
            slot: [
                {
                    "parameter": "s",
                    "resolution": "linked",
                    "reference_quality": "read",
                    "function_applicable": True,
                }
            ]
            for slot in slots
        }
        dated = {slot: dict(fn) for slot, fn in functions.items()}
        snapshot = SimpleNamespace(
            native_observed_setting_names=lambda _: set(),
            native_functions=lambda _, *, require_dated: dated,
            configuration={},
            native_function_preference_fields=lambda *_: {
                "p": SimpleNamespace(index=1)
            },
            native_function_reference_fields=lambda *_: {"s": None},
        )

        def project():
            return diagnostics.function_evidence_summary(
                snapshot, None, functions, references, readable
            )

        self.assertEqual(project()["fully_understood"], 8)
        readable[slots[1]]["p"]["observed_at"] = None
        readable[slots[2]]["p"]["quality"] = "historical"
        readable[slots[3]]["p"]["applicability"] = "not_confirmed"
        references[slots[4]][0]["reference_quality"] = "cached"
        references[slots[5]].clear()
        dated[slots[6]]["activity_mode"] = None
        dated[slots[7]]["identity_conflict"] = True
        result = project()
        self.assertEqual(result["configured_slots"], 8)
        self.assertEqual(result["fully_understood"], 1)
        self.assertTrue(result["by_slot"][slots[0]]["fully_understood"])
        for slot in slots[1:]:
            self.assertFalse(result["by_slot"][slot]["fully_understood"], slot)

    def test_native_hardware_discovery_does_not_promote_historical_registration(self):
        project = diagnostics.controller_discovery_summary
        details = {"serial": "gateway"}
        current = {
            "00_0010_7112_0100__000_2_0": SimpleNamespace(
                bus_src="Controller", product_details=details
            ),
            "00_7112_6651_0100__000_4_0": SimpleNamespace(
                bus_src="Module", product_details=details
            ),
        }
        inventory = parameters.device_inventory(current)
        profile, controller = parameters.find_profile(inventory)
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {"controller": "supported", "M1": "supported"},
            controller=controller,
            changeset=profile.configuration_changeset,
        )
        telemetry = SimpleNamespace(
            observed_inventory=inventory,
            historical_data=current,
            last_update_success=True,
            data=current,
            capability_identities={},
            unobserved_module_keys=set(),
            stale_http_keys=set(),
        )
        relay = SimpleNamespace(
            data=snapshot,
            last_update_success=True,
            _configuration_catalog=lambda: None,
        )
        runtime = SimpleNamespace(coordinator=telemetry, vbus_coordinator=relay)
        telemetry.api = SimpleNamespace(product_details=details)
        inventory_summary = diagnostics.native_source_inventory
        self.assertEqual(len(inventory_summary(telemetry)), 2)
        self.assertEqual(inventory_summary(telemetry)[0]["status"], "source_observed")
        self.assertEqual(
            inventory_summary(telemetry)[0]["routes"][0]["protocol"], "0x10"
        )
        self.assertEqual(
            inventory_summary(telemetry)[0]["routes"][0]["destination_address"],
            "0x7112",
        )
        wire_route = {
            "source_address": "0x7112",
            "destination_address": "0x0010",
            "protocol": "0x10",
            "command": "0x0100",
        }
        telemetry.api.gateway_discovery = {
            "status": "observed",
            "product": "dl3",
            "channels": [0, 3],
            "channel_observations": {
                str(channel): {
                    "status": "traffic_observed",
                    "observed_at": "2026-12-07T00:00:00+00:00",
                    "routes": [wire_route],
                }
                for channel in (0, 3)
            },
        }
        joined = {
            (row["channel"], row["address"]): row
            for row in inventory_summary(telemetry)
        }
        same = joined[("0x00", "0x7112")]
        self.assertEqual(same["status"], "source_observed")
        self.assertEqual(
            same["routes"][0]["wire_evidence"]["source"], "selected_dl3_channel"
        )
        other = joined[("0x03", "0x7112")]
        self.assertEqual(other["status"], "wire_only")
        self.assertEqual(other["eligible_current_fields"], 0)
        self.assertEqual(other["routes"][0]["status"], "wire_only")
        telemetry.last_update_success = False
        self.assertNotIn(
            "0x03", {row["channel"] for row in inventory_summary(telemetry)}
        )
        telemetry.last_update_success = True
        telemetry.api.gateway_discovery = {}
        telemetry.passive_observation = {
            "channel": 0,
            "channel_evidence": "default_data_mode",
            "source": "dedicated_passive_socket",
            "topology": [
                {**wire_route, "channel": 0, "receipt_age_seconds": 2},
                {**wire_route, "channel": 3, "receipt_age_seconds": 1},
            ],
        }
        matched = next(
            row["routes"][0]["wire_evidence"]
            for row in inventory_summary(telemetry)
            if row["address"] == "0x7112"
        )
        self.assertEqual(matched["receipt_age_at_comparison_seconds"], 2)
        self.assertNotIn("observed_at", matched)
        self.assertEqual(len(inventory_summary(telemetry)), 2)
        telemetry.passive_observation = {}
        telemetry.stale_http_keys = set(current)
        self.assertTrue(
            all(
                row["status"] == "reported_not_fresh"
                for row in inventory_summary(telemetry)
            )
        )
        # A selected exact independent observation is current even while
        # HTTP still reports a cached packet. The source counts stay separate.
        telemetry.passive_keys = {next(iter(current))}
        selected = next(
            row
            for row in inventory_summary(telemetry)
            if row["selected_passive_fields"]
        )
        self.assertEqual(selected["status"], "source_observed")
        self.assertEqual(selected["nonstale_http_fields"], 0)
        self.assertEqual(selected["selected_passive_fields"], 1)
        self.assertEqual(selected["eligible_current_fields"], 1)
        telemetry.passive_keys.clear()
        telemetry.stale_http_keys.clear()
        observed = project(runtime, controller)
        self.assertEqual(observed["profile_status"], "verified_layout")
        # A current route wins over a cached alias. Unknown and foreign
        # owners, absent keys and unobserved modules never become I/O.
        first_key, second_key = current
        controller_prefix = controller.key_for_address(controller.address)
        module_prefix = controller.key_for_address(0x6651)
        telemetry.data = {
            **current,
            "cached_alias": current[first_key],
            "foreign": current[first_key],
            "not_io": current[first_key],
        }
        telemetry.capability_identities = {
            first_key: f"{controller_prefix}/input/S1/temperature",
            "cached_alias": f"{controller_prefix}/input/S1/temperature",
            second_key: f"{module_prefix}/output/R1/state",
            "foreign": "other/00/7112/input/S2/temperature",
            "not_io": f"{controller_prefix}/device/status",
            "absent": f"{controller_prefix}/input/S3/temperature",
        }
        telemetry.stale_http_keys = {"cached_alias", second_key}
        telemetry.unobserved_module_keys = {second_key}
        report = project(runtime, controller)
        self.assertEqual(
            report["groups"]["controller"]["reported_io_properties"],
            {"input/S1/temperature": "reported_current"},
        )
        self.assertEqual(report["groups"]["M1"]["reported_io_properties"], {})
        telemetry.unobserved_module_keys.clear()
        report = project(runtime, controller)
        self.assertEqual(
            report["groups"]["M1"]["reported_io_properties"],
            {"output/R1/state": "reported_cached"},
        )
        telemetry.fallback_keys = {second_key}
        selected = project(runtime, controller)["groups"]["M1"]
        self.assertEqual(
            selected["reported_io_properties"], {"output/R1/state": "reported_current"}
        )
        self.assertEqual(selected["port_evidence"]["current_io_properties"], 1)
        self.assertEqual(selected["port_evidence"]["cached_io_properties"], 0)
        self.assertGreater(selected["port_evidence"]["profile_declared"], 0)
        self.assertEqual(selected["port_evidence"]["reported_outside_profile"], 0)
        telemetry.fallback_keys.clear()
        telemetry.data = current
        telemetry.capability_identities = {}
        telemetry.stale_http_keys.clear()
        self.assertEqual(observed["protocol_capability"]["status"], "not_confirmed")
        from dataclasses import replace
        from datetime import UTC, datetime

        stamp = datetime(2026, 12, 7, tzinfo=UTC)
        relay.data = replace(snapshot, protocol_capability=(0xAE, stamp))
        capability = project(runtime, controller)["protocol_capability"]
        self.assertEqual(capability["flags"], "0x000000AE")
        self.assertIs(capability["bulk_transactions_advertised"], True)
        self.assertEqual(capability["observed_at"], stamp.isoformat())
        relay.data = replace(snapshot, protocol_capability=(0, stamp))
        self.assertIs(
            project(runtime, controller)["protocol_capability"][
                "bulk_transactions_advertised"
            ],
            False,
        )
        relay.data = replace(snapshot, protocol_capability=(None, stamp))
        self.assertEqual(
            project(runtime, controller)["protocol_capability"]["status"], "no_response"
        )
        self.assertIsNone(
            project(runtime, controller)["protocol_capability"][
                "bulk_transactions_advertised"
            ]
        )
        relay.data = replace(
            snapshot,
            output_roles={
                "virtual/R1": (
                    parameters.ParameterObservation(2517, 0x103, "read"),
                    stamp,
                ),
                "controller/R1": (
                    parameters.ParameterObservation(1971, 2, "read"),
                    stamp,
                ),
                "analog/A1": (
                    parameters.ParameterObservation(2602, 0, "read"),
                    stamp,
                ),
            },
        )
        projected = project(runtime, controller)
        outputs = projected["output_registry"]
        self.assertEqual(projected["input_catalog_status"], "not_confirmed")
        coverage = projected["hardware_coverage"]
        self.assertEqual(coverage["status"], "partial")
        self.assertEqual(
            coverage["outputs"],
            {"expected": 49, "attempted": 3, "read": 3, "unresolved": 0, "pending": 46},
        )
        controller_coverage = projected["groups"]["controller"]["registry_coverage"]
        self.assertEqual(controller_coverage["outputs"]["read"], 2)
        self.assertEqual(controller_coverage["outputs"]["attempted"], 2)
        self.assertIsNone(controller_coverage["inputs"]["expected"])
        self.assertIsNone(controller_coverage["inputs"]["pending"])
        self.assertEqual(controller_coverage["modules"]["expected"], 0)
        module_coverage = projected["groups"]["M1"]["registry_coverage"]
        self.assertEqual(module_coverage["modules"]["expected"], 2)
        self.assertEqual(module_coverage["modules"]["pending"], 2)
        self.assertEqual(projected["groups"]["M2"]["source_status"], "not_observed")
        self.assertEqual(
            projected["groups"]["M2"]["ports"]["input/S1"]["observation_status"],
            "not_observed",
        )
        for registry in ("modules", "outputs"):
            parts = [
                group["registry_coverage"][registry]
                for group in projected["groups"].values()
            ] + [coverage["without_physical_mapping"][registry]]
            for metric in ("expected", "attempted", "read", "unresolved", "pending"):
                self.assertEqual(
                    sum(row[metric] for row in parts), coverage[registry][metric]
                )
        self.assertEqual(coverage["modules"]["expected"], 10)
        self.assertEqual(coverage["modules"]["pending"], 10)
        self.assertEqual(coverage["inputs"]["definitions_expected"], 312)
        self.assertEqual(coverage["inputs"]["expected"], 167)
        self.assertEqual(coverage["inputs"]["pending"], 167)
        self.assertEqual(
            projected["groups"]["controller"]["ports"]["output/R1"][
                "native_output_slot"
            ],
            "controller/R1",
        )
        self.assertEqual(len(outputs), 49)
        self.assertEqual(outputs["virtual/R1"]["assignment_status"], "assigned_role")
        self.assertEqual(outputs["virtual/R1"]["role"], 3)
        self.assertEqual(outputs["virtual/R1"]["instance"], 1)
        self.assertEqual(outputs["virtual/R1"]["observed_at"], stamp.isoformat())
        self.assertIsNone(outputs["virtual/R1"]["physical_address"])
        self.assertEqual(outputs["controller/R1"]["physical_address"], "0x7112")
        self.assertEqual(outputs["controller/R1"]["physical_port"], "output/R1")
        self.assertEqual(outputs["analog/A1"]["assignment_status"], "role_unclassified")
        self.assertEqual(outputs["analog/A1"]["physical_address"], "0x7112")
        self.assertEqual(outputs["analog/A1"]["physical_port"], "output/A")
        self.assertEqual(outputs["analog/A2"]["physical_port"], "output/B")
        self.assertIsNone(outputs["analog/A3"]["physical_address"])
        self.assertIsNone(outputs["M3/R1"]["physical_address"])
        self.assertEqual(outputs["virtual/R6"]["status"], "not_confirmed")
        self.assertEqual(
            projected["groups"]["controller"]["virtual_port_inventory"], "partial"
        )
        self.assertIsNone(projected["groups"]["M1"]["virtual_port_inventory"])
        relay.data = replace(
            relay.data,
            input_catalog_status="catalog_verified",
            input_layout={
                "Sensor_Regler_S1_Wert_C": (
                    "controller/S1",
                    225,
                    ("controller", "input/S1"),
                    "TemperatureCelsiusSensor",
                    None,
                ),
                "Sensor_Regler_S1_Type": (
                    "controller/S1",
                    227,
                    ("controller", "input/S1"),
                    "InputType",
                    {},
                ),
                "Sensor_Virtuell_Hk1_Moeglich": (
                    "virtual/Hk1",
                    1697,
                    None,
                    "Boolean",
                    {0: "not_possible", 1: "possible"},
                ),
                "Sensor_Virtuell_Hk1_Status": (
                    "virtual/Hk1",
                    1698,
                    None,
                    "WfX_Status",
                    {},
                ),
            },
            input_roles={
                "Sensor_Regler_S1_Type": (
                    parameters.ParameterObservation(227, 3, "read"),
                    stamp,
                ),
                "Sensor_Virtuell_Hk1_Moeglich": (
                    parameters.ParameterObservation(1697, 1, "read"),
                    stamp,
                ),
                "Sensor_Virtuell_Hk1_Status": (
                    parameters.ParameterObservation(1698, 99, "read"),
                    stamp,
                ),
            },
        )
        inputs = project(runtime, controller)
        coverage = inputs["hardware_coverage"]
        self.assertEqual(coverage["status"], "partial")
        self.assertEqual(coverage["inputs"]["definitions_verified"], 4)
        self.assertEqual(coverage["inputs"]["read_candidates_verified"], 3)
        self.assertEqual(coverage["inputs"]["read"], 3)
        self.assertEqual(coverage["inputs"]["pending"], 164)
        controller_inputs = inputs["groups"]["controller"]["registry_coverage"][
            "inputs"
        ]
        self.assertEqual(controller_inputs["read"], 1)
        self.assertEqual(controller_inputs["read_candidates_verified"], 1)
        self.assertIsNone(controller_inputs["expected"])
        # An undated role is raw evidence, not a confirmed assignment.
        prior = relay.data
        relay.data = replace(
            relay.data,
            output_roles={
                "controller/R1": (
                    parameters.ParameterObservation(1971, 2, "read"),
                    None,
                )
            },
        )
        undated = project(runtime, controller)
        self.assertEqual(undated["output_registry"]["controller/R1"]["raw_role"], 2)
        self.assertEqual(
            undated["output_registry"]["controller/R1"]["status"],
            "timestamp_unconfirmed",
        )
        self.assertEqual(
            undated["output_registry"]["controller/R1"]["assignment_status"],
            "not_confirmed",
        )
        self.assertEqual(
            undated["groups"]["controller"]["registry_coverage"]["outputs"]["read"], 0
        )
        name = "Sensor_Virtuell_Hk1_Moeglich"
        relay.data = replace(
            prior,
            input_roles={**prior.input_roles, name: (prior.input_roles[name][0], None)},
        )
        undated_input = project(runtime, controller)["input_registry"]["virtual/Hk1"][
            "definitions"
        ][name]
        self.assertEqual(undated_input["status"], "timestamp_unconfirmed")
        self.assertIsNone(undated_input["availability_status"])
        self.assertEqual(undated_input["raw_value"], 1)
        relay.data = prior

        self.assertEqual(
            inputs["groups"]["controller"]["virtual_port_inventory"], "partial"
        )
        self.assertEqual(
            inputs["groups"]["controller"]["ports"]["input/S1"]["native_input_slot"],
            "controller/S1",
        )
        configured = inputs["input_registry"]["controller/S1"]["definitions"][
            "Sensor_Regler_S1_Type"
        ]
        self.assertEqual(configured["raw_value"], 3)
        self.assertEqual(configured["type_status"], "type_unclassified")
        virtual = inputs["input_registry"]["virtual/Hk1"]
        self.assertIsNone(virtual["physical_port"])
        self.assertEqual(
            virtual["definitions"]["Sensor_Virtuell_Hk1_Moeglich"][
                "availability_status"
            ],
            "possible",
        )
        self.assertEqual(
            virtual["definitions"]["Sensor_Virtuell_Hk1_Status"]["raw_value"], 99
        )
        # A mismatched index or refused read is evidence of an attempt, not a
        # confirmed value, even if a stale raw value is present.
        relay.data = replace(
            relay.data,
            output_roles={
                **relay.data.output_roles,
                "virtual/R1": (
                    parameters.ParameterObservation(2518, 0x103, "read"),
                    stamp,
                ),
                "analog/A1": (
                    parameters.ParameterObservation(2602, 0, "refused"),
                    stamp,
                ),
            },
        )
        invalid = project(runtime, controller)
        self.assertEqual(
            invalid["output_registry"]["virtual/R1"]["status"], "layout_mismatch"
        )
        self.assertIsNone(invalid["output_registry"]["analog/A1"]["raw_role"])
        self.assertEqual(invalid["hardware_coverage"]["outputs"]["read"], 1)
        self.assertEqual(invalid["hardware_coverage"]["outputs"]["unresolved"], 2)
        relay.data = replace(relay.data, input_catalog_status="catalog_unavailable")
        retained = project(runtime, controller)["input_registry"]["controller/S1"][
            "definitions"
        ]["Sensor_Regler_S1_Type"]
        self.assertEqual(retained["evidence"], "historical")
        self.assertEqual(retained["observed_at"], stamp.isoformat())
        coverage = project(runtime, controller)["hardware_coverage"]
        self.assertEqual(coverage["inputs"]["definitions_verified"], 0)
        self.assertEqual(coverage["inputs"]["attempted"], 0)
        self.assertEqual(coverage["inputs"]["pending"], 167)
        self.assertEqual(
            project(runtime, controller)["groups"]["controller"][
                "virtual_port_inventory"
            ],
            "partial",
        )
        relay.last_update_success = False
        self.assertEqual(
            project(runtime, controller)["hardware_coverage"]["status"], "not_confirmed"
        )
        self.assertEqual(
            project(runtime, controller)["output_registry"]["virtual/R1"]["status"],
            "not_confirmed",
        )
        relay.last_update_success = True
        relay.data = snapshot
        registry = observed["module_registry"]
        self.assertEqual(set(registry), {"M1", "M2", "M3", "M4", "M5"})
        self.assertEqual(registry["M1"]["physical_address"], "0x6651")
        self.assertEqual(registry["M3"]["source_status"], "mapping_unconfirmed")
        self.assertIsNone(registry["M3"]["physical_address"])
        self.assertEqual(
            registry["M3"]["flags"]["Modul3_Aktiviert"]["status"], "not_confirmed"
        )
        relay.data = replace(
            snapshot,
            retained_module_flags={
                "M3": (
                    {
                        "Modul3_Aktiviert": parameters.ParameterObservation(
                            203, 1, "read"
                        )
                    },
                    stamp,
                )
            },
        )
        historical_modules = project(runtime, controller)
        module = historical_modules["module_registry"]["M3"]
        self.assertEqual(module["observed_at"], stamp.isoformat())
        self.assertEqual(
            module["flags"]["Modul3_Aktiviert"],
            {"index": 203, "status": "historical", "value": 1},
        )
        self.assertEqual(
            historical_modules["hardware_coverage"]["modules"]["attempted"], 0
        )
        self.assertEqual(
            historical_modules["structural_reconciliation"]["historical_roles"], 1
        )
        relay.data = snapshot
        self.assertEqual(
            observed["groups"]["controller"]["profile_port_limits"][
                "temperature_inputs"
            ],
            8,
        )
        self.assertEqual(observed["groups"]["M1"]["registration_status"], "supported")
        ports = observed["groups"]["controller"]["ports"]
        self.assertEqual(len(ports), 19)
        self.assertEqual(
            ports["input/S9"]["declared_kind"], "configurable_impulse_input"
        )
        self.assertEqual(ports["input/S9"]["observation_status"], "not_confirmed")
        self.assertEqual(
            observed["groups"]["controller"]["virtual_port_inventory"], "not_confirmed"
        )
        module_key = "00_7112_6651_0100__000_4_0"
        telemetry.capability_identities = {
            module_key: controller.key_for_address(0x6651) + "/input/S1/resistance"
        }
        observed = project(runtime, controller)
        port = observed["groups"]["M1"]["ports"]["input/S1"]
        self.assertEqual(port["properties"], {"resistance": "reported_current"})
        self.assertEqual(port["observation_status"], "reported_current")
        telemetry.stale_http_keys.add(module_key)
        self.assertEqual(
            project(runtime, controller)["groups"]["M1"]["ports"]["input/S1"][
                "observation_status"
            ],
            "reported_cached",
        )
        telemetry.stale_http_keys.clear()
        telemetry.observed_inventory = {controller: inventory[controller]}
        missing = project(runtime, controller)
        self.assertEqual(
            missing["groups"]["M1"]["source_status"],
            "previously_observed_unavailable",
        )
        self.assertEqual(
            missing["groups"]["M1"]["registration_status"], "not_confirmed"
        )
        self.assertEqual(
            missing["groups"]["M1"]["ports"]["input/S1"]["observation_status"],
            "source_unavailable",
        )
        relay.last_update_success = False
        self.assertIsNone(project(runtime, controller)["changeset"])
        telemetry.last_update_success = False
        self.assertEqual(
            project(runtime, controller), {"status": "controller_unavailable"}
        )

    def test_source_routes_are_not_physical_and_meter_remains_logical(self):
        project = self.ns["dashboard_route_category"]
        controller = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        module = configuration.DeviceIdentity(0, 0x6651, "EM #1", "gateway")
        profile = parameters.PROFILES[0]
        for address, source, suffix, unit, expected in (
            ("7113", "Modules", "000_2_0", "°C", "source"),
            ("7E61", "Module #1", "012_1_0", "%", "source"),
            ("7131", "HQM #1", "000_4_0", "Wh", "logical"),
        ):
            with self.subTest(address=address):
                endpoint = SimpleNamespace(
                    product_details={"serial": "gateway"}, bus_src=source, unit=unit
                )
                device = SimpleNamespace(
                    identifiers={("deltasol", f"gateway_{source}")}
                )
                routes = [(f"00_0010_{address}_10_0100__{suffix}", endpoint, None)]
                self.assertEqual(
                    project(device, routes, profile, controller, (controller, module)),
                    expected,
                )
                self.assertIsNone(
                    project(device, routes, None, controller, (controller, module))
                )
                device.identifiers.add(("deltasol", f"vbus:{module.native_key}"))
                self.assertIsNone(
                    project(device, routes, profile, controller, (controller, module))
                )

    def test_native_sensor_references_link_only_exact_measurement_and_visible_owner(
        self,
    ):
        project = self.ns["native_reference_sources"]
        controller = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        profile = parameters.PROFILES[0]
        snapshot = SimpleNamespace(
            profile=profile,
            controller=controller,
            changeset=0x2734DABC,
            input_catalog_status="catalog_verified",
            input_catalog_digest="verified-fixture",
            input_layout={
                "Sensor_Regler_S13_Wert_C": (
                    "controller/S13",
                    429,
                    ("controller", "input/S9"),
                    None,
                    None,
                ),
                "Sensor_Modul1_S1_Wert_C": (
                    "M1/S1",
                    920,
                    ("M1", "input/S1"),
                    None,
                    None,
                ),
                "SensorVolumenstrom_Regler_S13_Wert_LpH": (
                    "controller/S13",
                    582,
                    ("controller", "input/S9"),
                    None,
                    None,
                ),
                "SensorDruck_Regler_S20_Wert_Bar": (
                    "controller/S20",
                    722,
                    ("controller", "input/S12"),
                    None,
                    None,
                ),
            },
        )
        catalog = SimpleNamespace(
            matches=lambda *_: True,
            digest="verified-fixture",
            by_name={
                "temperature": SimpleNamespace(metadata={"type_chain": ["SensorNr"]}),
                "flow": SimpleNamespace(
                    metadata={"type_chain": ["SensorVolumenstromNr"]}
                ),
                "switch": SimpleNamespace(
                    metadata={"type_chain": ["SensorSchalterNr"]}
                ),
                "pressure": SimpleNamespace(metadata={"type_chain": ["SensorDruckNr"]}),
            },
        )
        observations = (
            ("sensor_reference", "temperature", 22),
            ("sensor_reference", "flow", 13),
            ("sensor_reference", "switch", 13),
            ("sensor_reference", "temperature", 52),
            ("analog_assignment", "actor", 1),
            ("output_reference", "encoded", 0x128),
            ("sensor_reference", "pressure", 20),
            ("sensor_reference", "flow", 22),
        )
        sources = {
            "gateway/00/6651/input/S1/temperature": {("module", "sensor.temp")},
            "gateway/00/7112/input/S9/flow": {("controller", "sensor.flow")},
            "gateway/00/7112/output/A/signal": {("controller", "sensor.pwm")},
            "gateway/00/7112/input/S12/pressure": {("controller", "sensor.pressure")},
            "gateway/00/6651/input/S1/flow": {("module", "sensor.unproven_flow")},
        }
        result = project(observations, snapshot, catalog, sources)
        self.assertEqual(result[observations[0]]["source_entity"], "sensor.temp")
        self.assertEqual(result[observations[1]]["source_entity"], "sensor.flow")
        self.assertNotIn("source_entity", result[observations[2]])
        self.assertEqual(result[observations[3]], {"source_slot": "virtual/Hk1"})
        self.assertEqual(result[observations[4]]["source_entity"], "sensor.pwm")
        self.assertEqual(result[observations[5]], {"source_slot": "virtual/R1"})
        self.assertEqual(result[observations[6]], {"source_slot": "controller/S20"})
        self.assertEqual(result[observations[7]], {"source_slot": "M1/S1"})
        relay = ("relay_dependency", "relay", 15)
        relay_source = "gateway/00/6651/output/R1/actual_speed"
        sources[relay_source] = {("module", "sensor.speed")}
        linked = project((relay,), snapshot, catalog, sources)
        self.assertEqual(linked[relay]["source_entity"], "sensor.speed")
        self.assertEqual(linked[relay]["source_port"], "output/R1")
        sources["gateway/00/6651/input/S1/temperature"].add(("other", "sensor.alias"))
        self.assertNotIn(
            "source_object",
            project(observations, snapshot, catalog, sources)[observations[0]],
        )
        self.assertNotIn(
            "source_object",
            project(observations, snapshot, catalog, {})[observations[1]],
        )
        self.assertEqual(project(observations, snapshot, None, sources), {})
        # The generic mapper consumes the explicit profile result, never
        # reuses a BX Plus exception or input name pattern on its own.
        from dataclasses import replace

        snapshot.profile = replace(profile, native_sensor_sources=None)
        unsupported = project(observations, snapshot, catalog, sources)
        self.assertEqual(unsupported[observations[0]], {"source_slot": "M1/S1"})
        self.assertEqual(
            unsupported[observations[1]], {"source_slot": "controller/S13"}
        )
        self.assertEqual(unsupported[observations[4]]["source_entity"], "sensor.pwm")

    def test_shared_function_mask_links_all_unique_controller_local_targets(self):
        project = self.ns["function_reference_sources"]
        relation = ("function_reference", "mask", 5)
        asset = {"id": "owner", "physical_owner": "controller"}
        targets = [
            {
                "id": f"target{n}",
                "physical_owner": "controller",
                "native_slot": f"Anlage_Wf{n}",
                "native_function": {"status": "configured"},
            }
            for n in (4, 9)
        ]
        evidence = {relation: {"source_slots": ["Anlage_Wf4", "Anlage_Wf9"]}}
        result = project(asset, targets, (relation,), evidence)
        self.assertEqual(result[relation]["source_objects"], ["target4", "target9"])
        index = self.ns["relationship_target_index"](targets)
        self.assertEqual(
            project(asset, (), (relation,), evidence, targets=index), result
        )

        (row,) = self.ns["project_assignments"](
            (relation,), {}, True, reference_sources=result
        )
        self.assertEqual(row["resolution"], "linked")
        self.assertEqual(row["source_objects"], ["target4", "target9"])
        for invalid in (
            targets[:1],
            [targets[0], {**targets[1], "physical_owner": "other"}],
            [*targets, {**targets[1], "id": "duplicate"}],
        ):
            self.assertEqual(project(asset, invalid, (relation,), evidence), {})

    def test_controller_relationship_source_requires_actual_native_entity_acl(self):
        check = self.ns["controller_reference_owner_readable"]
        controller = SimpleNamespace(serial="gateway", channel=0, address=0x7112)
        uid = "gateway_00_7112_rpt_settings"
        row = SimpleNamespace(
            platform="deltasol",
            config_entry_id="entry",
            unique_id=uid,
            device_id="controller",
            disabled_by=None,
            hidden_by=None,
        )
        state = SimpleNamespace(
            state="2",
            attributes={"native_relationships": [{"kind": "sensor_reference"}]},
        )
        registry = SimpleNamespace(
            async_get_entity_id=MagicMock(return_value="sensor.controller_settings"),
            async_get=MagicMock(return_value=row),
        )
        hass = SimpleNamespace(
            states=SimpleNamespace(get=MagicMock(return_value=state))
        )
        user = SimpleNamespace(
            is_admin=True,
            permissions=SimpleNamespace(check_entity=MagicMock(return_value=True)),
        )
        self.assertTrue(check(hass, registry, "entry", controller, "controller", user))
        registry.async_get_entity_id.assert_called_once_with("sensor", "deltasol", uid)
        user.permissions.check_entity.assert_called_once_with(
            "sensor.controller_settings", "read"
        )
        for field, value in (
            ("platform", "foreign"),
            ("config_entry_id", "foreign"),
            ("unique_id", "other"),
            ("device_id", "other"),
            ("disabled_by", "user"),
            ("hidden_by", "user"),
        ):
            previous = getattr(row, field)
            setattr(row, field, value)
            self.assertFalse(
                check(hass, registry, "entry", controller, "controller", user)
            )
            setattr(row, field, previous)
        user.permissions.check_entity.return_value = False
        self.assertFalse(check(hass, registry, "entry", controller, "controller", user))
        user.permissions.check_entity.return_value = True
        user.is_admin = False
        self.assertFalse(check(hass, registry, "entry", controller, "controller", user))
        user.is_admin = True
        state.state = "unavailable"
        self.assertFalse(check(hass, registry, "entry", controller, "controller", user))
        state.state = "2"
        state.attributes = {}
        self.assertFalse(check(hass, registry, "entry", controller, "controller", user))

    def test_physical_controller_mask_links_only_same_controller_stores(self):
        project = self.ns["function_reference_sources"]
        relation = (
            "function_reference",
            "Solar_Funktionskontrolle_SpeicherMaximal_SpeicherMaske",
            3,
        )
        asset = {"id": "controller", "category": "physical", "physical_owner": None}
        targets = [
            {
                "id": f"store{n}",
                "native_slot": f"Solar_Sp{n}",
                "physical_owner": "controller",
                "native_function": {"status": "configured"},
            }
            for n in (1, 2)
        ]
        evidence = {relation: {"source_slots": ["Solar_Sp1", "Solar_Sp2"]}}
        self.assertEqual(
            project(asset, targets, (relation,), evidence)[relation]["source_objects"],
            ["store1", "store2"],
        )
        for invalid in (
            targets[:1],
            [targets[0], {**targets[1], "physical_owner": "foreign"}],
            [*targets, {**targets[1], "id": "duplicate"}],
        ):
            self.assertEqual(project(asset, invalid, (relation,), evidence), {})

    def test_weekly_reference_source_is_controller_local_and_readable(self):
        project = self.ns["weekly_reference_sources"]
        relation = ("weekly_reference", "native_timer", 2)
        asset = {"physical_owner": "controller"}
        program = {
            "id": "weekly",
            "physical_owner": "controller",
            "object_kind": "weekly_program",
            "object_number": 2,
            "capabilities": [{"schedule": True, "availability": "available"}],
        }
        other = {**program, "physical_owner": "other", "id": "other_weekly"}
        self.assertEqual(
            project(asset, [program, other], (relation,)),
            {relation: {"source_object": "weekly"}},
        )
        self.assertEqual(project(asset, [other], (relation,)), {})
        self.assertEqual(
            project(asset, [program, {**program, "id": "duplicate"}], (relation,)),
            {},
        )
        self.assertEqual(
            project(asset, [{**program, "capabilities": []}], (relation,)), {}
        )
        read_only = {
            **program,
            "capabilities": [],
            "native_function": {
                "family": "weekly",
                "status": "configured",
                "initialized": True,
                "number": 2,
            },
        }
        self.assertEqual(
            project(asset, [read_only], (relation,)),
            {relation: {"source_object": "weekly"}},
        )
        for changes in ({"initialized": False}, {"status": "unused"}, {"number": 3}):
            self.assertEqual(
                project(
                    asset,
                    [
                        {
                            **read_only,
                            "native_function": {
                                **read_only["native_function"],
                                **changes,
                            },
                        }
                    ],
                    (relation,),
                ),
                {},
            )
        self.assertEqual(project({"physical_owner": None}, [program], (relation,)), {})

    def test_hqm_projection_keeps_controller_identity_and_requires_unique_owner(self):
        plan = self.ns["native_function_device_plan"]
        setting = bx_plus.BX_PLUS_HQM_SETTINGS[0]
        controller = configuration.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        meter = configuration.DeviceIdentity(0, 0x7131, "HQM", "gateway")
        other = configuration.DeviceIdentity(1, 0x7131, "Other HQM", "gateway")
        physical = SimpleNamespace(
            id="controller",
            identifiers={("deltasol", "vbus:" + controller.native_key)},
        )
        logical = SimpleNamespace(
            id="meter",
            identifiers={("deltasol", "vbus:" + meter.native_key)},
        )
        duplicate = SimpleNamespace(
            id="duplicate", identifiers={("deltasol", "gateway_HQM")}
        )
        profile = replace(
            parameters.PROFILES[0], settings=(setting,), native_function_alias=None
        )
        slot = setting.native_slot[0]
        function = {
            "family": "heat_meter",
            "type": "Wmz",
            "status": "configured",
            "slot": 1,
            "number": 1,
            "type_index": setting.installed_by.index,
            "type_value": setting.installed_by.allowed[0],
        }
        devices = [physical, logical]
        registry = SimpleNamespace(
            async_get_device=lambda *, identifiers: next(
                (device for device in devices if identifiers & device.identifiers), None
            )
        )
        local = {"controller", "meter"}
        functions = {slot: function}

        def owners(inventory=(controller, meter)):
            return plan(registry, local, controller, profile, inventory, functions)

        self.assertIs(owners()[slot][1], logical)
        self.assertEqual(owners()[slot][0]["name"], "Heat meter 1")
        self.assertFalse(owners((controller,)))
        self.assertFalse(owners((controller, other)))
        local.remove("meter")
        self.assertFalse(owners())
        local.add("meter")
        devices.append(duplicate)
        self.assertFalse(owners())
        devices.remove(duplicate)
        functions[slot] = {**function, "type_value": 255}
        self.assertFalse(owners())
        functions[slot] = function
        # A logical alias claiming the physical HQM device conflicts with
        # the heat-meter claim regardless of dashboard visibility.
        root = "Anlage_Wf1"
        logical.identifiers.add(("deltasol", "gateway_00_7112_function_" + root))
        functions[root] = {
            "family": "arrangement",
            "type": "Funktionsblock",
            "status": "configured",
            "slot": 1,
            "number": 1,
        }
        self.assertFalse(owners())
        functions.pop(root)
        self.assertIs(owners()[slot][1], logical)

    def test_opt_in_and_admin_are_independent(self):
        entry = SimpleNamespace(
            domain="deltasol",
            state="loaded",
            options={"enable_dashboard": True, "show_engineering": True},
            runtime_data=SimpleNamespace(closing=False),
        )
        admin = SimpleNamespace(is_admin=True)
        resident = SimpleNamespace(is_admin=False)
        self.assertTrue(self.ns["engineering_enabled"](entry, admin))
        self.assertFalse(self.ns["engineering_enabled"](entry, resident))
        entry.options["enable_dashboard"] = False
        self.assertFalse(self.ns["enabled"](entry))
        self.assertFalse(self.ns["engineering_enabled"](entry, admin))

    def test_diagnostics_permission_is_independent_of_engineering(self):
        access = self.ns["capability_access"]
        row = SimpleNamespace(entity_id="sensor.health", entity_category="diagnostic")
        state = SimpleNamespace(state="connected")
        admin = SimpleNamespace(is_admin=True)
        resident = SimpleNamespace(is_admin=False)
        self.assertEqual(
            access(row, None, state, admin, False, diagnostic=True),
            ("diagnostics", False),
        )
        self.assertIsNone(access(row, None, state, resident, True, diagnostic=True))

    def test_permitted_control_is_not_engineering_permission(self):
        check = MagicMock(return_value=True)
        user = SimpleNamespace(
            is_admin=False, permissions=SimpleNamespace(check_entity=check)
        )
        row = SimpleNamespace(entity_id="select.heating", entity_category=None)
        setting = SimpleNamespace(
            name="Heizung_Heizkreis1_Betriebsart", save=True, kind="select"
        )
        state = SimpleNamespace(state="Auto")
        access = self.ns["capability_access"]
        self.assertEqual(access(row, setting, state, user, False), ("controls", True))
        check.return_value = False
        self.assertEqual(access(row, setting, state, user, False), ("controls", False))
        self.assertEqual(
            access(row, None, state, user, False, relay=True), ("outputs", False)
        )
        check.return_value = True
        self.assertEqual(
            access(row, None, state, user, False, relay=True), ("outputs", False)
        )
        self.assertEqual(
            access(row, None, state, user, True, relay=True), ("outputs", True)
        )
        sensor = SimpleNamespace(entity_id="sensor.command", entity_category=None)
        self.assertIsNone(access(sensor, None, state, user, False, command=True))
        self.assertEqual(
            access(sensor, None, state, user, True, command=True),
            ("engineering", False),
        )
        state.state = "unavailable"
        check.return_value = True
        self.assertEqual(access(row, setting, state, user, False), ("controls", False))

    def test_action_failure_is_not_optimistic_success(self):
        classify = self.ns["action_error_code"]
        self.assertEqual(
            classify(ValueError("invalid preview"), False), "action_rejected"
        )
        self.assertEqual(
            classify(ValueError("Configuration conditional constraint rejected"), True),
            "action_rejected",
        )
        for error in (
            "Mutation verified; dependent reconciliation incomplete",
            "Mutation verified; dependent native entities not ready",
            "Mutation verified; HTTP renewal pending",
            "Mutation verified; target telemetry unavailable",
            "Readback confirmed; live identity no longer current",
            "Configuration readback confirmed; change record pending",
        ):
            self.assertEqual(
                classify(ValueError(error), True), "action_confirmed_incomplete"
            )
        for error in (
            "Relay parameter is no longer supported",
            "Relay options changed; rediscover first",
            "Request rejected; dependent reconciliation incomplete",
            "Previous mutation HTTP renewal pending; request not dispatched",
        ):
            self.assertEqual(classify(ValueError(error), True), "action_rejected")
        for error in (
            "VBus write outcome uncertain: requested",
            "VBus write outcome uncertain: partial; Mutation verified; dependent reconciliation incomplete",
            "VBus write acknowledgement differs",
            "VBus release not confirmed",
            "unexpected service failure",
        ):
            self.assertEqual(classify(ValueError(error), True), "action_uncertain")

    def test_live_nonselectable_relay_mode_authorizes_auto_only(self):
        access = self.ns["capability_access"]
        recovery = self.ns["relay_auto_recovery"]
        service = self.ns["service_request"]
        allowed = MagicMock(return_value=True)
        user = SimpleNamespace(
            is_admin=True, permissions=SimpleNamespace(check_entity=allowed)
        )
        row = SimpleNamespace(entity_id="select.em1_r1", entity_category=None)
        state = SimpleNamespace(
            state="unknown",
            attributes={"observed_mode_value": 1, "command_identity_current": True},
        )
        capability = SimpleNamespace(
            current_option=None, value=1, options=("Auto", "Off", "On")
        )
        self.assertTrue(recovery(state, capability))
        self.assertEqual(
            access(row, None, state, user, True, relay=True, relay_recovery=True),
            ("outputs", True),
        )
        self.assertEqual(
            access(row, None, state, user, False, relay=True, relay_recovery=True),
            ("outputs", False),
        )
        allowed.return_value = False
        self.assertEqual(
            access(row, None, state, user, True, relay=True, relay_recovery=True),
            ("outputs", False),
        )
        auto_only = {"kind": "select", "return_auto_only": True}
        self.assertEqual(
            service(auto_only, "Auto"), ("select", "select_option", {"option": "Auto"})
        )
        for mode in ("On", "Off", "Min"):
            with self.assertRaisesRegex(ValueError, "Only return to Auto"):
                service(auto_only, mode)
        self.assertFalse(recovery(state, None))
        state.attributes["observed_mode_value"] = 4
        self.assertFalse(recovery(state, capability))
        state.attributes["observed_mode_value"] = 1
        state.attributes["command_identity_current"] = False
        self.assertFalse(recovery(state, capability))
        state.attributes["command_identity_current"] = True
        state.state = "unavailable"
        self.assertFalse(recovery(state, capability))

    def test_unknown_observation_does_not_remove_verified_relay_control(self):
        access = self.ns["capability_access"]
        availability = self.ns["capability_availability"]
        user = SimpleNamespace(
            is_admin=True,
            permissions=SimpleNamespace(check_entity=MagicMock(return_value=True)),
        )
        row = SimpleNamespace(entity_id="select.em1_r1", entity_category=None)
        state = SimpleNamespace(
            state="unknown",
            attributes={"source": "vbus", "command_identity_current": True},
        )
        self.assertEqual(availability(state, None, None, True, True), "unknown")
        self.assertEqual(
            access(row, None, state, user, True, relay=True), ("outputs", True)
        )
        state.attributes["command_identity_current"] = False
        self.assertEqual(
            access(row, None, state, user, True, relay=True), ("outputs", False)
        )
        state.attributes["command_identity_current"] = True
        state.state = "unavailable"
        self.assertEqual(
            access(row, None, state, user, True, relay=True), ("outputs", False)
        )

    def test_discovery_button_unknown_is_not_unavailable(self):
        row = SimpleNamespace(
            entity_id="button.discovery", entity_category="diagnostic"
        )
        user = SimpleNamespace(
            is_admin=True,
            permissions=SimpleNamespace(check_entity=lambda *_: True),
        )
        state = SimpleNamespace(state="unknown")
        access = self.ns["capability_access"]
        self.assertEqual(access(row, None, state, user, True), ("engineering", True))
        self.assertIsNone(access(row, None, state, user, False))
        self.assertEqual(self.ns["observed_result"]("button", state, None), "submitted")

    def test_function_slot_is_not_a_new_device_or_inferred_topology(self):
        setting = SimpleNamespace(
            name="Anlage_Wf1_Feststoffkessel_dTEin",
            native_slot=("Anlage_Wf1", "Anlage_Wf", 1),
            weekly_slot=None,
        )
        self.assertEqual(self.ns["object_kind"](setting), ("solid_fuel", 1))
        self.assertEqual(self.ns["capability_section"](setting, None), "heating")
        setting.name = "Anlage_Wf1_Thermostat1_TEin"
        self.assertEqual(self.ns["object_kind"](setting), ("function", 1))

    def test_no_optimistic_readback(self):
        observed = self.ns["observed_result"]
        self.assertEqual(
            observed("number", SimpleNamespace(state="42"), 42), "observed"
        )
        self.assertEqual(
            observed("number", SimpleNamespace(state="41"), 42), "not_confirmed"
        )
        self.assertEqual(
            observed("number", SimpleNamespace(state="unavailable"), 42),
            "unavailable",
        )

    def test_action_scope_rejects_other_entry_or_denied_entity(self):
        allowed = {"entity_id": "number.allowed", "control": True}
        denied = {"entity_id": "number.denied", "control": False}
        calls = []

        def project(*args):
            calls.append(args[2:])
            return [{"id": "one", "objects": [{"capabilities": [allowed, denied]}]}]

        self.ns["dashboard_objects"] = project
        scope = self.ns["scoped_control"]
        self.assertIs(scope(None, None, "one", "number.allowed"), allowed)
        self.assertEqual(calls, [("one", "number.allowed")])
        for entry, entity in (
            ("two", "number.allowed"),
            ("one", "number.denied"),
            ("one", "light.other"),
        ):
            with self.assertRaises(ValueError):
                scope(None, None, entry, entity)

    def test_no_arbitrary_native_service_route(self):
        service = self.ns["service_request"]
        self.assertEqual(
            service({"kind": "number"}, 42), ("number", "set_value", {"value": 42})
        )
        with self.assertRaises(ValueError):
            service({"kind": "light"}, True)
        with self.assertRaises(ValueError):
            service({"kind": "number"}, True)

    def test_semantic_priority_distinguishes_target_from_measurement(self):
        role = self.ns["capability_role"]
        setting = SimpleNamespace(
            name="Heizung_Heizkreis1_Betriebsart", weekly_slot=None
        )
        temp = SimpleNamespace(attributes={"device_class": "temperature"})
        alarm = SimpleNamespace(attributes={"device_class": "problem"})
        self.assertEqual(role(setting, None, "controls"), ("mode", 100))
        self.assertEqual(role(None, temp, "status"), ("temperature", 95))
        self.assertGreater(role(None, alarm, "status")[1], 100)

    def test_domain_inheritance_does_not_guess_physical_sensor_assignment(self):
        inherit = self.ns["inherit_object_section"]
        asset = {
            "object_confirmed": True,
            "capabilities": [{"section": "heating"}, {"section": "overview"}],
        }
        inherit(asset)
        self.assertEqual(asset["capabilities"][1]["section"], "heating")
        asset["object_confirmed"] = False
        asset["capabilities"][1]["section"] = "overview"
        inherit(asset)
        self.assertEqual(asset["capabilities"][1]["section"], "overview")
        asset["object_confirmed"] = True
        asset["capabilities"].append({"section": "solar"})
        inherit(asset)
        self.assertEqual(asset["capabilities"][1]["section"], "overview")

    def test_legacy_command_history_is_readable_without_live_measurement(self):
        availability = self.ns["capability_availability"]
        state = SimpleNamespace(
            state="42",
            attributes={
                "freshness": "stale_last_known",
                "observed_at": "2026-12-17T10:00:00+00:00",
            },
        )
        for reason in ("module_not_observed", "previously_observed_unavailable"):
            state.attributes["Measurement status"] = reason
            self.assertEqual(availability(state, None, None, True, True), reason)
            self.assertEqual(
                availability(state, None, None, True, True, historical_command=True),
                "available",
            )
            stamp = state.attributes.pop("observed_at")
            self.assertEqual(
                availability(state, None, None, True, True, historical_command=True),
                reason,
            )
            state.attributes["observed_at"] = stamp
        state.attributes["Measurement status"] = "sensor_fault"
        self.assertEqual(
            availability(state, None, None, True, True, historical_command=True),
            "sensor_fault",
        )
        state.attributes["Measurement status"] = "module_not_observed"
        state.state = "unavailable"
        self.assertEqual(
            availability(state, None, None, True, True, historical_command=True),
            "module_not_observed",
        )

    def test_native_availability_precedes_aggregate_health(self):
        availability = self.ns["capability_availability"]
        state = SimpleNamespace(state="42")
        setting = object()
        for telemetry in (True, False):
            for parameter in (True, False):
                self.assertEqual(
                    availability(state, setting, None, telemetry, parameter),
                    "available",
                )
        state.attributes = {"source": "http", "freshness": "cached"}
        self.assertEqual(availability(state, None, None, False, False), "available")
        state.attributes = {"source": "vbus", "freshness": "unknown"}
        self.assertEqual(availability(state, None, None, False, False), "available")
        # A retained HA value is distinct from a current physical source.
        # Ordinary renewal gaps still preserve the usable value.
        for reason in (
            "sensor_fault",
            "telemetry_unavailable",
            "previously_observed_unavailable",
            "module_not_observed",
            "unit_mismatch",
            "field_missing",
            "equivalent_source_unavailable",
            "input_unconfirmed",
        ):
            state.attributes = {"Measurement status": reason}
            self.assertEqual(availability(state, None, None, True, True), reason)
        state.attributes = {"Measurement status": "packet_stale"}
        self.assertEqual(availability(state, None, None, True, True), "available")
        state.state = "unknown"
        for reason in ("input_unconfirmed", "module_not_observed", "sensor_fault"):
            state.attributes = {"Measurement status": reason}
            self.assertEqual(availability(state, None, None, True, True), reason)
        state.state = "unavailable"
        for reason in (
            "sensor_fault",
            "input_unconfirmed",
            "packet_stale",
            "field_missing",
            "module_not_observed",
        ):
            state.attributes["Measurement status"] = reason
            self.assertEqual(availability(state, None, None, False, False), reason)
        state.attributes = {"observation_quality": "inactive"}
        self.assertEqual(availability(state, setting, None, False, False), "inactive")
        state.attributes = {}
        self.assertEqual(
            availability(state, None, None, False, False), "telemetry_unavailable"
        )
        self.assertEqual(
            availability(state, setting, None, True, False), "parameter_unavailable"
        )
        state.state = "unknown"
        self.assertEqual(availability(state, setting, None, False, False), "unknown")

    def test_assignments_deduplicate_and_reject_conflicting_native_observations(self):
        project = self.ns["project_assignments"]
        observations = [
            ("relay_assignment", "actor", 15),
            ("relay_assignment", "actor", 15),
            ("sensor_reference", "sensor", 3),
            ("sensor_reference", "conflict", 4),
            ("sensor_reference", "conflict", 5),
        ]
        rows = project(observations, {15: ("module", 1)}, False)
        self.assertEqual(len(rows), 3)
        linked, conflict, sensor = rows
        self.assertEqual(linked["source_object"], "module")
        self.assertEqual(linked["source_output_number"], 1)
        self.assertNotIn("parameter", linked)
        self.assertEqual(conflict["resolution"], "ambiguous")
        self.assertEqual(conflict["candidate_numbers"], [4, 5])
        self.assertIsNone(conflict["number"])
        self.assertIsNone(conflict["source_object"])
        self.assertEqual(sensor["resolution"], "native_reference_only")
        self.assertIsNone(sensor["source_object"])
        self.assertEqual(project(observations, {}, True)[0]["parameter"], "actor")
        retained = [("relay_assignment", "actor", 15), ("sensor_reference", "old", 2)]
        historical = project((), {15: ("module", 1)}, False, retained)
        self.assertTrue(all(row["resolution"] == "last_known" for row in historical))
        self.assertTrue(all(row["source_object"] is None for row in historical))
        latest = project(observations, {15: ("module", 1)}, False, retained)
        self.assertEqual(latest[0]["resolution"], "linked")

    def test_stored_reference_is_not_a_live_link_or_a_command(self):
        project = self.ns["project_assignments"]
        sensor = ("sensor_reference", "Anlage_Wf1_Sensor1_Nr", 3)
        weekly = ("weekly_reference", "Anlage_Wf1_SchaltuhrNr", 0)
        source = {"source_object": "controller", "source_entity": "sensor.source"}
        rows = project(
            (), {}, True, reference_sources={sensor: source}, stored=(sensor, weekly)
        )
        self.assertEqual(rows[0]["resolution"], "stored_reference")
        self.assertIsNone(rows[0]["source_object"])
        self.assertEqual(rows[1]["resolution"], "unassigned")
        self.assertIsNone(rows[1]["source_object"])
        (actor,) = project(
            (), {}, True, stored=(("actor_reference", "Anlage_Wf1_Aktor1_Nr", 0),)
        )
        (resolved_actor,) = project(
            (("relay_assignment", "Anlage_Wf1_Aktor1_Nr", 15),),
            {15: ("module", 1)},
            True,
            stored=(("actor_reference", "Anlage_Wf1_Aktor1_Nr", 4),),
        )
        self.assertEqual(resolved_actor["kind"], "relay_assignment")
        self.assertEqual(resolved_actor["source_object"], "module")
        conflict = project(
            (("relay_assignment", "Anlage_Wf1_Aktor1_Nr", 15),),
            {15: ("module", 1)},
            True,
            stored=(("actor_reference", "Anlage_Wf1_Aktor1_Nr", 0),),
        )
        self.assertEqual({row["number"] for row in conflict}, {0, 15})
        self.assertTrue(all(row["resolution"] == "ambiguous" for row in conflict))
        self.assertTrue(all(row["source_object"] is None for row in conflict))
        self.assertEqual(actor["resolution"], "unassigned")
        self.assertIsNone(actor["source_object"])
        (unresolved,) = project(
            (),
            {},
            True,
            stored=(("sensor_reference", sensor[1], None),),
            reference_quality={sensor[1]: "read_refused"},
        )
        self.assertEqual(unresolved["reference_quality"], "read_refused")
        (resident,) = project(
            (),
            {},
            False,
            stored=(("sensor_reference", sensor[1], None),),
            reference_quality={sensor[1]: "read_refused"},
        )
        self.assertNotIn("reference_quality", resident)
        self.assertNotIn("parameter", resident)
        (zero,) = project((), {}, True, stored=(("sensor_reference", sensor[1], 0),))
        self.assertEqual(zero["resolution"], "unassigned")
        self.assertIsNone(zero["source_object"])
        self.assertEqual(unresolved["resolution"], "unresolved")
        self.assertIsNone(unresolved["number"])
        self.assertIsNone(unresolved["source_object"])
        (confirmed,) = project(
            (sensor,), {}, True, reference_sources={sensor: source}, stored=(sensor,)
        )
        self.assertEqual(confirmed["resolution"], "linked")
        self.assertEqual(confirmed["source_object"], "controller")
        (conflict,) = project(
            (sensor,),
            {},
            True,
            reference_sources={sensor: source},
            stored=(("sensor_reference", sensor[1], 4),),
        )
        self.assertEqual(conflict["resolution"], "ambiguous")
        self.assertIsNone(conflict["source_object"])

    def test_conflicting_relay_references_never_link_and_recover_on_unique_read(self):
        project = self.ns["project_assignments"]
        sources = {15: ("module", 1), 16: ("module", 2)}
        conflict = [("relay_assignment", "actor", n) for n in (15, 16)]
        (row,) = project(conflict, sources, True)
        self.assertEqual(row["resolution"], "ambiguous")
        self.assertEqual(row["candidate_numbers"], [15, 16])
        self.assertIsNone(row["source_object"])
        self.assertIsNone(row["source_output_number"])
        (historical,) = project((), sources, True, conflict)
        self.assertEqual(historical["resolution"], "last_known")
        self.assertEqual(historical["candidate_numbers"], [15, 16])
        self.assertIsNone(historical["source_object"])
        (recovered,) = project(conflict[:1], sources, True, conflict)
        self.assertEqual(recovered["resolution"], "linked")
        self.assertEqual(recovered["source_object"], "module")
        self.assertNotIn("candidate_numbers", recovered)
        (different_source,) = project(
            conflict[:1],
            sources,
            True,
            reference_sources={
                conflict[0]: {
                    "source_object": "other",
                    "source_entity": "sensor.speed",
                    "source_slot": "M1/R1",
                }
            },
        )
        self.assertEqual(different_source["resolution"], "ambiguous")
        self.assertIsNone(different_source["source_object"])
        self.assertNotIn("source_entity", different_source)
        self.assertEqual(different_source["source_slot"], "M1/R1")

    def test_reference_inventory_redacts_sensitive_aliases_and_never_grants_access(
        self,
    ):
        public = SimpleNamespace(
            name="Schema", index=1, type_id="enum", storage="persistent", metadata={}
        )
        secret = SimpleNamespace(
            name="Password", index=2, type_id="text", storage="persistent", metadata={}
        )
        alias = SimpleNamespace(
            name="Alias", index=2, type_id="text", storage="persistent", metadata={}
        )
        self.ns.update(
            is_sensitive=lambda item: item.name == "Password",
            configuration_evidence=lambda *_: {"write_access": "not_verified"},
            menu_parameter_reason=lambda *_: "hardware_or_topology_assignment",
        )
        profile = SimpleNamespace(settings=(), binding_review=lambda *_: ((), {}))
        contracts, inventory = self.ns["engineering_catalogue"](
            profile,
            SimpleNamespace(definitions=(public, secret, alias)),
            SimpleNamespace(changeset=1),
        )
        self.assertEqual(contracts, {})
        self.assertEqual(set(inventory), {"Schema"})
        self.assertEqual(inventory["Schema"]["write_access"], "not_confirmed")
        self.assertEqual(
            inventory["Schema"]["write_access_reason"],
            "hardware_or_topology_assignment",
        )

    def test_engineering_pack_projects_catalogue_and_preserves_redaction(self):
        public = SimpleNamespace(
            name="Schema", index=1, type_id="enum", storage="persistent", metadata={}
        )
        secret = SimpleNamespace(
            name="Password", index=2, type_id="text", storage="persistent", metadata={}
        )
        alias = SimpleNamespace(
            name="Alias", index=2, type_id="text", storage="persistent", metadata={}
        )
        sensitivity = MagicMock(side_effect=lambda item: item.name == "Password")
        self.ns.update(
            is_sensitive=sensitivity,
            configuration_evidence=lambda *_: {"write_access": "not_verified"},
            menu_parameter_reason=lambda *_: "hardware_or_topology_assignment",
        )
        profile = SimpleNamespace(settings=(), binding_review=lambda *_: ((), {}))
        catalog = SimpleNamespace(
            definitions=(public, alias, secret), digest="verified"
        )
        snapshot = SimpleNamespace(profile=profile, changeset=1)
        pack = self.ns["pack_engineering_report"]
        result = pack({"payload": "x" * 150000}, catalog, snapshot)
        self.assertEqual(result["encoding"], "gzip+base64")
        report = json.loads(gzip.decompress(base64.b64decode(result["data"])))
        self.assertEqual(set(report["reference_inventory"]), {"Schema"})
        self.assertEqual(sensitivity.call_count, 3)
        self.assertEqual(
            report["operational_contracts_source"],
            {"changeset": "00000001", "digest": "verified"},
        )
        self.assertEqual(pack({"status": "not_started"}), {"status": "not_started"})

    def test_pack_reuses_shared_metadata_without_changing_content(self):
        class CountedMetadata(dict):
            visits = 0

            def items(self):
                self.visits += 1
                return super().items()

        shared = CountedMetadata({"unit": "C", "limits": [0, 100]})
        equal = CountedMetadata(shared)
        different = CountedMetadata({"unit": "C", "limits": [0, 90]})
        report = self.ns["pack_engineering_report"](
            {
                "reference_inventory": {
                    "first": {"metadata": shared},
                    "equal": {"metadata": equal},
                    "different": {"metadata": different},
                },
                "configuration_discovery": {
                    "parameters": {"capture": {"metadata": shared}}
                },
            }
        )
        rows = report["reference_inventory"]
        capture = report["configuration_discovery"]["parameters"]["capture"]
        self.assertEqual(shared.visits, 1)
        self.assertEqual(equal.visits, 1)
        self.assertEqual(different.visits, 1)
        self.assertEqual(rows["first"]["metadata_ref"], capture["metadata_ref"])
        self.assertEqual(rows["first"]["metadata_ref"], rows["equal"]["metadata_ref"])
        self.assertNotEqual(
            rows["first"]["metadata_ref"], rows["different"]["metadata_ref"]
        )
        self.assertEqual(len(report["metadata_pool"]), 2)
        self.assertEqual(len(report["metadata_values"]), 2)

    def test_dashboard_delta_replaces_exact_rows_and_full_objects_on_scope_change(self):
        update = self.ns["dashboard_projection_update"]
        first = {
            "id": "one",
            "health": {"parameter_current": True},
            "objects": [
                {
                    "id": "physical",
                    "capabilities": [
                        {"entity_id": "sensor.temp", "last_observed_value": 42},
                        {"entity_id": "select.mode", "control": True},
                    ],
                },
                {"id": "logical", "capabilities": []},
            ],
        }
        second = json.loads(json.dumps(first))
        second["objects"][0]["capabilities"][0]["last_observed_value"] = 43
        patch = update([first], [second])
        self.assertEqual(
            patch,
            {
                "patch": [
                    {
                        "id": "one",
                        "fields": {},
                        "objects": [],
                        "rows": [
                            {
                                "id": "physical",
                                "capabilities": [
                                    {
                                        "entity_id": "sensor.temp",
                                        "last_observed_value": 43,
                                    }
                                ],
                            }
                        ],
                    }
                ]
            },
        )
        self.assertEqual(update(None, [first]), [first])
        self.assertEqual(update([first], []), [])
        second["objects"][0]["capabilities"].pop()
        self.assertEqual(
            update([first], [second])["patch"][0]["objects"],
            [second["objects"][0]],
        )
        second["objects"].pop()
        self.assertEqual(update([first], [second]), [second])
        self.assertEqual(
            first["objects"][0]["capabilities"][0]["last_observed_value"], 42
        )

    def test_native_observation_projection_updates_only_exact_existing_rows(self):
        update = self.ns["dashboard_observation_update"]

        def state(value, stamp, **kwargs):
            return SimpleNamespace(
                entity_id="sensor.temperature",
                state=str(value),
                attributes={
                    "observed_at": stamp,
                    "packet_at": stamp,
                    "packet_age_seconds": 0.1,
                    "unit_of_measurement": "°C",
                    "source": "http",
                    "source_mapping": "00_0010_7112_0100__000_2_0",
                    **kwargs,
                },
            )

        original = state(42, "first")
        row = {
            "entity_id": original.entity_id,
            "kind": "sensor",
            "depth": "status",
            "role": "temperature",
            "control": False,
            "transport_only": False,
            "availability": "available",
            "last_observed_value": 42.0,
            "last_observed_at": "first",
            "last_observed_unit": "°C",
        }
        unaffected = {"id": "logical", "capabilities": [], "relations": ["existing"]}
        installation = {
            "id": "one",
            "health": {"parameter_current": True},
            "objects": [
                {"id": "device", "capabilities": [row], "relations": ["existing"]},
                unaffected,
            ],
        }
        before = {"states": {original.entity_id: original}}
        after = {"states": {original.entity_id: state(43, "second")}}
        next_view = update(installation, before, after)
        self.assertEqual(
            next_view["objects"][0]["capabilities"][0],
            {
                **row,
                "last_observed_value": 43.0,
                "last_observed_at": "second",
            },
        )
        self.assertIs(next_view["objects"][1], unaffected)
        self.assertIs(
            next_view["objects"][0]["relations"],
            installation["objects"][0]["relations"],
        )
        self.assertEqual(row["last_observed_value"], 42)
        self.assertIs(update(installation, before, before), installation)
        self.assertEqual(
            self.ns["dashboard_projection_update"]([installation], [next_view])[
                "patch"
            ][0]["rows"],
            [
                {
                    "id": "device",
                    "capabilities": [next_view["objects"][0]["capabilities"][0]],
                }
            ],
        )
        for changed in (
            state(43, "second", source="vbus"),
            state(43, "second", unit_of_measurement="°F"),
            state(43, "second", **{"Measurement status": "sensor_fault"}),
            state(43, None),
            state("unavailable", "second"),
            state("nan", "second"),
            state(43, "second", native_function_slot="Anlage_Wf1"),
        ):
            with self.subTest(state=changed):
                self.assertIsNone(
                    update(
                        installation,
                        before,
                        {
                            "states": {
                                original.entity_id: changed,
                            }
                        },
                    )
                )
        self.assertIsNone(update(installation, before, {"states": {}}))

    def test_observation_baseline_rechecks_read_control_source_and_raw_fallback(self):
        # The existing full list is authoritative; this fixture exercises
        # only reuse admission, never an invented native state or write.
        entry_id = "one"

        def registry_row(entity_id, uid):
            return SimpleNamespace(
                platform="deltasol",
                config_entry_id=entry_id,
                disabled_by=None,
                hidden_by=None,
                device_id="device",
                entity_id=entity_id,
                unique_id=uid,
            )

        rows = [
            registry_row("sensor.temp", "serial_field"),
            registry_row("select.mode", "mode"),
        ]
        device = SimpleNamespace(
            identifiers={("deltasol", "serial")}, config_entry_id=entry_id
        )
        scope = {"sensor.temp": True, "select.mode": True, "control": True}
        state = SimpleNamespace(state="42", attributes={"observed_at": "first"})
        states = {
            "sensor.temp": state,
            "select.mode": SimpleNamespace(state="Auto", attributes={}),
        }
        endpoint = SimpleNamespace(
            value=42, unit="°C", product_details={"serial": "serial"}
        )
        telemetry = SimpleNamespace(
            structure_revision=1,
            equivalent_sensor_identity_groups={},
            unobserved_module_keys=set(),
            api=SimpleNamespace(product_details={"serial": "serial"}),
            historical_data={"field": endpoint},
            data={"field": endpoint},
            telemetry_observations={"field": (endpoint, "first")},
        )
        runtime = SimpleNamespace(configuration_changes={})
        snapshot = object()
        entry = SimpleNamespace(entry_id=entry_id, title="RESOL", runtime_data=runtime)
        user = SimpleNamespace(
            is_admin=False,
            permissions=SimpleNamespace(
                check_entity=lambda entity, policy: scope[
                    entity if policy == "read" else "control"
                ]
            ),
        )
        hass = SimpleNamespace(states=states)
        installation = {
            "id": entry_id,
            "name": "RESOL",
            "settings": False,
            "engineering": False,
            "health": {"telemetry": True},
            "objects": [
                {
                    "id": "device",
                    "capabilities": [{"entity_id": "sensor.temp", "kind": "sensor"}],
                }
            ],
        }
        namespace = dict(self.ns)
        method = next(
            node
            for node in ast.parse(PATH.read_text()).body
            if isinstance(node, ast.FunctionDef)
            and node.name == "dashboard_observation_baseline"
        )
        namespace.update(
            {
                "enabled": lambda *_: True,
                "engineering_enabled": lambda *_: False,
                "dashboard_entry_context": lambda *_: (
                    None,
                    snapshot,
                    telemetry,
                    True,
                    (),
                    None,
                    None,
                    False,
                    False,
                    False,
                    None,
                ),
                "dashboard_entry_health": lambda *_: {"telemetry": True},
                "er": SimpleNamespace(
                    async_get=lambda *_: None,
                    async_entries_for_config_entry=lambda *_: rows,
                ),
                "dr": SimpleNamespace(
                    async_get=lambda *_: SimpleNamespace(async_get=lambda *_: device)
                ),
                "registered_sensor_ids": lambda registry, entry, serial, key, registered_uids: (
                    tuple(
                        uid
                        for uid in (f"{serial}_{key}", key)
                        if uid in registered_uids
                    )
                ),
            }
        )
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(PATH), "exec"),
            namespace,
        )
        baseline = namespace["dashboard_observation_baseline"]
        first = baseline(hass, user, entry, installation)
        self.assertIsNotNone(first)
        self.assertEqual(first["raw_keys"], set())
        endpoint2 = SimpleNamespace(
            value=43, unit="°C", product_details={"serial": "serial"}
        )
        telemetry.data = telemetry.historical_data = {"field": endpoint2}
        telemetry.telemetry_observations = {"field": (endpoint2, "second")}
        self.assertIsNotNone(baseline(hass, user, entry, installation, first))
        scope["sensor.temp"] = False
        self.assertIsNone(baseline(hass, user, entry, installation, first))
        scope["sensor.temp"] = True
        scope["control"] = False
        self.assertIsNone(baseline(hass, user, entry, installation, first))
        scope["control"] = True
        telemetry.structure_revision += 1
        self.assertIsNone(baseline(hass, user, entry, installation, first))
        telemetry.structure_revision -= 1
        runtime.configuration_changes["mode"] = {"pending": True}
        self.assertIsNone(baseline(hass, user, entry, installation, first))
        runtime.configuration_changes.clear()
        states["sensor.temp"] = SimpleNamespace(state="unknown", attributes={})
        residual = baseline(hass, user, entry, installation)
        self.assertEqual(residual["raw_keys"], {"field"})
        telemetry.telemetry_observations = {"field": (endpoint2, "third")}
        self.assertIsNone(baseline(hass, user, entry, installation, residual))

    def test_native_subscription_coalesces_updates_and_detaches_on_unload(self):
        tree = ast.parse(PATH.read_text(encoding="utf-8"))
        method = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "ws_dashboard_subscribe"
        )
        method.decorator_list = []
        callbacks = []
        queued = []

        def listen(*args):
            callback = args[-1]
            callbacks.append(callback)
            return lambda: callbacks.remove(callback)

        def later(delay, callback):
            queued.append(callback)
            return SimpleNamespace(cancel=lambda: queued.remove(callback))

        # A subscription may listen, never request refresh or start I/O.
        # Explicit mocks make the no-poll contract independent of unrelated
        # scheduled VBus grants in the native HA integration test.
        coordinator = SimpleNamespace(
            async_add_listener=listen,
            async_refresh=MagicMock(),
            async_request_refresh=MagicMock(),
        )
        runtime = SimpleNamespace(
            coordinator=coordinator,
            vbus_coordinator=coordinator,
            capture_listeners=set(),
        )
        entry = SimpleNamespace(
            entry_id="one",
            runtime_data=runtime,
            async_on_state_change=listen,
        )
        entries = [entry]
        projection = [{"id": "one", "health": {"parameter_current": True}}]
        hass = SimpleNamespace(
            loop=SimpleNamespace(call_later=later),
            bus=SimpleNamespace(async_listen=listen),
            config_entries=SimpleNamespace(async_entries=lambda *_: entries),
        )
        connection = SimpleNamespace(
            user=object(),
            subscriptions={},
            send_result=MagicMock(),
            send_event=MagicMock(),
        )
        get_projection = MagicMock(side_effect=lambda *_: list(projection))

        def baseline(_hass, _user, _entry, old, prior=None):
            return {"health": projection[0]["health"]} if old == projection[0] else None

        reuse = MagicMock(side_effect=lambda item, *_: item)
        namespace = {
            "callback": lambda func: func,
            "DOMAIN": "deltasol",
            "SIGNAL_CONFIG_ENTRY_CHANGED": "changed",
            "async_dispatcher_connect": listen,
            "dashboard_objects": get_projection,
            "enabled": lambda entry: True,
            "dashboard_observation_baseline": baseline,
            "dashboard_observation_update": reuse,
            "dashboard_projection_update": self.ns["dashboard_projection_update"],
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(PATH), "exec"),
            namespace,
        )
        namespace["ws_dashboard_subscribe"](hass, connection, {"id": 1})
        self.assertEqual(connection.send_event.call_count, 1)
        self.assertEqual(len(callbacks), 6)
        self.assertEqual(len(runtime.capture_listeners), 1)
        for notify in callbacks:
            notify()
        self.assertEqual(len(queued), 1)
        queued.pop()()
        self.assertEqual(connection.send_event.call_count, 1)
        # Identical native source notification reuses the already sent
        # authorized single-installation projection, no full backend rebuild.
        before = get_projection.call_count
        callbacks[-1]()
        queued.pop()()
        self.assertEqual(get_projection.call_count, before)
        reuse.assert_called_once()
        projection[0] = {"id": "one", "health": {"parameter_current": False}}
        callbacks[-1]()
        queued.pop()()
        self.assertEqual(connection.send_event.call_count, 2)
        self.assertFalse(
            connection.send_event.call_args.args[1][0]["health"]["parameter_current"]
        )
        entries.clear()
        projection.clear()
        callbacks[0]()
        queued.pop()()
        self.assertEqual(connection.send_event.call_args.args, (1, []))
        self.assertEqual(len(callbacks), 3)
        self.assertFalse(runtime.capture_listeners)
        callbacks[0]()
        connection.subscriptions[1]()
        self.assertFalse(callbacks)
        self.assertFalse(queued)
        coordinator.async_refresh.assert_not_called()
        coordinator.async_request_refresh.assert_not_called()

        # Measure the actual subscription emitter on the same authorized
        # projection, two independent clients and a single changed reading.
        # This is JSON payload and notification frequency, not native HA
        # network latency or field CPU/Recorder evidence.
        rows = [
            {
                "entity_id": f"sensor.field_{index}",
                "last_observed_value": index,
                "last_observed_unit": "°C",
                "last_observed_at": "2026-12-20T12:00:00Z",
            }
            for index in range(189)
        ]
        entries.append(entry)
        projection.append(
            {
                "id": "one",
                "health": {"parameter_current": True},
                "objects": [{"id": "controller", "capabilities": rows}],
            }
        )
        full = SimpleNamespace(
            user=object(),
            subscriptions={},
            send_result=MagicMock(),
            send_event=MagicMock(),
        )
        delta = SimpleNamespace(
            user=object(),
            subscriptions={},
            send_result=MagicMock(),
            send_event=MagicMock(),
        )
        namespace["ws_dashboard_subscribe"](hass, full, {"id": 2})
        namespace["ws_dashboard_subscribe"](hass, delta, {"id": 3, "delta": True})
        self.assertEqual(
            full.send_event.call_args.args[1], delta.send_event.call_args.args[1]
        )
        previous_projection = json.loads(json.dumps(projection))
        updated_rows = list(rows)
        updated_rows[17] = {
            **rows[17],
            "last_observed_value": 43,
            "last_observed_at": "2026-12-20T12:00:10Z",
        }
        projection[0] = {
            **projection[0],
            "objects": [{"id": "controller", "capabilities": updated_rows}],
        }
        for _ in range(5):
            for notify in callbacks:
                notify()
        self.assertEqual(len(queued), 2)
        while queued:
            queued.pop(0)()
        self.assertEqual(full.send_event.call_count, 2)
        self.assertEqual(delta.send_event.call_count, 2)
        full_payload = full.send_event.call_args.args[1]
        delta_payload = delta.send_event.call_args.args[1]
        (change,) = delta_payload["patch"]
        self.assertEqual(change["fields"], {})
        self.assertEqual(change["objects"], [])
        self.assertEqual(
            change["rows"], [{"id": "controller", "capabilities": [updated_rows[17]]}]
        )
        previous_projection[0]["objects"][0]["capabilities"][17] = change["rows"][0][
            "capabilities"
        ][0]
        self.assertEqual(previous_projection, full_payload)
        full_bytes = len(json.dumps(full_payload, separators=(",", ":")).encode())
        delta_bytes = len(json.dumps(delta_payload, separators=(",", ":")).encode())
        self.assertLess(delta_bytes, full_bytes / 10)
        print(
            "DEVELOPER_DASHBOARD_EMITTER "
            + json.dumps(
                {
                    "full_json_bytes": full_bytes,
                    "delta_json_bytes": delta_bytes,
                    "ordinary_updates_per_client": 1,
                    "source_notifications_per_client": 30,
                }
            ),
            flush=True,
        )
        for notify in callbacks:
            notify()
        while queued:
            queued.pop(0)()
        self.assertEqual(full.send_event.call_count, 2)
        self.assertEqual(delta.send_event.call_count, 2)
        full.subscriptions[2]()
        delta.subscriptions[3]()
        self.assertFalse(callbacks)
        self.assertFalse(runtime.capture_listeners)
        coordinator.async_refresh.assert_not_called()
        coordinator.async_request_refresh.assert_not_called()

    def test_room_setpoint_is_a_daily_control_but_hysteresis_is_not(self):
        access = self.ns["capability_access"]
        user = SimpleNamespace(
            is_admin=False,
            permissions=SimpleNamespace(check_entity=lambda *_: True),
        )
        registered = SimpleNamespace(entity_id="number.room", entity_category=None)
        state = SimpleNamespace(state="21")
        setting = SimpleNamespace(
            name="Heizung_Heizkreis2_Raumthermostat3_TRaum",
            save=True,
            kind="number",
        )
        self.assertEqual(
            access(registered, setting, state, user, False), ("controls", True)
        )
        setting.name = "Heizung_Heizkreis2_Raumthermostat3_dTRaum"
        self.assertEqual(
            access(registered, setting, state, user, False), ("settings", False)
        )

    def test_telemetry_evidence_uses_selected_native_sensor_source(self):
        evidence = self.ns["telemetry_evidence"]
        state = SimpleNamespace(
            entity_id="sensor.actual",
            state="42",
            attributes={
                "source": "http",
                "source_mapping": "00_0010_7112_0100__000_2_0",
            },
        )
        self.assertEqual(
            evidence(state),
            {"telemetry_packet": "00_0010_7112_0100", "telemetry_field": "000_2_0"},
        )
        state.attributes["source_mapping"] = "00_0010_7E61_0100__000_2_0"
        self.assertEqual(evidence(state)["telemetry_packet"], "00_0010_7E61_0100")
        state.attributes = {
            "source": "vbus",
            "source_mapping": "7112/2734DABC/Sensor_Regler_S1_Wert_C/225",
        }
        self.assertEqual(evidence(state)["telemetry_source"], "vbus")
        state.state = "unavailable"
        self.assertEqual(evidence(state), {})
        state.state = "42"
        state.attributes["source_mapping"] = "private-secret"
        self.assertEqual(evidence(state), {})
        self.assertEqual(evidence(None), {})

    def test_every_static_profile_contract_has_an_authorized_dashboard_depth(self):
        admin = SimpleNamespace(
            is_admin=True, permissions=SimpleNamespace(check_entity=lambda *_: True)
        )
        resident = SimpleNamespace(is_admin=False, permissions=admin.permissions)
        access = self.ns["capability_access"]
        for setting in bx_plus.SETTINGS:
            with self.subTest(parameter=setting.name, kind=setting.kind):
                row = SimpleNamespace(
                    entity_id=f"{setting.kind}.native", entity_category="config"
                )
                state = SimpleNamespace(
                    state="unknown" if setting.kind == "button" else "1"
                )
                depth, writable = access(row, setting, state, admin, True)
                self.assertIn(
                    setting.kind, ("number", "select", "switch", "text", "button")
                )
                self.assertTrue(writable)
                self.assertIn(depth, ("controls", "settings", "engineering"))
                self.assertEqual(
                    depth == "engineering", not setting.save or setting.kind == "button"
                )
                resident_access = access(row, setting, state, resident, False)
                if depth == "engineering":
                    self.assertIsNone(resident_access)
                else:
                    self.assertEqual(resident_access, (depth, depth == "controls"))

    def test_shared_dhw_parameters_follow_only_the_confirmed_installed_contract(self):
        section = self.ns["capability_section"]
        setting = SimpleNamespace(
            name="Heizung_Wf2_Aktiviert_Modus",
            weekly_slot=None,
            native_slot=("Heizung_Wf2", "Heizung_Wf", 2),
            installed_by=SimpleNamespace(name="Heizung_Wf2_Type", allowed=(2,)),
        )
        self.assertEqual(section(setting, None, confirmed=True), "hot_water")
        self.assertEqual(section(setting, None), "heating")
        setting.installed_by.allowed = (1, 2)
        self.assertEqual(section(setting, None, confirmed=True), "heating")
        setting.installed_by.allowed = (4,)
        self.assertEqual(section(setting, None, confirmed=True), "hot_water")

    def test_device_registry_scope_uses_current_api_without_deprecated_access(self):
        class CurrentDevice:
            config_entry_id = "entry"

            @property
            def config_entries(self):
                raise AssertionError("Deprecated property must not be accessed")

        belongs = self.ns["device_belongs_to_entry"]
        self.assertTrue(belongs(CurrentDevice(), "entry"))
        self.assertFalse(belongs(CurrentDevice(), "other"))
        self.assertFalse(belongs(SimpleNamespace(config_entry_id=None), "entry"))
        legacy = SimpleNamespace(config_entries={"entry", "other"})
        self.assertTrue(belongs(legacy, "entry"))
        self.assertFalse(belongs(legacy, "foreign"))
