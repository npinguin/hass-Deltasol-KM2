"""Regression tests for profile, device, mode and parameter write gates."""

import ast
import asyncio
import importlib
import importlib.util
import json
import sys
import types
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

PACKAGE = "_deltasol_parameter_tests"
package = types.ModuleType(PACKAGE)
package.__path__ = [
    str(Path(__file__).resolve().parents[1] / "custom_components/deltasol")
]
sys.modules[PACKAGE] = package
parameters = importlib.import_module(f"{PACKAGE}.parameters")
parameters_configuration = importlib.import_module(f"{PACKAGE}.configuration")
bx_plus = importlib.import_module(f"{PACKAGE}.bx_plus")

NAME = "Relais_Regler_R4_Handbetrieb"
SPEED = "Relais_Regler_R4_ODrehzahl"
UID = "gateway_7112_R4_mode"
M1_NAME = "Relais_Modul1_R1_Handbetrieb"
M1_SPEED = "Relais_Modul1_R1_ODrehzahl"
M1_UID = "gateway_7112_M1_R1_mode"
M2_NAME = "Relais_Modul2_R5_Handbetrieb"
M2_SPEED = "Relais_Modul2_R5_ODrehzahl"
M2_UID = "gateway_7112_M2_R5_mode"


def telemetry(channel="00", address="7112", source="DeltaSol BX Plus [Regler]"):
    endpoint = Mock(bus_src=source)
    endpoint.product_details = {"serial": "gateway"}
    return {f"{channel}_0010_{address}_0100__000_2_0": endpoint}


def module(number):
    return telemetry(address=f"665{number}", source=f"EM #{number}")


class QualificationFixtureTests(unittest.TestCase):
    """Audit the independent HA peer before spending minutes in the HA gate."""

    @classmethod
    def setUpClass(cls):
        path = Path(__file__).with_name("qualify_ha.py")
        cls.tree = ast.parse(path.read_text(encoding="utf-8"))
        # Ordinary import of the independent peer. HA is only imported by
        # the actual lifecycle runner, not by the fixture declarations.
        spec = importlib.util.spec_from_file_location("_qualification_fixture", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        cls.fixture = vars(module)
        module.additional_relays()
        module.additional_configuration()

    def test_protocol_console_real_tcp_grants_and_selected_wire_trace(self):
        peer = self.fixture["Peer"]
        server_type = self.fixture["VBusServer"]
        handler = self.fixture["VBusHandler"]
        transport = importlib.import_module(f"{PACKAGE}.vbus")
        data = telemetry()
        profile, device = parameters.find_profile(parameters.device_inventory(data))
        cap = parameters.RelayCapability(
            profile.groups[0],
            4,
            2019,
            self.fixture["CHANGESET"],
            device,
            device,
            False,
            2,
        )
        initial = (peer.mode, peer.keep_connected, peer.grants, peer.writes)
        try:
            peer.mode = 2
            peer.keep_connected = True
            with server_type(("127.0.0.1", 0), handler) as server:
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    with patch.object(transport, "VBUS_PORT", server.server_address[1]):
                        for reuse in (True, False):
                            owner = parameters.RelayParameters(
                                "127.0.0.1", "local-test"
                            )
                            try:
                                for commands in (
                                    (
                                        ("SET", "On"),
                                        ("SET", "Auto"),
                                        ("EXPECT", "Auto"),
                                    ),
                                    (("SET", "On"), ("SET", "Auto")),
                                ):
                                    row = {"steps": []}
                                    cap = owner.protocol_test_step(
                                        data,
                                        cap,
                                        "grant",
                                        commands,
                                        reuse,
                                        False,
                                        Event(),
                                        row,
                                    )
                                    self.assertEqual(cap.current_option, "Auto")
                                    self.assertEqual(row["mutation_requests"], 2)
                                    self.assertEqual(
                                        row["acquisition"]["confirmed_grants"], 1
                                    )
                                    self.assertIn(
                                        row["release_confirmation"],
                                        (
                                            "controller_offer",
                                            "controller_live_packet",
                                        ),
                                    )
                                    writes = [
                                        frame
                                        for frame in row["active"]["frames"]
                                        if frame["direction"] == "tx"
                                        and frame["command"] == 0x0200
                                        and "hex" in frame
                                    ]
                                    self.assertEqual(
                                        [
                                            transport.Datagram.decode(
                                                bytes.fromhex(f["hex"])
                                            ).value
                                            for f in writes
                                        ],
                                        [4, 2],
                                    )
                                    self.assertTrue(
                                        all(
                                            "hex" not in f
                                            for f in owner.transport_health()[
                                                "last_wire_trace"
                                            ]["frames"]
                                        )
                                    )
                                health = owner.transport_health()
                                self.assertEqual(
                                    health["tcp_connections"], 1 if reuse else 2
                                )
                                self.assertEqual(health["sessions"], 2)
                            finally:
                                owner.close()
                finally:
                    server.shutdown()
                    thread.join(timeout=3)
            self.assertEqual(peer.grants - initial[2], 4)
            self.assertEqual(peer.writes - initial[3], 8)
            self.assertEqual(peer.mode, 2)
            self.assertFalse(peer.owner.locked())
        finally:
            peer.mode, peer.keep_connected, peer.grants, peer.writes = initial

    def test_raw_protocol_console_exact_tcp_sequence_without_discovery(self):
        peer = self.fixture["Peer"]
        server_type = self.fixture["VBusServer"]
        handler = self.fixture["VBusHandler"]
        transport = importlib.import_module(f"{PACKAGE}.vbus")
        script = "ACQUIRE\nGET CHANGESET\nSET 2019 4\nGET 2019\nSET 2019 2\nGET 2019\nRELEASE"
        ((kind, commands),) = parameters.parse_protocol_test(script, raw_address=0x7112)
        initial = (peer.mode, peer.keep_connected, peer.grants, peer.writes)
        try:
            peer.mode = 2
            peer.keep_connected = True
            with server_type(("127.0.0.1", 0), handler) as server:
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    with patch.object(transport, "VBUS_PORT", server.server_address[1]):
                        owner = parameters.RelayParameters("127.0.0.1", "local-test")
                        try:
                            for cycle in range(2):
                                row = {"steps": []}
                                owner.raw_protocol_step(
                                    0x7112,
                                    kind,
                                    commands,
                                    True,
                                    False,
                                    Event(),
                                    row,
                                    1.5,
                                )
                                self.assertEqual(row["reused_tcp"], bool(cycle))
                                self.assertEqual(row["mutation_requests"], 2)
                                self.assertEqual(
                                    row["acquisition"]["confirmed_grants"], 1
                                )
                                tx = [
                                    transport.Datagram.decode(
                                        bytes.fromhex(chunk["hex"])
                                    )
                                    for chunk in row["active"]["raw_chunks"]
                                    if chunk["direction"] == "tx"
                                ]
                                self.assertEqual(
                                    [(frame.command, frame.index) for frame in tx],
                                    [
                                        (0x0300, 0),
                                        (0x0300, 0),
                                        (0x0200, 2019),
                                        (0x0300, 2019),
                                        (0x0200, 2019),
                                        (0x0300, 2019),
                                        (0x0600, 0),
                                    ],
                                )
                                self.assertEqual(
                                    [
                                        row["steps"][n]["response"]["value"]
                                        for n in (2, 3, 4, 5)
                                    ],
                                    [4, 4, 2, 2],
                                )
                                self.assertNotIn(
                                    "raw_chunks",
                                    owner.transport_health()["last_wire_trace"],
                                )
                            self.assertEqual(
                                owner.transport_health()["tcp_connections"], 1
                            )
                        finally:
                            owner.close()
                finally:
                    server.shutdown()
                    thread.join(timeout=3)
            self.assertEqual(peer.grants - initial[2], 2)
            self.assertEqual(peer.writes - initial[3], 4)
            self.assertEqual(peer.mode, 2)
            self.assertFalse(peer.owner.locked())
        finally:
            peer.mode, peer.keep_connected, peer.grants, peer.writes = initial

    def test_raw_protocol_parser_preserves_exact_datagram(self):
        wire = "aa127120002000037d08000000000034"
        groups = parameters.parse_protocol_test(
            f"ACQUIRE\nRAW {wire} 0x0100\nRELEASE", raw_address=0x7112
        )
        self.assertEqual(groups, (("grant", ((bytes.fromhex(wire), 0x0100),)),))
        self.assertFalse(parameters.raw_mutation(bytes.fromhex(wire)))
        for script in (
            "ACQUIRE\nRAW aa00\nRELEASE",
            "ACQUIRE\nSET 2019 4294967296\nRELEASE",
            f"ACQUIRE\nRAW {wire}\nRELEASE",
        ):
            with self.subTest(script=script), self.assertRaises(ValueError):
                parameters.parse_protocol_test(script, raw_address=0x7113)

    def test_protocol_console_validates_entire_sequence_before_admission(self):
        parse = parameters.parse_protocol_test
        self.assertEqual(
            parse(
                "ACQUIRE\nGET CHANGESET\nSET On\nREADBACK\nEXPECT On\nRELEASE\nWAIT 1"
            ),
            (
                (
                    "grant",
                    (
                        ("CHANGESET", None),
                        ("SET", "On"),
                        ("GET", None),
                        ("EXPECT", "On"),
                    ),
                ),
                ("wait", 1.0),
            ),
        )
        for invalid in (
            "SET On",
            "ACQUIRE\nSET On",
            "ACQUIRE\nRELEASE",
            "WAIT nan",
            "ACQUIRE\nWAIT 5\nRELEASE",
            "ACQUIRE\nSET 123\nRELEASE",
            "ACQUIRE\nGET\nRELEASE\nRAW AA",
            "LISTEN 10",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse(invalid)

    def test_shared_recovery_wait_supports_predecessor_and_candidate(self):
        wait = self.fixture["await_native_control_recovery"]
        for version in ("predecessor", "candidate"):
            for blocked in ("update", "pending", "capability", "setting", "control"):
                if version == "predecessor" and blocked == "control":
                    continue
                with self.subTest(version=version, blocked=blocked):
                    settings = {} if blocked == "setting" else {"setting": 1}
                    relay = SimpleNamespace(
                        last_update_success=blocked != "update",
                        _pending_relay_recovery=(
                            {"relay"} if blocked == "pending" else set()
                        ),
                        data=SimpleNamespace(
                            capabilities=(
                                {} if blocked == "capability" else {"relay": 1}
                            ),
                            configuration=settings,
                        ),
                    )
                    if version == "candidate":
                        relay._control_recovery = blocked == "control"

                    async def recover(_delay, owner=relay):
                        owner.last_update_success = True
                        owner._pending_relay_recovery.clear()
                        owner.data.capabilities["relay"] = 1
                        owner.data.configuration["setting"] = 1
                        if hasattr(owner, "_control_recovery"):
                            owner._control_recovery = False

                    with patch("asyncio.sleep", side_effect=recover) as sleep:
                        asyncio.run(wait(relay, {"relay", "setting"}))
                        sleep.assert_awaited_once()
                    with patch("asyncio.sleep") as sleep:
                        asyncio.run(wait(relay, {"relay", "setting"}))
                        sleep.assert_not_awaited()

    def test_browser_preflight_requires_enabled_registered_panel(self):
        require = self.fixture["require_browser_panel"]
        entry = SimpleNamespace(
            options={"enable_dashboard": False},
            runtime_data=SimpleNamespace(dashboard_registered=False),
        )
        with self.assertRaisesRegex(AssertionError, "enabled installation"):
            require(entry, {"resol": object()})
        entry.options["enable_dashboard"] = True
        with self.assertRaisesRegex(AssertionError, "not registered"):
            require(entry, {})
        entry.runtime_data.dashboard_registered = True
        with self.assertRaisesRegex(AssertionError, "absent from native HA"):
            require(entry, {})
        require(entry, {"resol": object()})

    def test_http_trial_is_confirmed_once_and_later_boots_require_stable(self):
        config = {"server_port": 18123, "server_host": ["127.0.0.1"], "error": None}
        store = SimpleNamespace(
            stable={"server_port": 8123},
            pending=dict(config),
            active_config_type="pending",
            revert_deadline=object(),
            yaml_migration_done=True,
        )

        async def promote():
            store.stable = store.pending
            store.pending = None
            store.active_config_type = "stable"
            store.revert_deadline = None

        store.async_promote_pending = AsyncMock(side_effect=promote)
        confirm = self.fixture["confirm_qualification_http"]
        asyncio.run(confirm(store, initial_boot=True))
        store.async_promote_pending.assert_awaited_once()
        for _ in range(3):
            asyncio.run(confirm(store, initial_boot=False))
        store.async_promote_pending.assert_awaited_once()
        store.pending = dict(config)
        store.active_config_type = "pending"
        with self.assertRaisesRegex(AssertionError, "Unexpected pending"):
            asyncio.run(confirm(store, initial_boot=False))
        for invalid in (
            {"server_port": 8123},
            {"server_host": ["0.0.0.0"]},
            {"error": "apply_failed"},
        ):
            store.pending = {**config, **invalid}
            with self.assertRaises(AssertionError):
                asyncio.run(confirm(store, initial_boot=True))
        store.pending = None
        store.active_config_type = "stable"
        store.stable = {**config, "server_port": 8123}
        with self.assertRaises(AssertionError):
            asyncio.run(confirm(store, initial_boot=False))
        store.async_promote_pending.assert_awaited_once()

    def test_every_literal_peer_reference_has_correct_storage(self):
        peer = self.fixture["Peer"]
        failures = []
        for node in ast.walk(self.tree):
            if not (
                isinstance(node, ast.Subscript)
                and isinstance(node.value, ast.Attribute)
                and isinstance(node.value.value, ast.Name)
                and node.value.value.id == "Peer"
                and node.value.attr in ("settings", "extra_values")
                and isinstance(node.slice, ast.Constant)
                and type(node.slice.value) is int
            ):
                continue
            if node.slice.value not in getattr(peer, node.value.attr):
                failures.append((node.lineno, node.value.attr, node.slice.value))
        self.assertFalse(failures, failures)
        self.assertFalse(peer.settings.keys() & peer.extra_values.keys())

    def test_peer_scalar_matches_full_wire_map_for_both_units(self):
        f = self.fixture
        peer = f["Peer"]
        saved_unit = peer.settings[60]
        room = f["ROOM_SETPOINT"]
        saved_room = peer.settings[room]
        saved_reads = peer.reads
        try:
            for unit, room_raw in ((0, 200), (1, 680)):
                peer.settings[60] = unit
                peer.settings[room] = room_raw
                expected = {
                    0: f["CHANGESET"],
                    86: 1,
                    225: peer.temperature_vbus,
                    920: peer.module_temperature_vbus,
                    f["RELAY"]: peer.mode,
                    2015: 0,
                    191: 1,
                    193: int(peer.em_present),
                    f["EM_RELAY"]: peer.em_mode,
                    2169: 1,
                    **peer.settings,
                    **peer.extra_values,
                    **{idx: words[0] for idx, words in peer.weekly_words.items()},
                    **{
                        parent: peer.settings[parent] * (1 + unit)
                        for parent in f["COMPOUND_PARENTS"]
                    },
                    **{
                        alias: peer.settings[parent] * factor
                        for alias, parent, factor in f["COMPOUND_ALIASES"].values()
                    },
                    **{
                        parent: f["temperature_wire"](peer.settings[parent], unit)
                        for parent in f["TEMPERATURE_PARENTS"]
                        if parent != room
                    },
                    **{
                        alias: f["temperature_wire"](peer.settings[parent], delta == 2)
                        for alias, parent, delta in f["TEMPERATURE_ALIASES"].values()
                        if parent != room
                    },
                    room: room_raw,
                    room + 1: 200,
                    room + 2: 680,
                }
                self.assertEqual(
                    {index: f["peer_scalar"](index) for index in expected}, expected
                )
                with self.assertRaises(KeyError):
                    f["peer_scalar"](-1)
            peer.settings[room] = 700
            self.assertEqual(f["peer_scalar"](room), 700)
            self.assertEqual(f["peer_scalar"](room + 2), 700)
            self.assertEqual(f["peer_scalar"](room + 1), 210)
        finally:
            peer.settings[60] = saved_unit
            peer.settings[room] = saved_room
            peer.reads = saved_reads

    def test_all_fixture_indices_and_compound_unit_encodings(self):
        f = self.fixture
        peer = f["Peer"]
        definitions = {
            **f["CONFIG_SELECTORS"],
            **f["CONFIG_SETTINGS"],
            **f["TIMER_VALUES"],
        }
        aliases = {**f["COMPOUND_ALIASES"], **f["TEMPERATURE_ALIASES"]}
        self.assertEqual(
            len({row[0] for row in definitions.values()}), len(definitions)
        )
        self.assertEqual(len({row[0] for row in aliases.values()}), len(aliases))
        self.assertFalse(
            {row[0] for row in aliases.values()}
            & {row[0] for row in definitions.values()}
        )
        for name, row in {**definitions, **aliases}.items():
            self.assertEqual(peer.extra_lookups[f["semantic_hash"](name)], row[0], name)
        profile = parameters.PROFILES[0]
        contracts = {}
        for setting in profile.settings:
            contracts.setdefault(setting.name, []).append(setting)
        failures = []
        compound = set(f["COMPOUND_NAMES"]) | set(f["TEMPERATURE_NAMES"])
        for name, (index, initial, low, high) in f["CONFIG_SETTINGS"].items():
            self.assertLessEqual(low, initial, name)
            self.assertLessEqual(initial, high, name)
            if name in compound:
                continue
            matching = [
                setting for setting in contracts.get(name, ()) if setting.index == index
            ]
            if not matching or not any(
                setting.decode(initial) is not None for setting in matching
            ):
                failures.append((name, "scalar", initial))
        for names, units in (
            (f["COMPOUND_NAMES"], ("K", "°R")),
            (f["TEMPERATURE_NAMES"], ("°C", "°F")),
        ):
            for name in names:
                index, initial, _, _ = f["CONFIG_SETTINGS"][name]
                for selected, unit in enumerate(units):
                    wire = (
                        initial * (1 + selected)
                        if unit in ("K", "°R")
                        else f["temperature_wire"](initial, selected)
                    )
                    matching = [
                        setting
                        for setting in contracts.get(name, ())
                        if setting.index == index and setting.unit == unit
                    ]
                    if not matching or not any(
                        setting.decode(wire) is not None for setting in matching
                    ):
                        failures.append((name, unit, wire))
        self.assertFalse(failures, failures)


class ParameterTests(unittest.TestCase):
    def test_retained_command_binding_is_not_a_live_value(self):
        current = telemetry()
        previous = module(1)
        inventory = parameters.device_inventory({**current, **previous})
        profile, controller = parameters.find_profile(inventory)
        group = profile.groups[1]
        cap = parameters.RelayCapability(
            group,
            1,
            2173,
            123,
            controller,
            parameters.find_device(inventory, group.address),
            False,
            4,
        )
        uid = cap.unique_id
        stamp = datetime.now(UTC)
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=123,
            retained_relays={uid: (cap, stamp)},
        )
        self.assertEqual(snapshot.command_binding(uid), cap)
        self.assertNotIn(uid, snapshot.capabilities)
        self.assertEqual(snapshot.last_observation(uid), (cap, stamp))
        self.assertIsNone(replace(snapshot, changeset=124).command_binding(uid))
        removed = replace(
            snapshot, group_status={group.key: "not_registered_or_present"}
        )
        self.assertIsNone(removed.command_binding(uid))
        removed = removed.reconcile(snapshot)
        self.assertIsNone(
            replace(removed, group_status={}).reconcile(removed).command_binding(uid)
        )
        reverified = replace(
            removed, capabilities={uid: cap}, group_status={}
        ).reconcile(removed)
        self.assertEqual(reverified.command_binding(uid), cap)

    def test_restored_binding_requires_its_own_live_revalidation(self):
        current = telemetry()
        profile, controller = parameters.find_profile(
            parameters.device_inventory(current)
        )
        group = profile.groups[0]
        caps = [
            parameters.RelayCapability(
                group,
                number,
                group.indices[number - 1],
                123,
                controller,
                controller,
                False,
                2,
            )
            for number in (1, 2)
        ]
        stamp = datetime.now(UTC)
        old = parameters.RelayDiscovery(
            profile,
            {cap.unique_id: cap for cap in caps},
            {},
            controller=controller,
            changeset=123,
            observed_at=stamp,
        )
        restored = parameters.RelayDiscovery.restore_inventory(
            old.inventory_checkpoint(), profile, controller, 123, None
        )
        first, second = (cap.unique_id for cap in caps)
        self.assertIsNone(restored.command_binding(first))
        self.assertIsNone(restored.command_binding(second))
        self.assertEqual(restored.last_observation(second), (caps[1], stamp))
        live = replace(
            restored, capabilities={first: caps[0]}, observed_at=stamp
        ).reconcile(restored)
        self.assertEqual(live.command_binding(first), caps[0])
        self.assertIsNone(live.command_binding(second))
        withdrawn = replace(live, capabilities={}).reconcile(live)
        self.assertEqual(withdrawn.command_binding(first), caps[0])
        self.assertIsNone(withdrawn.command_binding(second))
        self.assertEqual(withdrawn.last_observation(second), (caps[1], stamp))

    def test_rejected_configuration_preserves_history_and_scopes_withdrawal(self):
        identity = parameters.DeviceIdentity(0, 0x7112, "controller", "gateway")
        changeset = parameters.PROFILES[0].configuration_changeset
        setting = parameters.Setting("Control", 100, "Control", "switch", True)
        day = replace(setting, name="Day", index=101, kind="text", weekly_slot=1)
        sibling = replace(day, name="Sibling", index=102)
        unrelated = replace(day, name="Unrelated", index=103, weekly_slot=2)
        words = parameters_configuration.parse_weekly_day("08:00-10:00")
        ordinary, first, second, other = (
            parameters.ConfigurationCapability(item, identity, identity, changeset, raw)
            for item, raw in (
                (setting, 1),
                (day, words),
                (sibling, words),
                (unrelated, words),
            )
        )
        first = replace(first, owners=("Timer",))
        second = replace(second, owners=("Timer",))
        caps = (ordinary, first, second, other)
        stamp = datetime.now(UTC)
        snapshot = parameters.RelayDiscovery(
            None,
            {},
            {},
            controller=identity,
            changeset=changeset,
            observed_at=stamp,
            configuration={cap.unique_id: cap for cap in caps},
        )
        for target, inactive, withdrawn in (
            (ordinary, False, ()),
            (ordinary, True, (ordinary,)),
            (first, False, ()),
            (first, True, (first, second)),
        ):
            with self.subTest(target=target.setting.name, inactive=inactive):
                updated, names, owners = snapshot.after_rejected_configuration(
                    target, inactive=inactive
                )
                expected = {target.setting.name} | {
                    cap.setting.name for cap in withdrawn
                }
                self.assertEqual(names, expected)
                self.assertEqual(owners, {"Timer"} if len(withdrawn) == 2 else set())
                self.assertEqual(
                    updated.property_reasons,
                    dict.fromkeys((cap.setting.name for cap in withdrawn), "inactive"),
                )
                for cap in caps:
                    uid = cap.unique_id
                    self.assertEqual(updated.last_observation(uid), (cap, stamp))
                    self.assertEqual(
                        uid in updated.configuration, cap.setting.name not in names
                    )
                    self.assertEqual(
                        updated.command_binding(uid),
                        None if cap in withdrawn else cap,
                    )
                missing = replace(updated, property_reasons={}).reconcile(updated)
                for cap in caps:
                    self.assertEqual(
                        missing.command_binding(cap.unique_id),
                        None if cap in withdrawn else cap,
                    )
                    self.assertEqual(
                        missing.last_observation(cap.unique_id), (cap, stamp)
                    )
                restored = replace(
                    missing,
                    configuration=snapshot.configuration,
                    property_reasons={},
                ).reconcile(missing)
                for cap in caps:
                    self.assertEqual(restored.command_binding(cap.unique_id), cap)

    def test_relay_invalidation_reconciles_one_consistent_observation(self):
        profile, controller = parameters.find_profile(
            parameters.device_inventory(telemetry())
        )
        group = profile.groups[0]
        relay, sibling = (
            parameters.RelayCapability(
                group,
                number,
                group.indices[number - 1],
                profile.configuration_changeset,
                controller,
                controller,
                False,
                2,
            )
            for number in (1, 2)
        )
        setting = parameters.Setting("Dependent", 100, "Dependent", "switch", True)
        dependent, unrelated = (
            parameters.ConfigurationCapability(
                item, controller, controller, profile.configuration_changeset, 1
            )
            for item in (setting, replace(setting, name="Unrelated", index=101))
        )
        stamp = datetime.now(UTC)
        original = parameters.RelayDiscovery(
            profile,
            {cap.unique_id: cap for cap in (relay, sibling)},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            observed_at=stamp,
            configuration={cap.unique_id: cap for cap in (dependent, unrelated)},
        )
        for reason in (None, "inactive", "requirements_not_confirmed"):
            with self.subTest(reason=reason):
                snapshot = replace(
                    original,
                    property_reasons={setting.name: reason} if reason else {},
                )
                updated = snapshot.invalidate_relay(relay.unique_id, {setting.name})
                self.assertTrue(updated.incomplete)
                self.assertEqual(updated.capabilities, {sibling.unique_id: sibling})
                self.assertEqual(
                    updated.configuration, {unrelated.unique_id: unrelated}
                )
                for cap in (relay, sibling, dependent, unrelated):
                    self.assertEqual(
                        updated.last_observation(cap.unique_id), (cap, stamp)
                    )
                self.assertEqual(updated.command_binding(relay.unique_id), relay)
                self.assertEqual(
                    updated.command_binding(dependent.unique_id),
                    None if reason == "inactive" else dependent,
                )
                self.assertEqual(
                    updated.command_binding(unrelated.unique_id), unrelated
                )
                self.assertEqual(updated.property_reasons, snapshot.property_reasons)

    def test_equivalent_http_packet_pairs_are_checked_once(self):
        short = "00_0010_7112_0100__000_2_0"
        full = "00_0010_7112_10_0100__000_2_0"
        endpoint = SimpleNamespace(
            name="Temperature",
            unit="°C",
            bus_src="Controller",
            bus_dest="Broadcast",
            product_details={"serial": "gateway"},
        )
        for keys in ((short, full), (full, short)):
            with self.subTest(keys=keys):
                with patch.object(
                    parameters,
                    "same_http_route_metadata",
                    wraps=parameters.same_http_route_metadata,
                ) as compare:
                    groups = parameters.equivalent_packet_groups(
                        dict.fromkeys(keys, endpoint)
                    )
                self.assertEqual(groups, dict.fromkeys(keys, tuple(sorted(keys))))
                compare.assert_called_once()
        conflict = SimpleNamespace(**{**vars(endpoint), "unit": "W"})
        self.assertEqual(
            parameters.equivalent_packet_groups({short: endpoint, full: conflict}),
            {},
        )

    def test_profile_packet_mapping_uses_shared_native_identity(self):
        c = parameters_configuration
        endpoints = telemetry()
        key, endpoint = next(iter(endpoints.items()))
        endpoint.unit = "°C"
        profile, controller = parameters.find_profile(
            parameters.device_inventory(endpoints)
        )
        self.assertIs(parameters.DeviceIdentity, c.DeviceIdentity)
        self.assertIs(parameters.http_field_identity, c.http_field_identity)
        self.assertIs(parameters.find_device, c.find_device)
        self.assertIs(profile.telemetry_binding, bx_plus.bx_plus_telemetry_binding)
        self.assertIs(
            profile.telemetry_parameter_candidates,
            bx_plus.bx_plus_telemetry_parameter_candidates,
        )
        identities = parameters.telemetry_capability_identities(endpoints, {})
        capability = identities[key]
        self.assertEqual(capability, "gateway/00/7112/input/S1/temperature")
        self.assertEqual(c.capability_device_key(capability), controller.native_key)
        self.assertEqual(controller.key_for_address(0x6651), "gateway/00/6651")

    def test_static_contract_metadata_reused_without_sharing_mutable_layouts(self):
        c = parameters_configuration
        setting = c.Setting(
            "Heizung_Heizkreis1_Test",
            100,
            "Test",
            "switch",
            True,
            installed_by=c.Dependency("Heizung_Heizkreis1_Type", 90, (1,)),
        )
        self.assertEqual(
            setting.native_slot, ("Heizung_Heizkreis1", "Heizung_Heizkreis", 1)
        )
        expected = setting.expected
        contract = setting.observation_contract
        expected.clear()
        self.assertEqual(
            setting.expected,
            {"Heizung_Heizkreis1_Test": 100, "Heizung_Heizkreis1_Type": 90},
        )
        changed = replace(setting, index=101, installed_by=None)
        self.assertEqual(changed.expected, {setting.name: 101})
        self.assertIsNone(changed.native_slot)
        self.assertNotEqual(changed.observation_contract, contract)
        self.assertEqual(
            replace(setting, label="Renamed").observation_contract, contract
        )

    def test_scheduling_reuses_selector_evidence_but_not_across_refreshes(self):
        c = parameters_configuration
        selector = c.Dependency("Native_Type", 90, (1,))
        first = c.Setting("Test_A", 100, "A", "switch", True, installed_by=selector)
        second = replace(first, name="Test_B", index=101)
        alternative = replace(first, installed_by=c.Dependency("Native_Type", 90, (2,)))
        contracts = (first, second, alternative)
        select = parameters.scheduled_setting_names
        row = parameters.ParameterObservation
        self.assertEqual(
            select(contracts, {"Native_Type": row(90, 1, "read")}), {"Test_A", "Test_B"}
        )
        self.assertEqual(
            select(contracts, {"Native_Type": row(90, 2, "read")}), {"Test_A"}
        )
        self.assertEqual(select(contracts, {"Native_Type": row(91, 1, "read")}), set())
        self.assertEqual(
            select(contracts, {"Native_Type": row(90, None, "read_refused")}), set()
        )

    def test_verified_selector_supersedes_stale_scheduling_hint(self):
        setting = parameters_configuration.Setting(
            "selector", 100, "Selector", "switch", True
        )
        identity = parameters.DeviceIdentity(0, 0x7112, "controller", "gateway")
        capability = parameters_configuration.ConfigurationCapability(
            setting, identity, identity, 123, 1
        )
        uid = capability.unique_id
        previous = parameters.RelayDiscovery(
            None,
            {},
            {},
            controller=identity,
            changeset=123,
            configuration={uid: replace(capability, raw=0)},
            selector_hints={
                "selector": parameters.ParameterObservation(100, 0, "read")
            },
            selector_total=1,
        )
        current = previous.after_action(capability, set())
        self.assertEqual(current.selector_hints["selector"].value, 1)
        self.assertEqual(previous.selector_hints["selector"].value, 0)
        self.assertEqual(current.selector_coverage, previous.selector_coverage)
        self.assertEqual(current.configuration[uid].raw, 1)

    def test_inactive_rotation_requires_exact_negative_selector_for_every_variant(self):
        setting = parameters_configuration.Setting
        dependency = parameters_configuration.Dependency
        selector = dependency("Native_Type", 90, (1,))
        alternative = dependency("Native_Type", 90, (2,))
        first = setting("Test_A", 100, "A", "switch", True, installed_by=selector)
        second = replace(first, installed_by=alternative)
        ordinary = replace(first, name="Test_B", installed_by=None)
        reasons = {"Test_A": "inactive", "Test_B": "inactive"}
        inactive = parameters.inactive_rotation_names
        contracts = (first, second, ordinary)
        for value in (1, 2):
            hints = {"Native_Type": parameters.ParameterObservation(90, value, "read")}
            self.assertEqual(inactive(contracts, hints, reasons), set())
        hints = {"Native_Type": parameters.ParameterObservation(90, 0, "read")}
        self.assertEqual(inactive(contracts, hints, reasons), {"Test_A"})
        self.assertEqual(inactive(contracts, hints, {}), set())
        self.assertEqual(inactive(contracts, {}, reasons), set())
        for observation in (
            parameters.ParameterObservation(91, 0, "read"),
            parameters.ParameterObservation(None, None, "not_resolved"),
            parameters.ParameterObservation(90, None, "read_refused"),
        ):
            self.assertEqual(
                inactive(contracts, {"Native_Type": observation}, reasons), set()
            )

    def test_inactivity_requires_positive_dependency_evidence_for_every_variant(self):
        c = parameters_configuration
        output = c.RangeDependency("Output", 90, 1, 100)
        actor = c.ActorReferences("Output", 90, ())
        first = c.Setting(
            "Control", 100, "Control", "switch", True, dependencies=(output,)
        )
        second = replace(first, dependencies=(actor,))
        fallback = replace(first, dependencies=(c.Dependency("Fallback", 91, (1,)),))
        inactive = parameters.inactive_contracts
        self.assertEqual(inactive((first, second), {"Output": 0}), {"Control"})
        self.assertFalse(inactive((first, second), {}))
        self.assertFalse(inactive((first, second), {"Output": None}))
        self.assertFalse(inactive((first, second), {"Output": 1}))
        self.assertFalse(inactive((first, fallback), {"Output": 0}))
        self.assertEqual(
            inactive((first, fallback), {"Output": 0, "Fallback": 0}), {"Control"}
        )
        alternative = replace(
            first, dependencies=(c.AnyDependencies(((output,), fallback.dependencies)),)
        )
        self.assertFalse(alternative.inactive({"Output": 0}))
        self.assertTrue(alternative.inactive({"Output": 0, "Fallback": 0}))
        self.assertFalse(alternative.inactive({"Output": 0, "Fallback": 1}))
        # An action-only prerequisite cannot withdraw the current activity
        # control: deactivation remains an ordinary native operation.
        activity = replace(
            first,
            dependencies=(),
            requested_conditions=(c.RequestedCondition(1, (output,)),),
        )
        self.assertFalse(activity.inactive({"Output": 0}))

    def test_compound_dependencies_distinguish_negative_from_missing_evidence(self):
        c = parameters_configuration
        setting = c.Setting("Control", 100, "Control", "switch", True)
        comparison = c.PeerComparison("A", 10, "B", 11, "ne")
        solar = c.SolarSelection("Mask", 20)
        weekly = c.WeeklyProgram("Program", 30)
        function = c.FunctionSelection("Mask", 40, heating=True)
        actor = c.ActorReferences("Actor_Nr", 50, ())
        selected = {root + "_Type": 0 for root, _ in function.slots}
        root = function.slots[0][0]
        selected.update(
            {
                "Mask": 1,
                root + "_Type": 1,
                root + "_Nr": 1,
                root + "_System": 0,
                root + "_Sensor1_Nr": 1,
                root + "_Relais1_Nr": 1,
            }
        )
        allocation, _ = weekly.layout(1)
        active_program = {"Program": 1, **dict.fromkeys(allocation, 1)}
        actor_values = {
            "Actor_Nr": 1,
            "Actor_Funktion": 3,
            "Aktor1_Funktion": 3,
            "Aktor1_RelaisNr": 1,
            "Aktor1_AusgangNr": 0,
            "Relais_Regler_R1_AktorFunktion": 3,
        }
        cases = (
            (comparison, {"A": 1, "B": 2}, {"A": 1, "B": 1}, {"A": 1}),
            (
                solar,
                {
                    "Solar_SystemId": 20101,
                    "Mask": 3,
                    "Solar_Kol1_Sensor1_Nr": 1,
                    "Solar_Kol2_Sensor1_Nr": 2,
                },
                {"Solar_SystemId": 10101, "Mask": 3},
                {"Mask": 3},
            ),
            (
                weekly,
                active_program,
                {**active_program, next(iter(allocation)): 0},
                {"Program": 1},
            ),
            (
                function,
                selected,
                {**selected, root + "_Relais1_Nr": 0},
                {**selected, root + "_Relais1_Nr": None},
            ),
            (
                actor,
                actor_values,
                {**actor_values, "Relais_Regler_R1_AktorFunktion": 0},
                {**actor_values, "Relais_Regler_R1_AktorFunktion": None},
            ),
        )
        for dependency, active, negative, missing in cases:
            with self.subTest(dependency=dependency):
                control = replace(setting, dependencies=(dependency,))
                self.assertTrue(dependency.matches(active))
                self.assertFalse(control.inactive(active))
                self.assertFalse(dependency.matches(negative))
                self.assertTrue(control.inactive(negative))
                self.assertFalse(dependency.matches(missing))
                self.assertFalse(control.inactive(missing))
                alternate = replace(
                    control, dependencies=(c.Dependency("Fallback", 90, (1,)),)
                )
                self.assertFalse(
                    parameters.inactive_contracts((control, alternate), negative)
                )
                self.assertEqual(
                    parameters.inactive_contracts(
                        (control, alternate), {**negative, "Fallback": 0}
                    ),
                    {"Control"},
                )
                requested_only = replace(
                    control,
                    dependencies=(),
                    requested_conditions=(c.RequestedCondition(1, (dependency,)),),
                )
                self.assertFalse(requested_only.inactive(negative))

    def test_solar_topology_withdrawal_survives_missing_read_and_recovers(self):
        tube = "Solar_Wf1_Roehrenkollektor"
        exchanger = "Solar_Wf1_ExtWT"
        names = {tube + "_tBeginn", exchanger + "_dTein"}
        contracts = tuple(
            s for s in bx_plus.BX_PLUS_SOLAR_DEDICATED_SETTINGS if s.name in names
        )
        profile = replace(parameters.PROFILES[0], settings=contracts)
        self.session.read.return_value = profile.configuration_changeset
        self.values.update(
            {
                "Solar_SystemId": (3416, 20201),
                "Solar_Relais1_Nr": (3452, 1),
                "Solar_Kol1_Sensor1_Nr": (3536, 1),
                "Solar_Kol2_Sensor1_Nr": (3550, 2),
                "Solar_Sp1_Sensor1_Nr": (3576, 1),
                "Solar_Sp1_Aktiviert_Modus": (3604, 1),
                "Solar_Sp2_Sensor1_Nr": (3612, 2),
                "Solar_Sp2_Aktiviert_Modus": (3640, 1),
                "TemperatureHysteresisSelector": (60, 0),
                tube + "_Aktiviert_Modus": (3834, 1),
                tube + "_KollektorMaske": (3839, 3),
                tube + "_tBeginn": (3840, 360),
                tube + "_tEnde": (3841, 420),
                exchanger + "_SpeicherMaske": (4089, 3),
                exchanger + "_Sensor1_Nr": (4094, 3),
                exchanger + "_Relais1_Nr": (4102, 2),
                exchanger + "_dTein": (4112, 60),
                exchanger + "_dTein_K": (4113, 60),
                exchanger + "_dTaus": (4115, 40),
                exchanger + "_dTaus_K": (4116, 40),
            }
        )
        inventory = parameters.device_inventory(telemetry())
        controller = parameters.find_device(inventory, profile.address)

        def read(previous=None):
            reasons = {}
            caps = parameters._read_settings(
                self.session,
                profile,
                profile.configuration_changeset,
                contracts,
                controller,
                inventory,
                reasons=reasons,
            )
            return parameters.RelayDiscovery(
                profile,
                {},
                {},
                controller=controller,
                changeset=profile.configuration_changeset,
                configuration=caps,
                property_reasons=reasons,
                observed_at=datetime.now(UTC),
            ).reconcile(previous)

        current = read()
        self.assertEqual(
            {cap.setting.name for cap in current.configuration.values()}, names
        )
        self.values["Solar_SystemId"] = (3416, 10101)
        removed = read(current)
        self.assertFalse(removed.configuration)
        self.assertEqual(removed.property_reasons, dict.fromkeys(names, "inactive"))
        for uid in current.configuration:
            self.assertIsNone(removed.command_binding(uid))
            self.assertEqual(
                removed.last_observation(uid), current.last_observation(uid)
            )
        del self.values["Solar_SystemId"]
        # Mere absence does not disprove a verified same-runtime binding,
        # but must never reverse the earlier explicit authority withdrawal.
        uncertain = read(current)
        missing_after_negative = read(removed)
        for uid, cap in current.configuration.items():
            self.assertEqual(uncertain.command_binding(uid), cap)
            self.assertIsNone(missing_after_negative.command_binding(uid))
            self.assertEqual(
                missing_after_negative.last_observation(uid),
                current.last_observation(uid),
            )
        self.values["Solar_SystemId"] = (3416, 20201)
        restored = read(missing_after_negative)
        self.assertEqual(restored.configuration, current.configuration)
        for uid, cap in current.configuration.items():
            self.assertEqual(restored.command_binding(uid), cap)
        self.session.write_verified.assert_not_called()

    def test_weekly_rotation_drops_only_positively_detached_history(self):
        owner = SimpleNamespace(name="Owner", index=90)
        other = SimpleNamespace(name="Other", index=91)
        cap = SimpleNamespace(
            setting=SimpleNamespace(name="Day", weekly_slot=1), owners=("Owner",)
        )
        previous = SimpleNamespace(
            known_settings={"day": cap}, property_reasons={"Day": "inactive"}
        )
        rotation = parameters.weekly_rotation_slots

        def row(index, value, status="read"):
            return parameters.ParameterObservation(index, value, status)

        hints = {"Owner": row(90, 0), "Other": row(91, 0)}
        self.assertEqual(rotation(previous, (owner, other), hints), set())
        hints["Other"] = row(91, 1)
        self.assertEqual(rotation(previous, (owner, other), hints), {1})
        hints["Other"] = row(91, 2)
        self.assertEqual(rotation(previous, (owner, other), hints), {2})
        for evidence in (
            row(90, None, "read_refused"),
            row(90, None, "not_resolved"),
            row(91, 0),
            row(90, -1),
            row(90, 51),
        ):
            hints["Owner"] = evidence
            self.assertEqual(rotation(previous, (owner, other), hints), {1, 2})
        hints["Owner"] = row(90, 0)
        previous.property_reasons.clear()
        self.assertEqual(rotation(previous, (owner, other), hints), {1, 2})

    def test_recovery_scope_includes_known_controller_context(self):
        profile = parameters.PROFILES[0]
        base = {
            setting.name: setting
            for setting in profile.settings
            if setting.name in ("TemperatureHysteresisSelector", "AutoSommerWinterzeit")
        }
        self.assertEqual(len(base), 2)
        operating = parameters.Setting(
            "Heating_TSoll",
            100,
            "Target",
            "number",
            True,
            dependencies=(
                parameters_configuration.Dependency(
                    "TemperatureHysteresisSelector", 60, (1,)
                ),
                parameters_configuration.Dependency("UnknownSelector", 99, (1,)),
            ),
        )
        unrelated = parameters.Setting(
            "OptionalLogging",
            101,
            "Logging",
            "switch",
            True,
            dependencies=(parameters_configuration.Dependency("SDPresent", 102, (1,)),),
        )
        foreign = parameters.Setting(
            "ForeignSetting", 103, "Foreign", "switch", True, owner_address=0x6651
        )
        settings = (*base.values(), operating, unrelated, foreign)
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=SimpleNamespace(address=profile.address),
            retained_settings={
                setting.name: (SimpleNamespace(setting=setting), None)
                for setting in settings
            },
        )
        self.assertEqual(
            snapshot.recovery_setting_names(), set(base) | {operating.name}
        )
        self.assertFalse(snapshot.configuration)
        self.assertFalse(snapshot.capabilities)

    def test_recovery_inventory_demand_excludes_live_and_inactive_settings(self):
        names = ("Missing", "Live", "Disabled", "Inactive", "Refused")
        caps = {
            name: SimpleNamespace(setting=SimpleNamespace(name=name)) for name in names
        }
        snapshot = parameters.RelayDiscovery(
            None,
            {},
            {},
            configuration={"Live": caps["Live"]},
            retained_settings={name: (cap, None) for name, cap in caps.items()},
            property_reasons={
                "Disabled": "monitoring_disabled",
                "Inactive": "inactive",
                "Refused": "read_refused",
            },
        )
        self.assertEqual(snapshot.recovery_inventory_names(), {"Missing", "Refused"})
        self.assertEqual(snapshot.restoration_read_names(), {"Missing", "Refused"})
        self.assertEqual(
            snapshot.restoration_read_names(first_attempt=True), {"Missing"}
        )
        self.assertEqual(set(snapshot.configuration), {"Live"})
        self.assertEqual(set(snapshot.retained_settings), set(names))

    def test_failed_restoration_is_admitted_before_optional_recovery(self):
        setting = parameters_configuration.Setting
        first = setting("KnownA", 100, "A", "switch", True, owner_address=0x7112)
        second = replace(first, name="KnownB", index=200, owner_address=0x7131)
        keys = (first.object_key(0x7112), second.object_key(0x7112))
        optional = ("device", 0x7132)
        snapshot = parameters.RelayDiscovery(
            None,
            {},
            {},
            controller=SimpleNamespace(address=0x7112),
            retained_settings={
                row.name: (SimpleNamespace(setting=row), None)
                for row in (first, second)
            },
            property_reasons={
                first.name: "read_refused",
                second.name: "requirements_not_confirmed",
            },
            failed_objects=(optional, *keys),
        )
        self.assertFalse(snapshot.restoration_read_names(first_attempt=True))
        self.assertEqual(snapshot.restoration_read_names(), {first.name, second.name})
        self.assertEqual(
            snapshot.failed_recovery_scope(), (frozenset({keys[0]}), {first.name})
        )
        rotated = replace(snapshot, failed_objects=(optional, keys[1], keys[0]))
        self.assertEqual(
            rotated.failed_recovery_scope(), (frozenset({keys[1]}), {second.name})
        )
        self.assertEqual(
            snapshot.failed_recovery_scope({first.name}),
            (frozenset({keys[1]}), {second.name}),
        )
        invalid = replace(
            snapshot,
            property_reasons={
                first.name: "layout_mismatch",
                second.name: "monitoring_disabled",
            },
            failed_objects=(optional,),
        )
        self.assertFalse(invalid.restoration_read_names())
        self.assertEqual(invalid.failed_recovery_scope(), ({optional}, frozenset()))

    def test_control_priority_keeps_unverified_demand_and_restores_known_settings(self):
        now = datetime.now(UTC)
        names = ("Target", "Sibling", "Inactive", "ChangedLayout")
        caps = {
            name: SimpleNamespace(setting=SimpleNamespace(name=name)) for name in names
        }
        previous = parameters.RelayDiscovery(
            None,
            {},
            {},
            controller="same",
            changeset=1,
            configuration=caps,
            observation_times=dict.fromkeys(names, now),
        )
        partial = parameters.RelayDiscovery(
            None,
            {},
            {},
            controller="same",
            changeset=1,
            configuration={"Sibling": caps["Sibling"]},
            observation_times={"Sibling": now},
            property_reasons={
                "Target": "read_refused",
                "Inactive": "inactive",
                "ChangedLayout": "layout_mismatch",
            },
        ).reconcile(previous)
        self.assertEqual(
            partial.unresolved_control_reads(previous, names), {"Target", "Sibling"}
        )
        self.assertEqual(partial.restoration_read_names(), {"Target"})
        self.assertFalse(partial.restoration_read_names(first_attempt=True))
        fresh = replace(
            partial,
            configuration={"Target": caps["Target"], "Sibling": caps["Sibling"]},
            observation_times=dict.fromkeys(
                ("Target", "Sibling"), now + timedelta(seconds=1)
            ),
            property_reasons={},
        ).reconcile(partial)
        self.assertFalse(
            fresh.unresolved_control_reads(previous, ("Target", "Sibling"))
        )
        older = replace(
            fresh,
            observation_times=dict.fromkeys(
                ("Target", "Sibling"), now - timedelta(seconds=1)
            ),
        )
        self.assertEqual(
            older.unresolved_control_reads(previous, ("Target", "Sibling")),
            {"Target", "Sibling"},
        )
        self.assertFalse(
            replace(partial, changeset=2).unresolved_control_reads(previous, names)
        )
        restored = replace(previous, configuration={}).reconcile(previous)
        self.assertEqual(restored.restoration_read_names(), set(names))

    def test_weekly_recovery_requires_fresh_exact_reference_evidence(self):
        now = datetime.now(UTC)
        owner = SimpleNamespace(name="weekly", index=99)
        before = parameters.RelayDiscovery(
            SimpleNamespace(weekly_owners=(owner,)),
            {},
            {},
            controller="same",
            changeset=1,
            selector_hints={"weekly": parameters.ParameterObservation(99, 1, "read")},
            selector_observation_times={"weekly": now},
        )
        for status, index, value, age, cached, expected in (
            ("read", 99, 0, 1, False, set()),
            ("read", 99, 50, 1, False, set()),
            ("layout_mismatch", 98, None, 1, False, set()),
            ("read", 98, 1, 1, False, {"weekly"}),
            ("read", 99, 51, 1, False, {"weekly"}),
            ("read", 99, 1, 0, False, {"weekly"}),
            ("read", 99, 1, -1, False, {"weekly"}),
            ("read", 99, 1, 1, True, {"weekly"}),
            ("read_refused", 99, None, 1, False, {"weekly"}),
            (None, None, None, 1, False, {"weekly"}),
        ):
            with self.subTest(status=status, index=index, age=age, cached=cached):
                result = replace(
                    before,
                    selector_hints={
                        "weekly": parameters.ParameterObservation(index, value, status)
                    }
                    if status
                    else {},
                    selector_observation_times={"weekly": now + timedelta(seconds=age)},
                    cached_selectors=frozenset({"weekly"}) if cached else frozenset(),
                    incomplete=True,
                    failed_objects=(("device", 0x7132),),
                )
                self.assertEqual(
                    result.unresolved_weekly_owners(before, {"weekly"}), expected
                )
        self.assertFalse(
            replace(before, changeset=2).unresolved_weekly_owners(before, {"weekly"})
        )

    def test_first_optional_refusal_ends_priority_demand_not_inventory(self):
        c = parameters_configuration
        first = c.Setting("Test_A", 100, "A", "switch", True)
        optional = replace(first, name="Test_B", index=200)
        profile = replace(parameters.PROFILES[0], settings=(first, optional))
        self.session.read.return_value = profile.configuration_changeset
        self.values[first.name] = (100, 1)
        names = {first.name, optional.name}

        def refuse(address, names, changeset, **kwargs):
            result = self.observe_parameters(address, names, changeset, **kwargs)
            for setting in (first, optional):
                if setting.name in result:
                    result[setting.name] = parameters.ParameterObservation(
                        setting.index, None, "read_refused"
                    )
            return result

        with patch.object(parameters, "PROFILES", (profile,)):
            before = self.api.discover(telemetry())
            uid = next(iter(before.configuration))
            self.session.read_parameter_observations.side_effect = refuse
            scoped = self.api.discover(
                telemetry(),
                previous=before,
                scope=parameters.RefreshScope(names=frozenset(names)),
            ).reconcile(before)
            self.assertEqual(scoped.property_reasons[optional.name], "read_refused")
            self.assertEqual(
                scoped.unresolved_control_reads(before, names), {first.name}
            )
            self.assertNotIn(uid, scoped.configuration)
            self.assertEqual(set(scoped.known_settings), {uid})
            self.assertNotIn(optional.name, scoped.retry_counts)
            self.assertEqual(scoped.retry_counts[first.name], 1)
            # Later ordinary inventory must still discover the optional
            # property when the controller starts providing its value.
            self.session.read_parameter_observations.side_effect = (
                self.observe_parameters
            )
            self.values[optional.name] = (200, 1)
            recovered = self.api.discover(
                telemetry(),
                previous=scoped,
                scope=parameters.RefreshScope(rotate_inventory=True),
            ).reconcile(scoped)
            self.assertEqual(
                {cap.setting.name for cap in recovered.configuration.values()},
                names,
            )
            self.assertNotIn(optional.name, recovered.property_reasons)
            self.assertFalse(recovered.unresolved_control_reads(scoped, names))
        self.session.write_verified.assert_not_called()

    def test_due_scope_preserves_fairness_and_recent_observations(self):
        now = datetime.now(UTC)
        interval = timedelta(seconds=5)
        static_interval = timedelta(minutes=1)
        names = [f"HC{i}_Betriebsart" for i in range(6)] + ["Display", "Logging"]
        snapshot = parameters.RelayDiscovery(
            None,
            {"relay": None},
            {},
            observed_at=now,
            configuration={
                n: SimpleNamespace(
                    setting=SimpleNamespace(name=n, save=True, kind="select")
                )
                for n in names
            },
            observation_times={n: now - static_interval for n in names},
        )
        first = snapshot.due_scope(now, interval, static_interval)
        self.assertFalse(first.relays)
        self.assertEqual(first.names, frozenset(names[:6] + ["Display"]))
        self.assertEqual(first.static_names, {"Display"})
        snapshot.observation_times.update(dict.fromkeys(first.names, now))
        second = snapshot.due_scope(now + interval, interval, static_interval)
        self.assertTrue(second.relays)
        self.assertEqual(second.names, frozenset(names[:6] + ["Logging"]))
        self.assertEqual(second.static_names, {"Logging"})
        recent = snapshot.due_scope(
            now + timedelta(seconds=1), interval, static_interval
        )
        self.assertEqual(recent.names, frozenset({"Logging"}))
        self.assertEqual(recent.static_names, recent.names)
        self.assertFalse(recent.relays)

    def test_operational_deadline_uses_oldest_actual_read_not_scan_completion(self):
        now = datetime.now(UTC)
        interval = timedelta(seconds=5)
        snapshot = parameters.RelayDiscovery(
            None,
            {"relay": None},
            {},
            observed_at=now,
            configuration={
                name: SimpleNamespace(
                    setting=SimpleNamespace(name=name, save=True, kind="select")
                )
                for name in ("HC1_Betriebsart", "Display")
            },
            observation_times={
                "relay": now - timedelta(seconds=3),
                "HC1_Betriebsart": now - timedelta(seconds=2),
                "Display": now - timedelta(minutes=20),
            },
        )
        self.assertEqual(snapshot.operational_deadline(now, interval), 2)
        self.assertEqual(snapshot.static_deadline(now, timedelta(minutes=1)), 0)
        self.assertEqual(
            snapshot.operational_deadline(now + timedelta(seconds=3), interval), 0
        )
        lead = timedelta(seconds=2)
        self.assertEqual(snapshot.operational_deadline(now, interval, lead=lead), 0)
        early = snapshot.due_scope(now, interval, timedelta(minutes=1), lead=lead)
        self.assertTrue(early.relays)
        self.assertEqual(early.names, frozenset({"Display"}))
        later = snapshot.due_scope(
            now + timedelta(seconds=1), interval, timedelta(minutes=1), lead=lead
        )
        self.assertIn("HC1_Betriebsart", later.names)
        # The two-grant lead coalesces staggered operational observations.
        # It does not advance the deadline of a recent static setting.
        snapshot.observation_times["Display"] = now - timedelta(seconds=3)
        self.assertEqual(snapshot.static_deadline(now, timedelta(minutes=1)), 57)
        snapshot.property_reasons["Display"] = "monitoring_disabled"
        self.assertEqual(snapshot.static_deadline(now, timedelta(minutes=1)), 60)
        snapshot.property_reasons.clear()
        combined = snapshot.due_scope(
            now, interval, timedelta(minutes=1), lead=timedelta(seconds=3.5)
        )
        self.assertTrue(combined.relays)
        self.assertEqual(combined.names, frozenset({"HC1_Betriebsart"}))
        self.assertFalse(combined.static_names)
        snapshot.observation_times["relay"] = None
        self.assertEqual(snapshot.operational_deadline(now, interval), 0)
        self.assertEqual(
            parameters.RelayDiscovery(None, {}, {}).operational_deadline(now, interval),
            5,
        )

    def test_due_scope_bounds_operating_backlog_and_rotates_oldest(self):
        now = datetime.now(UTC)
        interval = timedelta(seconds=5)
        static_interval = timedelta(minutes=1)
        names = [f"HC{i:02}_Betriebsart" for i in range(12)]
        snapshot = parameters.RelayDiscovery(
            None,
            {},
            {},
            observed_at=now,
            configuration={
                name: SimpleNamespace(
                    setting=SimpleNamespace(name=name, save=True, kind="select")
                )
                for name in (*names, "Display")
            },
            observation_times={
                name: now - static_interval for name in (*names, "Display")
            },
        )
        first = snapshot.due_scope(now, interval, static_interval)
        self.assertEqual(first.names, frozenset((*names[:8], "Display")))
        snapshot.observation_times.update(dict.fromkeys(first.names, now))
        second = snapshot.due_scope(now + interval, interval, static_interval)
        self.assertEqual(second.names, frozenset((*names[8:], *names[:4])))

    def test_due_scope_does_not_renew_unread_properties(self):
        now = datetime.now(UTC)
        interval = timedelta(seconds=5)
        static_interval = timedelta(minutes=1)
        snapshot = parameters.RelayDiscovery(
            None,
            {"relay": None},
            {},
            observed_at=now,
            configuration={
                name: SimpleNamespace(
                    setting=SimpleNamespace(name=name, save=True, kind="select")
                )
                for name in ("HC1_Betriebsart", "Display")
            },
            observation_times={
                "relay": None,
                "HC1_Betriebsart": None,
                "Display": now - static_interval,
            },
        )
        first = snapshot.due_scope(now, interval, static_interval)
        self.assertTrue(first.relays)
        self.assertEqual(first.names, frozenset({"HC1_Betriebsart", "Display"}))
        self.assertEqual(snapshot.due_scope(now, interval, static_interval), first)
        self.assertIsNone(snapshot.observation_times["relay"])
        self.assertIsNone(snapshot.observation_times["HC1_Betriebsart"])

    def setUp(self):
        self.api = parameters.RelayParameters("gateway", "secret")
        self.session = MagicMock()
        self.session.bus.return_value.__enter__.return_value = self.session
        self.session.read.return_value = 12345
        self.session.read_capabilities.return_value = 0xAE
        self.session.post_write_recovery = False
        self.values = {"Schema": (86, 0), NAME: (2019, 2), SPEED: (2015, 0)}
        self.session.read_parameters.side_effect = self.read_parameters
        self.session.read_parameter_observations.side_effect = self.observe_parameters
        self.ctx = MagicMock()
        self.ctx.__enter__.return_value = self.session
        self.patcher = patch.object(parameters, "open_vbus", return_value=self.ctx)
        self.connect = self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.clock = patch.object(parameters, "monotonic", return_value=100.0)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.wait = patch.object(parameters, "sleep")
        self.sleep = self.wait.start()
        self.addCleanup(self.wait.stop)

    def read_parameters(self, address, names, changeset):
        self.assertEqual(address, 0x7112)
        self.assertEqual(changeset, self.session.read.return_value)
        return {name: self.values[name] for name in names if name in self.values}

    def observe_parameters(self, address, names, changeset, **kwargs):
        found = self.read_parameters(address, names, changeset)
        return {
            name: parameters.ParameterObservation(*found[name], "read")
            if name in found
            else parameters.ParameterObservation(None, None, "not_resolved")
            for name in names
        }

    def test_controller_protocol_probe_uses_exact_layout_and_preserves_observation(
        self,
    ):
        self.api.discover(telemetry())
        self.session.read_capabilities.assert_not_called()
        self.session.read.return_value = 0x2734DABC
        snapshot = self.api.discover(telemetry())
        self.session.read_capabilities.assert_called_once_with(0x7112, optional=True)
        self.assertEqual(snapshot.protocol_capability[0], 0xAE)
        repeated = self.api.discover(telemetry(), previous=snapshot)
        self.assertEqual(repeated.protocol_capability, snapshot.protocol_capability)
        self.assertEqual(self.session.read_capabilities.call_count, 1)
        self.session.read_capabilities.return_value = None
        restarted = self.api.discover(telemetry())
        self.assertIsNone(restarted.protocol_capability[0])
        self.assertEqual(restarted.capabilities, snapshot.capabilities)
        self.assertEqual(self.session.read_capabilities.call_count, 2)

    def test_native_output_registry_rotates_without_authorizing_controls(self):
        self.session.read.return_value = 0x2734DABC
        self.values.update(
            {
                "Relais_Virtuell_R1_AktorFunktion": (2517, 0x103),
                "Relais_Virtuell_R2_AktorFunktion": (2531, 0),
                "Relais_Virtuell_R3_AktorFunktion": (2544, 2),
                "Relais_Virtuell_R4_AktorFunktion": (2559, -1),
                "Ausgang_Regler_A1_AktorFunktion": (2602, 4),
            }
        )
        first = self.api.discover(telemetry())
        self.assertEqual(len(first.output_roles), 6)
        self.assertEqual(first.output_cursor, 6)
        self.assertTrue(first.hardware_pending)
        self.session.read_parameter_observations.reset_mock()
        self.session.post_write_recovery = True
        hardware = parameters.read_hardware_registry(
            self.session, first.profile, first.changeset, None, first
        )
        self.assertEqual(hardware["output_roles"], first.output_roles)
        self.assertEqual(hardware["output_cursor"], first.output_cursor)
        self.session.read_parameter_observations.assert_not_called()
        self.session.post_write_recovery = False
        self.assertEqual(first.output_roles["virtual/R1"][0].value, 0x103)
        self.assertEqual(first.output_roles["virtual/R2"][0].value, 0)
        self.assertEqual(first.output_roles["virtual/R3"][0].status, "layout_mismatch")
        self.assertEqual(first.output_roles["virtual/R4"][0].status, "invalid_value")
        self.assertEqual(first.output_roles["virtual/R5"][0].status, "not_resolved")
        self.assertEqual(set(first.capabilities), {UID})
        second = self.api.discover(telemetry(), previous=first)
        self.assertEqual(
            second.output_roles["virtual/R1"], first.output_roles["virtual/R1"]
        )
        self.assertEqual(second.output_roles["analog/A1"][0].value, 4)
        self.assertEqual(second.output_cursor, 12)
        latest = second
        for _ in range(7):
            latest = self.api.discover(telemetry(), previous=latest)
        self.assertEqual(len(latest.output_roles), 49)
        self.assertFalse(latest.hardware_pending)
        self.assertEqual(set(latest.capabilities), {UID})
        self.session.read.return_value = 12345
        other = self.api.discover(telemetry(), previous=latest)
        self.assertFalse(other.output_roles)
        self.session.write_verified.assert_not_called()

    def test_full_hardware_cycle_reads_each_role_once_before_new_reconciliation(self):
        self.session.read.return_value = 0x2734DABC
        first = self.api.discover(telemetry())
        for _ in range(8):
            first = self.api.discover(telemetry(), previous=first)
        self.assertFalse(first.hardware_pending)
        cutoff = datetime.now(UTC)
        scope = parameters.RefreshScope(
            hardware_only=True, routine=True, hardware_refresh_after=cutoff
        )
        current = first
        for _ in range(12):
            current = self.api.discover(telemetry(), previous=current, scope=scope)
            if not current.hardware_pending:
                break
        self.assertFalse(current.hardware_pending)
        self.assertEqual(set(current.output_roles), set(first.output_roles))
        self.assertTrue(
            all(stamp >= cutoff for _, stamp in current.output_roles.values())
        )
        self.assertTrue(
            all(stamp >= cutoff for stamp in current.module_flag_times.values())
        )
        self.assertEqual(current.capabilities, first.capabilities)
        self.assertEqual(current.configuration, first.configuration)
        self.session.read_parameter_observations.reset_mock()
        settled = parameters.read_hardware_registry(
            self.session,
            current.profile,
            current.changeset,
            None,
            current,
            refresh_after=cutoff,
        )
        self.assertEqual(settled["output_roles"], current.output_roles)
        self.session.read_parameter_observations.assert_not_called()
        next_cutoff = max(
            stamp for _, stamp in current.output_roles.values()
        ) + timedelta(microseconds=1)
        renewed = parameters.read_hardware_registry(
            self.session,
            current.profile,
            current.changeset,
            None,
            current,
            refresh_after=next_cutoff,
        )
        self.assertNotEqual(renewed["output_roles"], current.output_roles)
        self.assertEqual(set(renewed["output_roles"]), set(current.output_roles))
        self.session.write_verified.assert_not_called()

    def test_hardware_checkpoint_resumes_missing_roles_as_history(self):
        self.session.read.return_value = 0x2734DABC
        self.values["Relais_Virtuell_R1_AktorFunktion"] = (2517, 0x103)
        first = self.api.discover(telemetry())
        stored = json.loads(json.dumps(first.inventory_checkpoint()))
        restored = parameters.RelayDiscovery.restore_inventory(
            stored, first.profile, first.controller, first.changeset, None
        )
        slot = "virtual/R1"
        self.assertEqual(restored.output_roles[slot], first.output_roles[slot])
        self.assertIn(("output", slot), restored.cached_hardware)
        self.assertFalse(restored.capabilities)
        self.assertTrue(restored.hardware_pending)
        renewed = parameters.read_hardware_registry(
            self.session, first.profile, first.changeset, None, restored
        )
        self.assertEqual(renewed["output_roles"][slot], first.output_roles[slot])
        self.assertIn(("output", slot), renewed["cached_hardware"])
        self.assertGreater(len(renewed["output_roles"]), len(restored.output_roles))
        stored["hardware"]["outputs"][slot][0] += 1
        rejected = parameters.RelayDiscovery.restore_inventory(
            stored, first.profile, first.controller, first.changeset, None
        )
        self.assertNotIn(slot, rejected.output_roles)
        self.assertNotIn(("output", slot), rejected.cached_hardware)
        self.session.write_verified.assert_not_called()

    def test_late_catalogue_retains_unfinished_rotation_without_live_authority(self):
        profile = parameters.PROFILES[0]
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "gateway")
        prior = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
        )
        pending = (frozenset({"DisplayLanguage"}), "TemperatureHysteresisSelector")
        stamp = datetime(2026, 12, 10, tzinfo=UTC)
        restored = replace(
            prior,
            input_catalog_digest="verified-layout",
            inventory_cursor="DisplayLanguage",
            inventory_pending=pending,
            inventory_reconciled_at=stamp,
        )
        merged = prior.merge_restored_inventory(restored)
        self.assertEqual(merged.inventory_cursor, "DisplayLanguage")
        self.assertEqual(merged.inventory_pending, pending)
        self.assertEqual(merged.inventory_reconciled_at, stamp)
        self.assertFalse(merged.configuration)
        self.assertFalse(merged.capabilities)
        current = replace(prior, inventory_cursor="newer")
        self.assertIs(current.merge_restored_inventory(restored), current)
        foreign = replace(prior, changeset=prior.changeset + 1)
        self.assertIs(foreign.merge_restored_inventory(restored), foreign)

    def test_hardware_only_turn_preserves_configuration_rotation(self):
        self.session.read.return_value = 0x2734DABC
        first = self.api.discover(telemetry())
        self.session.read_parameter_observations.reset_mock()
        result = self.api.discover(
            telemetry(),
            previous=first,
            scope=parameters.RefreshScope(hardware_only=True, routine=True),
        )
        self.assertTrue(result.hardware_pending)
        self.assertEqual(len(result.output_roles), 12)
        self.assertEqual(result.inventory_cursor, first.inventory_cursor)
        self.assertEqual(result.inventory_pending, first.inventory_pending)
        self.assertEqual(result.selector_hints, first.selector_hints)
        self.assertEqual(result.configuration, first.configuration)
        self.assertEqual(result.capabilities, first.capabilities)
        self.assertEqual(result.observation_times, first.observation_times)
        calls = self.session.read_parameter_observations.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].args[1], {"Schema": first.profile.schema_index})
        self.assertEqual(len(calls[1].args[1]), 6)
        self.session.write_verified.assert_not_called()

    def test_module_only_inventory_completes_after_io_without_relay_refresh(self):
        self.session.read.return_value = 0x2734DABC
        first = self.api.discover(telemetry())
        for _ in range(8):
            first = self.api.discover(telemetry(), previous=first)
        self.assertFalse(first.hardware_pending)
        previous = replace(
            first,
            module_flags={"M1": first.module_flags["M1"]},
            module_flag_times={"M1": first.module_flag_times["M1"]},
        )
        self.assertTrue(previous.hardware_pending)
        self.values.update(
            {
                "Modul2_Aktiviert": (197, 1),
                "Modul2_Vorhanden": (199, 0),
                "Modul3_Aktiviert": (203, 0),
                "Modul3_Vorhanden": (205, 0),
            }
        )
        self.session.read_parameter_observations.reset_mock()
        result = self.api.discover(
            telemetry(),
            previous=previous,
            scope=parameters.RefreshScope(hardware_only=True, routine=True),
        )
        self.assertFalse(result.hardware_pending)
        self.assertEqual(set(result.module_flags), set(first.profile.module_registry))
        self.assertEqual(set(result.module_flag_times), set(result.module_flags))
        self.assertEqual(result.module_flags["M1"], previous.module_flags["M1"])
        self.assertEqual(
            result.module_flag_times["M1"], previous.module_flag_times["M1"]
        )
        self.assertEqual(result.module_flags["M2"]["Modul2_Aktiviert"].value, 1)
        self.assertEqual(result.module_flags["M2"]["Modul2_Vorhanden"].value, 0)
        self.assertEqual(
            result.module_flags["M5"]["Modul5_Vorhanden"].status, "not_resolved"
        )
        self.assertEqual(result.output_roles, previous.output_roles)
        self.assertEqual(result.input_roles, previous.input_roles)
        self.assertEqual(result.capabilities, previous.capabilities)
        self.assertEqual(result.configuration, previous.configuration)
        self.assertEqual(result.observation_times, previous.observation_times)
        self.assertEqual(result.inventory_cursor, previous.inventory_cursor)
        calls = self.session.read_parameter_observations.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].args[1], {"Schema": first.profile.schema_index})
        self.assertEqual(
            calls[1].args[1],
            dict(
                pair
                for flags in previous.pending_module_registry.values()
                for pair in flags
            ),
        )

        # A later inventory turn reobserves registration without a relay turn.
        self.values["Modul3_Aktiviert"] = (203, 1)
        renewed = self.api.discover(
            telemetry(),
            previous=result,
            scope=parameters.RefreshScope(rotate_inventory=True, routine=True),
        )
        self.assertEqual(renewed.module_flags["M3"]["Modul3_Aktiviert"].value, 1)
        self.assertEqual(renewed.capabilities, result.capabilities)
        self.assertEqual(renewed.group_status, result.group_status)
        self.session.write_verified.assert_not_called()

    def test_independent_registry_zero_withdraws_only_affected_relay(self):
        self.activate_modules()
        self.session.read.return_value = 0x2734DABC
        data = {**telemetry(), **module(1), **module(2)}
        first = self.api.discover(data)
        self.assertEqual(set(first.capabilities), {UID, M1_UID, M2_UID})
        previous = replace(
            first,
            module_flag_times={
                slot: stamp
                for slot, stamp in first.module_flag_times.items()
                if slot != "M1"
            },
        )
        self.values["Modul1_Vorhanden"] = (193, 0)
        scope = parameters.RefreshScope(hardware_only=True, routine=True)
        result = self.api.discover(data, previous=previous, scope=scope)
        self.assertEqual(set(result.capabilities), {UID, M2_UID})
        self.assertEqual(result.group_status["M1"], "not_registered_or_present")
        self.assertIsNone(result.command_binding(M1_UID))
        reconciled = result.reconcile(previous)
        self.assertEqual(reconciled.known_relays[M1_UID], first.capabilities[M1_UID])
        self.assertIsNone(reconciled.command_binding(M1_UID))
        for uid in (UID, M2_UID):
            self.assertEqual(result.capabilities[uid], first.capabilities[uid])
            self.assertEqual(
                result.observation_times[uid], first.observation_times[uid]
            )
        # Positive registry evidence is not a new live mode observation.
        self.values["Modul1_Vorhanden"] = (193, 1)
        pending = replace(
            reconciled,
            module_flag_times={
                slot: stamp
                for slot, stamp in reconciled.module_flag_times.items()
                if slot != "M1"
            },
        )
        renewed = self.api.discover(data, previous=pending, scope=scope)
        self.assertNotIn(M1_UID, renewed.capabilities)
        self.assertIsNone(renewed.command_binding(M1_UID))
        fresh = self.api.discover(data)
        self.assertEqual(fresh.capabilities[M1_UID], first.capabilities[M1_UID])
        # Combined discovery with a missing physical route still observes
        # exact negative controller registration. Preserve that withdrawal
        # when a later inconclusive read no longer reports the zero.
        self.values["Modul1_Vorhanden"] = (193, 0)
        missing = {**telemetry(), **module(2)}
        combined = self.api.discover(
            missing,
            previous=previous,
            scope=parameters.RefreshScope(
                relays=True, rotate_inventory=True, routine=True
            ),
        ).reconcile(previous)
        self.assertEqual(combined.group_status["M1"], "not_registered_or_present")
        self.assertEqual(combined.module_flags["M1"]["Modul1_Vorhanden"].value, 0)
        self.assertIsNone(combined.command_binding(M1_UID))
        self.assertIn(M1_UID, combined.unverified_bindings)
        uncertain = replace(combined, module_flags={}, module_flag_times={}).reconcile(
            combined
        )
        self.assertIsNone(uncertain.command_binding(M1_UID))

        # A missing route is not proof of removal, but the exact controller
        # registry can settle it in the already admitted recovery grant.
        recovery = parameters.RefreshScope(recovery_relays=frozenset({M1_UID}))
        before = self.api.transport_health()["sessions"]
        removed = self.api.discover(missing, previous=first, scope=recovery).reconcile(
            first
        )
        self.assertEqual(self.api.transport_health()["sessions"], before + 1)
        self.assertEqual(removed.group_status["M1"], "not_registered_or_present")
        self.assertEqual(removed.module_flags["M1"]["Modul1_Vorhanden"].value, 0)
        self.assertIsNone(removed.command_binding(M1_UID))
        self.assertEqual(
            removed.last_observation(M1_UID), first.last_observation(M1_UID)
        )
        self.assertEqual(removed.capabilities[UID], first.capabilities[UID])
        self.assertEqual(removed.capabilities[M2_UID], first.capabilities[M2_UID])
        self.values["Modul1_Vorhanden"] = (193, 1)
        unresolved = self.api.discover(
            missing, previous=first, scope=recovery
        ).reconcile(first)
        self.assertEqual(unresolved.group_status["M1"], "not_observed_or_ambiguous")
        self.assertNotIn(M1_UID, unresolved.capabilities)
        self.assertEqual(unresolved.module_flags["M1"]["Modul1_Vorhanden"].value, 1)
        self.session.write_verified.assert_not_called()

    def test_native_output_speed_read_applicability_does_not_require_editor(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.CATALOG_SOURCES[0]
        profile = replace(parameters.PROFILES[0], settings=())
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "gateway")
        for root, base in (("Relais_Regler_R1", 1971), ("Ausgang_Regler_A1", 2602)):
            speed = base + (4 if root.startswith("Ausgang_") else 2)
            fields = (
                (root + "_AktorFunktion", base, "Number", "volatile"),
                (root + "_ODrehzahl", speed, "Boolean", "preferences"),
                (root + "_MinDrehzahl", speed + 1, "Number", "preferences"),
                (root + "_MaxDrehzahl", speed + 2, "Number", "preferences"),
            )
            vendor = catalogue.Catalog(
                source.digest,
                tuple(
                    catalogue.Definition(
                        name,
                        index,
                        storage,
                        kind,
                        {
                            "rpt_storage": storage,
                            "struct_ref": root,
                            "type_chain": [
                                f"{root.split('_', 1)[0]}_Vt{{0}}_{name.removeprefix(root + '_')}",
                                kind,
                            ],
                            "force_use": "true",
                            "menu_refs": [{"menu": root}],
                        },
                    )
                    for name, index, kind, storage in fields
                ),
                source,
            )

            def snapshot(value, root=root, speed=speed):
                return parameters.RelayDiscovery(
                    profile,
                    {},
                    {},
                    controller=controller,
                    changeset=profile.configuration_changeset,
                    selector_hints={}
                    if value is None
                    else {
                        root + "_ODrehzahl": parameters.ParameterObservation(
                            speed, value, "read"
                        ),
                    },
                )

            for field in ("MinDrehzahl", "MaxDrehzahl"):
                definition = vendor.by_name[root + "_" + field]
                for value, expected in (
                    (1, "applicable"),
                    (0, "inactive"),
                    (None, "not_confirmed"),
                    (3, "not_confirmed"),
                ):
                    self.assertEqual(
                        snapshot(value).native_preference_applicability(
                            vendor, definition, ()
                        ),
                        expected,
                    )

    def test_switch_state_uses_exact_registry_and_renews_after_mode_change(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.CATALOG_SOURCES[0]
        profile = parameters.PROFILES[0]
        root = "Sensor_Modul1_S3"
        switch = "SensorSchalter_Modul1_S3"
        type_name, state, invert = (
            root + "_Type",
            switch + "_Wert",
            switch + "_Invertiert",
        )
        menu = "EingaengeAusgaenge_Eingaenge_Modul1_S3"

        def definition(name, index, kind, owner, storage="preferences", **metadata):
            return catalogue.Definition(
                name,
                index,
                storage,
                kind,
                {
                    "rpt_storage": storage,
                    "struct_ref": owner,
                    "type_chain": [kind],
                    **metadata,
                },
            )

        definitions = (
            definition(
                type_name,
                956,
                "Sensor_Vt{0}_Type",
                root,
                value_text=[
                    {"id": label}
                    for label in (
                        "kein",
                        "KTY",
                        "Pt500",
                        "Pt1000",
                        "BAS",
                        "RTA",
                        "Schalter",
                        "Impuls",
                        "FW7",
                    )
                ],
            ),
            definition(
                root + "_Wert_C",
                954,
                "TemperatureCelsiusSensor",
                root,
                "volatile",
                compound_ref=root + "_Wert",
                storeFactor="0.1",
            ),
            definition(invert, 1436, "Boolean", switch, menu_refs=[{"menu": menu}]),
            definition(state, 1435, "State", switch, "volatile"),
        )
        vendor = catalogue.Catalog(source.digest, definitions, source)
        layout = profile.native_input_registry(vendor)
        self.assertEqual(layout[state][:3], ("M1/S3", 1435, ("M1", "input/S3")))
        self.assertEqual(layout[state][4], {})
        for wrong in (
            replace(definitions[-1], index=1434),
            replace(
                definitions[-1],
                metadata={**definitions[-1].metadata, "type_chain": ["Number"]},
            ),
            replace(definitions[2], index=1440),
        ):
            malformed = catalogue.Catalog(
                source.digest,
                tuple(wrong if d.name == wrong.name else d for d in definitions),
                source,
            )
            self.assertNotIn(state, profile.native_input_registry(malformed))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({type_name: (956, 6), state: (1435, 1)})
        hardware = parameters.read_hardware_registry(
            self.session,
            profile,
            profile.configuration_changeset,
            vendor,
        )
        self.assertEqual(hardware["input_roles"][state][0].value, 1)
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "gateway")
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            **hardware,
        )
        # Exercise a mode-only turn: the previously read state must be
        # retained as historical, not reinterpreted for the new mode.
        snapshot = replace(
            snapshot,
            input_roles={
                state: snapshot.input_roles[state],
            },
            input_cursor=0,
        )
        self.values[type_name] = (956, 3)
        changed = parameters.read_hardware_registry(
            self.session,
            profile,
            profile.configuration_changeset,
            vendor,
            snapshot,
        )
        self.assertIn(("input", state), changed["cached_hardware"])
        self.assertEqual(changed["input_roles"][state][0].value, 1)
        self.session.write_verified.assert_not_called()

    def test_native_switch_logical_state_requires_exact_current_input_owner(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.CATALOG_SOURCES[0]
        profile = parameters.PROFILES[0]
        controller = parameters.DeviceIdentity(
            0, profile.address, "Controller", "gateway"
        )
        group = next(group for group in profile.groups if group.key == "M1")
        module = parameters.DeviceIdentity(0, group.address, "Module", "gateway")
        root = "Sensor_Modul1_S3"
        switch = "SensorSchalter_Modul1_S3"
        selector, state = root + "_Type", switch + "_Wert"
        definitions = (
            catalogue.Definition(
                selector,
                956,
                "preferences",
                "SensorType",
                {
                    "type_chain": ["Sensor_Vt{0}_Type"],
                    "rpt_storage": "preferences",
                    "struct_ref": root,
                    "value_text": [
                        {"id": label}
                        for label in (
                            "kein",
                            "KTY",
                            "Pt500",
                            "Pt1000",
                            "BAS",
                            "RTA",
                            "Schalter",
                            "Impuls",
                            "FW7",
                        )
                    ],
                },
            ),
            catalogue.Definition(
                root + "_Wert_C",
                954,
                "volatile",
                "TemperatureCelsiusSensor",
                {
                    "type_chain": ["TemperatureCelsiusSensor"],
                    "rpt_storage": "volatile",
                    "struct_ref": root,
                    "compound_ref": root + "_Wert",
                    "storeFactor": "0.1",
                },
            ),
            catalogue.Definition(
                switch + "_Invertiert",
                1436,
                "preferences",
                "Boolean",
                {
                    "type_chain": ["Boolean"],
                    "rpt_storage": "preferences",
                    "struct_ref": switch,
                    "menu_refs": [{"menu": "EingaengeAusgaenge_Eingaenge_Modul1_S3"}],
                },
            ),
            catalogue.Definition(
                state,
                1435,
                "volatile",
                "State",
                {
                    "type_chain": ["SensorSchalterWert", "State"],
                    "rpt_storage": "volatile",
                    "struct_ref": switch,
                    "value_text": [{"label": "Aus"}, {"label": "Ein"}],
                },
            ),
        )
        vendor = catalogue.Catalog(source.digest, definitions, source)
        layout = profile.native_input_registry(vendor)
        self.assertEqual(layout[state][4], {0: "Aus", 1: "Ein"})
        stamp = datetime.now(UTC)
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            input_catalog_status="catalog_verified",
            input_catalog_digest=vendor.digest,
            input_layout=layout,
            input_roles={
                selector: (parameters.ParameterObservation(956, 6, "read"), stamp),
                state: (parameters.ParameterObservation(1435, 1, "read"), stamp),
            },
        )

        def value(current=snapshot, inventory=(controller, module)):
            return current.native_switch_observations(vendor, inventory)[state]

        self.assertIs(value()["value"], True)
        self.assertEqual(value()["port"], "input/S3")
        self.assertTrue(value()["source_observed"])
        for raw, expected, status in (
            (0, False, "read"),
            (1, True, "read"),
            (2, None, "invalid_value"),
        ):
            current = replace(
                snapshot,
                input_roles={
                    **snapshot.input_roles,
                    state: (parameters.ParameterObservation(1435, raw, "read"), stamp),
                },
            )
            self.assertIs(value(current)["value"], expected)
            self.assertEqual(value(current)["status"], status)
        for mode, status in ((3, "inactive"), (9, "not_confirmed")):
            current = replace(
                snapshot,
                input_roles={
                    **snapshot.input_roles,
                    selector: (
                        parameters.ParameterObservation(956, mode, "read"),
                        stamp,
                    ),
                },
            )
            self.assertIsNone(value(current)["value"])
            self.assertEqual(value(current)["status"], status)
        for current in (
            replace(snapshot, cached_hardware=frozenset({("input", state)})),
            replace(snapshot, cached_hardware=frozenset({("input", selector)})),
            replace(
                snapshot,
                input_roles={
                    **snapshot.input_roles,
                    state: (parameters.ParameterObservation(1434, 1, "read"), stamp),
                },
            ),
            replace(
                snapshot,
                input_roles={
                    **snapshot.input_roles,
                    state: (
                        parameters.ParameterObservation(1435, None, "refused"),
                        stamp,
                    ),
                },
            ),
        ):
            self.assertIsNone(value(current)["value"])
        self.assertIsNone(value(inventory=(controller,))["value"])
        self.assertFalse(
            replace(
                snapshot, input_catalog_digest="foreign"
            ).native_switch_observations(vendor, (controller, module))
        )
        wrong_enum = replace(
            vendor,
            definitions=(
                *definitions[:-1],
                replace(
                    definitions[-1],
                    metadata={
                        **definitions[-1].metadata,
                        "value_text": [{"label": "Ein"}, {"label": "Aus"}],
                    },
                ),
            ),
        )
        self.assertIsNone(
            snapshot.native_switch_observations(wrong_enum, (controller, module))[
                state
            ]["value"]
        )

    def test_native_input_registry_uses_catalogue_and_shared_read_budget(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.CATALOG_SOURCES[0]
        profile = parameters.PROFILES[0]

        def definition(name, index, storage, kind, **metadata):
            return catalogue.Definition(
                name,
                index,
                storage,
                kind,
                {
                    "rpt_storage": storage,
                    "struct_ref": name.rsplit("_", 1)[0],
                    "type_chain": (kind,),
                    **metadata,
                },
            )

        definitions = (
            definition(
                "Sensor_Regler_S1_Wert_C",
                225,
                "volatile",
                "TemperatureCelsiusSensor",
                struct_ref="Sensor_Regler_S1",
                compound_ref="Sensor_Regler_S1_Wert",
                storeFactor="0.1",
            ),
            definition(
                "Sensor_Regler_S1_Type", 227, "preferences", "Sensor_Vt{0}_Type"
            ),
            definition("Sensor_Virtuell_Hk1_Moeglich", 1697, "volatile", "Boolean"),
            definition("Sensor_Virtuell_Hk1_Status", 1698, "volatile", "WfX_Status"),
            definition(
                "Sensor_Virtuell_S1_Type", 1500, "preferences", "Sensor_Vt{0}_Type"
            ),
            definition(
                "Sensor_Modul3_S1_Type", 1125, "preferences", "Sensor_Vt{0}_Type"
            ),
        )
        catalog = catalogue.Catalog(source.digest, definitions, source)
        self.session.read.return_value = profile.configuration_changeset
        self.values.update(
            {
                "Sensor_Regler_S1_Type": (227, 3),
                "Sensor_Virtuell_Hk1_Moeglich": (1697, 2),
                "Sensor_Virtuell_Hk1_Status": (1699, 99),
            }
        )
        hardware = parameters.read_hardware_registry(
            self.session, profile, profile.configuration_changeset, catalog
        )
        self.assertEqual(hardware["input_catalog_status"], "catalog_verified")
        self.assertEqual(len(hardware["input_layout"]), 4)
        # Duplicate native scalar indices cannot establish a typed port or
        # role even when one name has otherwise correct catalogue metadata.
        collision = catalogue.Catalog(
            source.digest,
            (
                *definitions,
                definition("UnrelatedTemperature", 225, "volatile", "Number"),
                definition("UnrelatedType", 227, "preferences", "Number"),
            ),
            source,
        )
        collision_layout = profile.native_input_registry(collision)
        self.assertNotIn("Sensor_Regler_S1_Wert_C", collision_layout)
        self.assertNotIn("Sensor_Regler_S1_Type", collision_layout)
        self.assertIn("Sensor_Virtuell_Hk1_Status", collision_layout)
        self.assertEqual(len(hardware["input_roles"]), 3)
        self.assertEqual(len(hardware["output_roles"]), 3)
        self.assertEqual(
            hardware["input_layout"]["Sensor_Regler_S1_Wert_C"][2],
            ("controller", "input/S1"),
        )
        self.assertIsNone(hardware["input_layout"]["Sensor_Virtuell_Hk1_Status"][2])
        self.assertEqual(hardware["input_roles"]["Sensor_Regler_S1_Type"][0].value, 3)
        self.assertEqual(hardware["input_layout"]["Sensor_Regler_S1_Type"][4], {})
        self.assertEqual(
            hardware["input_roles"]["Sensor_Virtuell_Hk1_Moeglich"][0].status,
            "invalid_value",
        )
        self.assertEqual(
            hardware["input_roles"]["Sensor_Virtuell_Hk1_Status"][0].status,
            "layout_mismatch",
        )
        self.session.read_parameter_observations.assert_called_once()
        expected = self.session.read_parameter_observations.call_args.args[1]
        self.assertEqual(len(expected), 6)
        self.assertNotIn("Sensor_Regler_S1_Wert_C", expected)
        self.assertEqual(
            set(self.session.read_parameter_observations.call_args.kwargs["direct"]),
            {
                "Sensor_Regler_S1_Type",
                "Sensor_Virtuell_Hk1_Moeglich",
                "Sensor_Virtuell_Hk1_Status",
            },
        )
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "gateway")
        previous = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            **hardware,
        )
        name = "Sensor_Regler_S1_Type"
        stamp = datetime.now(UTC)
        stored = json.loads(
            json.dumps(previous.inventory_checkpoint(reconciled_at=stamp))
        )
        restored = parameters.RelayDiscovery.restore_inventory(
            stored, profile, controller, profile.configuration_changeset, catalog
        )
        self.assertEqual(restored.input_roles, {name: hardware["input_roles"][name]})
        self.assertIn(("input", name), restored.cached_hardware)
        self.assertEqual(restored.inventory_reconciled_at, stamp)
        stored["rotation"]["cursor"] = "foreign"
        rejected_rotation = parameters.RelayDiscovery.restore_inventory(
            stored, profile, controller, profile.configuration_changeset, catalog
        )
        self.assertIsNone(rejected_rotation.inventory_reconciled_at)
        self.assertEqual(rejected_rotation.input_roles, restored.input_roles)
        stored["hardware"]["catalog_digest"] = "foreign"
        rejected_archive = parameters.RelayDiscovery.restore_inventory(
            stored, profile, controller, profile.configuration_changeset, catalog
        )
        self.assertFalse(rejected_archive.input_roles)
        self.assertIsNone(rejected_archive.inventory_reconciled_at)
        lost = parameters.read_hardware_registry(
            self.session, profile, profile.configuration_changeset, None, previous
        )
        self.assertEqual(lost["input_catalog_status"], "catalog_unavailable")
        self.assertEqual(lost["input_roles"], hardware["input_roles"])
        self.assertIn(("input", name), lost["cached_hardware"])
        self.assertEqual(len(lost["output_roles"]), 9)
        incompatible = parameters.read_hardware_registry(
            self.session, profile, profile.configuration_changeset, object(), previous
        )
        self.assertEqual(incompatible["input_catalog_status"], "catalog_incompatible")
        self.assertIn(("input", name), incompatible["cached_hardware"])
        # A layout-only checkpoint still supplies the exact declarations
        # when the catalogue becomes available after initial discovery.
        layout_only = replace(
            restored,
            input_roles={},
            output_roles={},
            cached_hardware=frozenset(),
            inventory_reconciled_at=None,
        )
        empty = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
        )
        merged = empty.merge_restored_inventory(layout_only)
        self.assertEqual(merged.input_layout, restored.input_layout)
        self.assertEqual(merged.input_catalog_digest, restored.input_catalog_digest)
        self.assertFalse(merged.input_roles)
        self.assertFalse(merged.capabilities)
        self.assertTrue(merged.hardware_pending)
        rejected = parameters.read_hardware_registry(
            self.session, profile, 12345, catalog, previous
        )
        self.assertFalse(rejected["input_roles"])
        self.assertFalse(rejected["input_layout"])
        self.session.write_verified.assert_not_called()

    def test_exact_native_module_registry_is_independent_of_physical_sources(self):
        self.session.read.return_value = 0x2734DABC
        self.values.update(
            {
                "Modul1_Aktiviert": (191, 1),
                "Modul1_Vorhanden": (193, 0),
                "Modul3_Aktiviert": (203, 1),
                "Modul3_Vorhanden": (205, 0),
                "Modul4_Aktiviert": (209, 2),
                "Modul5_Aktiviert": (214, 1),
            }
        )
        snapshot = self.api.discover(telemetry())
        self.assertEqual(set(snapshot.module_flags), {"M1", "M2", "M3", "M4", "M5"})
        self.assertEqual(set(snapshot.capabilities), {UID})
        # The exact negative controller registration settles the relay group
        # even without a physical route; registry-only slots stay independent.
        self.assertEqual(snapshot.group_status["M1"], "not_registered_or_present")
        self.assertIsNone(snapshot.command_binding(M1_UID))
        self.assertNotIn("M3", snapshot.group_status)
        flags = snapshot.module_flags
        self.assertEqual(flags["M1"]["Modul1_Vorhanden"].value, 0)
        self.assertEqual(flags["M3"]["Modul3_Aktiviert"].value, 1)
        self.assertEqual(flags["M3"]["Modul3_Vorhanden"].value, 0)
        self.assertEqual(flags["M4"]["Modul4_Aktiviert"].status, "invalid_value")
        self.assertEqual(flags["M5"]["Modul5_Aktiviert"].status, "layout_mismatch")
        self.assertEqual(flags["M5"]["Modul5_Vorhanden"].status, "not_resolved")
        self.assertEqual(set(snapshot.module_flag_times), set(flags))
        stored = json.loads(json.dumps(snapshot.inventory_checkpoint()))
        historical = parameters.RelayDiscovery.restore_inventory(
            stored, snapshot.profile, snapshot.controller, snapshot.changeset, None
        )
        self.assertEqual(
            historical.retained_module_flags["M3"],
            (flags["M3"], snapshot.module_flag_times["M3"]),
        )
        self.assertNotIn("M4", historical.retained_module_flags)
        self.assertNotIn("M5", historical.retained_module_flags)
        self.assertFalse(historical.module_flags)
        self.assertFalse(historical.module_flag_times)
        self.assertFalse(historical.capabilities)
        self.assertIn("M3", historical.pending_module_registry)
        self.assertEqual(
            historical.inventory_checkpoint()["hardware"]["modules"]["M3"],
            stored["hardware"]["modules"]["M3"],
        )
        renewed = snapshot.reconcile(historical)
        self.assertNotIn("M3", renewed.retained_module_flags)
        self.assertEqual(renewed.module_flags["M3"], flags["M3"])
        stored["hardware"]["modules"]["M3"]["Modul3_Aktiviert"][0] += 1
        invalid = parameters.RelayDiscovery.restore_inventory(
            stored, snapshot.profile, snapshot.controller, snapshot.changeset, None
        )
        self.assertNotIn("Modul3_Aktiviert", invalid.retained_module_flags["M3"][0])
        self.assertIn("M3", invalid.pending_module_registry)
        # A missing slot on a later partial turn retains positive evidence
        # only. A refused or invalid former read cannot count as coverage.
        partial = replace(snapshot, module_flags={}, module_flag_times={})
        retained = partial.reconcile(snapshot)
        self.assertEqual(
            retained.retained_module_flags["M3"],
            historical.retained_module_flags["M3"],
        )
        self.assertNotIn("M4", retained.retained_module_flags)
        self.assertNotIn("M5", retained.retained_module_flags)
        self.assertIn("M3", retained.pending_module_registry)
        self.session.read.return_value = 12345
        other = self.api.discover(telemetry())
        self.assertFalse(other.module_flags)
        self.assertFalse(other.module_flag_times)
        self.session.write_verified.assert_not_called()

    def test_main_heating_activity_and_native_manual(self):
        for slot in range(1, 8):
            root = f"Heizung_Heizkreis{slot}"
            setting = next(
                s
                for s in bx_plus.BX_PLUS_ACTIVITY_SETTINGS
                if s.name == root + "_Aktiviert_Modus"
            )
            values = {
                root + "_Type": 1,
                setting.name: 0,
                root + "_Relais1_Nr": 3,
                root + "_Relais2_Nr": 4,
                root + "_Relais3_Nr": 5,
                root + "_Sensor1_Nr": 2,
                root + "_Sensor2_Nr": 3,
                root + "_System": 0,
                root + "_Heizsystem": 1,
                root + "_OSchaltuhr": 0,
            }
            self.assertTrue(setting.accepts(values, 1))
            self.assertFalse(setting.accepts(values, 2))
            values[root + "_Aktiviert_SensorSchalter_Nr"] = 6
            self.assertTrue(setting.accepts(values, 2))
            values[root + "_Relais3_Nr"] = 4
            self.assertFalse(setting.accepts(values, 1))
            self.assertTrue(setting.accepts(values, 0))
        settings = bx_plus.BX_PLUS_REMAINING_OPERATING_SETTINGS
        for slot in range(1, 5):
            root = f"Ausgang_Regler_A{slot}"
            setting = next(s for s in settings if s.name == root + "_Handbetrieb")
            values = {
                setting.name: 2,
                root + "_AktorFunktion": 7,
                root + "_ODrehzahl": 0,
            }
            self.assertFalse(setting.save)
            self.assertTrue(setting.accepts(values, 0))
            self.assertFalse(setting.accepts(values, 1))
            values.update(
                {
                    root + "_ODrehzahl": 1,
                    root + "_MinDrehzahl": 30,
                    root + "_MaxDrehzahl": 100,
                }
            )
            self.assertTrue(setting.accepts(values, 1))
            self.assertTrue(setting.accepts(values, 3))
            values[root + "_AktorFunktion"] = 1
            self.assertFalse(setting.accepts(values, 4))
        root = "Heizung_RelaisPumpe1"
        setting = next(s for s in settings if s.name == root + "_Handbetrieb")
        values = {
            setting.name: 2,
            root + "_Type": 2,
            root + "_Aktiviert_Modus": 1,
            root + "_Relais1_Nr": 1,
            root + "_Relais1_Funktion": 7,
            "Aktor1_Funktion": 7,
            "Aktor1_RelaisNr": 1,
            "Aktor1_AusgangNr": 0,
            "Relais_Regler_R1_AktorFunktion": 7,
        }
        self.assertTrue(setting.accepts(values, 4))
        self.assertFalse(setting.accepts(values, 1))
        values["Relais_Regler_R1_AktorFunktion"] = 8
        self.assertFalse(setting.accepts(values, 4))

    def test_native_analog_manual_uses_volatile_writer(self):
        root = "Ausgang_Regler_A1"
        name = root + "_Handbetrieb"
        role = root + "_AktorFunktion"
        self.session.read.return_value = 0x2734DABC
        self.values.update({role: (2602, 7), name: (2612, 2)})
        hints = {role: parameters.ParameterObservation(2602, 7, "read")}
        cap = next(
            cap
            for cap in self.api.discover(telemetry(), hints).configuration.values()
            if cap.setting.name == name
        )

        def write(address, index, value, changeset, *, save):
            self.assertEqual((index, value, save), (2612, 4, False))
            self.values[name] = (index, value)
            return value

        self.session.write_verified.side_effect = write
        cap = self.api.set_configuration(telemetry(), cap, "On")
        self.assertEqual(cap.value, "On")
        self.api.set_configuration(telemetry(), cap, "On")
        self.values[role] = (2602, 1)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, "Off")
        self.session.write_verified.assert_called_once()

    def test_cooling_priority_bounds(self):
        RelativeConstraint = parameters_configuration.RelativeConstraint

        values = {"Solar_SystemId": 20201}
        self.assertTrue(
            RelativeConstraint(
                "Solar_SystemId", 3416, "solar_cooling_priority"
            ).matches(0, values)
        )
        self.assertFalse(
            RelativeConstraint(
                "Solar_SystemId", 3416, "solar_cooling_priority"
            ).matches(5, values)
        )
        self.assertFalse(
            RelativeConstraint("Solar_SystemId", 3416, "solar_store_priority").matches(
                0, values
            )
        )

    def test_solar_store_activation_validates_companions(self):
        setting = next(
            s
            for s in bx_plus.BX_PLUS_ACTIVITY_SETTINGS
            if s.name == "Solar_Sp1_Aktiviert_Modus"
        )
        values = {
            "Solar_SystemId": 20201,
            "Solar_Kol1_Sensor1_Nr": 1,
            "Solar_Relais1_Nr": 1,
            "Solar_Sp1_Sensor1_Nr": 2,
            "Solar_Sp1_Aktiviert_Modus": 0,
            "TemperatureHysteresisSelector": 0,
            "Solar_Sp1_tMin": 30,
            "Solar_Sp1_MinDrehzahl": 30,
        }
        for suffix, alias, raw in (
            ("dTein", "_K", 60),
            ("dTaus", "_K", 40),
            ("dTsoll", "_K", 100),
            ("Tsoll", "_C", 500),
            ("Tmax", "_C", 800),
            ("Hmax", "_K", 20),
            ("Anstieg", "_K", 20),
        ):
            values["Solar_Sp1_" + suffix] = raw
            values["Solar_Sp1_" + suffix + alias] = raw
        self.assertTrue(setting.accepts(values, 1))
        self.assertFalse(setting.accepts(values, 2))
        values["Solar_Sp1_Aktiviert_SensorSchalter_Nr"] = 3
        self.assertTrue(setting.accepts(values, 2))
        values["Solar_Sp1_Tmax"] = values["Solar_Sp1_Tmax_C"] = 400
        self.assertFalse(setting.accepts(values, 1))
        self.assertTrue(setting.accepts(values, 0))

    def test_collector_cooling_margin(self):
        setting = next(
            s
            for s in bx_plus.BX_PLUS_REMAINING_OPERATING_SETTINGS
            if s.name == "Solar_Urlaubsfunktion_Kuehlung"
        )
        values = {
            "Solar_SystemId": 20201,
            "Solar_Kol1_Sensor1_Nr": 1,
            "Solar_Relais1_Nr": 1,
            "Solar_Sp1_Sensor1_Nr": 2,
            "Solar_Urlaubsfunktion_Vorrang1": 1,
            "Solar_Urlaubsfunktion_Vorrang2": 0,
            "Solar_Urlaubsfunktion_Speicherkuehlung_Aktiviert": 0,
            "TemperatureHysteresisSelector": 0,
            "Solar_Kol1_Tnot": 1300,
            "Solar_Kol1_Tnot_C": 1300,
            "Solar_Urlaubsfunktion_Kollektorkuehlung_TKolMax": 1200,
            "Solar_Urlaubsfunktion_Kollektorkuehlung_TKolMax_C": 1200,
        }
        self.assertTrue(setting.accepts(values, 2))
        values["Solar_Urlaubsfunktion_Kollektorkuehlung_TKolMax"] = 1210
        values["Solar_Urlaubsfunktion_Kollektorkuehlung_TKolMax_C"] = 1210
        self.assertFalse(setting.accepts(values, 2))
        self.assertTrue(setting.accepts(values, 0))

    def test_function_selection_refresh_preserves_complete_assignment_context(self):
        c = parameters_configuration
        for heating in (False, True):
            with self.subTest(heating=heating):
                reference = c.FunctionSelection("Mask", 300, heating=heating)
                active_root, active_base = reference.slots[1]
                inactive_root, inactive_base = reference.slots[0]
                first = c.Setting(
                    "A_Selection",
                    100,
                    "Selection",
                    "switch",
                    True,
                    dependencies=(reference,),
                )
                # Independently needed details must remain available.
                sibling = c.Setting(
                    "B_Sibling",
                    200,
                    "Sibling",
                    "switch",
                    True,
                    dependencies=(
                        c.Dependency(inactive_root + "_Nr", inactive_base + 1, (1,)),
                    ),
                )
                profile = replace(parameters.PROFILES[0], settings=(first, sibling))
                self.session.read.return_value = profile.configuration_changeset
                self.values.update(
                    {name: (index, 0) for name, index in reference.expected.items()}
                )
                self.values.update(
                    {
                        "Mask": (300, 2),
                        first.name: (100, 0),
                        sibling.name: (200, 1),
                        active_root + "_Type": (active_base, 1 if heating else 6),
                        active_root + "_Nr": (active_base + 1, 2),
                        inactive_root + "_Nr": (inactive_base + 1, 1),
                    }
                )
                if heating:
                    self.values.update(
                        {
                            active_root + "_System": (active_base + 13, 0),
                            active_root + "_Sensor1_Nr": (active_base + 112, 1),
                            active_root + "_Relais1_Nr": (active_base + 80, 2),
                        }
                    )
                inventory = parameters.device_inventory(telemetry())
                controller = parameters.find_device(inventory, profile.address)

                def read(profile, settings, controller, inventory, reasons=None):
                    self.session.read_parameter_observations.reset_mock()
                    result = parameters._read_settings(
                        self.session,
                        profile,
                        profile.configuration_changeset,
                        settings,
                        controller,
                        inventory,
                        reasons=reasons,
                    )
                    names = [
                        name
                        for call in self.session.read_parameter_observations.call_args_list
                        for name in call.args[1]
                    ]
                    return result, names

                args = (profile, (first, sibling), controller, inventory)
                complete, full_names = read(*args)
                observed, selected_names = read(*args, reasons={})
                self.assertEqual(
                    [
                        call.kwargs.get("schema")
                        for call in self.session.read_parameter_observations.call_args_list
                    ],
                    [profile.schema_index],
                )
                self.assertEqual(observed, complete)
                self.assertEqual(len(observed), 2)
                expected_names = first.expected.keys() | sibling.expected.keys()
                self.assertEqual(set(selected_names), expected_names)
                self.assertEqual(len(selected_names), len(expected_names))
                self.assertEqual(selected_names, full_names)
                self.assertTrue(set(reference.expected) <= set(selected_names))
                capability = next(
                    cap for cap in observed.values() if cap.setting == first
                )
                self.assertEqual(
                    dict(capability.reference_context)[inactive_root + "_Nr"], 1
                )
                with patch.object(parameters, "PROFILES", (profile,)):
                    # Full action path sees the same complete assignment context.
                    self.api.set_configuration(telemetry(), capability, False)
                    self.session.write_verified.assert_not_called()
                    # Even a nonmatching slot is part of the original context.
                    detail = inactive_root + "_Nr"
                    original_detail = self.values[detail]
                    self.values[detail] = (inactive_base + 1, 2)
                    self.assertTrue(
                        reference.matches(
                            {name: raw for name, (_, raw) in self.values.items()}
                        )
                    )
                    with self.assertRaises(parameters.VBusError):
                        self.api.set_configuration(telemetry(), capability, True)
                    self.session.write_verified.assert_not_called()
                    self.values[detail] = original_detail
                    # A still-valid but changed native assignment must reject
                    # the stale context before any write.
                    if heating:
                        changed_name = active_root + "_Sensor1_Nr"
                        changed_value = (active_base + 112, 2)
                    else:
                        changed_root, changed_base = reference.slots[-1]
                        changed_name = changed_root + "_Type"
                        changed_value = (changed_base, 6)
                        changed_detail = changed_root + "_Nr"
                        original_changed_detail = self.values[changed_detail]
                        self.values[changed_detail] = (changed_base + 1, 3)
                    original = self.values[changed_name]
                    self.values[changed_name] = changed_value
                    self.assertTrue(
                        reference.matches(
                            {name: raw for name, (_, raw) in self.values.items()}
                        )
                    )
                    with self.assertRaises(parameters.VBusError):
                        self.api.set_configuration(telemetry(), capability, True)
                    self.session.write_verified.assert_not_called()
                    self.values[changed_name] = original
                    if not heating:
                        self.values[changed_detail] = original_changed_detail

                    def write(address, index, value, changeset, *, save):
                        self.assertTrue(save)
                        self.values["A_Selection"] = (index, value)
                        return value

                    self.session.write_verified.side_effect = write
                    try:
                        verified = self.api.set_configuration(
                            telemetry(), capability, True
                        )
                        self.assertEqual(verified.raw, 1)
                        self.assertEqual(
                            verified.reference_context, capability.reference_context
                        )
                        self.session.write_verified.assert_called_once()
                    finally:
                        self.session.write_verified.reset_mock(side_effect=True)
                # Unknown Type is not positive installation or assignment proof.
                del self.values[reference.slots[-1][0] + "_Type"]
                missing, missing_names = read(*args, reasons={})
                self.assertEqual(
                    {cap.setting.name for cap in missing.values()}, {sibling.name}
                )
                self.assertTrue(set(reference.expected) <= set(missing_names))

    def test_function_selection_uses_native_number_not_slot(self):
        c = parameters_configuration
        solid = c.FunctionSelection("mask", 1)
        values = {root + "_Type": 0 for root, _ in solid.slots}
        values.update({"mask": 2, "Anlage_Wf12_Type": 6, "Anlage_Wf12_Nr": 2})
        self.assertTrue(solid.matches(values))
        self.assertFalse(solid.matches({**values, "mask": 1 << 11}))
        self.assertFalse(
            solid.matches({**values, "Anlage_Wf1_Type": 6, "Anlage_Wf1_Nr": 2})
        )
        self.assertFalse(solid.matches({**values, "Anlage_Wf4_Type": None}))
        self.assertFalse(solid.matches({**values, "mask": 0}))
        internal = c.FunctionSelection("mask", 1, heating=True)
        values = {root + "_Type": 0 for root, _ in internal.slots}
        values.update(
            {
                "mask": 2,
                "Heizung_Heizkreis2_Type": 1,
                "Heizung_Heizkreis2_Nr": 2,
                "Heizung_Heizkreis2_System": 0,
                "Heizung_Heizkreis2_Sensor1_Nr": 1,
                "Heizung_Heizkreis2_Relais1_Nr": 2,
            }
        )
        self.assertTrue(internal.matches(values))
        self.assertFalse(internal.matches({**values, "Heizung_Heizkreis2_Nr": 1}))
        self.assertFalse(
            internal.matches({**values, "Heizung_Heizkreis2_Relais1_Nr": 0})
        )

    def test_native_flow_predicate_thresholds(self):
        settings = [
            s
            for s in bx_plus.BX_PLUS_COORDINATION_OPTIONS
            if "_Funktionsblock_Volumenstrom" in s.name
        ]
        self.assertEqual(len(settings), 64)
        for slot in range(1, 17):
            root = f"Anlage_Wf{slot}"
            prefix = root + "_Funktionsblock"
            for selector, alias in ((0, "_LpMin"), (1, "_GpMin")):
                pair = [
                    s
                    for s in settings
                    if s.name.startswith(prefix)
                    and s.compound_mirrors[0][2].endswith(alias)
                ]
                self.assertEqual(len(pair), 2)
                values = {
                    root + "_Type": 9,
                    root + "_Aktiviert_Modus": 1,
                    root + "_SensorVolumenstrom1_Nr": 1,
                    root + "_Relais1_Nr": 2,
                    prefix + "_OVolumenstrom": 1,
                    "FlowSelector": selector,
                    prefix + "_VolumenstromEin": 80,
                    prefix + "_VolumenstromEin" + alias: 80,
                    prefix + "_VolumenstromAus": 75,
                    prefix + "_VolumenstromAus" + alias: 75,
                }
                on = next(s for s in pair if s.name.endswith("Ein"))
                off = next(s for s in pair if s.name.endswith("Aus"))
                self.assertTrue(on.accepts(values, 76))
                self.assertFalse(on.accepts(values, 75))
                self.assertTrue(off.accepts(values, 79))
                self.assertFalse(off.accepts(values, 80))
                self.assertFalse(
                    on.accepts({**values, prefix + "_OVolumenstrom": 0}, 81)
                )
                self.assertFalse(
                    on.accepts({**values, "FlowSelector": 1 - selector}, 81)
                )
                self.assertFalse(
                    on.accepts({**values, prefix + "_VolumenstromAus" + alias: 74}, 81)
                )

    def test_solid_fuel_interlock_all_slots(self):
        switches = [
            s
            for s in bx_plus.BX_PLUS_COORDINATION_OPTIONS
            if s.name.endswith("_OFeststoffkesselAus")
        ]
        self.assertEqual(len(switches), 23)
        for setting in switches:
            root = setting.name.removesuffix("_OFeststoffkesselAus")
            selection = next(setting.function_selections())
            values = {name: 0 for name in selection.expected}
            values.update(
                {selection.name: 2, "Anlage_Wf12_Type": 6, "Anlage_Wf12_Nr": 2}
            )
            values[setting.installed_by.name] = setting.installed_by.allowed[0]
            values[setting.name] = 0
            if "_Nachheizung" in root:
                circuit = root.removesuffix("_Nachheizung")
                values.update(
                    {
                        circuit + "_Aktiviert_Modus": 1,
                        circuit + "_System": 0,
                        circuit + "_ONachheizung": 1,
                        root + "_Aktiviert_Modus": 1,
                        root + "_Modus": 2,
                        circuit + "_Relais6_Nr": 1,
                    }
                )
            else:
                values.update(
                    {
                        root + "_Aktiviert_Modus": 1,
                        root + "_NhRelais1_Nr": 1,
                        root + "_Sensor1_Nr": 1,
                        root + "_ThBwErwaermung_Modus": 0,
                    }
                )
            self.assertTrue(setting.accepts(values, 1), setting.name)
            self.assertFalse(setting.accepts({**values, selection.name: 1}, 1))
            self.assertTrue(setting.accepts({**values, selection.name: 1}, 0))

    def activate_modules(self):
        self.values.update(
            {
                "Modul1_Aktiviert": (191, 1),
                "Modul1_Vorhanden": (193, 1),
                M1_NAME: (2173, 2),
                M1_SPEED: (2169, 1),
                "Modul2_Aktiviert": (197, 1),
                "Modul2_Vorhanden": (199, 1),
                M2_NAME: (2299, 2),
                M2_SPEED: (2295, 0),
            }
        )

    def discover(self, data=None):
        return self.api.discover(telemetry() if data is None else data).capabilities

    def test_shared_activity_modes_use_installed_context_and_preserve_companions(self):
        config = parameters_configuration
        settings = bx_plus.BX_PLUS_ACTIVITY_SETTINGS
        root = "Anlage_Wf1"
        mode = root + "_Aktiviert_Modus"
        values = {
            root + "_Type": 2,
            mode: 0,
            root + "_Sensor1_Nr": 1,
            root + "_Relais1_Nr": 2,
            root + "_Relais2_Nr": 3,
            root + "_Mischer_dtIntervall": 5,
            root + "_Mischer_TZiel": 500,
            root + "_Mischer_TZiel_C": 500,
            "TemperatureHysteresisSelector": 0,
        }

        def contract(name, observed):
            (setting,) = [s for s in settings if s.name == name and s.accepts(observed)]
            return setting

        setting = contract(mode, values)
        self.assertTrue(setting.accepts(values, 0))
        self.assertTrue(setting.accepts(values, 1))
        self.assertFalse(setting.accepts(values, 2))
        values[root + "_Aktiviert_SensorSchalter_Nr"] = 4
        self.assertTrue(setting.accepts(values, 2))
        self.assertFalse(setting.accepts({**values, root + "_Relais2_Nr": 2}, 1))
        self.assertFalse(setting.accepts({**values, root + "_Mischer_TZiel_C": 510}, 1))
        self.assertTrue(setting.accepts({**values, root + "_Mischer_TZiel_C": 510}, 0))
        self.assertFalse(setting.accepts({**values, root + "_Type": 6}, 0))
        self.assertFalse(
            any(
                s.accepts({**values, root + "_Type": 6})
                for s in settings
                if s.name == mode
            )
        )

        root = "Anlage_Wf1"
        mode = root + "_Aktiviert_Modus"
        values = {
            root + "_Type": 3,
            mode: 0,
            root + "_Sensor1_Nr": 1,
            root + "_Sensor2_Nr": 2,
            root + "_Relais1_Nr": 3,
            root + "_OSchaltuhr": 1,
            root + "_SchaltuhrNr": 1,
            root + "_Boilerladung_TBoilerEin": 450,
            root + "_Boilerladung_TBoilerEin_C": 450,
            root + "_Boilerladung_TBoilerAus": 550,
            root + "_Boilerladung_TBoilerAus_C": 550,
            "TemperatureHysteresisSelector": 0,
        }
        setting = contract(mode, values)
        self.assertFalse(setting.accepts(values, 1))
        self.assertTrue(setting.accepts(values, 0))
        allocation, days = config.WeeklyProgram.layout(1)
        values.update(dict.fromkeys(allocation, 1))
        values.update(dict.fromkeys(days, bytes([255]) * 12))
        self.assertTrue(setting.accepts(values, 1))
        values[next(iter(days))] = b"bad"
        self.assertFalse(setting.accepts(values, 1))
        values[root + "_OSchaltuhr"] = 0
        self.assertTrue(setting.accepts(values, 1))

        root = "Wmz1"
        mode = root + "_Aktiviert_Modus"
        values = {
            root + "_Type": 2,
            mode: 1,
            root + "_Impulszaehler_Sensor1_Nr": 1,
        }
        setting = contract(mode, values)
        self.assertIsNone(setting.owner_address)
        self.assertTrue(setting.accepts(values, 0))
        self.assertTrue(setting.accepts({**values, mode: 0}, 1))
        self.assertFalse(setting.accepts(values, 2))
        values[root + "_Aktiviert_SensorSchalter_Nr"] = 3
        self.assertTrue(setting.accepts(values, 2))
        values[root + "_Type"] = 1
        values[root + "_OVolumenstromSensor"] = 1
        values[root + "_OBezugsrelais1"] = 0
        for sensor in range(1, 4):
            values[f"{root}_Sensor{sensor}_Nr"] = sensor
        setting = contract(mode, values)
        self.assertTrue(setting.accepts(values, 1))
        self.assertFalse(
            setting.accepts({**values, root + "_OVolumenstromSensor": 0}, 1)
        )

    def test_circulation_activity_validates_only_installed_variant(self):
        config = parameters_configuration
        for slot in range(1, 17):
            root = f"Heizung_Wf{slot}"
            prefix = root + "_Zirkulation"
            variant = prefix + "_Variante"
            mode = root + "_Aktiviert_Modus"
            switch = root + "_Aktiviert_SensorSchalter_Nr"
            thermal = {
                root + "_Sensor1_Nr": 1,
                "TemperatureHysteresisSelector": 0,
                prefix + "_TEin": 400,
                prefix + "_TEin_C": 400,
                prefix + "_TAus": 450,
                prefix + "_TAus_C": 450,
            }
            allocation, days = config.WeeklyProgram.layout(1)
            timer = {
                root + "_SchaltuhrNr": 1,
                **dict.fromkeys(allocation, 1),
                **dict.fromkeys(days, bytes([255]) * 12),
            }
            demand = {
                root + "_SensorSchalter1_Nr": 3,
                prefix + "_dtLaufzeit": 180,
                prefix + "_dtPausenzeit": 30,
                prefix + "_dtVerzoegerung": 0,
            }
            for value, required in enumerate(
                (thermal, timer, thermal | timer, demand, demand | timer)
            ):
                with self.subTest(slot=slot, variant=value):
                    values = {
                        root + "_Type": 4,
                        root + "_Relais1_Nr": 2,
                        mode: 0,
                        variant: value,
                        **required,
                    }
                    (setting,) = [
                        s
                        for s in bx_plus.BX_PLUS_ACTIVITY_SETTINGS
                        if s.name == mode and s.accepts(values)
                    ]
                    self.assertTrue(setting.accepts(values, 0))
                    self.assertTrue(setting.accepts(values, 1))
                    self.assertFalse(setting.accepts(values, 2))
                    self.assertTrue(setting.accepts({**values, switch: 4}, 2))
                    for name in required:
                        missing = dict(values)
                        del missing[name]
                        self.assertFalse(setting.accepts(missing, 1), name)
                        self.assertTrue(setting.accepts(missing, 0), name)
                    self.assertFalse(
                        setting.accepts({**values, root + "_Relais1_Nr": 0}, 1)
                    )
                    self.assertFalse(setting.accepts({**values, variant: 5}, 1))
                    if value in (1, 2, 4):
                        bad = {**values, next(iter(days)): b"bad"}
                        self.assertFalse(setting.accepts(bad, 1))
                    if value in (3, 4):
                        bad = {**values, prefix + "_dtLaufzeit": 181}
                        self.assertFalse(setting.accepts(bad, 1))

    def test_dedicated_solar_activity_checks_live_context_and_companions(self):
        base = {
            "Solar_SystemId": 20201,
            "Solar_Relais1_Nr": 1,
            "Solar_Kol1_Sensor1_Nr": 1,
            "Solar_Kol2_Sensor1_Nr": 2,
            "Solar_Sp1_Sensor1_Nr": 3,
            "Solar_Sp1_Aktiviert_Modus": 1,
            "TemperatureHysteresisSelector": 0,
        }
        for kind, count, suffixes in (
            (
                "Roehrenkollektor",
                3,
                {
                    "KollektorMaske": 3,
                    "tBeginn": 360,
                    "tEnde": 420,
                    "Laufzeit": 30,
                    "Pausezeit": 10,
                },
            ),
            (
                "Bypass",
                3,
                {
                    "KollektorMaske": 3,
                    "Sensor1_Nr": 4,
                    "Relais1_Nr": 2,
                    "Variante": 0,
                    "dTein": 60,
                    "dTein_K": 60,
                    "dTaus": 40,
                    "dTaus_K": 40,
                },
            ),
            (
                "CsBypass",
                1,
                {
                    "KollektorMaske": 3,
                    "SensorEinstrahlung_Nr": 5,
                    "Einstrahlung": 200,
                    "Verzoegerung": 120,
                },
            ),
            (
                "Zieltemperatur",
                1,
                {
                    "Sensor1_Nr": 4,
                    "Zieltemperatur": 650,
                    "Zieltemperatur_C": 650,
                    "Anstieg": 20,
                    "Anstieg_K": 20,
                },
            ),
        ):
            for slot in range(1, count + 1):
                with self.subTest(kind=kind, slot=slot):
                    root = f"Solar_Wf{slot}_{kind}"
                    mode = root + "_Aktiviert_Modus"
                    values = {
                        **base,
                        mode: 0,
                        **{root + "_" + key: val for key, val in suffixes.items()},
                    }
                    (setting,) = [
                        s for s in bx_plus.BX_PLUS_ACTIVITY_SETTINGS if s.name == mode
                    ]
                    self.assertTrue(setting.accepts(values, 0))
                    self.assertTrue(setting.accepts(values, 1))
                    self.assertFalse(setting.accepts(values, 2))
                    self.assertTrue(
                        setting.accepts(
                            {**values, root + "_Aktiviert_SensorSchalter_Nr": 6}, 2
                        )
                    )
                    self.assertFalse(
                        setting.accepts({**values, "Solar_SystemId": 1}, 1)
                    )
                    self.assertFalse(
                        setting.accepts({**values, "Solar_Relais1_Nr": 0}, 1)
                    )
                    for key in suffixes:
                        missing = dict(values)
                        del missing[root + "_" + key]
                        self.assertFalse(setting.accepts(missing, 1), key)
                    if "KollektorMaske" in suffixes:
                        self.assertFalse(
                            setting.accepts({**values, root + "_KollektorMaske": 4}, 1)
                        )
                        self.assertFalse(
                            setting.accepts({**values, "Solar_Kol2_Sensor1_Nr": 0}, 1)
                        )

    def test_native_actor_reference_controls_and_namespaces(self):
        for slot in range(1, 17):
            root = f"Anlage_Wf{slot}"
            actor = 71
            role = 19 | (slot << 8)
            common = {
                root + "_Aktiviert_Modus": 1,
                root + "_Relais1_Nr": actor,
                root + "_Relais1_Funktion": role,
                f"Aktor{actor}_Funktion": role,
                f"Aktor{actor}_RelaisNr": 2,
                f"Aktor{actor}_AusgangNr": 1,
                "Relais_Regler_R2_AktorFunktion": role,
                "Ausgang_Regler_A1_AktorFunktion": role,
                "Relais_Regler_R1_AktorFunktion": 2,
                "Ausgang_Regler_A2_AktorFunktion": 3,
            }
            prefix = root + "_Parallelrelais"
            for flag, duration in (
                ("ONachlauf", "dtNachlauf"),
                ("OVerzoegerung", "dtVerzoegerung"),
            ):
                setting = next(
                    s
                    for s in bx_plus.BX_PLUS_REFERENCE_SETTINGS
                    if s.name == prefix + "_" + flag
                )
                values = {
                    **common,
                    root + "_Type": 1,
                    root + "_Bezugsrelais1_Nr": 257,
                    setting.name: 0,
                    prefix + "_" + duration: 10,
                }
                self.assertTrue(setting.accepts(values, 1))
                for reference in (2, 258, 513, 768, 0, 71):
                    self.assertFalse(
                        setting.accepts(
                            {**values, root + "_Bezugsrelais1_Nr": reference}, 1
                        )
                    )
                self.assertTrue(
                    setting.accepts({**values, root + "_Bezugsrelais1_Nr": 514}, 1)
                )
                self.assertFalse(
                    setting.accepts({**values, prefix + "_" + duration: 31}, 1)
                )
                self.assertTrue(
                    setting.accepts({**values, prefix + "_" + duration: 31}, 0)
                )
                self.assertFalse(
                    setting.accepts({**values, f"Aktor{actor}_Funktion": 0}, 1)
                )
                self.assertFalse(
                    setting.accepts({**values, "Relais_Regler_R2_AktorFunktion": 3}, 1)
                )
                self.assertTrue(
                    setting.accepts({**values, root + "_Bezugsrelais1_Nr": 1}, 1)
                )
                module_values = {
                    **values,
                    root + "_Bezugsrelais1_Nr": 271,
                    "Relais_Modul1_R1_AktorFunktion": 2,
                    "Modul1_Aktiviert": 1,
                    "Modul1_Vorhanden": 1,
                }
                self.assertTrue(setting.accepts(module_values, 1))
                self.assertFalse(
                    setting.accepts({**module_values, "Modul1_Vorhanden": 0}, 1)
                )
            prefix = root + "_Funktionsblock"
            flag, mode = (
                next(
                    s
                    for s in bx_plus.BX_PLUS_REFERENCE_SETTINGS
                    if s.name == prefix + "_" + name
                )
                for name in ("OBezugsrelais", "Bezugsrelais_Modus")
            )
            values = {
                **common,
                root + "_Type": 9,
                flag.name: 0,
                mode.name: 0,
                **{f"{prefix}_Bezugsrelais{number}_Nr": 0 for number in range(1, 6)},
                prefix + "_Bezugsrelais1_Nr": 1,
                prefix + "_Bezugsrelais3_Nr": 514,
            }
            self.assertTrue(flag.accepts(values, 1))
            self.assertFalse(mode.accepts(values))
            values[flag.name] = 1
            for raw in range(4):
                self.assertTrue(mode.accepts(values, raw))
            self.assertFalse(mode.accepts(values, 4))
            self.assertFalse(
                mode.accepts({**values, prefix + "_Bezugsrelais2_Nr": 257}, 1)
            )
            self.assertFalse(
                mode.accepts({**values, prefix + "_Bezugsrelais2_Nr": 258}, 1)
            )
            missing = dict(values)
            del missing[prefix + "_Bezugsrelais5_Nr"]
            self.assertFalse(mode.accepts(missing, 1))

    def test_demand_minimum_runtime_option(self):
        for slot in range(1, 3):
            root = f"Heizung_RelaisAnforderung{slot}"
            setting = next(
                s
                for s in bx_plus.BX_PLUS_HEATING_OPERATING_SETTINGS
                if s.name == root + "_OMindestlaufzeit"
            )
            values = {
                root + "_Type": 1,
                root + "_Aktiviert_Modus": 1,
                root + "_ORelais1": 1,
                root + "_Relais1_Nr": 2,
                root + "_Mindestlaufzeit_tMin": 20,
                setting.name: 0,
            }
            self.assertTrue(setting.accepts(values, 1))
            self.assertFalse(
                setting.accepts({**values, root + "_Mindestlaufzeit_tMin": 21}, 1)
            )
            self.assertTrue(
                setting.accepts({**values, root + "_Mindestlaufzeit_tMin": 21}, 0)
            )
            values.update(
                {
                    root + "_ORelais1": 0,
                    root + "_OAusgang1": 1,
                    root + "_Ausgang1_Nr": 2,
                }
            )
            self.assertTrue(setting.accepts(values, 1))
            self.assertFalse(setting.accepts({**values, root + "_Ausgang1_Nr": 0}, 1))

    def test_arrangement_activity_reference_and_return_contexts(self):
        for slot in range(1, 17):
            root = f"Anlage_Wf{slot}"
            settings = {
                s.installed_by.allowed[0]: s
                for s in bx_plus.BX_PLUS_ACTIVITY_SETTINGS
                if s.name == root + "_Aktiviert_Modus"
            }
            base = {
                root + "_Aktiviert_Modus": 0,
                root + "_Relais1_Nr": 71,
                root + "_Relais2_Nr": 72,
                root + "_Sensor1_Nr": 1,
                root + "_Sensor2_Nr": 2,
                root + "_Sensor3_Nr": 3,
                "TemperatureHysteresisSelector": 0,
            }
            parallel = root + "_Parallelrelais"
            values = {
                **base,
                root + "_Type": 1,
                root + "_Relais1_Funktion": 275,
                root + "_Bezugsrelais1_Nr": 257,
                "Aktor71_Funktion": 275,
                "Aktor71_RelaisNr": 2,
                "Aktor71_AusgangNr": 0,
                "Relais_Regler_R2_AktorFunktion": 275,
                "Relais_Regler_R1_AktorFunktion": 2,
                parallel + "_ONachlauf": 0,
                parallel + "_OVerzoegerung": 1,
                parallel + "_dtVerzoegerung": 1,
            }
            setting = settings[1]
            self.assertTrue(setting.accepts(values, 1))
            self.assertFalse(
                setting.accepts({**values, root + "_Bezugsrelais1_Nr": 258}, 1)
            )
            self.assertFalse(
                setting.accepts({**values, parallel + "_dtVerzoegerung": 31}, 1)
            )
            self.assertFalse(setting.accepts(values, 2))
            self.assertTrue(
                setting.accepts({**values, root + "_Aktiviert_SensorSchalter_Nr": 4}, 2)
            )
            self.assertTrue(
                setting.accepts({**values, root + "_Bezugsrelais1_Nr": 0}, 0)
            )
            preheat = root + "_Ruecklaufanhebung"
            mixing = root + "_RLBeimischung"
            for unit, suffix, temp_suffix, high, low, target, maximum, summer in (
                (0, "_K", "_C", 40, 20, 0, 600, 200),
                (1, "_R", "_F", 80, 40, 0, 1400, 680),
            ):
                thermal = {
                    **base,
                    "TemperatureHysteresisSelector": unit,
                    root + "_Type": 8,
                    preheat + "_OSommerAus": 0,
                    preheat + "_dTEin": high,
                    preheat + "_dTEin" + suffix: high,
                    preheat + "_dTAus": low,
                    preheat + "_dTAus" + suffix: low,
                }
                setting = settings[8]
                self.assertTrue(setting.accepts(thermal, 1))
                self.assertFalse(
                    setting.accepts({**thermal, preheat + "_OSommerAus": 1}, 1)
                )
                thermal.update(
                    {
                        preheat + "_OSommerAus": 1,
                        preheat + "_TSommerAus": summer,
                        preheat + "_TSommerAus" + temp_suffix: summer,
                    }
                )
                self.assertTrue(setting.accepts(thermal, 1))
                self.assertFalse(
                    setting.accepts({**thermal, root + "_Sensor3_Nr": 0}, 1)
                )
                values = {
                    **base,
                    "TemperatureHysteresisSelector": unit,
                    root + "_Type": 11,
                    mixing + "_dTEin": high,
                    mixing + "_dTEin" + suffix: high,
                    mixing + "_dTAus": low,
                    mixing + "_dTAus" + suffix: low,
                    mixing + "_dTSoll": target,
                    mixing + "_dTSoll" + suffix: target,
                    mixing + "_TMax_Kesselruecklauf": maximum,
                    mixing + "_TMax_Kesselruecklauf" + temp_suffix: maximum,
                    mixing + "_Mischerstellzeit": 5,
                    mixing + "_Mischerlaufzeit": 120,
                    mixing + "_Justierzeit": 60,
                    mixing + "_OHeizkreisIntern": 0,
                }
                setting = settings[11]
                self.assertTrue(setting.accepts(values, 1))
                self.assertFalse(
                    setting.accepts({**values, root + "_Relais2_Nr": 71}, 1)
                )
                self.assertFalse(
                    setting.accepts({**values, mixing + "_Justierzeit": 61}, 1)
                )
                self.assertFalse(
                    setting.accepts({**values, mixing + "_OHeizkreisIntern": 1}, 1)
                )
                selection = next(setting.function_selections())
                values.update({name: 0 for name in selection.expected})
                values.update(
                    {
                        mixing + "_OHeizkreisIntern": 1,
                        selection.name: 2,
                        "Heizung_Heizkreis2_Type": 1,
                        "Heizung_Heizkreis2_Nr": 2,
                        "Heizung_Heizkreis2_System": 0,
                        "Heizung_Heizkreis2_Sensor1_Nr": 1,
                        "Heizung_Heizkreis2_Relais1_Nr": 2,
                    }
                )
                self.assertTrue(setting.accepts(values, 1))
                self.assertFalse(setting.accepts({**values, selection.name: 1}, 1))
                self.assertTrue(setting.accepts({**values, selection.name: 0}, 0))

    def test_actor_reference_readback_rejects_stale_assignment(self):
        self.session.read.return_value = 0x2734DABC
        root = "Anlage_Wf1"
        flag = root + "_Parallelrelais_ONachlauf"
        self.values.update(
            {
                root + "_Type": (6559, 1),
                root + "_Aktiviert_Modus": (6566, 1),
                root + "_Relais1_Nr": (6592, 71),
                root + "_Relais1_Funktion": (6593, 275),
                root + "_Bezugsrelais1_Nr": (6616, 257),
                flag: (6621, 0),
                root + "_Parallelrelais_dtNachlauf": (6622, 10),
                "Aktor71_Funktion": (3010, 275),
                "Aktor71_RelaisNr": (3011, 2),
                "Aktor71_AusgangNr": (3012, 0),
                "Relais_Regler_R2_AktorFunktion": (1985, 275),
                "Relais_Regler_R1_AktorFunktion": (1971, 2),
                "Relais_Regler_R3_AktorFunktion": (1999, 3),
            }
        )
        hints = {root + "_Type": parameters.ParameterObservation(6559, 1, "read")}
        cap = next(
            cap
            for cap in self.api.discover(telemetry(), hints).configuration.values()
            if cap.setting.name == flag
        )
        self.assertTrue(cap.reference_context)
        # Count actual semantic resolution and value reads through the real
        # observation implementation, independently of the discovery mock.
        inventory = parameters.device_inventory(telemetry())
        profile, controller = parameters.find_profile(inventory)
        vbus = importlib.import_module(f"{PACKAGE}.vbus")
        session = vbus.VBusSession(Mock())
        # The mocked wire reads run inside an acquired controller grant.
        # Without its target, direct reads must repeat the Schema anchor.
        session._target_address = profile.address
        wire_values = {index: value for index, value in self.values.values()}

        def resolve(address, name):
            return self.values.get(name, (None, None))[0]

        def read(address, index):
            return cap.changeset if index == 0 else wire_values[index]

        session.resolve = Mock(side_effect=resolve)
        session.read = Mock(side_effect=read)

        def observe(reasons=None, catalog=None):
            return parameters._read_settings(
                session,
                profile,
                cap.changeset,
                (cap.setting,),
                controller,
                inventory,
                reasons=reasons,
                catalog=catalog,
            )

        with session.read_only_lookup_cache():
            refreshed = observe({})
        self.assertEqual(refreshed[cap.unique_id], cap)
        self.assertEqual(
            [call.args[1] for call in session.resolve.call_args_list].count("Schema"),
            1,
        )
        self.assertEqual(
            [call.args[1] for call in session.read.call_args_list].count(
                profile.schema_index
            ),
            1,
        )
        read_only_changeset_reads = [
            call.args[1] for call in session.read.call_args_list
        ].count(0)
        session.resolve.reset_mock()
        session.read.reset_mock()
        self.assertEqual(observe()[cap.unique_id], cap)
        self.assertEqual(
            [call.args[1] for call in session.resolve.call_args_list].count("Schema"),
            4,
        )
        self.assertEqual(
            [call.args[1] for call in session.read.call_args_list].count(0),
            read_only_changeset_reads,
        )
        # Compare the same native wire workload with a verified catalogue.
        # Only stored registry and output words are eligible for direct
        # reads; the reciprocal values are still read and compared.
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, cap.changeset)
        actor_words = {
            name: index
            for name, (index, _) in self.values.items()
            if name.startswith("Aktor71_") or name.endswith("_AktorFunktion")
        }
        vendor = catalogue.Catalog(
            source.digest,
            tuple(
                catalogue.Definition(
                    name,
                    index,
                    "unspecified",
                    "Number",
                    {"type_chain": ["Number"], "rpt_storage": "preferences"},
                )
                for name, index in actor_words.items()
            ),
            source,
        )
        session.resolve.reset_mock()
        session.read.reset_mock()
        with session.read_only_lookup_cache():
            self.assertEqual(observe({})[cap.unique_id], cap)
        old_lookups = len(session.resolve.call_args_list)
        old_reads = len(session.read.call_args_list)
        session.resolve.reset_mock()
        session.read.reset_mock()
        with session.read_only_lookup_cache():
            self.assertEqual(observe({}, vendor)[cap.unique_id], cap)
        self.assertLess(len(session.resolve.call_args_list), old_lookups)
        self.assertEqual(len(session.read.call_args_list), old_reads)
        self.assertFalse(
            actor_words.keys()
            & {call.args[1] for call in session.resolve.call_args_list}
        )
        # Independent command validation retains dynamic resolution even
        # when a catalogue is available.
        session.resolve.reset_mock()
        session.read.reset_mock()
        self.assertEqual(observe(catalog=vendor)[cap.unique_id], cap)
        self.assertIn(
            "Aktor71_RelaisNr",
            {call.args[1] for call in session.resolve.call_args_list},
        )
        # Neither an incorrect initial Schema nor a layout change during
        # a later phase can produce a positively observed capability.
        session.resolve.side_effect = lambda address, name: (
            profile.schema_index + 1 if name == "Schema" else resolve(address, name)
        )
        with (
            self.assertRaisesRegex(parameters.VBusError, "layout"),
            session.read_only_lookup_cache(),
        ):
            observe({})
        session.resolve.side_effect = resolve
        changeset_reads = 0

        def changed_layout(address, index):
            nonlocal changeset_reads
            if index == 0:
                changeset_reads += 1
                if changeset_reads > 2:
                    return cap.changeset + 1
            return read(address, index)

        session.read.side_effect = changed_layout
        with (
            self.assertRaisesRegex(parameters.VBusError, "changeset"),
            session.read_only_lookup_cache(),
        ):
            observe({})
        self.assertEqual(changeset_reads, 3)
        # A different but otherwise valid reference must not inherit old intent.
        self.values[root + "_Bezugsrelais1_Nr"] = (6616, 259)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, True)
        self.session.write_verified.assert_not_called()
        self.values[root + "_Bezugsrelais1_Nr"] = (6616, 257)

        def write(address, index, value, changeset, save=False):
            self.assertEqual(
                (address, index, value, changeset, save),
                (0x7112, 6621, 1, 0x2734DABC, True),
            )
            self.values[flag] = (index, value)

        self.session.write_verified.side_effect = write
        result = self.api.set_configuration(telemetry(), cap, True)
        self.assertTrue(result.value)
        self.session.write_verified.assert_called_once()
        self.api.set_configuration(telemetry(), result, True)
        self.session.write_verified.assert_called_once()

    def test_function_block_restart_delay_option_all_slots(self):
        for slot in range(1, 17):
            root = f"Anlage_Wf{slot}"
            name = root + "_Funktionsblock_OMindestausschaltzeit"
            delay = root + "_Funktionsblock_dtMindestausschaltzeit"
            setting = next(s for s in bx_plus.BX_PLUS_TIMING_SETTINGS if s.name == name)
            values = {
                root + "_Type": 9,
                root + "_Aktiviert_Modus": 1,
                root + "_Relais1_Nr": 2,
                name: 0,
                delay: 60,
            }
            with self.subTest(slot=slot):
                self.assertTrue(setting.accepts(values, 1))
                self.assertTrue(setting.accepts({**values, delay: 0}, 0))
                self.assertFalse(setting.accepts({**values, delay: 0}, 1))
                self.assertFalse(setting.accepts({**values, delay: 1440}, 1))
                self.assertFalse(
                    setting.accepts({**values, root + "_Relais1_Nr": 0}, 1)
                )
                values[root + "_Aktiviert_Modus"] = 2
                self.assertFalse(setting.accepts(values, 1))
                values[root + "_Aktiviert_SensorSchalter_Nr"] = 3
                self.assertTrue(setting.accepts(values, 1))

    def test_room_activation_preserves_required_sensor_and_timer(self):
        config = parameters_configuration
        root = "Heizung_Heizkreis1"
        room = root + "_Raumthermostat1"
        controls = bx_plus.BX_PLUS_ROOM_THERMAL_CONTROLS
        setting = next(s for s in controls if s.name == room + "_Aktiviert")
        hc_off = next(s for s in controls if s.name == root + "_RTH_HKaus")
        values = {
            root + "_Type": 1,
            root + "_Aktiviert_Modus": 1,
            root + "_System": 0,
            root + "_Relais1_Nr": 1,
            root + "_Heizsystem": 1,
            root + "_RTH_HKaus": 0,
            room + "_Option": 1,
            room + "_Aktiviert": 1,
            room + "_Typ": 0,
            room + "_Sensor1_Nr": 3,
            room + "_OSchaltuhr": 0,
            room + "_TRaum": 200,
            room + "_TRaum_C": 200,
            room + "_dTRaum": 5,
            room + "_dTRaum_K": 5,
            "TemperatureHysteresisSelector": 0,
        }
        self.assertTrue(setting.accepts(values, 1))
        self.assertTrue(setting.accepts(values, 0))
        self.assertTrue(hc_off.accepts(values, 1))
        self.assertFalse(setting.accepts(values, 2))
        self.assertFalse(setting.accepts({**values, room + "_Aktiviert": 2}))
        values[root + "_Heizsystem"] = 4
        self.assertFalse(setting.accepts(values, 0))
        other = root + "_Raumthermostat2"
        values.update(
            {
                other + suffix: values[room + suffix]
                for suffix in (
                    "_Option",
                    "_Aktiviert",
                    "_Typ",
                    "_Sensor1_Nr",
                    "_OSchaltuhr",
                    "_TRaum",
                    "_TRaum_C",
                    "_dTRaum",
                    "_dTRaum_K",
                )
            }
        )
        self.assertTrue(setting.accepts(values, 0))
        values[other + "_Aktiviert"] = 0
        self.assertFalse(setting.accepts(values, 0))
        values[room + "_OSchaltuhr"] = 1
        self.assertFalse(setting.accepts(values, 1))
        values.update(
            {
                room + "_SchaltuhrNr": 1,
                room + "_dTAbsenkung": 50,
                room + "_dTAbsenkung_K": 50,
            }
        )
        allocation, days = config.WeeklyProgram.layout(1)
        values.update(dict.fromkeys(allocation, 1))
        values.update(dict.fromkeys(days, bytes([255]) * 12))
        self.assertTrue(setting.accepts(values, 1))
        values[next(iter(days))] = b"bad"
        self.assertFalse(setting.accepts(values, 1))
        self.assertFalse(hc_off.accepts(values, 1))
        values[room + "_Typ"] = 1
        values[room + "_SensorSchalter1_Nr"] = 4
        self.assertTrue(setting.accepts(values, 1))
        self.assertTrue(setting.accepts(values, 0))
        self.assertTrue(hc_off.accepts(values, 1))
        values[room + "_SensorSchalter1_Nr"] = 0
        self.assertFalse(setting.accepts(values, 1))

    def test_room_thermal_regulation_uses_only_requested_mode_inputs(self):
        controls = bx_plus.BX_PLUS_ROOM_THERMAL_CONTROLS
        root = "Heizung_RelaisPumpe1"
        mode = root + "_Anlauf_Modus"
        setting = next(s for s in controls if s.name == mode)
        values = {
            root + "_Type": 2,
            root + "_Aktiviert_Modus": 1,
            root + "_Relais1_Nr": 1,
            mode: 0,
        }
        self.assertTrue(setting.accepts(values, 0))
        self.assertFalse(setting.accepts(values, 1))
        self.assertFalse(setting.accepts(values, 2))
        values[root + "_Anlauf_dtAnlauf"] = 30
        self.assertTrue(setting.accepts(values, 2))
        values.update(
            {
                root + "_AnlaufNachlauf_Sensor1_Nr": 1,
                root + "_Anlauf_TAnlauf": 450,
                root + "_Anlauf_TAnlauf_C": 450,
                "TemperatureHysteresisSelector": 0,
            }
        )
        self.assertTrue(setting.accepts(values, 1))
        values[root + "_Anlauf_TAnlauf_C"] = 460
        self.assertFalse(setting.accepts(values, 1))
        self.assertTrue(setting.accepts(values, 2))

        root = "Heizung_Heizkreis1"
        prefix = root + "_Nachheizung"
        mode = prefix + "_Modus"
        setting = next(s for s in controls if s.name == mode)
        values = {
            root + "_Type": 1,
            root + "_Aktiviert_Modus": 1,
            root + "_System": 0,
            root + "_Relais1_Nr": 1,
            root + "_ONachheizung": 1,
            root + "_Relais6_Nr": 2,
            prefix + "_Aktiviert_Modus": 1,
            mode: 2,
        }
        self.assertTrue(setting.accepts(values, 2))
        self.assertFalse(setting.accepts(values, 0))
        values.update(
            {
                root + "_Sensor4_Nr": 1,
                prefix + "_dTEin": -50,
                prefix + "_dTEin_K": -50,
                prefix + "_dTAus": 50,
                prefix + "_dTAus_K": 50,
                "TemperatureHysteresisSelector": 0,
            }
        )
        self.assertTrue(setting.accepts(values, 0))
        self.assertFalse(setting.accepts(values, 1))
        values[root + "_Sensor5_Nr"] = 2
        self.assertTrue(setting.accepts(values, 1))
        values[prefix + "_dTAus"] = values[prefix + "_dTAus_K"] = -50
        self.assertFalse(setting.accepts(values, 1))
        self.assertTrue(setting.accepts(values, 2))

        root = "Heizung_Wf1"
        prefix = root + "_BwVorerwaermung"
        values = {
            root + "_Type": 3,
            root + "_Aktiviert_Modus": 1,
            root + "_Relais1_Nr": 1,
            root + "_Sensor1_Nr": 2,
            root + "_SensorDurchfluss1_Nr": 3,
            prefix + "_OVentil": 0,
            prefix + "_ODifferenz": 0,
            prefix + "_TMax": 600,
            prefix + "_TMax_C": 600,
            prefix + "_dTMax": 50,
            prefix + "_dTMax_K": 50,
            "TemperatureHysteresisSelector": 0,
        }
        for suffix, raw in (("TMax", 650), ("dTMax", 55)):
            (setting,) = [
                s
                for s in controls
                if s.name == prefix + "_" + suffix and s.accepts(values)
            ]
            self.assertTrue(setting.accepts(values, raw))
            self.assertFalse(setting.accepts(values, raw + 1))
            self.assertFalse(
                setting.accepts({**values, root + "_SensorDurchfluss1_Nr": 0}, raw)
            )
            self.assertFalse(setting.accepts({**values, prefix + "_OVentil": 1}, raw))

    def test_operating_mode_options_use_requested_native_input_and_companions(self):
        settings = bx_plus.BX_PLUS_OPERATING_MODE_OPTIONS
        root = "Heizung_Wf1"
        prefix = root + "_ThBwErwaermung"
        mode = prefix + "_Modus"
        values = {
            root + "_Type": 2,
            root + "_Aktiviert_Modus": 1,
            root + "_NhRelais1_Nr": 1,
            root + "_Sensor1_Nr": 2,
            prefix + "_OLadepumpe": 0,
            "TemperatureHysteresisSelector": 0,
            mode: 0,
            prefix + "_TEin": 450,
            prefix + "_TEin_C": 450,
            prefix + "_TAus": 550,
            prefix + "_TAus_C": 550,
        }

        def setting_for(name, observed):
            (setting,) = [s for s in settings if s.name == name and s.accepts(observed)]
            return setting

        setting = setting_for(mode, values)
        self.assertFalse(setting.accepts(values, 1))
        self.assertTrue(setting.accepts(values, 0))
        values[root + "_Sensor2_Nr"] = 3
        self.assertTrue(setting.accepts(values, 1))
        self.assertFalse(setting.accepts({**values, prefix + "_TAus_C": 450}, 1))
        self.assertFalse(setting.accepts({**values, prefix + "_OLadepumpe": 1}, 1))
        for flag, sensor in (
            (
                root + "_OBetriebsartenschalterAus",
                root + "_SensorBetriebsartenschalter1_Nr",
            ),
            (prefix + "_OManuelleAufheizung", root + "_SensorSchalter1_Nr"),
        ):
            values.update({flag: 0, sensor: 4})
            setting = setting_for(flag, values)
            self.assertTrue(setting.accepts(values, 1))
            self.assertFalse(setting.accepts({**values, sensor: 0}, 1))

        root = "Heizung_Heizkreis1"
        prefix = root + "_Kuehlung"
        mode = prefix + "_Modus"
        values = {
            root + "_Type": 1,
            root + "_Aktiviert_Modus": 1,
            root + "_System": 2,
            root + "_Sensor1_Nr": 1,
            root + "_Sensor2_Nr": 2,
            prefix + "_Relais1_Nr": 3,
            prefix + "_Aussen_TAussen": 250,
            prefix + "_Aussen_TAussen_C": 250,
            "TemperatureHysteresisSelector": 0,
            mode: 0,
        }
        setting = setting_for(mode, values)
        self.assertTrue(setting.accepts(values, 0))
        self.assertFalse(setting.accepts(values, 1))
        self.assertFalse(setting.accepts(values, 2))
        values[prefix + "_ExtSchalter_Sensor1_Nr"] = 4
        self.assertTrue(setting.accepts(values, 1))
        self.assertTrue(setting.accepts(values, 2))
        values[root + "_Sensor2_Nr"] = 0
        self.assertTrue(setting.accepts(values, 1))
        self.assertFalse(setting.accepts(values, 2))

        root = "Solar_Kol1"
        flag = root + "_Omin"
        values = {
            "Solar_SystemId": 10101,
            "Solar_Relais1_Nr": 1,
            root + "_Sensor1_Nr": 1,
            "TemperatureHysteresisSelector": 0,
            flag: 0,
            root + "_Tmin": 150,
            root + "_Tmin_C": 150,
        }
        setting = setting_for(flag, values)
        self.assertTrue(setting.accepts(values, 1))
        self.assertFalse(
            setting.accepts({**values, root + "_Tmin": 155, root + "_Tmin_C": 155}, 1)
        )

    def test_coordination_options_require_live_assignments_and_setpoint_context(self):
        settings = {
            setting.name: setting for setting in bx_plus.BX_PLUS_COORDINATION_OPTIONS
        }
        root = "Heizung_Wf1"
        solar = root + "_OSolarAus"
        tset = root + "_SolarAus_OTSoll"
        values = {
            root + "_Type": 2,
            root + "_Aktiviert_Modus": 1,
            root + "_NhRelais1_Nr": 1,
            root + "_Sensor1_Nr": 1,
            root + "_ThBwErwaermung_Modus": 0,
            solar: 0,
            tset: 0,
            root + "_SolarAus_SpeicherMaske": 1,
            "Solar_SystemId": 10101,
            "Solar_Kol1_Sensor1_Nr": 1,
            "Solar_Relais1_Nr": 1,
            "Solar_Sp1_Sensor1_Nr": 2,
            "Solar_Sp1_Aktiviert_Modus": 1,
            "TemperatureHysteresisSelector": 0,
            "Solar_Sp1_Tsoll": 500,
            "Solar_Sp1_Tsoll_C": 500,
            "Solar_Sp1_Tmax": 800,
            "Solar_Sp1_Tmax_C": 800,
        }
        self.assertTrue(settings[solar].accepts(values, 1))
        self.assertFalse(settings[tset].accepts(values, 1))
        values[solar] = 1
        self.assertTrue(settings[tset].accepts(values, 1))
        values[tset] = 1
        values["Solar_Sp1_Tsoll_C"] = 510
        self.assertFalse(settings[tset].accepts(values, 1))
        self.assertFalse(settings[solar].accepts(values, 1))
        self.assertTrue(settings[solar].accepts(values, 0))
        values["Solar_Sp1_Tsoll_C"] = 500
        values["Solar_Sp1_Tmax"] = values["Solar_Sp1_Tmax_C"] = 490
        self.assertFalse(settings[tset].accepts(values, 1))
        values["Solar_Sp1_Tmax"] = values["Solar_Sp1_Tmax_C"] = 800
        values[root + "_SolarAus_SpeicherMaske"] = 2
        self.assertFalse(settings[solar].accepts(values, 1))
        values[root + "_SolarAus_SpeicherMaske"] = 1
        values[root + "_ThBwErwaermung_Modus"] = 1
        self.assertFalse(settings[solar].accepts(values, 1))
        values[root + "_Sensor2_Nr"] = 3
        self.assertTrue(settings[solar].accepts(values, 1))
        holiday = root + "_OUrlaubAus"
        values[holiday] = 0
        values["InbetriebnahmeAbgeschlossen"] = 1
        values["Urlaubsfunktion_Tage"] = 0
        self.assertTrue(settings[holiday].accepts(values, 1))
        values["InbetriebnahmeAbgeschlossen"] = 0
        self.assertFalse(settings[holiday].accepts(values, 1))

    def test_existing_weekly_timer_flag_validates_all_days_and_reference(self):
        config = parameters_configuration
        self.session.read.return_value = 0x2734DABC
        root = "Anlage_Wf1"
        flag = root + "_OSchaltuhr"
        ref = root + "_SchaltuhrNr"
        self.values.update(
            {
                root + "_Type": (6559, 3),
                root + "_Aktiviert_Modus": (6566, 1),
                root + "_Relais1_Nr": (6592, 1),
                root + "_Sensor1_Nr": (6576, 2),
                root + "_Sensor2_Nr": (6580, 3),
                flag: (6574, 0),
                ref: (6620, 1),
            }
        )
        day_words = {}
        for slot in (1, 2):
            allocation, days = config.WeeklyProgram.layout(slot)
            for name, index in allocation.items():
                self.values[name] = (index, 1)
            for name, index in days.items():
                words = config.parse_weekly_day("08:00-10:00")
                self.values[name] = (index, words[0])
                day_words[name] = words

        def observe(address, names, changeset, **kwargs):
            result = self.observe_parameters(address, names, changeset, **kwargs)
            for name in kwargs.get("packed") or {}:
                if name in day_words:
                    row = result[name]
                    result[name] = parameters.ParameterObservation(
                        row.index, row.value, "read", day_words[name]
                    )
            return result

        self.session.read_parameter_observations.side_effect = observe
        hints = {root + "_Type": parameters.ParameterObservation(6559, 3, "read")}

        def controls():
            return {
                cap.setting.name: cap
                for cap in self.api.discover(telemetry(), hints).configuration.values()
            }

        def write(address, index, value, changeset, *, save):
            self.assertEqual((address, index, save), (0x7112, 6574, True))
            self.values[flag] = (index, value)
            return value

        self.session.write_verified.side_effect = write
        cap = controls()[flag]
        self.assertEqual(cap.program_reference, 1)
        self.assertFalse(cap.value)
        self.values[ref] = (6620, 2)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, True)
        self.values[ref] = (6620, 1)
        self.values["Wsu1_Belegt"] = (18414, 0)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, True)
        self.assertNotIn(flag, controls())
        self.values["Wsu1_Belegt"] = (18414, 1)
        day = "Wsu1_Schaltuhr_Woche_TagSo_Daten"
        original = day_words.pop(day)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, True)
        self.session.write_verified.assert_not_called()
        day_words[day] = original
        self.assertTrue(self.api.set_configuration(telemetry(), cap, True).value)
        cap = controls()[flag]
        self.assertTrue(self.api.set_configuration(telemetry(), cap, True).value)
        self.assertFalse(self.api.set_configuration(telemetry(), cap, False).value)
        self.assertEqual(self.session.write_verified.call_count, 2)
        self.session.write_packed_verified.assert_not_called()
        self.assertEqual(self.values[ref], (6620, 1))
        self.assertEqual(day_words[day], original)

    def test_weekly_observation_reuses_schema_only_within_the_read_grant(self):
        c = parameters_configuration
        profile, controller = parameters.find_profile(
            parameters.device_inventory(telemetry())
        )
        changeset = profile.configuration_changeset
        owner = c.WeeklyOwner("Timer", 90, (c.Dependency("Enabled", 91, (1,)),))
        profile = replace(profile, weekly_owners=(owner,))
        setting = c.Setting(
            "Day",
            100,
            "Day",
            "text",
            True,
            installed_by=c.Dependency("Allocated", 101, (1,)),
            dependencies=(c.Dependency("Initialized", 102, (1,)),),
            weekly_slot=1,
        )
        indices = {
            "Schema": profile.schema_index,
            "Timer": 90,
            "Enabled": 91,
            "Day": 100,
            "Allocated": 101,
            "Initialized": 102,
        }
        words = c.parse_weekly_day("08:00-10:00")
        values = {0: changeset, profile.schema_index: 0, 90: 1, 91: 1, 101: 1, 102: 1}
        session = importlib.import_module(f"{PACKAGE}.vbus").VBusSession(Mock())
        session.resolve = Mock(side_effect=lambda address, name: indices.get(name))

        def read(address, index, *, subindex=0):
            return words[subindex] if index == 100 else values[index]

        session.read = Mock(side_effect=read)
        hints = {owner.name: parameters.ParameterObservation(owner.index, 1, "read")}

        def observe(complete=False):
            return parameters._read_weekly_settings(
                session,
                profile,
                changeset,
                (setting,),
                controller,
                hints,
                complete=complete,
                reasons={} if not complete else None,
            )

        with session.read_only_lookup_cache():
            ordinary = observe()
        self.assertEqual(len(ordinary), 1)
        self.assertEqual(next(iter(ordinary.values())).value, "08:00-10:00")
        self.assertEqual(
            [call.args[1] for call in session.resolve.call_args_list].count("Schema"),
            1,
        )
        self.assertEqual(
            [call.args[1] for call in session.read.call_args_list].count(0), 6
        )
        session.resolve.reset_mock()
        session.read.reset_mock()
        self.assertEqual(observe(complete=True), ordinary)
        self.assertEqual(
            [call.args[1] for call in session.resolve.call_args_list].count("Schema"),
            3,
        )
        self.assertEqual(
            [call.args[1] for call in session.read.call_args_list].count(0), 6
        )

        # A new grant independently verifies Schema again.
        indices["Schema"] += 1
        with self.assertRaisesRegex(parameters.VBusError, "layout"):
            observe()
        indices["Schema"] -= 1
        checks = 0

        def changed(address, index, *, subindex=0):
            nonlocal checks
            if index == 0:
                checks += 1
                if checks > 2:
                    return changeset + 1
            return read(address, index, subindex=subindex)

        session.read.side_effect = changed
        with self.assertRaisesRegex(parameters.VBusError, "changeset"):
            observe()

    def test_weekly_schedule_uses_existing_owner_and_reconciles_partial_write(self):
        config = parameters_configuration
        self.session.read.return_value = 0x2734DABC
        definitions = {}
        for owner in bx_plus.WEEKLY_OWNERS:
            self.values[owner.name] = (owner.index, 0)
            for name, index in owner.expected.items():
                kind = "WochenschaltuhrNr" if name == owner.name else "Boolean"
                definitions[name] = config.Definition(
                    name, index, "unspecified", kind, {"type_chain": [kind]}
                )
        owner = next(
            o for o in bx_plus.WEEKLY_OWNERS if o.name == "Anlage_Wf1_SchaltuhrNr"
        )
        self.values[owner.name] = (owner.index, 1)
        for condition in owner.conditions:
            self.values[condition.name] = (condition.index, condition.allowed[0])
        day = "Wsu1_Schaltuhr_Woche_TagMo_Daten"
        flags = {"Wsu1_Belegt": 18414, "Wsu1_Schaltuhr_Woche_Initialisiert": 18418}
        for name, index in flags.items():
            definitions[name] = config.Definition(
                name, index, "unspecified", "Boolean", {"type_chain": ["Boolean"]}
            )
            self.values[name] = (index, 1)
        definitions[day] = config.Definition(
            day,
            18419,
            "unspecified",
            "Blob",
            {"type_chain": ["Blob"], "size_bytes": 12, "rpt_storage": "preferences"},
        )
        catalog_module = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalog_module.source_for(0x7112, 0x2734DABC)
        catalogue = catalog_module.Catalog(
            source.digest, tuple(definitions.values()), source
        )
        words = config.parse_weekly_day("08:00-10:00, 18:00-20:00")
        state = list(words)

        def observe(address, names, changeset, **kwargs):
            self.values[day] = (18419, state[0])
            result = self.observe_parameters(address, names, changeset, **kwargs)
            if day in (kwargs.get("packed") or {}):
                result[day] = parameters.ParameterObservation(
                    18419, state[0], "read", tuple(state)
                )
            return result

        self.session.read_parameter_observations.side_effect = observe
        hints = {
            name: parameters.ParameterObservation(index, value, "read")
            for name, (index, value) in self.values.items()
        }

        def capability():
            return next(
                cap
                for cap in self.api.discover(
                    telemetry(), hints, catalogue
                ).configuration.values()
                if cap.setting.name == day
            )

        # No historical allocation hint is needed for a newly linked program.
        for name in flags:
            hints.pop(name)
        cap = capability()
        self.assertEqual(cap.value, "08:00-10:00, 18:00-20:00")
        self.assertEqual(cap.owners, (owner.name,))
        prior = self.api.discover(telemetry(), hints, catalogue)
        scope = parameters.RefreshScope(objects=frozenset({("weekly", 1)}))

        # Restart retains the day words but intentionally not live owner
        # authority. A named restoration read must find the real link before
        # any optional selector rotation, with no supplied capture hints.
        restored = parameters.RelayDiscovery.restore_inventory(
            json.loads(json.dumps(prior.inventory_checkpoint())),
            prior.profile,
            prior.controller,
            prior.changeset,
            catalogue,
        )
        self.assertIn(cap.unique_id, restored.known_settings)
        self.assertFalse(restored.known_settings[cap.unique_id].owners)
        self.assertFalse(restored.configuration)
        # Recover an initially missing catalogue in the same HA session.
        without_catalogue = parameters.RelayDiscovery.restore_inventory(
            prior.inventory_checkpoint(),
            prior.profile,
            prior.controller,
            prior.changeset,
            None,
        )
        self.assertNotIn(cap.unique_id, without_catalogue.known_settings)
        rebound = without_catalogue.merge_restored_inventory(restored)
        self.assertEqual(
            rebound.last_observation(cap.unique_id),
            restored.last_observation(cap.unique_id),
        )
        self.assertIn(day, rebound.restoration_read_names(first_attempt=True))
        self.assertFalse(rebound.configuration)
        self.assertIs(prior.merge_restored_inventory(restored), prior)
        foreign = replace(without_catalogue, changeset=prior.changeset + 1)
        self.assertIs(foreign.merge_restored_inventory(restored), foreign)
        restored = rebound
        named = parameters.RefreshScope(names=frozenset({day}))
        recovered = self.api.discover(
            telemetry(), {}, catalogue, restored, scope=named
        ).reconcile(restored)
        self.assertEqual(recovered.configuration[cap.unique_id], cap)
        self.values[owner.name] = (owner.index, 0)
        detached = self.api.discover(
            telemetry(), {}, catalogue, restored, scope=named
        ).reconcile(restored)
        self.assertNotIn(cap.unique_id, detached.configuration)
        self.assertIn(cap.unique_id, detached.known_settings)
        self.assertEqual(detached.property_quality(cap.unique_id), "inactive")
        self.assertNotIn(day, detached.restoration_read_names())
        self.values[owner.name] = (owner.index, 1)

        def refuse_reference(address, names, changeset, **kwargs):
            rows = observe(address, names, changeset, **kwargs)
            if owner.name in rows:
                rows[owner.name] = parameters.ParameterObservation(
                    owner.index, None, "read_refused"
                )
            return rows

        self.session.read_parameter_observations.side_effect = refuse_reference
        refused = self.api.discover(
            telemetry(), {}, catalogue, restored, scope=named
        ).reconcile(restored)
        self.assertNotIn(cap.unique_id, refused.configuration)
        self.assertIn(day, refused.restoration_read_names())
        objects, retry = refused.failed_recovery_scope()
        self.assertEqual(objects, {("weekly", 1)})
        self.assertIn(day, retry)
        self.assertEqual(
            refused.last_observation(cap.unique_id),
            restored.last_observation(cap.unique_id),
        )
        self.session.read_parameter_observations.side_effect = observe
        retried = self.api.discover(
            telemetry(),
            {},
            catalogue,
            refused,
            scope=parameters.RefreshScope(objects=objects, names=retry),
        ).reconcile(refused)
        self.assertEqual(retried.configuration[cap.unique_id], cap)
        self.assertNotIn(day, retried.restoration_read_names())
        self.session.write_verified.assert_not_called()
        self.session.write_packed_verified.assert_not_called()

        # One real existing program, with actual grant reads counted. Once
        # detached, only its selector rotates; a new link restores the same
        # capability and does not rely on its historical packed value.
        # This narrow legacy journey deliberately isolates the owner selector.
        # Full allocation discovery has its own independent inventory cases.
        profile = replace(
            prior.profile,
            settings=(),
            weekly_owners=(owner,),
            additional_function_inventory=None,
        )
        isolated = replace(
            prior,
            profile=profile,
            configuration={cap.unique_id: cap},
            retained_settings={},
            property_reasons={},
            selector_hints={owner.name: hints[owner.name]},
            selector_total=1,
            selector_cursor=0,
            inventory_cursor=None,
            inventory_pending=None,
        )
        rotation = parameters.RefreshScope(rotate_inventory=True)
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(
                parameters.ControllerProfile,
                "settings_for",
                return_value=(cap.setting,),
            ),
        ):
            self.values[owner.name] = (owner.index, 0)
            self.session.read_parameter_observations.reset_mock()
            detached = self.api.discover(
                telemetry(), hints, catalogue, isolated, scope=rotation
            ).reconcile(isolated)
            self.assertEqual(detached.property_quality(cap.unique_id), "inactive")
            self.assertEqual(
                detached.last_observation(cap.unique_id),
                isolated.last_observation(cap.unique_id),
            )
            reads = [
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            ]
            self.assertEqual(reads.count(owner.name), 2)
            self.assertNotIn(day, reads)
            for _ in range(3):
                self.session.read_parameter_observations.reset_mock()
                detached = self.api.discover(
                    telemetry(), hints, catalogue, detached, scope=rotation
                ).reconcile(detached)
                reads = [
                    name
                    for call in self.session.read_parameter_observations.call_args_list
                    for name in call.args[1]
                ]
                self.assertEqual(reads.count(owner.name), 1)
                self.assertNotIn(day, reads)
                self.assertEqual(detached.property_quality(cap.unique_id), "inactive")
            self.values[owner.name] = (owner.index, 1)
            linked = self.api.discover(
                telemetry(), hints, catalogue, detached, scope=rotation
            ).reconcile(detached)
            self.assertEqual(linked.configuration[cap.unique_id].value, cap.value)

        def refused_reference(address, names, changeset, **kwargs):
            result = observe(address, names, changeset, **kwargs)
            if owner.name in result:
                result[owner.name] = parameters.ParameterObservation(
                    owner.index, None, "read_refused"
                )
            return result

        self.session.read_parameter_observations.side_effect = refused_reference
        refused = self.api.discover(
            telemetry(), hints, catalogue, prior, scope=scope
        ).reconcile(prior)
        self.assertNotIn(cap.unique_id, refused.configuration)
        self.assertEqual(
            refused.property_quality(cap.unique_id), "parameter_unavailable"
        )
        self.assertEqual(
            refused.last_observation(cap.unique_id),
            prior.last_observation(cap.unique_id),
        )
        self.assertIn(("weekly", 1), refused.failed_objects)
        self.session.read_parameter_observations.side_effect = observe
        # Even with a negative scheduling hint, recover the last known
        # reference through a real read of the existing owner, not a save.
        negative_hint = parameters.ParameterObservation(
            owner.index, None, "read_refused"
        )
        refused = replace(
            refused,
            selector_hints={**refused.selector_hints, owner.name: negative_hint},
        )
        recovered = self.api.discover(
            telemetry(), hints, catalogue, refused, scope=scope
        ).reconcile(refused)
        self.assertEqual(recovered.configuration[cap.unique_id].value, cap.value)
        self.assertNotIn(("weekly", 1), recovered.failed_objects)
        self.session.write_packed_verified.assert_not_called()
        self.session.write_verified.assert_not_called()
        self.values["Wsu1_Belegt"] = (18414, 0)
        unavailable = self.api.discover(
            telemetry(),
            hints,
            catalogue,
            prior,
            scope=parameters.RefreshScope(objects=frozenset({("weekly", 1)})),
        ).reconcile(prior)
        self.assertEqual(unavailable.property_quality(cap.unique_id), "inactive")
        self.assertNotIn(cap.unique_id, unavailable.configuration)

        # Preflight uses the same positive disproof as inventory, without
        # requiring a later polling turn to withdraw the command binding.
        for flag, index in flags.items():
            self.values[flag] = (index, 0)
            with self.assertRaises(
                parameters.ConfigurationConstraintRejected
            ) as rejected:
                self.api.set_configuration(telemetry(), cap, "09:00-10:00", catalogue)
            self.assertTrue(rejected.exception.inactive)
            self.values[flag] = (index, 1)
        self.values.pop("Wsu1_Belegt")
        with self.assertRaises(parameters.VBusError) as rejected:
            self.api.set_configuration(telemetry(), cap, "09:00-10:00", catalogue)
        self.assertFalse(getattr(rejected.exception, "inactive", False))
        self.values["Wsu1_Belegt"] = (18414, 1)
        self.session.write_packed_verified.assert_not_called()
        self.session.write_verified.assert_not_called()
        for invalid in (
            "24:00-24:00",
            "08:01-09:00",
            "09:00-08:00",
            "08:00-10:00, 09:00-11:00",
        ):
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(telemetry(), cap, invalid, catalogue)
        self.session.write_packed_verified.assert_not_called()

        def write(address, index, before, wanted, changeset):
            self.assertEqual((address, index, changeset), (0x7112, 18419, 0x2734DABC))
            self.assertEqual(before, tuple(state))
            state[:] = wanted

        self.session.write_packed_verified.side_effect = write
        updated = self.api.set_configuration(
            telemetry(), cap, "08:30-10:00, 18:00-20:00", catalogue
        )
        self.assertEqual(updated.value, "08:30-10:00, 18:00-20:00")
        self.assertEqual(updated.unique_id, cap.unique_id)
        self.api.set_configuration(telemetry(), updated, updated.value, catalogue)
        self.session.write_packed_verified.assert_called_once()
        other = next(o for o in bx_plus.WEEKLY_OWNERS if o.name != owner.name)
        self.values[other.name] = (other.index, 1)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), updated, "", catalogue)
        # The shared reference was observed, but none of its conditions
        # were resolved. Even with an unchanged displayed owner set, an
        # unknown shared function must not be treated as definitely inactive.
        hints[other.name] = parameters.ParameterObservation(other.index, 1, "read")
        shared = capability()
        self.assertIn(other.name, shared.owners)
        self.assertNotIn(other.name, shared.active_owners)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), shared, "", catalogue)
        self.session.write_packed_verified.assert_called_once()
        # A positive reference with a definite disabled timer is different
        # from an unknown function: the unchanged day is a valid no-op.
        timer = other.conditions[-1]
        installed = other.conditions[0]
        self.values[installed.name] = (installed.index, installed.allowed[0])
        self.values[timer.name] = (timer.index, 0)
        verified = self.api.set_configuration(
            telemetry(), shared, shared.value, catalogue
        )
        self.assertEqual(verified.owners, shared.owners)
        self.assertEqual(verified.active_owners, shared.active_owners)
        self.values[other.name] = (other.index, 0)
        hints.pop(other.name)
        self.session.write_packed_verified.assert_called_once()

        circulation = next(
            o for o in bx_plus.WEEKLY_OWNERS if o.name == "Heizung_Wf1_SchaltuhrNr"
        )
        self.values[circulation.name] = (circulation.index, 1)
        hints[circulation.name] = parameters.ParameterObservation(
            circulation.index, 1, "read"
        )
        for name, value in (
            ("Heizung_Wf1_Type", 4),
            ("Heizung_Wf1_Aktiviert_Modus", 1),
            ("Heizung_Wf1_OSchaltuhr", 0),
        ):
            self.values[name] = (circulation.expected[name], value)
        variant = "Heizung_Wf1_Zirkulation_Variante"
        self.values.pop(variant, None)
        shared = capability()
        self.assertNotIn(circulation.name, shared.active_owners)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), shared, shared.value, catalogue)
        for value in range(5):
            with self.subTest(variant=value):
                self.values[variant] = (circulation.expected[variant], value)
                current = capability()
                self.assertIn(circulation.name, current.owners)
                self.assertEqual(
                    circulation.name in current.active_owners, value in (1, 2, 4)
                )
                self.api.set_configuration(
                    telemetry(), current, current.value, catalogue
                )
                self.assertEqual(current.unique_id, updated.unique_id)
        self.values[variant] = (circulation.expected[variant], 3)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), current, "", catalogue)
        self.values[circulation.name] = (circulation.index, 0)
        hints.pop(circulation.name)
        self.session.write_packed_verified.assert_called_once()

        def partial(address, index, before, wanted, changeset):
            state[0] = wanted[0]
            raise parameters.VBusError("VBus write outcome uncertain")

        self.session.write_packed_verified.side_effect = partial
        with self.assertRaisesRegex(
            parameters.ConfigurationWriteUncertain, "outcome uncertain: partial"
        ) as failure:
            self.api.set_configuration(
                telemetry(), updated, "06:00-07:00, 09:00-10:00, 11:00-12:00", catalogue
            )
        observed = failure.exception.observed
        self.assertEqual(observed.unique_id, updated.unique_id)
        self.assertEqual(observed.raw, (0x28241C18, -1, -1))
        self.assertEqual(observed.value, "06:00-07:00, 09:00-10:00")
        self.assertEqual(observed.owners, updated.owners)
        self.assertEqual(observed.reference_context, updated.reference_context)
        self.assertEqual(self.session.write_packed_verified.call_count, 2)
        self.session.write_verified.assert_not_called()

        # The same failed mutation without a live, allocated program cannot
        # supply command authority. No stale snapshot or automatic retry.
        state[:] = updated.raw

        def lost_allocation(address, index, before, wanted, changeset):
            state[0] = wanted[0]
            self.values["Wsu1_Belegt"] = (18414, 0)
            raise parameters.VBusError("VBus write outcome uncertain")

        self.session.write_packed_verified.side_effect = lost_allocation
        with self.assertRaisesRegex(
            parameters.ConfigurationWriteUncertain, "outcome uncertain: unavailable"
        ) as failure:
            self.api.set_configuration(
                telemetry(), updated, "06:00-07:00, 09:00-10:00, 11:00-12:00", catalogue
            )
        self.assertIsNone(failure.exception.observed)
        self.assertEqual(self.session.write_packed_verified.call_count, 3)
        self.session.write_verified.assert_not_called()

    def test_compound_differential_requires_live_parent_child_and_unit(self):
        self.session.read.return_value = 0x2734DABC
        variants = [
            s
            for s in bx_plus.BX_PLUS_DIFFERENTIAL_SETTINGS
            if s.name == "Anlage_Wf1_Feststoffkessel_dTEin"
        ]
        celsius, fahrenheit = variants
        self.values.update(
            {
                "TemperatureHysteresisSelector": (60, 0),
                "Anlage_Wf1_Type": (6559, 6),
                "Anlage_Wf1_Aktiviert_Modus": (6566, 1),
            }
        )
        for parent, index, child, child_index in celsius.compound_mirrors:
            raw = {"dTEin": 50, "dTAus": 30, "dTSoll": 100}[parent.rsplit("_", 1)[1]]
            self.values[parent] = (index, raw)
            self.values[child] = (child_index, raw)
            self.values[child[:-2] + "_R"] = (child_index + 1, raw * 2)
        hints = {"Anlage_Wf1_Type": parameters.ParameterObservation(6559, 6, "read")}

        def discover():
            return {
                uid: cap
                for uid, cap in self.api.discover(
                    telemetry(), hints
                ).configuration.items()
                if cap.setting.compound_mirrors
            }

        def capability():
            return next(
                c for c in discover().values() if c.setting.name == celsius.name
            )

        initial = capability()
        self.assertEqual(initial.value, 5)
        self.assertEqual(initial.setting.unit, "K")
        self.assertEqual(len(discover()), 3)

        def write(address, index, value, changeset, *, save):
            self.assertEqual(
                (address, index, changeset, save), (0x7112, 6663, 0x2734DABC, True)
            )
            self.values[celsius.name] = (index, value)
            self.values[celsius.name + "_K"] = (index + 1, value)
            return value

        self.session.write_verified.side_effect = write
        self.assertEqual(self.api.set_configuration(telemetry(), initial, 6).value, 6)
        self.session.write_verified.assert_called_once()
        self.assertEqual(
            self.api.set_configuration(telemetry(), capability(), 6).value, 6
        )
        self.session.write_verified.assert_called_once()
        for invalid in (3, 10, 6.5):
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(telemetry(), capability(), invalid)
        # Mismatched parent/child and changed unit must not generate writes.
        self.values[celsius.name + "_K"] = (6664, 50)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), initial, 7)
        self.assertFalse(discover())
        self.values["TemperatureHysteresisSelector"] = (60, 1)
        for parent, index, child, child_index in fahrenheit.compound_mirrors:
            self.values[parent] = (index, self.values[child][1])
        replacement = capability()
        self.assertEqual(replacement.unique_id, initial.unique_id)
        self.assertEqual(replacement.setting.unit, "°R")
        self.assertEqual(replacement.value, 10)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), initial, 7)
        self.session.write_verified.assert_called_once()

    def test_mixer_family_requires_live_installed_type_and_activity(self):
        self.session.read.return_value = 0x2734DABC
        setting = bx_plus.BX_PLUS_MIXER_SETTINGS[0]
        self.values.update(
            {
                setting.name: (setting.index, 4),
                setting.installed_by.name: (setting.installed_by.index, 2),
                setting.dependencies[0].name: (setting.dependencies[0].index, 1),
            }
        )
        self.assertFalse(self.api.discover(telemetry()).configuration)
        hints = {
            setting.installed_by.name: parameters.ParameterObservation(
                setting.installed_by.index, 2, "read"
            )
        }
        observed = self.api.discover(telemetry(), hints).configuration
        cap = next(iter(observed.values()))
        self.assertEqual(cap.value, 4)
        self.assertEqual(cap.setting.kind, "number")
        self.assertEqual(cap.setting.unit, "s")
        self.values[setting.installed_by.name] = (setting.installed_by.index, 0)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, 5)
        self.session.write_verified.assert_not_called()
        self.assertFalse(self.api.discover(telemetry(), hints).configuration)
        self.values[setting.installed_by.name] = (setting.installed_by.index, 2)
        self.values[setting.dependencies[0].name] = (setting.dependencies[0].index, 0)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, 5)
        self.session.write_verified.assert_not_called()
        self.values[setting.dependencies[0].name] = (setting.dependencies[0].index, 1)

        def write(address, index, value, changeset, *, save):
            self.assertEqual(
                (address, index, value, changeset, save),
                (0x7112, setting.index, 5, 0x2734DABC, True),
            )
            self.values[setting.name] = (index, value)
            return value

        self.session.write_verified.side_effect = write
        self.assertEqual(self.api.set_configuration(telemetry(), cap, 5).value, 5)
        self.session.write_verified.assert_called_once()
        for invalid in (0, 21, 4.5):
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(telemetry(), cap, invalid)
        self.session.write_verified.assert_called_once()

    def test_hqm_display_family_checks_activation_and_typed_factor(self):
        self.session.read.return_value = 0x2734DABC
        switch, unit, factor = bx_plus.BX_PLUS_HQM_SETTINGS[:3]
        installed = switch.installed_by
        active = switch.dependencies[0]
        self.values.update(
            {
                installed.name: (installed.index, 1),
                active.name: (active.index, 1),
                switch.name: (switch.index, 0),
                unit.name: (unit.index, 0),
                factor.name: (factor.index, 5000000),
            }
        )
        hints = {
            installed.name: parameters.ParameterObservation(installed.index, 1, "read")
        }

        data = {
            **telemetry(),
            **telemetry(address="7131", source="DeltaSol BX Plus [HQM #1]"),
        }

        def controls(inventory=data):
            return {
                cap.setting.name: cap
                for cap in self.api.discover(inventory, hints).configuration.values()
            }

        self.assertEqual(set(controls()), {switch.name})
        self.assertEqual(controls()[switch.name].device.address, 0x7131)
        self.assertEqual(controls()[switch.name].controller.address, 0x7112)
        self.assertFalse(controls(telemetry()))
        self.assertFalse(controls({**telemetry(), **telemetry(address="7132")}))
        ambiguous = dict(data)
        ambiguous["00_0010_7131_0100__002_2_0"] = Mock(
            bus_src="Other meter", product_details={"serial": "gateway"}
        )
        self.assertFalse(controls(ambiguous))

        def write(address, index, value, changeset, *, save):
            self.assertTrue(save)
            self.assertEqual(address, 0x7112)
            name = next(name for name, pair in self.values.items() if pair[0] == index)
            self.values[name] = (index, value)
            return value

        self.session.write_verified.side_effect = write
        initial = self.api.discover(data, hints)
        verified = self.api.set_configuration(data, controls()[switch.name], True)
        dependents, _, owners = initial.affected_configuration(switch.name)
        self.assertEqual(dependents, {unit.name, factor.name})
        self.assertFalse(owners)
        current = initial.after_action(verified, dependents)
        refreshed = self.api.discover(
            data,
            hints,
            previous=current,
            scope=parameters.RefreshScope(names=frozenset(dependents)),
        ).reconcile(current)
        caps = {cap.setting.name: cap for cap in refreshed.configuration.values()}
        self.assertEqual(set(caps), {switch.name, unit.name, factor.name})
        self.api.set_configuration(data, caps[unit.name], "Gas")
        self.api.set_configuration(data, caps[factor.name], 0.5000001)
        self.assertEqual(self.values[factor.name][1], 5000001)
        self.assertEqual(self.session.write_verified.call_count, 3)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), caps[unit.name], "Coal")
        self.assertEqual(self.session.write_verified.call_count, 3)
        self.values[switch.name] = (switch.index, 0)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(data, caps[unit.name], "Coal")
        self.assertEqual(self.session.write_verified.call_count, 3)
        self.assertEqual(set(controls()), {switch.name})

    def test_global_holiday_duration_requires_commissioning(self):
        self.session.read.return_value = 0x2734DABC
        self.values.update(
            {
                "Urlaubsfunktion_Tage": (19063, 0),
                "InbetriebnahmeAbgeschlossen": (68, 0),
            }
        )
        self.assertFalse(self.api.discover(telemetry()).configuration)
        self.values["InbetriebnahmeAbgeschlossen"] = (68, 1)
        cap = next(
            c
            for c in self.api.discover(telemetry()).configuration.values()
            if c.setting.name == "Urlaubsfunktion_Tage"
        )
        self.assertEqual(cap.value, 0)
        for invalid in (-1, 201, 0.5):
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(telemetry(), cap, invalid)
        self.session.write_verified.assert_not_called()

        def write(address, index, value, changeset, *, save):
            self.assertEqual(
                (address, index, changeset, save), (0x7112, 19063, 0x2734DABC, True)
            )
            self.values["Urlaubsfunktion_Tage"] = (index, value)

        self.session.write_verified.side_effect = write
        changed = self.api.set_configuration(telemetry(), cap, 7)
        self.assertEqual(changed.value, 7)
        self.assertEqual(self.api.set_configuration(telemetry(), changed, 0).value, 0)
        self.values["InbetriebnahmeAbgeschlossen"] = (68, 0)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), changed, 1)
        self.assertEqual(self.session.write_verified.call_count, 2)

    def test_native_heating_mode_respects_coupling_and_holiday(self):
        self.session.read.return_value = 0x2734DABC
        master = "Heizung_Heizkreis1"
        follower = "Heizung_Heizkreis2"
        self.values.update(
            {
                master + "_Type": (13684, 1),
                master + "_Aktiviert_Modus": (13689, 1),
                master + "_Betriebsart": (14014, 0),
                master + "_OUrlaub": (14176, 0),
                follower + "_Type": (14179, 1),
                follower + "_Aktiviert_Modus": (14184, 1),
                follower + "_Betriebsart": (14509, 0),
                follower + "_Kopplung": (14534, 1),
                follower + "_OUrlaub": (14671, 0),
                "Urlaubsfunktion_Tage": (19063, 0),
            }
        )
        hints = {
            name: parameters.ParameterObservation(index, raw, "read")
            for name, (index, raw) in self.values.items()
            if name.endswith("_Type")
        }

        def controls():
            return {
                cap.setting.name: cap
                for cap in self.api.discover(telemetry(), hints).configuration.values()
            }

        cap = controls()[master + "_Betriebsart"]
        self.assertEqual(cap.value, "Auto")
        self.assertNotIn(follower + "_Betriebsart", controls())
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, "Holiday")
        self.session.write_verified.assert_not_called()

        def write(address, index, value, changeset, *, save):
            self.assertEqual((address, changeset, save), (0x7112, 0x2734DABC, True))
            name = {14014: master, 14509: follower}[index] + "_Betriebsart"
            self.values[name] = (index, value)

        self.session.write_verified.side_effect = write
        day = self.api.set_configuration(telemetry(), cap, "Day")
        self.assertEqual(day.value, "Day")
        self.assertEqual(day.unique_id, cap.unique_id)
        self.api.set_configuration(telemetry(), day, "Day")
        self.session.write_verified.assert_called_once()
        self.values["Urlaubsfunktion_Tage"] = (19063, 7)
        holiday = self.api.set_configuration(telemetry(), day, "Holiday")
        self.assertEqual(holiday.value, "Holiday")
        self.values[master + "_OUrlaub"] = (14176, 1)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), holiday, "Auto")
        self.assertEqual(self.session.write_verified.call_count, 2)
        self.values["Urlaubsfunktion_Tage"] = (19063, 0)
        self.assertEqual(
            self.api.set_configuration(telemetry(), holiday, "Auto").value, "Auto"
        )
        self.values[follower + "_Kopplung"] = (14534, 0)
        independent = controls()[follower + "_Betriebsart"]
        self.assertEqual(
            self.api.set_configuration(telemetry(), independent, "Night").value,
            "Night",
        )
        self.values[follower + "_Kopplung"] = (14534, 1)
        with self.assertRaises(parameters.ConfigurationConstraintRejected) as rejected:
            self.api.set_configuration(telemetry(), independent, "Off")
        self.assertTrue(rejected.exception.inactive)
        self.assertEqual(self.session.write_verified.call_count, 4)

        # Missing coupling evidence still rejects a write but is not proof
        # of inactive topology. Do not silently convert missing data to zero.
        self.values.pop(follower + "_Kopplung")
        with self.assertRaises(parameters.VBusError) as rejected:
            self.api.set_configuration(telemetry(), independent, "Off")
        self.assertFalse(getattr(rejected.exception, "inactive", False))
        self.assertEqual(self.session.write_verified.call_count, 4)

    def test_heating_curve_checks_live_mode_and_quantization(self):
        self.session.read.return_value = 0x2734DABC
        setting = bx_plus.BX_PLUS_HEATING_SETTINGS[0]
        installed = setting.installed_by
        active, mode = setting.dependencies
        self.values.update(
            {
                installed.name: (installed.index, 1),
                active.name: (active.index, 1),
                mode.name: (mode.index, 1),
                setting.name: (setting.index, 12),
            }
        )
        hints = {
            installed.name: parameters.ParameterObservation(installed.index, 1, "read")
        }
        cap = next(
            cap
            for cap in self.api.discover(telemetry(), hints).configuration.values()
            if cap.setting.name == setting.name
        )
        self.assertEqual(cap.value, 1.2)

        def write(address, index, value, changeset, *, save):
            self.assertEqual((index, value, save), (setting.index, 15, True))
            self.values[setting.name] = (index, value)
            return value

        self.session.write_verified.side_effect = write
        self.assertEqual(self.api.set_configuration(telemetry(), cap, 1.5).value, 1.5)
        self.values[mode.name] = (mode.index, 2)
        self.assertFalse(
            any(
                cap.setting.name == setting.name
                for cap in self.api.discover(telemetry(), hints).configuration.values()
            )
        )
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, 1.6)
        self.session.write_verified.assert_called_once()

    def test_read_only_pump_group_registration_is_shared_between_relays(self):
        self.session.read.return_value = 0x2734DABC
        self.activate_modules()
        settings = bx_plus.BX_PLUS_PUMP_SETTINGS[10:14]
        self.assertEqual({setting.owner_relay for setting in settings}, {1, 2})
        for setting in settings:
            role = setting.optional_role
            self.values[role.name] = (role.index, 2)
            self.values[setting.name] = (
                setting.index,
                30 if "MinDrehzahl" in setting.name else 80,
            )
        self.values.update(
            {
                "Relais_Modul1_R2_Handbetrieb": (2187, 2),
                "Relais_Modul1_R2_ODrehzahl": (2183, 1),
            }
        )
        inventory = parameters.device_inventory({**telemetry(), **module(1)})
        profile, controller = parameters.find_profile(inventory)
        with patch.object(
            parameters, "_read_group", wraps=parameters._read_group
        ) as read:
            observed = parameters._read_settings(
                self.session,
                profile,
                0x2734DABC,
                settings,
                controller,
                inventory,
                reasons={},
            )
            self.assertEqual(len(observed), 4)
            self.assertEqual(read.call_count, 1)
            self.assertEqual(read.call_args.args[6], (1, 2))
        self.values["Relais_Modul1_R2_Handbetrieb"] = (2187, 1)
        observed = parameters._read_settings(
            self.session,
            profile,
            0x2734DABC,
            settings,
            controller,
            inventory,
            reasons={},
        )
        self.assertEqual({cap.setting.owner_relay for cap in observed.values()}, {1})

    def test_read_only_relay_layout_reuses_only_exact_stored_speed_index(self):
        inventory = parameters.device_inventory(telemetry())
        profile, _ = parameters.find_profile(inventory)
        changeset = profile.configuration_changeset
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(profile.address, changeset)
        vbus = importlib.import_module(f"{PACKAGE}.vbus")
        session = vbus.VBusSession(Mock())
        session._target_address = profile.address
        indices = {"Schema": profile.schema_index, NAME: 2019, SPEED: 2015}
        values = {0: changeset, profile.schema_index: 0, 2019: 2, 2015: 1}
        session.resolve = Mock(side_effect=lambda address, name: indices.get(name))
        session.read = Mock(side_effect=lambda address, index: values[index])
        vendor = catalogue.Catalog(
            source.digest,
            tuple(
                catalogue.Definition(
                    name,
                    indices[name],
                    "unspecified",
                    "Number",
                    {"type_chain": ["Number"], "rpt_storage": "preferences"},
                )
                for name in (NAME, SPEED)
            ),
            source,
        )
        expected = {NAME: 2019, SPEED: 2015}
        parameters._checked_parameters(
            session, profile, changeset, {"Schema": profile.schema_index}
        )
        session.resolve.reset_mock()
        session.read.reset_mock()
        ordinary = parameters._checked_parameters(session, profile, changeset, expected)
        dynamic_reads = session.read.call_count
        self.assertEqual(
            [call.args[1] for call in session.resolve.call_args_list], [NAME, SPEED]
        )
        session.resolve.reset_mock()
        session.read.reset_mock()
        self.assertEqual(
            parameters._checked_parameters(
                session, profile, changeset, expected, catalog=vendor
            ),
            ordinary,
        )
        self.assertEqual(session.read.call_count, dynamic_reads)
        self.assertEqual(
            [call.args[1] for call in session.resolve.call_args_list], [NAME]
        )
        # A new grant cannot borrow the previous Schema proof.
        session._verified_read_schema = None
        indices["Schema"] += 1
        with self.assertRaisesRegex(parameters.VBusError, "layout"):
            parameters._checked_parameters(
                session, profile, changeset, expected, catalog=vendor
            )

    def test_fixed_relay_dependency_reads_settle_only_verified_inactive_controls(self):
        self.session.read.return_value = 0x2734DABC
        self.activate_modules()
        settings = bx_plus.BX_PLUS_PUMP_SETTINGS[10:12]
        role = settings[0].optional_role
        self.values[role.name] = (role.index, 2)
        for setting, value in zip(settings, (30, 80), strict=True):
            self.values[setting.name] = (setting.index, value)
        data = {**telemetry(), **module(1)}
        hints = {role.name: parameters.ParameterObservation(role.index, 2, "read")}
        initial = self.api.discover(data, hints)
        names = {setting.name for setting in settings}
        self.assertTrue(
            names.issubset(cap.setting.name for cap in initial.configuration.values())
        )
        previous = initial.invalidate_configuration(names)
        for speed, mode, inactive in (
            (0, 0, True),
            (0, 2, True),
            (0, 4, True),
            (0, 42, False),
            (None, 2, False),
            (None, 4, False),
            (1, 3, False),
            (1, 2, False),
        ):
            with self.subTest(speed=speed, mode=mode):
                self.values[M1_NAME] = (2173, mode)
                if speed is None:
                    self.values.pop(M1_SPEED, None)
                else:
                    self.values[M1_SPEED] = (2169, speed)
                result = self.api.discover(
                    data,
                    hints,
                    previous=previous,
                    scope=parameters.RefreshScope(names=frozenset(names)),
                ).reconcile(previous)
                self.assertEqual(
                    {
                        name
                        for name in names
                        if result.property_reasons.get(name) == "inactive"
                    },
                    names if inactive else set(),
                )
                self.assertEqual(
                    result.unresolved_control_reads(previous, names),
                    set() if inactive or (speed == 1 and mode == 2) else names,
                )
        self.session.write_verified.assert_not_called()

    def test_pump_speed_requires_registered_speed_controlled_pump_and_pair(self):
        self.session.read.return_value = 0x2734DABC
        self.activate_modules()
        minimum, maximum = bx_plus.BX_PLUS_PUMP_SETTINGS[10:12]
        role = minimum.optional_role
        self.values.update(
            {
                role.name: (role.index, 2),
                minimum.name: (minimum.index, 30),
                maximum.name: (maximum.index, 80),
            }
        )
        hints = {role.name: parameters.ParameterObservation(role.index, 2, "read")}
        data = {**telemetry(), **module(1)}

        def controls():
            return {
                cap.setting.name: cap
                for cap in self.api.discover(data, hints).configuration.values()
            }

        caps = controls()
        self.assertEqual(set(caps), {minimum.name, maximum.name})
        self.assertEqual(caps[minimum.name].device.address, 0x6651)

        def write(address, index, value, changeset, *, save):
            self.assertTrue(save)
            self.values[minimum.name] = (index, value)
            return value

        self.session.write_verified.side_effect = write
        self.assertEqual(
            self.api.set_configuration(data, caps[minimum.name], 40).value, 40
        )
        for value in (19, 81, 40.5):
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(data, caps[minimum.name], value)
        for name, index, invalid, valid in (
            (role.name, role.index, 3, 2),
            (M1_SPEED, 2169, 0, 1),
            (M1_NAME, 2173, 1, 2),
            ("Modul1_Aktiviert", 191, 0, 1),
        ):
            self.values[name] = (index, invalid)
            self.assertFalse(controls())
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(data, caps[minimum.name], 50)
            self.values[name] = (index, valid)
        self.session.write_verified.assert_called_once()

    def test_pump_native_speed_control_without_volatile_role(self):
        self.session.read.return_value = 0x2734DABC
        self.values.update(
            {
                "Relais_Regler_R1_Handbetrieb": (1977, 2),
                "Relais_Regler_R1_ODrehzahl": (1973, 1),
                "Relais_Regler_R1_MinDrehzahl": (1974, 30),
                "Relais_Regler_R1_MaxDrehzahl": (1975, 80),
            }
        )

        def pumps():
            return {
                cap.setting.name: cap
                for cap in self.api.discover(telemetry()).configuration.values()
                if cap.setting.owner_relay is not None
            }

        name = "Relais_Regler_R1_MinDrehzahl"
        caps = pumps()
        self.assertEqual(len(caps), 2)
        cap = caps[name]

        def write(address, index, value, changeset, *, save):
            self.assertEqual((address, index, value, save), (0x7112, 1974, 40, True))
            self.values[name] = (index, value)
            return value

        self.session.write_verified.side_effect = write
        self.assertEqual(self.api.set_configuration(telemetry(), cap, 40).value, 40)
        # Explicit non-pump role and wrong resolved index remain disqualifying.
        role = "Relais_Regler_R1_AktorFunktion"
        for row in ((1971, 3), (1972, 2)):
            self.values[role] = row
            self.assertFalse(pumps())
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(telemetry(), cap, 50)
        del self.values[role]
        self.values["Relais_Regler_R1_ODrehzahl"] = (1973, 0)
        self.assertFalse(pumps())
        self.session.write_verified.assert_called_once()

    def test_transfer_thresholds_use_independent_sensors_and_selected_alias(self):
        self.session.read.return_value = 0x2734DABC
        name = "Anlage_Wf1_Feststoffkessel_TMin"
        target = next(
            setting
            for setting in bx_plus.BX_PLUS_TRANSFER_SETTINGS
            if setting.name == name and setting.unit == "°C"
        )
        self.values.update(
            {
                "Anlage_Wf1_Type": (6559, 6),
                "Anlage_Wf1_Aktiviert_Modus": (6566, 1),
                "TemperatureHysteresisSelector": (60, 0),
                name: (6675, 600),
                name + "_C": (6676, 600),
                "Anlage_Wf1_Feststoffkessel_TMax": (6672, 600),
                "Anlage_Wf1_Feststoffkessel_TMax_C": (6673, 600),
            }
        )
        hints = {"Anlage_Wf1_Type": parameters.ParameterObservation(6559, 6, "read")}

        def controls():
            return {
                cap.setting.name: cap
                for cap in self.api.discover(telemetry(), hints).configuration.values()
            }

        cap = controls()[name]
        self.assertEqual(cap.setting, target)
        self.assertEqual(cap.value, 60)

        def write(address, index, value, changeset, *, save):
            self.assertEqual((address, index, value, save), (0x7112, 6675, 650, True))
            self.values[name] = (index, value)
            self.values[name + "_C"] = (index + 1, value)
            return value

        self.session.write_verified.side_effect = write
        # Different sensors: a source minimum above the sink maximum is valid.
        self.assertEqual(self.api.set_configuration(telemetry(), cap, 65).value, 65)
        for invalid in (96, 3, 65.5):
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(telemetry(), cap, invalid)
        self.values[name + "_C"] = (6676, 600)
        self.assertNotIn(name, controls())
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, 70)
        self.session.write_verified.assert_called_once()

    def test_optional_transfer_controls_follow_existing_function_options(self):
        block = next(
            s
            for s in bx_plus.BX_PLUS_DIFFERENTIAL_SETTINGS
            if s.name == "Anlage_Wf1_Funktionsblock_dTEin" and s.unit == "K"
        )
        values = {
            "Anlage_Wf1_Type": 9,
            "Anlage_Wf1_Aktiviert_Modus": 2,
            "TemperatureHysteresisSelector": 0,
            "Anlage_Wf1_Funktionsblock_ODifferenz": 1,
        }
        for parent, _, child, _ in block.compound_mirrors:
            raw = {"dTEin": 50, "dTAus": 30, "dTSoll": 100}[parent.rsplit("_", 1)[1]]
            values[parent] = values[child] = raw
        self.assertTrue(block.accepts(values, block.encode(6)))
        self.assertFalse(block.accepts(values, block.encode(3)))
        values["Anlage_Wf1_Funktionsblock_ODifferenz"] = 0
        self.assertFalse(block.accepts(values))

        mixer = next(
            s
            for s in bx_plus.BX_PLUS_SOLID_FUEL_MIXER_SETTINGS
            if s.name == "Anlage_Wf1_Feststoffkessel_Mischer_dtIntervall"
        )
        values.update(
            {
                "Anlage_Wf1_Type": 6,
                "Anlage_Wf1_Feststoffkessel_OMischer": 1,
                mixer.name: 4,
            }
        )
        self.assertTrue(mixer.accepts(values, mixer.encode(5)))
        values["Anlage_Wf1_Feststoffkessel_OMischer"] = 0
        self.assertFalse(mixer.accepts(values))
        target = next(
            s
            for s in bx_plus.BX_PLUS_TRANSFER_SETTINGS
            if s.name == "Anlage_Wf1_Feststoffkessel_Zieltemperatur_TZiel"
            and s.unit == "°C"
        )
        values.update(
            {
                "Anlage_Wf1_Feststoffkessel_OZieltemperatur": 1,
                target.name: 650,
                target.name + "_C": 650,
            }
        )
        self.assertTrue(target.accepts(values, target.encode(70)))
        values["Anlage_Wf1_Feststoffkessel_OZieltemperatur"] = 0
        self.assertFalse(target.accepts(values))

    def test_heating_comfort_requires_applicable_native_configuration(self):
        settings = bx_plus.BX_PLUS_HEATING_COMFORT_SETTINGS
        night = next(
            s
            for s in settings
            if s.name == "Heizung_Heizkreis1_dTNachtkorrektur" and s.unit == "K"
        )
        values = {
            "Heizung_Heizkreis1_Type": 1,
            "Heizung_Heizkreis1_Aktiviert_Modus": 1,
            "Heizung_Heizkreis1_System": 0,
            "Heizung_Heizkreis1_Heizsystem": 1,
            "Heizung_Heizkreis1_OSchaltuhr": 1,
            "Heizung_Heizkreis1_ModusSchaltuhr": 0,
            "TemperatureHysteresisSelector": 0,
            night.name: -50,
            night.name + "_K": -50,
        }
        self.assertTrue(night.accepts(values, night.encode(-6)))
        self.assertFalse(night.accepts(values, -201))
        values["Heizung_Heizkreis1_ModusSchaltuhr"] = 1
        self.assertFalse(night.accepts(values))
        room = next(
            s
            for s in settings
            if s.name == "Heizung_Heizkreis1_Raumthermostat1_TRaum" and s.unit == "°C"
        )
        values.update(
            {
                "Heizung_Heizkreis1_Raumthermostat1_Option": 1,
                "Heizung_Heizkreis1_Raumthermostat1_Aktiviert": 1,
                "Heizung_Heizkreis1_Raumthermostat1_Typ": 0,
                "Heizung_Heizkreis1_Raumthermostat1_Sensor1_Nr": 2,
                room.name: 200,
                room.name + "_C": 200,
            }
        )
        self.assertTrue(room.accepts(values, room.encode(21)))
        setback = next(
            s
            for s in settings
            if s.name == "Heizung_Heizkreis1_Raumthermostat1_dTAbsenkung"
            and s.unit == "K"
        )
        values.update({setback.name: 50, setback.name + "_K": 50})
        self.assertFalse(setback.accepts(values))
        values["Heizung_Heizkreis1_Raumthermostat1_OSchaltuhr"] = 1
        self.assertTrue(setback.accepts(values, setback.encode(6)))
        values["Heizung_Heizkreis1_Raumthermostat1_Sensor1_Nr"] = 0
        self.assertFalse(setback.accepts(values))
        self.assertFalse(room.accepts(values))
        values["Heizung_Heizkreis1_Raumthermostat1_Sensor1_Nr"] = 2
        cutoff = next(
            s
            for s in settings
            if s.name == "Heizung_Heizkreis1_TSommerNacht" and s.unit == "°C"
        )
        clock = next(
            s for s in settings if s.name == "Heizung_Heizkreis1_tSommerTagEin"
        )
        values.update(
            {
                "Heizung_Heizkreis1_OHeizgrenze": 1,
                "Heizung_Heizkreis1_Sensor2_Nr": 3,
                "Heizung_Heizkreis1_Heizgrenze": 1,
                cutoff.name: 140,
                cutoff.name + "_C": 140,
                clock.name: 540,
            }
        )
        self.assertTrue(cutoff.accepts(values, cutoff.encode(15)))
        self.assertTrue(clock.accepts(values, clock.encode(555)))
        self.assertFalse(clock.accepts(values, 556))
        values["Heizung_Heizkreis1_Heizgrenze"] = 0
        self.assertFalse(cutoff.accepts(values))
        self.assertFalse(clock.accepts(values))
        values["Heizung_Heizkreis1_Raumthermostat1_Typ"] = 1
        self.assertFalse(room.accepts(values))
        values["Heizung_Heizkreis1_Raumthermostat1_Typ"] = 0
        values["Heizung_Heizkreis1_System"] = 1
        self.assertFalse(room.accepts(values))

    def test_loading_pair_rejects_bad_sibling_and_keeps_topology_unchanged(self):
        setting = next(
            candidate
            for candidate in bx_plus.BX_PLUS_LOADING_SETTINGS
            if candidate.name == "Heizung_Wf1_ThBwErwaermung_TEin"
            and candidate.unit == "°C"
        )
        values = {
            "Heizung_Wf1_Type": 2,
            "Heizung_Wf1_Aktiviert_Modus": 2,
            "Heizung_Wf1_ThBwErwaermung_Modus": 0,
            "TemperatureHysteresisSelector": 0,
            "Heizung_Wf1_ThBwErwaermung_TEin": 450,
            "Heizung_Wf1_ThBwErwaermung_TEin_C": 450,
            "Heizung_Wf1_ThBwErwaermung_TAus": 550,
            "Heizung_Wf1_ThBwErwaermung_TAus_C": 550,
        }
        self.assertEqual(setting.native_slot, ("Heizung_Wf1", "Heizung_Wf", 1))
        self.assertTrue(setting.accepts(values, setting.encode(50)))
        self.assertFalse(setting.accepts(values, setting.encode(55)))
        values["Heizung_Wf1_ThBwErwaermung_Modus"] = 1
        self.assertTrue(setting.accepts(values, setting.encode(50)))
        values["Heizung_Wf1_ThBwErwaermung_TAus"] = 9999
        values["Heizung_Wf1_ThBwErwaermung_TAus_C"] = 9999
        self.assertFalse(setting.accepts(values, setting.encode(50)))

    def test_thermostat_preserves_orientation_and_switch_controlled_mode(self):
        setting = next(
            setting
            for setting in bx_plus.BX_PLUS_THERMOSTAT_SETTINGS
            if setting.name == "Anlage_Wf1_Funktionsblock_TTh1Ein"
            and setting.unit == "°C"
        )
        values = {
            "Anlage_Wf1_Type": 9,
            "Anlage_Wf1_Aktiviert_Modus": 2,
            "TemperatureHysteresisSelector": 0,
            "Anlage_Wf1_Funktionsblock_OThermostat1": 1,
            "Anlage_Wf1_Funktionsblock_TTh1Ein": 500,
            "Anlage_Wf1_Funktionsblock_TTh1Ein_C": 500,
            "Anlage_Wf1_Funktionsblock_TTh1Aus": 600,
            "Anlage_Wf1_Funktionsblock_TTh1Aus_C": 600,
        }
        self.assertTrue(setting.accepts(values))
        self.assertTrue(setting.accepts(values, setting.encode(55)))
        self.assertFalse(setting.accepts(values, setting.encode(60)))
        self.assertFalse(setting.accepts(values, setting.encode(65)))
        values["Anlage_Wf1_Funktionsblock_OThermostat1"] = 0
        self.assertFalse(setting.accepts(values))

    def test_circulation_runtime_requires_demand_mode_and_exact_seconds(self):
        self.session.read.return_value = 0x2734DABC
        setting = next(
            s
            for s in bx_plus.BX_PLUS_TIMING_SETTINGS
            if s.name == "Heizung_Wf1_Zirkulation_dtLaufzeit"
        )
        self.values.update(
            {
                "Heizung_Wf1_Type": (11266, 4),
                "Heizung_Wf1_Aktiviert_Modus": (11273, 2),
                "Heizung_Wf1_Zirkulation_Variante": (11405, 3),
                setting.name: (setting.index, 180),
            }
        )
        hints = {"Heizung_Wf1_Type": parameters.ParameterObservation(11266, 4, "read")}
        cap = next(
            cap
            for cap in self.api.discover(telemetry(), hints).configuration.values()
            if cap.setting.name == setting.name
        )
        self.assertEqual(cap.value, 180)
        self.assertEqual(cap.setting.unit, "s")
        self.assertEqual(cap.setting.encode(195), 195)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, 191)
        self.values["Heizung_Wf1_Zirkulation_Variante"] = (11405, 1)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, 195)
        self.session.write_verified.assert_not_called()

    def test_verified_configuration_save_and_reconnect(self):
        self.session.read.return_value = 0x2734DABC
        self.values["AutoSommerWinterzeit"] = (56, 1)
        self.values["TemperatureHysteresisSelector"] = (60, 0)
        observed = self.api.discover(telemetry()).configuration
        self.assertEqual(len(observed), 2)
        capability = next(
            cap
            for cap in observed.values()
            if cap.setting.name == "TemperatureHysteresisSelector"
        )
        self.assertEqual(capability.value, "°C")
        self.session.write_verified.assert_not_called()
        before = self.connect.call_count

        def write(address, index, value, changeset, *, save):
            self.assertEqual(
                (address, index, value, changeset, save),
                (0x7112, 60, 1, 0x2734DABC, True),
            )
            self.values["TemperatureHysteresisSelector"] = (60, 1)
            return value

        self.session.write_verified.side_effect = write
        result = self.api.set_configuration(telemetry(), capability, "°F")
        self.assertEqual(result.value, "°F")
        self.assertEqual(self.connect.call_count, before + 2)
        self.session.write_verified.assert_called_once()
        self.api.set_configuration(telemetry(), result, "°F")
        self.session.write_verified.assert_called_once()
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), result, "invalid")
        self.values["TemperatureHysteresisSelector"] = (61, 1)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), result, "°C")
        self.session.write_verified.assert_called_once()

    def test_configuration_reconnect_mismatch_never_resaves(self):
        self.session.read.return_value = 0x2734DABC
        self.values["AutoSommerWinterzeit"] = (56, 1)
        cap = next(iter(self.api.discover(telemetry()).configuration.values()))
        self.session.write_verified.return_value = 0
        with self.assertRaisesRegex(parameters.VBusError, "reconnect readback"):
            self.api.set_configuration(telemetry(), cap, False)
        self.session.write_verified.assert_called_once()
        self.session.read.return_value = 12345
        self.assertEqual(self.api.discover(telemetry()).configuration, {})

    def test_native_function_changes_without_rescanning_capture(self):
        from dataclasses import replace

        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        settings = tuple(
            parameters.Setting(
                f"Value{i}",
                200 + i,
                f"Value {i}",
                "number",
                True,
                limits=("0", "10", "1", "1"),
                installed_by=parameters_configuration.Dependency(
                    f"Type{i}", 300 + i, (1,)
                ),
            )
            for i in range(5)
        )
        definitions = tuple(
            catalogue.Definition(
                setting.name,
                setting.index,
                "unspecified",
                "Number",
                {"type_chain": ["Number"], "minimum": "0", "maximum": "10"},
            )
            for setting in settings
        ) + tuple(
            catalogue.Definition(
                setting.installed_by.name,
                setting.installed_by.index,
                "unspecified",
                "Selector",
                {},
            )
            for setting in settings
        )
        source = catalogue.source_for(0x7112, 0x2734DABC)
        vendor = catalogue.Catalog(source.digest, definitions, source)
        profile = replace(parameters.PROFILES[0], settings=settings)
        self.session.read.return_value = 0x2734DABC
        for i in range(5):
            self.values[f"Type{i}"] = (300 + i, 0)
            self.values[f"Value{i}"] = (200 + i, 5)
        # A refused/unresolved selector is attempted but never a valid read.
        del self.values["Type0"]
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(parameters, "INITIAL_SELECTORS_PER_REFRESH", 4),
        ):
            first = self.api.discover(telemetry(), {}, vendor)
            self.assertEqual(len(first.selector_hints), 4)
            self.assertEqual(first.selector_total, 5)
            self.assertEqual(
                first.selector_coverage,
                {
                    "total": 5,
                    "attempted": 4,
                    "observed": 3,
                    "cached": 0,
                    "refused": 0,
                    "unresolved": 1,
                    "layout_mismatch": 0,
                    "pending": 1,
                },
            )
            self.assertFalse(first.configuration)
            stored = json.loads(json.dumps(first.inventory_checkpoint()))
            restored = parameters.RelayDiscovery.restore_inventory(
                stored, profile, first.controller, first.changeset, vendor
            )
            self.assertFalse(restored.configuration)
            self.assertFalse(restored.capabilities)
            self.assertEqual(restored.selector_hints, first.selector_hints)
            self.assertEqual(
                set(first.selector_observation_times), set(first.selector_hints)
            )
            self.assertEqual(
                restored.selector_observation_times, first.selector_observation_times
            )
            self.assertTrue(all(len(row) == 3 for row in stored["selectors"].values()))
            legacy = json.loads(json.dumps(stored))
            legacy.pop("selector_observed_at")
            old = parameters.RelayDiscovery.restore_inventory(
                legacy, profile, first.controller, first.changeset, vendor
            )
            self.assertEqual(old.cached_selectors, restored.cached_selectors)
            self.assertFalse(old.selector_observation_times)
            legacy["selector_observed_at"] = {"Type1": "invalid"}
            compatible = parameters.RelayDiscovery.restore_inventory(
                legacy, profile, first.controller, first.changeset, vendor
            )
            self.assertIn("Type0", compatible.cached_selectors)
            self.assertNotIn("Type0", compatible.selector_observation_times)
            self.assertNotIn("Type1", compatible.selector_hints)
            self.assertNotIn("Type1", compatible.selector_observation_times)
            self.assertEqual(restored.selector_coverage["observed"], 0)
            self.assertEqual(restored.selector_coverage["cached"], 4)
            self.assertEqual(restored.selector_coverage["pending"], 1)
            stored["selectors"]["Type1"][0] += 1
            invalid = parameters.RelayDiscovery.restore_inventory(
                stored, profile, first.controller, first.changeset, vendor
            )
            self.assertNotIn("Type1", invalid.selector_hints)
            self.values["Type4"] = (304, 1)
            historical = {
                **first.selector_hints,
                "Type1": parameters.ParameterObservation(999, 0, "read"),
            }
            self.session.read_parameter_observations.reset_mock()
            seeded = self.api.discover(telemetry(), historical, vendor)
            read_names = {
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            }
            self.assertEqual(seeded.cached_selectors, {"Type3"})
            self.assertFalse(read_names & seeded.cached_selectors)
            self.assertTrue({"Type0", "Type1", "Type2", "Type4"} <= read_names)
            self.assertEqual(seeded.selector_coverage["observed"], 3)
            self.assertEqual(seeded.selector_coverage["pending"], 0)
            self.assertEqual(
                {cap.setting.name for cap in seeded.configuration.values()},
                {"Value4"},
            )
            self.session.read_parameter_observations.reset_mock()
            second = self.api.discover(telemetry(), {}, vendor, restored)
            read_names = {
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            }
            # Fill the unused first-pass budget with retained selectors,
            # without renewing the remaining historical row prematurely.
            self.assertTrue({"Type0", "Type1", "Type2", "Type4"} <= read_names)
            self.assertNotIn("Type3", read_names)
            self.assertEqual(len(second.selector_hints), 5)
            self.assertEqual(second.selector_total, 5)
            self.assertEqual(second.selector_coverage["observed"], 3)
            self.assertEqual(second.cached_selectors, {"Type3"})
            self.assertEqual(second.selector_coverage["cached"], 1)
            self.assertEqual(second.selector_coverage["pending"], 0)
            for name in second.cached_selectors:
                self.assertEqual(
                    second.selector_observation_times[name],
                    first.selector_observation_times[name],
                )
            self.assertIn("Type4", second.selector_observation_times)
            capability = next(iter(second.configuration.values()))
            self.assertEqual(capability.setting.name, "Value4")
            self.assertEqual(capability.value, 5)
            self.values["Type0"] = (300, 1)
            self.values["Type4"] = (304, 0)
            third = self.api.discover(telemetry(), {}, vendor, second)
            # Complete the remaining retained cohort first. The old
            # positive Value4 hint must not admit a now-inactive setting.
            self.assertFalse(third.cached_selectors)
            self.assertNotIn(capability.unique_id, third.configuration)
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(telemetry(), capability, 6, vendor)
            # Ordinary rotation retries the previously unresolved selector.
            # The newly enabled Value0 must become live without a capture.
            fourth = self.api.discover(telemetry(), {}, vendor, third).reconcile(second)
            self.assertEqual(fourth.selector_coverage["observed"], 5)
            self.assertEqual(
                [cap.setting.name for cap in fourth.configuration.values()],
                ["Value0"],
            )
            self.assertEqual(fourth.property_quality(capability.unique_id), "inactive")
            self.assertNotIn(capability.unique_id, fourth.configuration)
        self.session.write_verified.assert_not_called()

    def test_dependency_index_preserves_all_profile_relationships(self):
        from dataclasses import replace

        profile = parameters.PROFILES[0]
        changeset = profile.configuration_changeset
        expected = {}
        weekly = {}
        for setting in profile.settings:
            for name in setting.expected:
                expected.setdefault(name, []).append(setting)
        for owner in profile.weekly_owners:
            for name in owner.expected:
                weekly.setdefault(name, set()).add(owner.name)
        for name in expected.keys() | weekly.keys():
            self.assertEqual(
                profile.dependent_settings(changeset, name),
                tuple(expected.get(name, ())),
            )
            self.assertEqual(
                profile.affected_weekly_owners(changeset, name),
                weekly.get(name, set()),
            )
        self.assertEqual(profile.dependent_settings(changeset + 1, "Schema"), ())
        self.assertEqual(profile.affected_weekly_owners(changeset + 1, "Schema"), set())
        replacement = replace(profile, settings=(), weekly_owners=())
        name = next(iter(expected))
        self.assertEqual(replacement.dependent_settings(changeset, name), ())
        name = next(iter(weekly))
        owners = profile.affected_weekly_owners(changeset, name)
        owners.clear()
        self.assertEqual(profile.affected_weekly_owners(changeset, name), weekly[name])
        self.assertEqual(replacement.affected_weekly_owners(changeset, name), set())

    def test_profile_binding_review_reports_mismatch_and_keeps_valid_control(self):
        from dataclasses import replace

        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        base = parameters.PROFILES[0]
        setting = next(s for s in base.settings if s.name == "AutoSommerWinterzeit")
        another = next(
            s for s in base.settings if s.name == "TemperatureHysteresisSelector"
        )
        profile = replace(
            base,
            settings=(setting, another),
            weekly_owners=(),
            weekly_factory=None,
            menu_review=None,
        )
        source = catalogue.source_for(base.address, base.configuration_changeset)
        definitions = (
            catalogue.Definition(
                setting.name,
                setting.index,
                "unspecified",
                "Boolean",
                {"type_chain": ["Boolean"]},
            ),
            catalogue.Definition(
                another.name, another.index + 1, "unspecified", "Enum", {}
            ),
        )
        vendor = catalogue.Catalog(source.digest, definitions, source)
        bound, rejected = profile.binding_review(source.changeset, vendor)
        self.assertEqual(bound, (setting,))
        self.assertEqual(
            rejected, {another.name: ("Catalogue contract layout differs",)}
        )
        with patch.object(
            parameters, "bind_setting", wraps=parameters.bind_setting
        ) as bind:
            self.assertIs(profile.settings_for(source.changeset, vendor), bound)
            self.assertEqual(
                profile.binding_review(source.changeset, vendor)[1], rejected
            )
            bind.assert_not_called()
            # A different catalogue with the same advertised digest cannot
            # inherit a previously approved binding.
            replacement = catalogue.Catalog(source.digest, (), source)
            self.assertEqual(profile.settings_for(source.changeset, replacement), ())
            self.assertEqual(bind.call_count, 2)
            # A changed profile must likewise compile its own contracts.
            alternate = replace(profile, settings=(another,))
            self.assertEqual(alternate.settings_for(source.changeset, vendor), ())
            self.assertEqual(bind.call_count, 3)
        rejected.clear()
        self.assertEqual(
            profile.binding_review(source.changeset, vendor)[1],
            {another.name: ("Catalogue contract layout differs",)},
        )
        self.assertEqual(profile.binding_review(source.changeset + 1, vendor), ((), {}))
        self.assertFalse(profile.weekly_owners)
        self.assertIsNone(profile.menu_review)

    def test_profile_read_predicates_and_index_share_exact_binding(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        base = parameters.PROFILES[0]
        setting = next(s for s in base.settings if s.name == "AutoSommerWinterzeit")
        source = catalogue.source_for(base.address, base.configuration_changeset)
        definition = catalogue.Definition(
            setting.name,
            setting.index,
            "unspecified",
            "Boolean",
            {"type_chain": ["Boolean"]},
        )
        vendor = catalogue.Catalog(source.digest, (definition,), source)
        reference = MagicMock(return_value=())
        installation = MagicMock(return_value=())
        profile = replace(
            base,
            settings=(setting,),
            weekly_factory=None,
            native_reference_conditions=reference,
            native_installation_preference_conditions=installation,
        )
        state = parameters.RelayDiscovery(profile, {}, {}, changeset=source.changeset)
        first = state.native_preference_contracts(vendor)
        self.assertIs(first, state.native_preference_contracts(vendor))
        self.assertEqual(first[setting.name], (setting,))
        for _ in range(3):
            self.assertEqual(
                profile.reference_read_conditions(
                    "root", 1, definition.name, catalog=vendor
                ),
                (),
            )
            self.assertEqual(
                profile.installation_read_conditions(vendor, definition), ()
            )
        reference.assert_called_once()
        installation.assert_called_once()
        profile.reference_read_conditions("root", 2, definition.name, catalog=vendor)
        self.assertEqual(reference.call_count, 2)
        # A replacement catalogue, profile, or noncanonical definition must
        # not inherit even an otherwise identical static predicate.
        replacement = catalogue.Catalog(source.digest, (definition,), source)
        profile.reference_read_conditions(
            "root", 1, definition.name, catalog=replacement
        )
        replace(profile).reference_read_conditions(
            "root", 1, definition.name, catalog=vendor
        )
        self.assertEqual(reference.call_count, 4)
        profile.installation_read_conditions(
            vendor, replace(definition, index=definition.index + 1)
        )
        self.assertEqual(installation.call_count, 2)
        self.assertIsNot(first, state.native_preference_contracts(replacement))

    def test_verified_archive_reuses_only_exact_contents(self):
        import hashlib
        import io
        import tempfile
        import zipfile

        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.CATALOG_SOURCES[0]
        name = "Schema"
        xml = (
            f'<menu><value id="{name}" index="1" '
            f'idHash="{catalogue.parameter_hash(name)}">'
            '<type id="Number"/></value></menu>'
        ).encode()
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr(source.menu_member, xml)
        data = stream.getvalue()
        source = replace(source, digest=hashlib.sha256(data).hexdigest())
        self.addCleanup(catalogue._parse_verified_archive.cache_clear)
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(catalogue, "CATALOG_SOURCES", (source,)),
            patch.object(catalogue, "parse_menu", wraps=catalogue.parse_menu) as parse,
        ):
            path = Path(directory) / source.filename
            path.write_bytes(data)
            first = catalogue.load_catalog(path, source)
            self.assertTrue(first.matches(source.address, source.changeset))
            self.assertIs(catalogue.load_catalog(path, source), first)
            parse.assert_called_once()
            path.write_bytes(data + b"altered")
            with self.assertRaises(catalogue.CatalogError):
                catalogue.load_catalog(path, source)
            path.unlink()
            with self.assertRaises(catalogue.CatalogMissing):
                catalogue.load_catalog(path, source)
            path.write_bytes(data)
            self.assertIs(catalogue.load_catalog(path, source), first)
            parse.assert_called_once()

    def test_catalogue_provenance_never_changes_identity_or_authorizes_write(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        self.session.read.return_value = source.changeset
        self.values["AutoSommerWinterzeit"] = (56, 1)
        definition = catalogue.Definition(
            "AutoSommerWinterzeit",
            56,
            "unspecified",
            "Boolean",
            {"type_chain": ["Boolean"]},
        )
        vendor = catalogue.Catalog(source.digest, (definition,), source)
        unverified = catalogue.Catalog(source.digest, (definition,))
        data = telemetry()
        before = self.api.discover(data).configuration
        after = self.api.discover(data, {}, vendor).configuration
        self.assertEqual(set(before), set(after))
        uid = next(iter(before))
        self.assertEqual(before[uid].value, after[uid].value)
        self.assertEqual(self.api.discover(data, {}, unverified).configuration, {})
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(data, before[uid], False, unverified)
        self.session.write_verified.assert_not_called()

    def test_constant_flow_setpoint_respects_existing_protection(self):
        setting = next(
            s
            for s in bx_plus.BX_PLUS_HEATING_OPERATING_SETTINGS
            if s.name == "Heizung_Heizkreis1_TVorlaufVorgabe" and s.unit == "°C"
        )
        values = {
            "Heizung_Heizkreis1_Type": 1,
            "Heizung_Heizkreis1_Aktiviert_Modus": 1,
            "Heizung_Heizkreis1_System": 0,
            "Heizung_Heizkreis1_Heizsystem": 2,
            "TemperatureHysteresisSelector": 0,
        }
        for parent, _, child, _ in setting.compound_mirrors:
            raw = {
                "TVorlaufMin": 200,
                "TVorlaufMax": 500,
                "TVorlaufVorgabe": 450,
            }[parent.rsplit("_", 1)[1]]
            values[parent] = values[child] = raw
        self.assertTrue(setting.accepts(values, setting.encode(48)))
        self.assertFalse(setting.accepts(values, setting.encode(51)))
        self.assertFalse(setting.accepts(values, setting.encode(19)))
        values["Heizung_Heizkreis1_TVorlaufMax_C"] = 600
        self.assertFalse(setting.accepts(values, setting.encode(48)))

    def test_supplementary_heating_cooling_and_circulation_operating_constraints(self):
        settings = bx_plus.BX_PLUS_HEATING_OPERATING_SETTINGS
        root = "Heizung_Heizkreis1"
        prefix = root + "_Nachheizung"
        on = next(s for s in settings if s.name == prefix + "_dTEin" and s.unit == "K")
        early = next(s for s in settings if s.name == prefix + "_tFruehstart")
        values = {
            root + "_Type": 1,
            root + "_Aktiviert_Modus": 1,
            root + "_System": 0,
            root + "_ONachheizung": 1,
            prefix + "_Modus": 0,
            prefix + "_Aktiviert_Modus": 1,
            root + "_Relais6_Nr": 2,
            root + "_Sensor4_Nr": 4,
            prefix + "_dTEin": -50,
            prefix + "_dTEin_K": -50,
            prefix + "_dTAus": 50,
            prefix + "_dTAus_K": 50,
            prefix + "_tFruehstart": 60,
            "TemperatureHysteresisSelector": 0,
        }
        self.assertTrue(on.accepts(values, on.encode(-4.5)))
        self.assertFalse(on.accepts(values, on.encode(5)))
        self.assertFalse(early.accepts(values))
        values[prefix + "_OFruehstart"] = 1
        self.assertTrue(early.accepts(values, early.encode(90)))
        values[prefix + "_Modus"] = 1
        zone = next(
            s for s in settings if s.name == on.name and s.unit == "K" and s != on
        )
        self.assertFalse(on.accepts(values))
        self.assertFalse(zone.accepts(values))
        values[root + "_Sensor5_Nr"] = 5
        self.assertTrue(zone.accepts(values, zone.encode(-4.5)))
        clock = next(s for s in settings if s.name == root + "_Kuehlung_Timer_tEin")
        values.update(
            {
                clock.name: 540,
                root + "_Kuehlung_OTimer": 1,
                root + "_Kuehlung_Relais1_Nr": 3,
            }
        )
        self.assertFalse(clock.accepts(values))
        values[root + "_System"] = 2
        self.assertTrue(clock.accepts(values, clock.encode(555)))
        values[root + "_Kuehlung_OTimer"] = 0
        self.assertFalse(clock.accepts(values))
        pump = "Anlage_WTUmwaelzpumpe"
        duration = next(
            s
            for s in bx_plus.BX_PLUS_ADDITIONAL_OPERATING_SETTINGS
            if s.name == pump + "_RuhemodusDauer"
        )
        values = {
            pump + "_Relais_Nr": 2,
            pump + "_Aktiviert_Modus": 1,
            pump + "_ORuhemodus": 1,
            duration.name: 120,
        }
        self.assertTrue(duration.accepts(values, duration.encode(12.5)))
        self.assertFalse(duration.accepts(values, 126))
        values[pump + "_ORuhemodus"] = 0
        self.assertFalse(duration.accepts(values))

    def test_native_analogue_heating_flow_adjustment_requires_installed_feedback(self):
        root = "Heizung_RelaisAnforderung1"
        settings = bx_plus.BX_PLUS_HEATING_OPERATING_SETTINGS
        names = (
            root + "_Ausgang_dTSollVorlauf",
            root + "_Ausgang_Vorlauf_dTHysterese",
            root + "_Ausgang_Vorlauf_dVKorrektur",
            root + "_Ausgang_Vorlauf_dtIntervall",
        )
        offset, hysteresis, voltage, interval = (
            next(s for s in settings if s.name == name and s.unit in ("K", "V", "s"))
            for name in names
        )
        values = {
            root + "_Type": 1,
            root + "_Aktiviert_Modus": 1,
            root + "_OAusgang1": 1,
            root + "_Ausgang1_Nr": 1,
            root + "_Ausgang_OVorlauf": 1,
            root + "_Ausgang_Vorlauf_Sensor1_Nr": 2,
            "TemperatureHysteresisSelector": 0,
            offset.name: 50,
            offset.name + "_K": 50,
            hysteresis.name: 10,
            hysteresis.name + "_K": 10,
            voltage.name: 1,
            interval.name: 30,
        }
        for setting, value in (
            (offset, 7),
            (hysteresis, 1.5),
            (voltage, 0.2),
            (interval, 35),
        ):
            self.assertTrue(setting.accepts(values, setting.encode(value)))
        self.assertFalse(hysteresis.accepts(values, 11))
        self.assertFalse(voltage.accepts(values, 11))
        self.assertFalse(interval.accepts(values, 31))
        values[root + "_Ausgang_Vorlauf_Sensor1_Nr"] = 0
        self.assertTrue(offset.accepts(values))
        for setting in (hysteresis, voltage, interval):
            self.assertFalse(setting.accepts(values))
        values[root + "_Ausgang1_Nr"] = 0
        self.assertFalse(offset.accepts(values))

    def test_native_menu_review_reasons_do_not_grant_access(self):
        reason = bx_plus.native_menu_review_reason
        for name, expected in (
            ("Relais_Modul1_R1_Handbetrieb", "existing_relay_owner"),
            ("Wmz1_WertJahr_Wh", "runtime_or_history_preserved"),
            ("Heizung_Heizkreis1_Relais2_Nr", "hardware_or_topology_assignment"),
            (
                "Heizung_Heizkreis1_Kuehlung_Taupunkt_dTErhoehung",
                "protection_or_safety_configuration",
            ),
            (
                "Heizung_RelaisAnforderung1_Ausgang_Spannung1",
                "commissioning_or_control_scheme",
            ),
            ("Solar_Sp5_Vorrang", "unsupported_native_topology_slot"),
            (
                "Solar_Wf1_DrainBack_Befuellzeit",
                "hydraulic_applicability_review_required",
            ),
            (
                "Anlage_Wf16_Feststoffkessel_OMischer",
                "native_registration_clears_assignment",
            ),
            (
                "Anlage_Wf1_Funktionsblock_OVolumenstrom",
                "native_registration_clears_assignment",
            ),
            (
                "Heizung_Heizkreis7_Raumthermostat5_Option",
                "native_registration_clears_assignment",
            ),
            (
                "Heizung_Wf16_BwVorerwaermung_OVentil",
                "native_registration_clears_assignment",
            ),
            (
                "Heizung_Wf1_ThBwErwaermung_OLadepumpe",
                "native_registration_clears_assignment",
            ),
            (
                "Heizung_RelaisAnforderung2_Aktiviert_Modus",
                "native_function_registry_membership",
            ),
            (
                "Heizung_RelaisPumpe1_Aktiviert_Modus",
                "native_function_registry_membership",
            ),
            (
                "Heizung_RelaisVentil2_Aktiviert_Modus",
                "native_function_registry_membership",
            ),
            ("Heizung_Heizkreis1_OSchaltuhr", "program_option_review_required"),
            ("Solar_Spreizladung_dTDifferenz", "native_operating_contract_unverified"),
        ):
            self.assertEqual(reason(name), expected)

    def test_all_native_allocation_options_preserve_installed_assignments(self):
        names = {setting.name for setting in bx_plus.BX_PLUS_SETTINGS}
        for prefix, suffix in (
            ("Anlage_Wf", "Feststoffkessel_OMischer"),
            ("Anlage_Wf", "Funktionsblock_OVolumenstrom"),
            ("Heizung_Wf", "ThBwErwaermung_OLadepumpe"),
            ("Heizung_Wf", "BwVorerwaermung_OVentil"),
        ):
            for slot in range(1, 17):
                name = f"{prefix}{slot}_{suffix}"
                self.assertEqual(
                    bx_plus.native_menu_review_reason(name),
                    "native_registration_clears_assignment",
                )
                self.assertNotIn(name, names)

    def test_final_native_hardware_review_has_no_operational_writer(self):
        names = {setting.name for setting in bx_plus.BX_PLUS_SETTINGS}
        cases = {
            "Anlage_WTUmwaelzpumpe_Aktiviert_Modus": "native_menu_permanently_hidden",
            "Solar_OVorlaufSensor": "native_registration_clears_assignment",
            "Solar_ORuecklaufSensor": "native_registration_clears_assignment",
            "Solar_Wf1_DrainBack_OBooster": "native_registration_clears_assignment",
        }
        for circuit in range(1, 8):
            root = f"Heizung_Heizkreis{circuit}"
            cases[root + "_ONachheizung"] = "native_registration_clears_assignment"
            for suffix in ("OFernzugriff", "Fernzugriff_Modus"):
                cases[root + "_" + suffix] = "native_input_source_configuration"
            for room in range(1, 6):
                name = f"{root}_Raumthermostat{room}_Option"
                cases[name] = "native_registration_clears_assignment"
        for slot in range(1, 3):
            for family in ("Anforderung", "Pumpe", "Ventil"):
                root = f"Heizung_Relais{family}{slot}"
                cases[root + "_Aktiviert_Modus"] = "native_function_registry_membership"
            root = f"Heizung_RelaisAnforderung{slot}"
            for suffix in ("ORelais1", "OAusgang1"):
                cases[root + "_" + suffix] = "native_output_assignment_configuration"
        self.assertEqual(len(cases), 70)
        for name, reason in cases.items():
            self.assertEqual(bx_plus.native_menu_review_reason(name), reason)
            self.assertNotIn(name, names)

    def test_native_mixer_requires_assignments_and_full_hysteresis_margin(self):
        settings = bx_plus.BX_PLUS_HEATING_OPERATING_SETTINGS
        root = "Heizung_Heizkreis1"
        name = root + "_Mischer_dTEin"
        on = next(s for s in settings if s.name == name and s.unit == "K")
        off = next(
            s for s in settings if s.name == root + "_Mischer_dTAus" and s.unit == "K"
        )
        interval = next(s for s in settings if s.name == root + "_MischerIntervall")
        values = {
            root + "_Type": 1,
            root + "_Aktiviert_Modus": 1,
            root + "_System": 0,
            root + "_Sensor1_Nr": 1,
            root + "_Relais2_Nr": 2,
            root + "_Relais3_Nr": 3,
            interval.name: 4,
            on.name: 15,
            on.name + "_K": 15,
            off.name: 10,
            off.name + "_K": 10,
            "TemperatureHysteresisSelector": 0,
        }
        self.assertTrue(on.accepts(values, on.encode(1.5)))
        self.assertFalse(on.accepts(values, on.encode(1.4)))
        self.assertFalse(off.accepts(values, off.encode(1.1)))
        self.assertTrue(interval.accepts(values, interval.encode(6)))
        values[root + "_Relais3_Nr"] = 0
        self.assertFalse(interval.accepts(values))
        self.assertFalse(on.accepts(values))

    def test_native_cooling_settings_and_mixer_target_follow_assignments(self):
        root = "Heizung_Heizkreis1"
        prefix = root + "_Kuehlung"
        settings = bx_plus.BX_PLUS_HEATING_OPERATING_SETTINGS

        def find(suffix):
            return next(
                s for s in settings if s.name == prefix + suffix and s.unit == "°C"
            )

        outside = find("_Aussen_TAussen")
        constant = find("_Kuehlsystem_TVorlauf")
        linear = find("_Kuehlsystem_TVorlauf1")
        values = {
            root + "_Type": 1,
            root + "_Aktiviert_Modus": 1,
            root + "_System": 2,
            root + "_Sensor1_Nr": 1,
            root + "_Sensor2_Nr": 2,
            prefix + "_Relais1_Nr": 3,
            prefix + "_Modus": 0,
            prefix + "_Kuehlsystem": 0,
            outside.name: 240,
            outside.name + "_C": 240,
            constant.name: 200,
            constant.name + "_C": 200,
            linear.name: 200,
            linear.name + "_C": 200,
            "TemperatureHysteresisSelector": 0,
        }
        self.assertTrue(outside.accepts(values, outside.encode(25)))
        self.assertTrue(constant.accepts(values, constant.encode(21)))
        self.assertFalse(linear.accepts(values))
        values[prefix + "_Kuehlsystem"] = 1
        self.assertFalse(constant.accepts(values))
        self.assertTrue(linear.accepts(values, linear.encode(19)))
        values[prefix + "_Modus"] = 1
        self.assertFalse(outside.accepts(values))
        values[root + "_Sensor2_Nr"] = 0
        self.assertFalse(linear.accepts(values))
        values[prefix + "_Relais1_Nr"] = 0
        self.assertFalse(linear.accepts(values))

        root = "Anlage_Wf1"
        target = next(
            s
            for s in bx_plus.BX_PLUS_ADDITIONAL_OPERATING_SETTINGS
            if s.name == root + "_Mischer_TZiel" and s.unit == "°C"
        )
        values = {
            root + "_Type": 2,
            root + "_Aktiviert_Modus": 1,
            root + "_Sensor1_Nr": 1,
            root + "_Relais1_Nr": 2,
            root + "_Relais2_Nr": 3,
            target.name: 600,
            target.name + "_C": 600,
            "TemperatureHysteresisSelector": 0,
        }
        self.assertTrue(target.accepts(values, target.encode(65)))
        values[root + "_Relais2_Nr"] = 0
        self.assertFalse(target.accepts(values))

    def test_native_sd_logging_requires_usable_card(self):
        interval, method = bx_plus.BX_PLUS_LOGGING_SETTINGS
        values = {
            "SDKarte_Status_KarteVorhanden": 1,
            "SDKarte_Status_Schreibfehler": 0,
            "SDKarte_Status_KarteUnbekannt": 0,
            "SDKarte_Status_KarteUnformatiert": 0,
            "SDKarte_Status_KarteVoll": 0,
            "SDKarte_Status_KarteSchreibgeschuetzt": 0,
            interval.name: 60,
            method.name: 0,
        }
        self.assertTrue(interval.accepts(values, interval.encode(1200)))
        self.assertFalse(interval.accepts(values, 1201))
        self.assertTrue(
            method.accepts(values, method.encode("Cyclic (overwrite oldest)"))
        )
        for status in ("KarteVoll", "KarteSchreibgeschuetzt", "Schreibfehler"):
            name = "SDKarte_Status_" + status
            values[name] = 1
            self.assertFalse(interval.accepts(values))
            self.assertFalse(method.accepts(values))
            values[name] = 0
        del values["SDKarte_Status_KarteVorhanden"]
        self.assertFalse(method.accepts(values))

    def test_native_linear_and_room_control_follow_installed_mode(self):
        root = "Heizung_Heizkreis1"
        settings = bx_plus.BX_PLUS_HEATING_OPERATING_SETTINGS

        def find(suffix, unit=None):
            return next(
                s
                for s in settings
                if s.name == root + "_Heizsystem_" + suffix and s.unit == unit
            )

        linear = find("Gerade_TAussen1", "°C")
        initial = find("Raum_TStart", "°C")
        factor = find("Raumeinfluss_Faktor")
        aggregation = find("Raumeinfluss_Abweichung")
        values = {
            root + "_Type": 1,
            root + "_Aktiviert_Modus": 1,
            root + "_System": 0,
            root + "_Sensor1_Nr": 1,
            root + "_Sensor2_Nr": 2,
            root + "_Heizsystem": 3,
            linear.name: 100,
            linear.name + "_C": 100,
            root + "_Heizsystem_Gerade_TAussen2": 0,
            initial.name: 400,
            initial.name + "_C": 400,
            factor.name: 4,
            aggregation.name: 2,
            "TemperatureHysteresisSelector": 0,
        }
        self.assertTrue(linear.accepts(values, linear.encode(0)))
        self.assertFalse(initial.accepts(values))
        values[root + "_Heizsystem"] = 4
        self.assertFalse(linear.accepts(values))
        self.assertFalse(initial.accepts(values))
        for n in (2, 5):
            room = f"{root}_Raumthermostat{n}"
            values.update(
                {
                    room + "_Option": 1,
                    room + "_Aktiviert": 1,
                    room + "_Typ": 0,
                    room + "_Sensor1_Nr": n,
                }
            )
        self.assertTrue(initial.accepts(values, initial.encode(50)))
        self.assertTrue(aggregation.accepts(values, aggregation.encode("Maximum")))
        self.assertEqual(aggregation.decode(1), "Minimum")
        self.assertFalse(factor.accepts(values))
        values[root + "_Heizsystem"] = 5
        self.assertTrue(factor.accepts(values, factor.encode(9)))
        self.assertFalse(factor.accepts(values, 10))
        self.assertTrue(aggregation.accepts(values))
        values[root + "_Raumthermostat2_Aktiviert"] = 0
        self.assertTrue(factor.accepts(values))
        values[root + "_Raumthermostat5_Sensor1_Nr"] = 0
        self.assertFalse(factor.accepts(values))
        self.assertFalse(aggregation.accepts(values))

    def test_native_demand_runtime_and_function_block_restart_delay(self):
        settings = bx_plus.BX_PLUS_HEATING_OPERATING_SETTINGS
        root = "Heizung_RelaisAnforderung1"
        name = root + "_Mindestlaufzeit_tMin"
        relay, analogue = (s for s in settings if s.name == name)
        values = {
            root + "_Type": 1,
            root + "_Aktiviert_Modus": 1,
            root + "_OMindestlaufzeit": 1,
            root + "_ORelais1": 1,
            root + "_Relais1_Nr": 2,
            root + "_OAusgang1": 1,
            root + "_Ausgang1_Nr": 1,
            name: 10,
        }
        self.assertTrue(relay.accepts(values, relay.encode(15)))
        self.assertFalse(relay.accepts(values, 16))
        self.assertFalse(analogue.accepts(values))
        values[root + "_ORelais1"] = 0
        self.assertFalse(relay.accepts(values))
        self.assertTrue(analogue.accepts(values, analogue.encode(20)))
        values[root + "_OMindestlaufzeit"] = 0
        self.assertFalse(analogue.accepts(values))

        root = "Anlage_Wf1"
        setting = next(
            s
            for s in bx_plus.BX_PLUS_TIMING_SETTINGS
            if s.name == root + "_Funktionsblock_dtMindestausschaltzeit"
        )
        values = {
            root + "_Type": 9,
            root + "_Aktiviert_Modus": 1,
            root + "_Funktionsblock_OMindestausschaltzeit": 1,
            root + "_Relais1_Nr": 1,
            setting.name: 60,
        }
        self.assertTrue(setting.accepts(values, setting.encode(1439)))
        self.assertFalse(setting.accepts(values, 1440))
        values[root + "_Relais1_Nr"] = 0
        self.assertFalse(setting.accepts(values))

    def test_heating_pump_start_and_overrun_follow_native_mode(self):
        settings = bx_plus.BX_PLUS_HEATING_OPERATING_SETTINGS
        root = "Heizung_RelaisPumpe2"
        timed = next(s for s in settings if s.name == root + "_Anlauf_dtAnlauf")
        thermal = next(
            s for s in settings if s.name == root + "_Anlauf_TAnlauf" and s.unit == "°C"
        )
        values = {
            root + "_Type": 2,
            root + "_Aktiviert_Modus": 1,
            root + "_Relais1_Nr": 4,
            root + "_Anlauf_Modus": 2,
            timed.name: 60,
            thermal.name: 500,
            thermal.name + "_C": 500,
            "TemperatureHysteresisSelector": 0,
        }
        self.assertTrue(timed.accepts(values, timed.encode(75)))
        self.assertFalse(thermal.accepts(values))
        values[root + "_Anlauf_Modus"] = 1
        self.assertFalse(timed.accepts(values))
        self.assertFalse(thermal.accepts(values))
        values[root + "_AnlaufNachlauf_Sensor1_Nr"] = 6
        self.assertTrue(thermal.accepts(values, thermal.encode(55)))
        values[root + "_Relais1_Nr"] = 0
        self.assertFalse(thermal.accepts(values))

    def test_energy_saving_requires_enabled_option_and_assigned_sensor(self):
        setting = next(
            s
            for s in bx_plus.BX_PLUS_HEATING_OPERATING_SETTINGS
            if s.name == "Heizung_Heizkreis1_Energiesparbetrieb_dtPause"
        )
        values = {
            "Heizung_Heizkreis1_Type": 1,
            "Heizung_Heizkreis1_Aktiviert_Modus": 1,
            "Heizung_Heizkreis1_System": 0,
            "Heizung_Heizkreis1_OEnergiesparbetrieb": 1,
            "Heizung_Heizkreis1_Energiesparbetrieb_Sensor1_Nr": 2,
            setting.name: 15,
        }
        self.assertTrue(setting.accepts(values, setting.encode(20)))
        values["Heizung_Heizkreis1_Energiesparbetrieb_Sensor1_Nr"] = 0
        self.assertFalse(setting.accepts(values))
        values["Heizung_Heizkreis1_Energiesparbetrieb_Sensor1_Nr"] = 2
        values["Heizung_Heizkreis1_OEnergiesparbetrieb"] = 0
        self.assertFalse(setting.accepts(values))

    def test_solar_defaults_are_not_installed_store_evidence(self):
        self.session.read.return_value = 0x2734DABC
        name = "Solar_Sp1_dTein"
        setting = next(
            s
            for s in bx_plus.BX_PLUS_SOLAR_STORE_SETTINGS
            if s.name == name and s.unit == "K"
        )
        self.values.update(
            {
                "TemperatureHysteresisSelector": (60, 0),
                "Solar_Sp1_Aktiviert_Modus": (3604, 1),
            }
        )
        for parent, index, child, child_index in setting.compound_mirrors:
            raw = {"dTein": 60, "dTaus": 40, "dTsoll": 100}[parent.rsplit("_", 1)[1]]
            self.values[parent] = (index, raw)
            self.values[child] = (child_index, raw)
        hints = {
            "Solar_Sp1_Sensor1_Nr": parameters.ParameterObservation(3576, 2, "read")
        }

        def controls():
            return {
                cap.setting.name: cap
                for cap in self.api.discover(telemetry(), hints).configuration.values()
            }

        self.assertNotIn(name, controls())
        self.values.update(
            {
                "Solar_Sp1_Sensor1_Nr": (3576, 2),
                "Solar_Kol1_Sensor1_Nr": (3536, 1),
                "Solar_Relais1_Nr": (3452, 1),
            }
        )
        cap = controls()[name]
        self.assertEqual(cap.value, 6)
        self.assertEqual(cap.setting.native_slot, ("Solar_Sp1", "Solar_Sp", 1))

        def write(address, index, value, changeset, *, save):
            self.assertEqual((address, index, value, save), (0x7112, 3579, 70, True))
            self.values[name] = (index, value)
            self.values[name + "_K"] = (index + 1, value)
            return value

        self.session.write_verified.side_effect = write
        self.assertEqual(self.api.set_configuration(telemetry(), cap, 7).value, 7)
        for invalid in (4, 10, 7.25):
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(telemetry(), cap, invalid)
        del self.values["Solar_Relais1_Nr"]
        self.assertNotIn(name, controls())
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, 8)
        self.session.write_verified.assert_called_once()

    def test_live_negative_assignment_ends_read_demand_and_restores_identity(self):
        c = parameters_configuration
        output = c.RangeDependency("Assigned_Output", 3452, 1, 100)
        setting = c.Setting(
            "Dependent", 3579, "Dependent", "switch", True, dependencies=(output,)
        )
        profile = replace(parameters.PROFILES[0], settings=(setting,))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({"Assigned_Output": (3452, 1), "Dependent": (3579, 1)})
        scope = parameters.RefreshScope(names=frozenset({setting.name}))
        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            uid = next(iter(initial.configuration))
            # Refusal/absence must not be interpreted as positive removal.
            del self.values["Assigned_Output"]
            unknown = self.api.discover(
                telemetry(), previous=initial, scope=scope
            ).reconcile(initial)
            self.assertNotIn(uid, unknown.configuration)
            self.assertEqual(
                unknown.unresolved_control_reads(initial, scope.names), scope.names
            )
            self.values["Assigned_Output"] = (3452, 0)
            # First verify the external change from a healthy snapshot, then
            # verify that the same evidence resolves an already queued demand.
            inactive = self.api.discover(
                telemetry(), previous=initial, scope=scope
            ).reconcile(initial)
            self.assertEqual(inactive.property_reasons[setting.name], "inactive")
            self.assertFalse(inactive.unresolved_control_reads(initial, scope.names))
            after_refusal = self.api.discover(
                telemetry(), previous=unknown, scope=scope
            ).reconcile(unknown)
            self.assertFalse(
                after_refusal.unresolved_control_reads(unknown, scope.names)
            )
            self.assertNotIn(uid, inactive.configuration)
            self.assertIn(uid, inactive.known_settings)
            self.assertFalse(inactive.failed_objects)
            self.values["Assigned_Output"] = (3452, 1)
            restored = self.api.discover(
                telemetry(), previous=inactive, scope=scope
            ).reconcile(inactive)
            self.assertIn(uid, restored.configuration)
            self.assertEqual(restored.configuration[uid].raw, 1)
            self.assertNotIn(setting.name, restored.property_reasons)
        self.session.write_verified.assert_not_called()

    def test_solar_priority_uses_native_store_count(self):
        settings = {
            setting.name: setting
            for setting in bx_plus.BX_PLUS_SOLAR_STORE_SETTINGS
            if setting.name.endswith("_Vorrang")
        }
        self.assertEqual(len(settings), 4)
        setting = settings["Solar_Sp1_Vorrang"]
        values = {
            "Solar_SystemId": 20201,
            "Solar_Sp1_Sensor1_Nr": 2,
            "Solar_Sp1_Aktiviert_Modus": 1,
            "Solar_Kol1_Sensor1_Nr": 1,
            "Solar_Relais1_Nr": 1,
            setting.name: 1,
        }
        self.assertTrue(setting.accepts(values, 2))
        self.assertFalse(setting.accepts(values, 3))
        values["Solar_SystemId"] = 10401
        self.assertTrue(setting.accepts(values, 4))
        self.assertFalse(setting.accepts(values, 5))
        for system in (10101, 10501, 0):
            values["Solar_SystemId"] = system
            self.assertFalse(setting.accepts(values, 1))
        values["Solar_SystemId"] = 20201
        values["Solar_Sp1_Sensor1_Nr"] = 0
        self.assertFalse(setting.accepts(values, 1))

    def test_heat_exchange_hysteresis_requires_selected_unit_and_assignments(self):
        setting = next(
            setting
            for setting in bx_plus.BX_PLUS_TRANSFER_SETTINGS
            if setting.name == "Anlage_Wf1_Waermeaustausch_HMinMax"
            and setting.unit == "K"
        )
        values = {
            setting.name: 20,
            setting.name + "_K": 20,
            "Anlage_Wf1_Type": 5,
            "Anlage_Wf1_Aktiviert_Modus": 1,
            "Anlage_Wf1_Sensor1_Nr": 1,
            "Anlage_Wf1_Sensor2_Nr": 2,
            "Anlage_Wf1_Relais1_Nr": 1,
            "TemperatureHysteresisSelector": 0,
        }
        self.assertTrue(setting.accepts(values, 25))
        self.assertFalse(setting.accepts(values, 26))
        values["Anlage_Wf1_Sensor2_Nr"] = 0
        self.assertFalse(setting.accepts(values, 25))
        values["Anlage_Wf1_Sensor2_Nr"] = 2
        values["TemperatureHysteresisSelector"] = 1
        self.assertFalse(setting.accepts(values, 25))

    def test_native_solar_startup_duration_save_and_assignment_recheck(self):
        name = "Solar_Losreissimpuls"
        self.session.read.return_value = 0x2734DABC
        self.values.update(
            {
                name: (3438, 10),
                "Solar_SystemId": (3416, 10101),
                "Solar_Kol1_Sensor1_Nr": (3536, 1),
                "Solar_Relais1_Nr": (3452, 1),
                "Solar_Relais1_Funktion": (3453, 2),
                "Solar_Sp1_Sensor1_Nr": (3576, 2),
                "Solar_Sp1_Aktiviert_Modus": (3604, 1),
                "Aktor1_Funktion": (2660, 2),
                "Aktor1_RelaisNr": (2661, 1),
                "Aktor1_AusgangNr": (2662, 0),
                "Relais_Regler_R1_AktorFunktion": (1971, 2),
            }
        )
        hints = {
            "Solar_Kol1_Sensor1_Nr": parameters.ParameterObservation(3536, 1, "read")
        }

        def controls():
            return {
                cap.setting.name: cap
                for cap in self.api.discover(telemetry(), hints).configuration.values()
            }

        cap = controls()[name]

        def write(address, index, value, changeset, *, save):
            self.assertEqual((address, index, value, save), (0x7112, 3438, 25, True))
            self.values[name] = (index, value)
            return value

        self.session.write_verified.side_effect = write
        self.assertEqual(self.api.set_configuration(telemetry(), cap, 25).value, 25)
        for invalid in (9, 301, 25.5):
            with self.assertRaises((parameters.VBusError, ValueError)):
                self.api.set_configuration(telemetry(), cap, invalid)
        self.values["Relais_Regler_R1_AktorFunktion"] = (1971, 3)
        self.assertNotIn(name, controls())
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, 30)
        self.values["Relais_Regler_R1_AktorFunktion"] = (1971, 2)
        self.values["Solar_Sp1_Aktiviert_Modus"] = (3604, 0)
        self.assertNotIn(name, controls())
        self.session.write_verified.assert_called_once()

    def test_solar_loading_logic_requires_live_sequence_and_enabled_options(self):
        self.session.read.return_value = 0x2734DABC
        self.values.update(
            {
                "Solar_Kol1_Sensor1_Nr": (3536, 1),
                "Solar_Relais1_Nr": (3452, 1),
                "Solar_Sp1_Sensor1_Nr": (3576, 2),
                "Solar_Sp1_Aktiviert_Modus": (3604, 1),
                "Solar_Sp2_Sensor1_Nr": (3612, 3),
                "Solar_Sp2_Aktiviert_Modus": (3640, 1),
                "Solar_Beladungstyp": (3417, 0),
                "Solar_OPausendrehzahl": (3420, 1),
                "Solar_OPumpenverzoegerung": (3422, 1),
                "Solar_Pendelpause": (3418, 2),
                "Solar_Umwaelzzeit": (3419, 15),
                "Solar_Pausendrehzahl": (3421, 30),
                "Solar_Pumpenverzoegerung": (3423, 15),
            }
        )
        hints = {
            "Solar_Kol1_Sensor1_Nr": parameters.ParameterObservation(3536, 1, "read")
        }

        def controls():
            return {
                cap.setting.name: cap
                for cap in self.api.discover(telemetry(), hints).configuration.values()
            }

        names = {
            s.name
            for s in bx_plus.BX_PLUS_SOLAR_LOADING_LOGIC_SETTINGS
            if s.kind == "number" and s.name != "Solar_Spreizladung_dTDifferenz"
        }
        self.assertTrue(names <= controls().keys())
        cap = controls()["Solar_Pendelpause"]

        def write(address, index, value, changeset, *, save):
            self.assertEqual((address, index, value, save), (0x7112, 3418, 3, True))
            self.values[cap.setting.name] = (index, value)
            return value

        self.session.write_verified.side_effect = write
        self.assertEqual(self.api.set_configuration(telemetry(), cap, 3).value, 3)
        self.values["Solar_Beladungstyp"] = (3417, 1)
        self.assertNotIn(cap.setting.name, controls())
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, 4)
        self.values["Solar_Beladungstyp"] = (3417, 0)
        self.values["Solar_Sp2_Sensor1_Nr"] = (3612, 0)
        self.assertEqual(names & controls().keys(), {"Solar_Pumpenverzoegerung"})
        self.values["Solar_OPumpenverzoegerung"] = (3422, 0)
        self.assertFalse(names & controls().keys())
        self.session.write_verified.assert_called_once()

    def test_thermal_options_require_order_and_preserve_remaining_predicate(self):
        settings = bx_plus.BX_PLUS_THERMAL_OPTIONS
        root = "Anlage_Wf1"
        prefix = root + "_Funktionsblock"
        flag = prefix + "_OThermostat1"
        other = prefix + "_OThermostat2"
        values = {
            root + "_Type": 9,
            root + "_Aktiviert_Modus": 1,
            root + "_Relais1_Nr": 1,
            root + "_Sensor1_Nr": 1,
            root + "_Sensor2_Nr": 2,
            root + "_Sensor3_Nr": 3,
            root + "_Sensor4_Nr": 4,
            "TemperatureHysteresisSelector": 0,
            flag: 0,
            other: 1,
            prefix + "_ODifferenz": 0,
        }
        for suffix, raw in (
            ("TTh1Ein", 400),
            ("TTh1Aus", 450),
            ("TTh2Ein", 500),
            ("TTh2Aus", 450),
            ("dTEin", 60),
            ("dTAus", 40),
            ("dTSoll", 100),
            ("Anstieg", 20),
        ):
            name = prefix + "_" + suffix
            values[name] = raw
            values[name + ("_C" if suffix.startswith("TTh") else "_K")] = raw

        def choose(name, observed):
            (setting,) = [s for s in settings if s.name == name and s.accepts(observed)]
            return setting

        setting = choose(flag, values)
        self.assertTrue(setting.accepts(values, setting.encode(True)))
        self.assertTrue(setting.accepts({**values, other: 0}, 0))  # no-op
        values[flag] = 1
        self.assertTrue(setting.accepts(values, setting.encode(False)))
        self.assertFalse(setting.accepts({**values, other: 0}, 0))
        reference = parameters_configuration.WeeklyProgram(
            root + "_SchaltuhrNr", 6620, True
        )
        allocation, days = reference.layout(1)
        timer_values = {
            **values,
            other: 0,
            root + "_OSchaltuhr": 1,
            reference.name: 1,
            **dict.fromkeys(allocation, 1),
            **dict.fromkeys(days, bytes([255]) * 12),
        }
        self.assertTrue(setting.accepts(timer_values, 0))
        timer_values[next(iter(days))] = b"invalid"
        self.assertFalse(setting.accepts(timer_values, 0))
        self.assertFalse(setting.accepts({**values, root + "_Sensor2_Nr": 0}, 0))
        self.assertFalse(setting.accepts({**values, prefix + "_TTh2Ein_C": 510}, 0))
        on = prefix + "_TTh1Ein"
        self.assertFalse(setting.accepts({**values, on: 450, on + "_C": 450}, 1))
        self.assertFalse(setting.accepts({**values, on: 401, on + "_C": 401}, 1))
        self.assertTrue(setting.accepts({**values, on: 500, on + "_C": 500}, 1))
        self.assertFalse(setting.accepts({**values, root + "_Sensor1_Nr": 0}, 1))
        diff = choose(prefix + "_ODifferenz", values)
        self.assertTrue(diff.accepts(values, 1))
        target = prefix + "_dTSoll"
        self.assertFalse(diff.accepts({**values, target: 50, target + "_K": 50}, 1))
        self.assertTrue(diff.accepts(values, 0))

        root = "Anlage_Wf1"
        prefix = root + "_Feststoffkessel"
        flag = prefix + "_OZieltemperatur"
        target = prefix + "_Zieltemperatur_TZiel"
        values.update({root + "_Type": 6, flag: 0, target: 600, target + "_C": 600})
        setting = choose(flag, values)
        self.assertTrue(setting.accepts(values, 1))
        self.assertFalse(
            setting.accepts({**values, target: 601, target + "_C": 601}, 1)
        )
        self.assertFalse(setting.accepts({**values, root + "_Sensor3_Nr": 0}, 1))

        root = "Heizung_Wf1"
        prefix = root + "_BwVorerwaermung"
        flag = prefix + "_ODifferenz"
        on, off = prefix + "_dTEin", prefix + "_dTAus"
        values = {
            root + "_Type": 3,
            root + "_Aktiviert_Modus": 1,
            root + "_Relais1_Nr": 1,
            root + "_Sensor1_Nr": 1,
            root + "_Sensor2_Nr": 2,
            root + "_Sensor3_Nr": 3,
            root + "_SensorDurchfluss1_Nr": 4,
            "TemperatureHysteresisSelector": 1,
            flag: 0,
            on: 120,
            on + "_R": 120,
            off: 80,
            off + "_R": 80,
        }
        setting = choose(flag, values)
        self.assertTrue(setting.accepts(values, 1))
        self.assertFalse(setting.accepts({**values, off: 120, off + "_R": 120}, 1))
        self.assertFalse(
            setting.accepts({**values, root + "_SensorDurchfluss1_Nr": 0}, 1)
        )

    def test_installed_program_options_preserve_companions_and_context(self):
        settings = bx_plus.BX_PLUS_PROGRAM_OPTIONS

        def contracts(name, values):
            return [s for s in settings if s.name == name and s.accepts(values)]

        def check(name, values, invalid):
            matches = contracts(name, values)
            self.assertEqual(len(matches), 1, name)
            setting = matches[0]
            self.assertTrue(setting.accepts(values, setting.encode(True)), name)
            for key, raw in invalid:
                bad = {**values, key: raw}
                self.assertFalse(setting.accepts(bad, 1), key)
            return setting

        root = "Anlage_Wf1"
        flag = root + "_Ruecklaufanhebung_OSommerAus"
        target = root + "_Ruecklaufanhebung_TSommerAus"
        values = {
            root + "_Type": 8,
            root + "_Aktiviert_Modus": 1,
            root + "_Relais1_Nr": 1,
            root + "_Sensor1_Nr": 1,
            root + "_Sensor2_Nr": 2,
            root + "_Sensor3_Nr": 3,
            "TemperatureHysteresisSelector": 0,
            flag: 0,
            target: 200,
            target + "_C": 200,
        }
        setting = check(
            flag,
            values,
            ((root + "_Type", 7), (root + "_Sensor3_Nr", 0), (target, 201)),
        )
        self.assertFalse(setting.accepts({**values, root + "_Aktiviert_Modus": 2}, 1))
        self.assertTrue(
            setting.accepts(
                {
                    **values,
                    root + "_Aktiviert_Modus": 2,
                    root + "_Aktiviert_SensorSchalter_Nr": 5,
                },
                1,
            )
        )

        root = "Heizung_Heizkreis1"
        flag = root + "_OHeizgrenze"
        mode = root + "_Heizgrenze"
        day = root + "_TSommerTag"
        night = root + "_TSommerNacht"
        values = {
            root + "_Type": 1,
            root + "_Aktiviert_Modus": 1,
            root + "_System": 0,
            root + "_Relais1_Nr": 1,
            root + "_Sensor1_Nr": 1,
            root + "_Sensor2_Nr": 2,
            "TemperatureHysteresisSelector": 0,
            flag: 0,
            mode: 0,
            day: 180,
            day + "_C": 180,
            night: 140,
            night + "_C": 140,
            root + "_tSommerTagEin": 360,
            root + "_tSommerTagAus": 1320,
        }
        check(
            flag, values, ((root + "_System", 1), (root + "_Sensor2_Nr", 0), (day, 181))
        )
        self.assertFalse(contracts(mode, values))
        values[flag] = 1
        (select,) = contracts(mode, values)
        self.assertTrue(select.accepts(values, select.encode("Day/Night")))
        self.assertFalse(select.accepts({**values, root + "_tSommerTagEin": 361}, 1))
        self.assertTrue(select.accepts({**values, root + "_tSommerTagEin": 361}, 0))
        values[mode] = 1
        check(flag, values, ((night, 141), (root + "_tSommerTagAus", 1321)))

        flag = root + "_OEnergiesparbetrieb"
        prefix = root + "_Energiesparbetrieb"
        values.update(
            {
                flag: 0,
                prefix + "_Sensor1_Nr": 3,
                prefix + "_dTAus": 40,
                prefix + "_dTAus_K": 40,
                prefix + "_dtPause": 15,
                prefix + "_dtLaufzeit": 2,
            }
        )
        check(
            flag,
            values,
            (
                (prefix + "_Sensor1_Nr", 0),
                (prefix + "_dtPause", 61),
                (prefix + "_dTAus", 45),
            ),
        )

        flag = root + "_OUrlaub"
        values.update(
            {
                flag: 0,
                "InbetriebnahmeAbgeschlossen": 1,
                "Urlaubsfunktion_Tage": 7,
                root + "_Betriebsart": 0,
            }
        )
        setting = check(flag, values, (("Urlaubsfunktion_Tage", 201),))
        self.assertTrue(setting.accepts({**values, root + "_Betriebsart": 4}, 0))

        root = "Solar_Wf1_ExtWT"
        flag = root + "_OZieltemperatur"
        target = root + "_ZieltemperaturSekundaer"
        rise = root + "_dTAnstieg"
        values = {
            flag: 0,
            "Solar_SystemId": 10201,
            "Solar_Relais1_Nr": 1,
            "Solar_Sp1_Sensor1_Nr": 2,
            "Solar_Sp1_Aktiviert_Modus": 1,
            root + "_Sensor1_Nr": 3,
            root + "_Sensor2_Nr": 4,
            root + "_Relais1_Nr": 2,
            root + "_SpeicherMaske": 1,
            "TemperatureHysteresisSelector": 0,
            target: 500,
            target + "_C": 500,
            rise: 20,
            rise + "_K": 20,
        }
        check(flag, values, ((root + "_Sensor2_Nr", 0), (rise, 21), (target, 501)))

        root = "Anlage_WTUmwaelzpumpe"
        flag = root + "_ORuhemodus"
        values = {
            flag: 0,
            root + "_Relais_Nr": 1,
            root + "_Aktiviert_Modus": 1,
            root + "_RuhemodusDauer": 20,
        }
        check(flag, values, ((root + "_Relais_Nr", 0), (root + "_RuhemodusDauer", 21)))
        flag = root + "_ONachlauf"
        values.update({flag: 0, root + "_Nachlaufzeit": 30})
        check(flag, values, ((root + "_Nachlaufzeit", 61),))

    def test_dhw_overrun_option_rechecks_installed_pump_and_sensor_mode(self):
        self.session.read.return_value = 0x2734DABC
        root = "Heizung_Wf1"
        name = root + "_ThBwErwaermung_ONachlaufzeit"
        duration = root + "_ThBwErwaermung_Nachlaufzeit"
        self.values.update(
            {
                root + "_Type": (11266, 2),
                root + "_Aktiviert_Modus": (11273, 1),
                root + "_ThBwErwaermung_OLadepumpe": (11375, 1),
                root + "_Relais2_Nr": (11329, 1),
                root + "_NhRelais1_Nr": (11337, 2),
                root + "_Sensor1_Nr": (11290, 1),
                root + "_ThBwErwaermung_Modus": (11378, 0),
                name: (11376, 0),
                duration: (11377, 4),
            }
        )
        hints = {root + "_Type": parameters.ParameterObservation(11266, 2, "read")}

        def controls():
            return {
                cap.setting.name: cap
                for cap in self.api.discover(telemetry(), hints).configuration.values()
            }

        cap = controls()[name]
        self.assertFalse(cap.value)
        self.assertNotIn(duration, controls())

        def write(address, index, value, changeset, *, save):
            self.assertEqual((address, index, save), (0x7112, 11376, True))
            self.values[name] = (index, value)
            return value

        self.session.write_verified.side_effect = write
        self.values[root + "_ThBwErwaermung_Modus"] = (11378, 1)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, True)
        self.values[root + "_Sensor2_Nr"] = (11294, 2)
        self.values[root + "_Aktiviert_Modus"] = (11273, 2)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, True)
        self.values[root + "_Aktiviert_SensorSchalter_Nr"] = (11275, 3)
        self.values[duration] = (11377, 11)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, True)
        self.session.write_verified.assert_not_called()
        self.values[duration] = (11377, 4)
        self.assertTrue(self.api.set_configuration(telemetry(), cap, True).value)
        self.assertIn(duration, controls())
        cap = controls()[name]
        self.assertFalse(self.api.set_configuration(telemetry(), cap, False).value)
        self.assertNotIn(duration, controls())
        self.assertEqual(self.values[duration], (11377, 4))
        self.assertEqual(self.session.write_verified.call_count, 2)

    def test_solar_loading_options_save_and_recheck_companions(self):
        self.session.read.return_value = 0x2734DABC
        self.values.update(
            {
                "Solar_SystemId": (3416, 10201),
                "Solar_Kol1_Sensor1_Nr": (3536, 1),
                "Solar_Relais1_Nr": (3452, 1),
                "Solar_Sp1_Sensor1_Nr": (3576, 2),
                "Solar_Sp1_Aktiviert_Modus": (3604, 1),
                "Solar_Sp2_Sensor1_Nr": (3612, 3),
                "Solar_Sp2_Aktiviert_Modus": (3640, 1),
                "Solar_Beladungstyp": (3417, 0),
                "Solar_OPausendrehzahl": (3420, 0),
                "Solar_Pausendrehzahl": (3421, 30),
                "Solar_OPumpenverzoegerung": (3422, 0),
                "Solar_Pumpenverzoegerung": (3423, 15),
            }
        )
        hints = {
            "Solar_Kol1_Sensor1_Nr": parameters.ParameterObservation(3536, 1, "read")
        }

        def controls():
            return {
                cap.setting.name: cap
                for cap in self.api.discover(telemetry(), hints).configuration.values()
            }

        name = "Solar_OPumpenverzoegerung"
        cap = controls()[name]
        self.assertFalse(cap.value)
        self.assertNotIn("Solar_Pumpenverzoegerung", controls())

        def write(address, index, value, changeset, *, save):
            self.assertEqual((address, index, save), (0x7112, 3422, True))
            self.values[name] = (index, value)
            return value

        self.session.write_verified.side_effect = write
        self.values["Solar_Pumpenverzoegerung"] = (3423, 16)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, True)
        self.session.write_verified.assert_not_called()
        self.values["Solar_Pumpenverzoegerung"] = (3423, 15)
        self.assertTrue(self.api.set_configuration(telemetry(), cap, True).value)
        self.assertIn("Solar_Pumpenverzoegerung", controls())
        cap = controls()[name]
        self.assertTrue(self.api.set_configuration(telemetry(), cap, True).value)
        self.session.write_verified.assert_called_once()
        self.assertFalse(self.api.set_configuration(telemetry(), cap, False).value)
        self.assertNotIn("Solar_Pumpenverzoegerung", controls())
        self.assertEqual(self.values["Solar_Pumpenverzoegerung"], (3423, 15))
        self.assertEqual(self.session.write_verified.call_count, 2)
        pause = controls()["Solar_OPausendrehzahl"]
        self.values["Solar_Sp2_Sensor1_Nr"] = (3612, 0)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), pause, True)
        self.assertEqual(self.session.write_verified.call_count, 2)

    def test_native_spread_loading_uses_live_eligibility_and_actual_store_pair(self):
        name = "Solar_Spreizladung_dTDifferenz"
        setting = next(
            s
            for s in bx_plus.BX_PLUS_SOLAR_LOADING_LOGIC_SETTINGS
            if s.name == name and s.unit == "K"
        )
        values = {
            name: 300,
            name + "_K": 300,
            "Solar_SystemId": 10301,
            "Solar_Relais1_Nr": 1,
            "Solar_Kol1_Sensor1_Nr": 1,
            "Solar_OSpreizladung": 1,
            "Solar_ParallelbeladungMoeglich": 1,
            "Solar_Sp2_Sensor1_Nr": 2,
            "Solar_Sp2_Aktiviert_Modus": 1,
            "Solar_Sp3_Sensor1_Nr": 3,
            "Solar_Sp3_Aktiviert_Modus": 1,
            "TemperatureHysteresisSelector": 0,
        }
        self.assertTrue(setting.accepts(values, setting.encode(35)))
        self.assertFalse(setting.accepts(values, 199))
        values["Solar_SystemId"] = 10201
        self.assertFalse(setting.accepts(values))
        values["Solar_SystemId"] = 10301
        values["Solar_ParallelbeladungMoeglich"] = 0
        self.assertFalse(setting.accepts(values))
        values["Solar_ParallelbeladungMoeglich"] = 1
        values["Solar_OSpreizladung"] = 0
        self.assertFalse(setting.accepts(values))
        values["Solar_OSpreizladung"] = 1
        del values["Solar_ParallelbeladungMoeglich"]
        self.assertFalse(setting.accepts(values))
        option = next(
            s
            for s in bx_plus.BX_PLUS_SOLAR_LOADING_LOGIC_SETTINGS
            if s.name == "Solar_OSpreizladung"
            and any(
                d.name == "TemperatureHysteresisSelector" and d.allowed == (0,)
                for d in s.dependencies
                if isinstance(d, parameters_configuration.Dependency)
            )
        )
        values["Solar_ParallelbeladungMoeglich"] = 1
        values["Solar_OSpreizladung"] = 0
        self.assertTrue(option.accepts(values, option.encode(True)))
        values[name + "_K"] = 310
        self.assertFalse(option.accepts(values, 1))
        values[name] = values[name + "_K"] = 305
        self.assertFalse(option.accepts(values, 1))
        self.assertTrue(option.accepts(values, 0))

    def test_dedicated_solar_bypass_requires_selected_collectors_and_assignment(self):
        self.session.read.return_value = 0x2734DABC
        root = "Solar_Wf1_Bypass"
        name = root + "_dTein"
        self.values.update(
            {
                root + "_Sensor1_Nr": (3896, 3),
                root + "_Relais1_Nr": (3900, 2),
                root + "_Aktiviert_Modus": (3888, 1),
                root + "_Variante": (3894, 0),
                root + "_KollektorMaske": (3893, 3),
                "Solar_Kol1_Sensor1_Nr": (3536, 1),
                "Solar_Kol2_Sensor1_Nr": (3550, 2),
                "Solar_Relais1_Nr": (3452, 1),
                "TemperatureHysteresisSelector": (60, 0),
                name: (3908, 60),
                name + "_K": (3909, 60),
                root + "_dTaus": (3911, 40),
                root + "_dTaus_K": (3912, 40),
            }
        )
        hints = {root + "_Sensor1_Nr": parameters.ParameterObservation(3896, 3, "read")}

        def controls():
            return {
                cap.setting.name: cap
                for cap in self.api.discover(telemetry(), hints).configuration.values()
            }

        cap = controls()[name]
        self.assertEqual(cap.setting.native_slot, (root, "Solar_Bypass", 1))
        self.assertEqual(cap.value, 6)

        def write(address, index, value, changeset, *, save):
            self.assertEqual((address, index, value, save), (0x7112, 3908, 70, True))
            self.values[name] = (index, value)
            self.values[name + "_K"] = (index + 1, value)
            return value

        self.session.write_verified.side_effect = write
        self.assertEqual(self.api.set_configuration(telemetry(), cap, 7).value, 7)
        self.values["Solar_Kol2_Sensor1_Nr"] = (3550, 0)
        self.assertNotIn(name, controls())
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, 8)
        self.values[root + "_KollektorMaske"] = (3893, 1)
        replacement = controls()[name]
        self.assertEqual(replacement.unique_id, cap.unique_id)
        with self.assertRaises(parameters.VBusError):
            self.api.set_configuration(telemetry(), cap, 8)
        self.values[root + "_Relais1_Nr"] = (3900, 0)
        self.assertNotIn(name, controls())
        self.session.write_verified.assert_called_once()

    def test_dedicated_solar_target_and_cs_bypass_require_live_references(self):
        settings = bx_plus.BX_PLUS_SOLAR_DEDICATED_SETTINGS
        target = next(
            s
            for s in settings
            if s.name == "Solar_Wf1_Zieltemperatur_Zieltemperatur" and s.unit == "°C"
        )
        values = {
            target.name: 650,
            target.name + "_C": 650,
            "Solar_Wf1_Zieltemperatur_Sensor1_Nr": 3,
            "Solar_Wf1_Zieltemperatur_Aktiviert_Modus": 1,
            "Solar_Kol1_Sensor1_Nr": 1,
            "Solar_Sp1_Sensor1_Nr": 2,
            "Solar_Sp1_Aktiviert_Modus": 1,
            "Solar_Relais1_Nr": 1,
            "TemperatureHysteresisSelector": 0,
        }
        self.assertTrue(target.accepts(values, target.encode(70)))
        values["Solar_Wf1_Zieltemperatur_Sensor1_Nr"] = 0
        self.assertFalse(target.accepts(values))
        cs = next(s for s in settings if s.name == "Solar_Wf1_CsBypass_Einstrahlung")
        values.update(
            {
                cs.name: 200,
                "Solar_Wf1_CsBypass_SensorEinstrahlung_Nr": 4,
                "Solar_Wf1_CsBypass_Aktiviert_Modus": 1,
                "Solar_Wf1_CsBypass_KollektorMaske": 1,
            }
        )
        self.assertTrue(cs.accepts(values, cs.encode(250)))
        values["Solar_Wf1_CsBypass_SensorEinstrahlung_Nr"] = 0
        self.assertFalse(cs.accepts(values))

    def test_native_solar_tube_exchanger_dynamic_constraints(self):
        settings = bx_plus.BX_PLUS_SOLAR_DEDICATED_SETTINGS
        tube = "Solar_Wf1_Roehrenkollektor"
        start = next(s for s in settings if s.name == tube + "_tBeginn")
        values = {
            "Solar_SystemId": 20101,
            "Solar_Relais1_Nr": 1,
            "Solar_Kol1_Sensor1_Nr": 1,
            "Solar_Kol2_Sensor1_Nr": 2,
            tube + "_Aktiviert_Modus": 1,
            tube + "_KollektorMaske": 3,
            tube + "_tBeginn": 360,
            tube + "_tEnde": 420,
        }
        self.assertTrue(start.accepts(values, start.encode(390)))
        self.assertFalse(start.accepts(values, start.encode(420)))
        values["Solar_SystemId"] = 10101
        self.assertFalse(start.accepts(values))
        values["Solar_SystemId"] = 20101
        values["Solar_Kol2_Sensor1_Nr"] = 0
        self.assertFalse(start.accepts(values))
        root = "Solar_Wf1_ExtWT"
        on = next(s for s in settings if s.name == root + "_dTein" and s.unit == "K")
        values = {
            "Solar_SystemId": 10201,
            "Solar_Relais1_Nr": 1,
            "Solar_Sp1_Sensor1_Nr": 1,
            "Solar_Sp1_Aktiviert_Modus": 1,
            "Solar_Sp2_Sensor1_Nr": 2,
            "Solar_Sp2_Aktiviert_Modus": 1,
            root + "_SpeicherMaske": 3,
            root + "_Sensor1_Nr": 3,
            root + "_Relais1_Nr": 2,
            root + "_dTein": 60,
            root + "_dTein_K": 60,
            root + "_dTaus": 40,
            root + "_dTaus_K": 40,
            "TemperatureHysteresisSelector": 0,
        }
        self.assertTrue(on.accepts(values, on.encode(4.5)))
        self.assertFalse(on.accepts(values, on.encode(4)))
        values["Solar_Sp2_Aktiviert_Modus"] = 0
        self.assertFalse(on.accepts(values))

    def test_return_mixing_requires_installed_sensors_outputs_and_order(self):
        self.session.read.return_value = 0x2734DABC
        prefix = "Anlage_Wf1"
        name = prefix + "_RLBeimischung_dTEin"
        setting = next(
            s
            for s in bx_plus.BX_PLUS_ADDITIONAL_OPERATING_SETTINGS
            if s.name == name and s.unit == "K"
        )
        self.values.update(
            {
                prefix + "_Type": (6559, 11),
                prefix + "_Aktiviert_Modus": (6566, 1),
                prefix + "_Sensor1_Nr": (6576, 1),
                prefix + "_Sensor2_Nr": (6580, 2),
                prefix + "_Sensor3_Nr": (6584, 3),
                prefix + "_Relais1_Nr": (6592, 1),
                prefix + "_Relais2_Nr": (6600, 2),
                "TemperatureHysteresisSelector": (60, 0),
                name: (6759, 50),
                name + "_K": (6760, 50),
                prefix + "_RLBeimischung_dTAus": (6762, 30),
                prefix + "_RLBeimischung_dTAus_K": (6763, 30),
            }
        )
        hints = {prefix + "_Type": parameters.ParameterObservation(6559, 11, "read")}

        def controls():
            return {
                cap.setting.name: cap
                for cap in self.api.discover(telemetry(), hints).configuration.values()
            }

        cap = controls()[name]
        self.assertEqual(cap.value, 5)
        self.assertEqual(cap.setting.native_slot, (prefix, "Anlage_Wf", 1))

        def write(address, index, value, changeset, *, save):
            self.assertEqual((address, index, value, save), (0x7112, 6759, 55, True))
            self.values[name] = (index, value)
            self.values[name + "_K"] = (index + 1, value)
            return value

        self.session.write_verified.side_effect = write
        self.assertEqual(self.api.set_configuration(telemetry(), cap, 5.5).value, 5.5)
        for invalid in (3, 5.25, 26):
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(telemetry(), cap, invalid)
        for dependency, index in (
            (prefix + "_Sensor3_Nr", 6584),
            (prefix + "_Relais2_Nr", 6600),
            (prefix + "_Aktiviert_Modus", 6566),
            (prefix + "_Type", 6559),
        ):
            old = self.values[dependency]
            self.values[dependency] = (index, 0)
            self.assertNotIn(name, controls())
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(telemetry(), cap, 6)
            self.values[dependency] = old
        self.session.write_verified.assert_called_once()
        # The same semantic contract has the corresponding Fahrenheit variant.
        fahrenheit = next(
            s
            for s in bx_plus.BX_PLUS_ADDITIONAL_OPERATING_SETTINGS
            if s.name == name and s.unit == "°R"
        )
        values = {key: raw for key, (_, raw) in self.values.items()}
        values.update(
            {
                "TemperatureHysteresisSelector": 1,
                name: 110,
                name + "_R": 110,
                prefix + "_RLBeimischung_dTAus": 60,
                prefix + "_RLBeimischung_dTAus_R": 60,
            }
        )
        self.assertTrue(fahrenheit.accepts(values, fahrenheit.encode(12)))
        self.assertFalse(fahrenheit.accepts(values, fahrenheit.encode(6)))
        values[name + "_R"] = 100
        self.assertFalse(fahrenheit.accepts(values))
        self.assertEqual(setting.name, fahrenheit.name)

    def test_return_mixing_target_and_timing_require_live_assignment(self):
        prefix = "Anlage_Wf1_RLBeimischung"
        values = {
            "Anlage_Wf1_Type": 11,
            "Anlage_Wf1_Aktiviert_Modus": 1,
            "Anlage_Wf1_Sensor1_Nr": 1,
            "Anlage_Wf1_Sensor2_Nr": 2,
            "Anlage_Wf1_Sensor3_Nr": 3,
            "Anlage_Wf1_Relais1_Nr": 1,
            "Anlage_Wf1_Relais2_Nr": 2,
            "TemperatureHysteresisSelector": 0,
            prefix + "_dTSoll": 70,
            prefix + "_dTSoll_K": 70,
            prefix + "_Mischerlaufzeit": 105,
            prefix + "_Mischerstellzeit": 2,
        }
        settings = {
            (s.name, s.unit): s for s in bx_plus.BX_PLUS_ADDITIONAL_OPERATING_SETTINGS
        }
        for suffix, unit, wanted, invalid in (
            ("dTSoll", "K", -10, 26),
            ("Mischerlaufzeit", "s", 120, 601),
            ("Mischerstellzeit", "s", 5, 21),
        ):
            setting = settings[(prefix + "_" + suffix, unit)]
            self.assertTrue(setting.accepts(values, setting.encode(wanted)))
            with self.assertRaises(ValueError):
                setting.encode(invalid)
            values["Anlage_Wf1_Relais2_Nr"] = 0
            self.assertFalse(setting.accepts(values))
            values["Anlage_Wf1_Relais2_Nr"] = 2
        fahrenheit = settings[(prefix + "_dTSoll", "°R")]
        values["TemperatureHysteresisSelector"] = 1
        values[prefix + "_dTSoll"] = 140
        values[prefix + "_dTSoll_R"] = 140
        self.assertTrue(fahrenheit.accepts(values, fahrenheit.encode(-20)))
        values[prefix + "_dTSoll_R"] = 120
        self.assertFalse(fahrenheit.accepts(values))

    def test_circulation_temperature_requires_thermal_variant_and_order(self):
        setting = next(
            s
            for s in bx_plus.BX_PLUS_ADDITIONAL_OPERATING_SETTINGS
            if s.name == "Heizung_Wf1_Zirkulation_TEin" and s.unit == "°C"
        )
        values = {
            "Heizung_Wf1_Type": 4,
            "Heizung_Wf1_Aktiviert_Modus": 1,
            "Heizung_Wf1_Zirkulation_Variante": 0,
            "TemperatureHysteresisSelector": 0,
            setting.name: 400,
            setting.name + "_C": 400,
            "Heizung_Wf1_Zirkulation_TAus": 450,
            "Heizung_Wf1_Zirkulation_TAus_C": 450,
        }
        self.assertTrue(setting.accepts(values, setting.encode(42)))
        self.assertFalse(setting.accepts(values, setting.encode(45)))
        values["Heizung_Wf1_Zirkulation_Variante"] = 1
        self.assertFalse(setting.accepts(values))
        values["Heizung_Wf1_Zirkulation_Variante"] = 2
        self.assertTrue(setting.accepts(values))
        values[setting.name + "_C"] = 410
        self.assertFalse(setting.accepts(values))

    def test_configuration_numeric_and_dependency_contract(self):
        setting = parameters.Setting(
            "Setting",
            200,
            "Setting",
            "number",
            True,
            limits=("0", "10", "0.5", "0.1"),
            dependencies=(parameters_configuration.Dependency("Active", 201, (1,)),),
        )
        self.assertEqual(setting.encode(2.5), 25)
        self.assertEqual(setting.decode(25), 2.5)
        self.assertTrue(setting.accepts({"Setting": 25, "Active": 1}))
        self.assertFalse(setting.accepts({"Setting": 25, "Active": 0}))
        for invalid in (2.3, 11, True):
            with self.assertRaises(parameters.VBusError):
                parameters.encode_action(setting, invalid)

    def test_relative_constraint_before_write(self):
        from dataclasses import replace

        setting = parameters.Setting(
            "Threshold",
            200,
            "Threshold",
            "number",
            True,
            limits=("0", "10", "0.5", "0.1"),
            dependencies=(parameters_configuration.Dependency("Active", 201, (1,)),),
            relative_constraints=(
                parameters_configuration.RelativeConstraint("Maximum", 202, "lt"),
            ),
        )
        self.session.read.return_value = 0x2734DABC
        self.values.update(
            {"Threshold": (200, 25), "Active": (201, 1), "Maximum": (202, 60)}
        )
        profile = replace(parameters.PROFILES[0], settings=(setting,))
        with patch.object(parameters, "PROFILES", (profile,)):
            cap = next(iter(self.api.discover(telemetry()).configuration.values()))
            with self.assertRaisesRegex(parameters.VBusError, "conditional constraint"):
                self.api.set_configuration(telemetry(), cap, 6)
            self.session.write_verified.assert_not_called()
            self.values["Active"] = (201, 0)
            with self.assertRaises(parameters.VBusError):
                self.api.set_configuration(telemetry(), cap, 3)
            self.session.write_verified.assert_not_called()
            self.values["Active"] = (201, 1)

            def write(address, index, value, changeset, *, save):
                self.assertTrue(save)
                self.values["Threshold"] = (index, value)
                return value

            self.session.write_verified.side_effect = write
            result = self.api.set_configuration(telemetry(), cap, 3)
            self.assertEqual(result.value, 3)
            self.session.write_verified.assert_called_once()

    def test_positive_discovery_only(self):
        result = self.discover()
        self.assertEqual(list(result), [UID])
        self.assertEqual(result[UID].current_option, "Auto")
        self.assertEqual(result[UID].index, 2019)
        self.session.write_verified.assert_not_called()

    def test_partial_discovery_retains_only_historical_observations(self):
        self.activate_modules()
        data = {**telemetry(), **module(1)}
        first = self.api.discover(data)
        setting = parameters.ConfigurationCapability(
            parameters.Setting("Historical", 100, "Historical", "switch", True),
            first.controller,
            first.controller,
            first.changeset,
            1,
        )
        uid = setting.unique_id
        first = replace(first, configuration={uid: setting})
        del self.values[M1_SPEED]
        partial = self.api.discover(data).reconcile(first)
        self.assertEqual(set(partial.capabilities), {UID})
        self.assertEqual(
            partial.retained_relays[M1_UID],
            (first.capabilities[M1_UID], first.observed_at),
        )
        self.assertEqual(partial.retained_settings[uid], (setting, first.observed_at))
        self.assertNotIn(uid, partial.configuration)
        self.assertFalse(first.retained_relays)
        self.values[M1_SPEED] = (2169, 1)
        recovered = self.api.discover(data).reconcile(partial)
        self.assertIn(M1_UID, recovered.capabilities)
        self.assertNotIn(M1_UID, recovered.retained_relays)
        self.assertIn(uid, recovered.retained_settings)
        self.assertFalse(
            replace(
                recovered, changeset=12346, retained_relays={}, retained_settings={}
            )
            .reconcile(recovered)
            .retained_settings
        )
        self.session.write_verified.assert_not_called()

    def test_object_grants_follow_existing_native_ownership(self):
        setting = parameters_configuration.Setting
        dependency = parameters_configuration.Dependency
        first = setting(
            "Heizung_Heizkreis1_A",
            1,
            "A",
            "switch",
            True,
            installed_by=dependency("Heizung_Heizkreis1_Type", 2, (1,)),
        )
        second = replace(first, name="Heizung_Heizkreis1_B", index=3)
        other = replace(
            first,
            name="Heizung_Heizkreis2_A",
            index=4,
            installed_by=dependency("Heizung_Heizkreis2_Type", 5, (1,)),
        )
        variant = replace(first, installed_by=replace(first.installed_by, allowed=(2,)))
        self.assertEqual(first.object_key(0x7112), ("function", "Heizung_Heizkreis1"))
        self.assertEqual(
            replace(first, owner_relay=1, owner_address=0x6651).object_key(0x7112),
            ("device", 0x6651),
        )
        self.assertEqual(
            replace(first, weekly_slot=1).object_key(0x7112), ("weekly", 1)
        )
        batches = list(
            parameters.setting_batches((first, other, second, variant), 0x7112)
        )
        self.assertEqual(batches, [(first, variant, second, other)])
        isolated = list(
            parameters.setting_batches(
                (first, other, second, variant),
                0x7112,
                (other.object_key(0x7112),),
            )
        )
        self.assertEqual(isolated, [(first, variant, second), (other,)])
        conflicting = replace(other, installed_by=replace(first.installed_by, index=99))
        self.assertEqual(
            list(parameters.setting_batches((first, conflicting), 0x7112)),
            [(first,), (conflicting,)],
        )
        with patch.object(parameters, "SETTINGS_PER_GRANT", 2):
            batches = list(parameters.setting_batches((first, second, variant), 0x7112))
        self.assertEqual(batches, [(first, variant), (second,)])

    def test_large_type_variants_read_only_expand_matching_layout(self):
        c = parameters_configuration
        first = c.Setting(
            "Activity",
            100,
            "Activity",
            "switch",
            True,
            installed_by=c.Dependency("Type", 101, (1,)),
        )
        extra = tuple(c.Dependency(f"Other_{i}", 400 + i, (1,)) for i in range(40))
        second = replace(
            first,
            installed_by=c.Dependency("Type", 101, (2,)),
            dependencies=extra,
        )
        settings = (first, second)
        profile = parameters.PROFILES[0]
        self.session.read.return_value = profile.configuration_changeset
        inventory = parameters.device_inventory(telemetry())
        controller = parameters.find_device(inventory, profile.address)
        self.values.update({"Activity": (100, 1), "Type": (101, 1)})
        self.values.update({dep.name: (dep.index, 1) for dep in extra})

        def observe(reasons, candidates=settings):
            self.session.read_parameter_observations.reset_mock()
            result = parameters._read_settings(
                self.session,
                profile,
                profile.configuration_changeset,
                candidates,
                controller,
                inventory,
                reasons=reasons,
            )
            names = [
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            ]
            return result, names

        full, all_names = observe(None)
        reduced, names = observe({})
        self.assertEqual(full, reduced)
        self.assertEqual(len(reduced), 1)
        self.assertEqual(set(names), {"Activity", "Type"})
        self.assertEqual(len(names), 3)
        self.assertEqual(len(all_names), 42)
        self.assertEqual(
            [
                call.kwargs.get("schema")
                for call in self.session.read_parameter_observations.call_args_list
            ],
            [profile.schema_index, None],
        )
        self.values["Type"] = (101, 2)
        full, _ = observe(None)
        reduced, names = observe({})
        self.assertEqual(full, reduced)
        self.assertEqual(set(names), set(second.expected))
        self.assertEqual(next(iter(reduced.values())).setting, second)

        # A shared or overlapping variant is not positively excluded.
        overlapping = replace(second, installed_by=c.Dependency("Type", 101, (1, 2)))
        self.values["Type"] = (101, 1)
        full, _ = observe(None, (first, overlapping))
        reduced, names = observe({}, (first, overlapping))
        self.assertEqual(full, reduced)
        self.assertEqual(set(names), set(overlapping.expected))

        for status, index in (
            ("not_resolved", None),
            ("read_refused", 101),
            ("layout_mismatch", 999),
        ):

            def unavailable(
                address, names, changeset, *, status=status, index=index, **kwargs
            ):
                rows = self.observe_parameters(address, names, changeset, **kwargs)
                if "Type" in rows:
                    rows["Type"] = parameters.ParameterObservation(index, None, status)
                return rows

            self.session.read_parameter_observations.side_effect = unavailable
            reasons = {}
            reduced, names = observe(reasons)
            self.assertFalse(reduced)
            self.assertEqual(set(names), set(second.expected))
            self.assertNotEqual(reasons.get("Activity"), "inactive")

        def changed(address, names, changeset, **kwargs):
            rows = self.observe_parameters(address, names, changeset, **kwargs)
            if set(names) == {"Type"}:
                self.values["Type"] = (101, 2)
            return rows

        self.session.read_parameter_observations.side_effect = changed
        self.values["Type"] = (101, 1)
        reasons = {}
        reduced, names = observe(reasons)
        self.assertFalse(reduced)
        self.assertEqual(set(names), {"Activity", "Type"})
        self.assertEqual(reasons["Activity"], "requirements_not_confirmed")
        self.session.read_parameter_observations.side_effect = self.observe_parameters
        recovered, _ = observe({})
        self.assertEqual(next(iter(recovered.values())).setting, second)
        self.session.write_verified.assert_not_called()

    def test_arrangement_activity_prunes_actual_bx_plus_type_layout(self):
        profile = parameters.PROFILES[0]
        self.session.read.return_value = profile.configuration_changeset
        inventory = parameters.device_inventory(telemetry())
        controller = parameters.find_device(inventory, profile.address)

        for slot in (3, 4):
            root = f"Anlage_Wf{slot}"
            name = root + "_Aktiviert_Modus"
            variants = tuple(
                setting
                for setting in bx_plus.BX_PLUS_ACTIVITY_SETTINGS
                if setting.name == name
            )
            expected = {
                key: index
                for setting in variants
                for key, index in setting.expected.items()
            }
            self.assertGreater(len(expected), parameters.SETTINGS_PER_GRANT)
            self.values.update({key: (index, 0) for key, index in expected.items()})
            for kind in (1, 2, 3):
                with self.subTest(slot=slot, kind=kind):
                    selector = root + "_Type"
                    self.values[selector] = (expected[selector], kind)
                    self.values[name] = (expected[name], 1)
                    self.session.read_parameter_observations.reset_mock()
                    full = parameters._read_settings(
                        self.session,
                        profile,
                        profile.configuration_changeset,
                        variants,
                        controller,
                        inventory,
                    )
                    before = sum(
                        len(call.args[1])
                        for call in self.session.read_parameter_observations.call_args_list
                    )
                    self.session.read_parameter_observations.reset_mock()
                    reduced = parameters._read_settings(
                        self.session,
                        profile,
                        profile.configuration_changeset,
                        variants,
                        controller,
                        inventory,
                        reasons={},
                    )
                    after = sum(
                        len(call.args[1])
                        for call in self.session.read_parameter_observations.call_args_list
                    )
                    self.assertEqual(full, reduced)
                    self.assertEqual(len(reduced), 1)
                    self.assertLess(after, before)
                    print(
                        f"NATIVE_ACTIVITY_LAYOUT {root} type={kind} "
                        f"semantic_names_before={before} after={after}",
                        flush=True,
                    )
        self.session.write_verified.assert_not_called()

    def test_shared_property_dependencies_fill_existing_grant(self):
        c = parameters_configuration
        shared = tuple(c.Dependency(f"Shared_{i}", 400 + i, (1,)) for i in range(19))
        separate = tuple(c.Dependency(f"Other_{i}", 600 + i, (1,)) for i in range(19))
        first = c.Setting("First", 100, "First", "switch", True, dependencies=shared)
        middle = c.Setting(
            "Middle", 200, "Middle", "switch", True, dependencies=separate
        )
        last = replace(first, name="Last", index=300)
        profile = replace(parameters.PROFILES[0], settings=(first, middle, last))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({dep.name: (dep.index, 1) for dep in (*shared, *separate)})
        self.values.update({row.name: (row.index, 1) for row in profile.settings})
        self.assertEqual(
            list(parameters.setting_batches(profile.settings, profile.address)),
            [(first, last), (middle,)],
        )
        with patch.object(parameters, "PROFILES", (profile,)):
            before = self.api.transport_health()["sessions"]
            result = self.api.discover(telemetry())
            self.assertEqual(self.api.transport_health()["sessions"] - before, 3)
            self.assertEqual(
                {cap.setting.name for cap in result.configuration.values()},
                {first.name, middle.name, last.name},
            )
            names = [
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            ]
            self.assertEqual(names.count(shared[0].name), 1)
            self.assertEqual(names.count(separate[0].name), 1)
            self.session.write_verified.assert_not_called()

        # An oversized indivisible layout can absorb a subset, but never
        # increase its original full static footprint.
        big = replace(
            first,
            dependencies=(
                *shared,
                *separate,
                c.Dependency(last.name, last.index, (1,)),
            ),
        )
        extra = replace(last, name="Extra", index=301)
        self.assertEqual(
            list(parameters.setting_batches((big, last, extra), profile.address)),
            [(big, last), (extra,)],
        )
        conflicting = replace(last, dependencies=(replace(shared[0], index=999),))
        self.assertEqual(
            list(parameters.setting_batches((big, conflicting), profile.address)),
            [(big,), (conflicting,)],
        )
        # A failed physical object remains isolated from its healthy peers.
        isolated = replace(last, owner_address=0x7131)
        self.assertEqual(
            list(
                parameters.setting_batches(
                    (first, middle, isolated),
                    profile.address,
                    (isolated.object_key(profile.address),),
                )
            ),
            [(first,), (middle,), (isolated,)],
        )

    def test_small_automatic_due_scope_reuses_planning_grant(self):
        setting = parameters_configuration.Setting
        first = setting("HC1_Betriebsart", 100, "A", "switch", True)
        sibling = replace(first, name="Test_B", index=200)
        profile = replace(parameters.PROFILES[0], settings=(first, sibling))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({first.name: (100, 0), sibling.name: (200, 0)})
        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            uid = next(
                uid
                for uid, cap in initial.configuration.items()
                if cap.setting == first
            )
            sibling_uid = next(
                uid
                for uid, cap in initial.configuration.items()
                if cap.setting == sibling
            )
            self.values.update({first.name: (100, 1), sibling.name: (200, 1)})
            scope = parameters.RefreshScope(names=frozenset({first.name}), relays=True)
            before = self.api.transport_health()["sessions"]
            result = self.api.discover(
                telemetry(), previous=initial, scope=scope
            ).reconcile(initial)
            self.assertEqual(self.api.transport_health()["sessions"], before + 2)
            before = self.api.transport_health()["sessions"]
            self.session.read_parameter_observations.reset_mock()
            combined = self.api.discover(
                telemetry(), previous=initial, scope=replace(scope, routine=True)
            ).reconcile(initial)
            self.assertEqual(self.api.transport_health()["sessions"], before + 1)
            self.assertEqual(combined.configuration, result.configuration)
            self.assertEqual(combined.configuration[uid].raw, 1)
            self.assertEqual(
                combined.last_observation(sibling_uid),
                initial.last_observation(sibling_uid),
            )
            names = {
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            }
            self.assertIn("Schema", names)
            self.assertIn(NAME, names)
            self.assertIn(first.name, names)
            self.assertNotIn(sibling.name, names)
            self.session.write_verified.assert_not_called()
            for excluded in (
                replace(scope, routine=True, rotate_inventory=True),
                replace(scope, routine=True, objects=frozenset({("device", 0x7112)})),
                replace(scope, routine=True, owners=frozenset({"owner"})),
            ):
                self.assertIsNone(
                    parameters.routine_settings_batch(
                        excluded, (first,), initial, profile.address
                    )
                )
            self.assertIsNone(
                parameters.routine_settings_batch(
                    replace(scope, routine=True),
                    (first,),
                    replace(initial, failed_objects=(("device", profile.address),)),
                    profile.address,
                )
            )
            # A generator object is always truthy. Only a yielded
            # dependency must prevent the single-grant optimisation.
            for dependency in (
                parameters_configuration.WeeklyProgram("Weekly", 101),
                parameters_configuration.ActorReferences("Actor_Nr", 101, ()),
                parameters_configuration.FunctionSelection("Function", 101),
            ):
                with (
                    self.subTest(dependency=type(dependency).__name__),
                    patch.object(parameters, "ROUTINE_NAMES_PER_GRANT", 1000),
                ):
                    self.assertIsNone(
                        parameters.routine_settings_batch(
                            replace(scope, routine=True),
                            (replace(first, dependencies=(dependency,)),),
                            initial,
                            profile.address,
                        )
                    )
            with (
                patch.object(parameters, "ROUTINE_NAMES_PER_GRANT", 1),
                patch.object(parameters, "SETTINGS_PER_GRANT", 1),
            ):
                self.assertEqual(
                    parameters.routine_settings_batch(
                        replace(scope, routine=True),
                        (first, sibling),
                        initial,
                        profile.address,
                    ),
                    (first,),
                )
                self.assertIsNone(
                    parameters.routine_settings_batch(
                        replace(scope, routine=True),
                        (sibling, replace(sibling, name="Another", index=201)),
                        initial,
                        profile.address,
                    )
                )

    def test_operating_settings_share_bounded_relay_grant_and_oldest_first(self):
        c = parameters_configuration
        first = c.Setting(
            "HC1_Betriebsart",
            100,
            "Mode",
            "switch",
            True,
            dependencies=tuple(
                c.Dependency(f"Mode_{n}", 400 + n, (1,)) for n in range(10)
            ),
        )
        second = replace(
            first,
            name="HC2_Betriebsart",
            index=200,
            dependencies=tuple(
                c.Dependency(f"Store_{n}", 500 + n, (1,)) for n in range(10)
            ),
        )
        sibling = replace(first, name="Static", index=300)
        profile = replace(parameters.PROFILES[0], settings=(first, second, sibling))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update(
            {
                dep.name: (dep.index, 1)
                for setting in profile.settings
                for dep in setting.dependencies
            }
        )
        self.values.update({row.name: (row.index, 0) for row in profile.settings})
        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            by_name = {
                cap.setting.name: uid for uid, cap in initial.configuration.items()
            }
            scope = parameters.RefreshScope(
                names=frozenset({first.name, second.name}), relays=True, routine=True
            )
            self.values.update({row.name: (row.index, 1) for row in profile.settings})
            before = self.api.transport_health()["sessions"]
            explicit = self.api.discover(
                telemetry(), previous=initial, scope=replace(scope, routine=False)
            ).reconcile(initial)
            self.assertEqual(self.api.transport_health()["sessions"], before + 2)
            before = self.api.transport_health()["sessions"]
            combined = self.api.discover(
                telemetry(), previous=initial, scope=scope
            ).reconcile(initial)
            self.assertEqual(self.api.transport_health()["sessions"], before + 1)
            self.assertEqual(combined.configuration, explicit.configuration)
            self.assertEqual(combined.capabilities, explicit.capabilities)
            self.assertEqual(
                combined.last_observation(by_name[sibling.name]),
                initial.last_observation(by_name[sibling.name]),
            )
            for setting in (first, second):
                self.assertEqual(combined.configuration[by_name[setting.name]].raw, 1)
            # A small ordinary mixed batch fits the same existing bound.
            mixed = replace(scope, names=scope.names | {sibling.name})
            before = self.api.transport_health()["sessions"]
            mixed_result = self.api.discover(
                telemetry(), previous=initial, scope=mixed
            ).reconcile(initial)
            self.assertEqual(self.api.transport_health()["sessions"], before + 1)
            self.assertEqual(mixed_result.configuration[by_name[sibling.name]].raw, 1)
            # With the exact 22-name operational bound, the static property
            # stays pending and receives its own normal grant.
            with patch.object(parameters, "SETTINGS_PER_GRANT", 22):
                self.assertEqual(
                    parameters.routine_settings_batch(
                        mixed, (first, second, sibling), initial, profile.address
                    ),
                    (first, second),
                )
                before = self.api.transport_health()["sessions"]
                self.session.read_parameter_observations.reset_mock()
                batches = self.api.discovery_batches(
                    telemetry(), previous=initial, scope=mixed, progressive=True
                )
                try:
                    planning = next(batches)
                    partial = batches.send(planning())
                    self.assertEqual(
                        self.api.transport_health()["sessions"], before + 1
                    )
                    self.assertEqual(
                        partial.last_observation(by_name[sibling.name]),
                        initial.last_observation(by_name[sibling.name]),
                    )
                    for setting in (first, second):
                        self.assertEqual(
                            partial.configuration[by_name[setting.name]].raw, 1
                        )
                    operation = batches.send(None)
                    with self.assertRaises(StopIteration) as done:
                        batches.send(operation())
                    result = done.exception.value.reconcile(initial)
                    self.assertEqual(result.configuration, mixed_result.configuration)
                    self.assertEqual(
                        self.api.transport_health()["sessions"], before + 2
                    )
                    names = [
                        name
                        for call in self.session.read_parameter_observations.call_args_list
                        for name in call.args[1]
                    ]
                    for setting in (first, second, sibling):
                        self.assertEqual(names.count(setting.name), 1)
                finally:
                    batches.close()
                # A superseding action may stop after the oldest due grant.
                # Its static property can lead; unread operating properties
                # retain their original observations and remain due.
                stale = replace(
                    initial,
                    observation_times={
                        **initial.observation_times,
                        by_name[sibling.name]: initial.observed_at
                        - timedelta(minutes=2),
                        by_name[first.name]: initial.observed_at
                        - timedelta(seconds=10),
                        by_name[second.name]: initial.observed_at
                        - timedelta(seconds=11),
                    },
                )
                batches = self.api.discovery_batches(
                    telemetry(), previous=stale, scope=mixed, progressive=True
                )
                try:
                    planning = next(batches)
                    partial = batches.send(planning()).reconcile(stale)
                finally:
                    batches.close()
                self.assertEqual(partial.configuration[by_name[sibling.name]].raw, 1)
                self.assertGreater(
                    partial.last_observation(by_name[sibling.name])[1],
                    stale.last_observation(by_name[sibling.name])[1],
                )
                pending = {
                    setting.name
                    for setting in (first, second)
                    if partial.last_observation(by_name[setting.name])
                    == stale.last_observation(by_name[setting.name])
                }
                self.assertTrue(pending)
                self.assertLessEqual(
                    pending,
                    partial.due_scope(
                        datetime.now(UTC),
                        timedelta(seconds=5),
                        timedelta(minutes=1),
                    ).names,
                )
            # A dynamically expanding static property remains a separate
            # grant; all operational variants stay together.
            dynamic = replace(sibling, dependencies=(c.WeeklyProgram("Weekly", 800),))
            self.assertEqual(
                parameters.routine_settings_batch(
                    mixed, (first, second, dynamic), initial, profile.address
                ),
                (first, second),
            )
            with patch.object(parameters, "SETTINGS_PER_GRANT", 12):
                self.assertEqual(
                    parameters.routine_settings_batch(
                        scope, (first, second), initial, profile.address
                    ),
                    (first,),
                )
                # Two separate due grants retain their native identities, but
                # the oldest actual operating observation is attempted first.
                prior = replace(
                    initial,
                    observation_times={
                        **initial.observation_times,
                        by_name[second.name]: initial.observed_at
                        - timedelta(seconds=10),
                    },
                )
                self.session.read_parameter_observations.reset_mock()
                ordered = self.api.discover(
                    telemetry(), previous=prior, scope=replace(scope, relays=False)
                ).reconcile(prior)
                names = [
                    name
                    for call in self.session.read_parameter_observations.call_args_list
                    for name in call.args[1]
                ]
                self.assertLess(names.index(second.name), names.index(first.name))
                self.assertEqual(ordered.configuration, combined.configuration)
            self.session.write_verified.assert_not_called()

    def test_due_static_control_can_precede_everyday_control(self):
        setting = parameters_configuration.Setting
        everyday = setting("HC1_Betriebsart", 100, "Mode", "switch", True)
        static = replace(everyday, name="Display", index=200)
        profile = replace(parameters.PROFILES[0], settings=(everyday, static))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({row.name: (row.index, 0) for row in profile.settings})
        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            uid = next(
                uid
                for uid, cap in initial.configuration.items()
                if cap.setting == static
            )
            prior = replace(
                initial,
                observation_times={
                    **initial.observation_times,
                    uid: initial.observed_at - timedelta(minutes=2),
                },
            )
            scope = parameters.RefreshScope(
                names=frozenset({everyday.name, static.name}), relays=True, routine=True
            )
            with patch.object(parameters, "SETTINGS_PER_GRANT", 1):
                self.assertEqual(
                    parameters.routine_settings_batch(
                        scope, (everyday, static), prior, profile.address
                    ),
                    (static,),
                )
                grants, _ = parameters.planned_setting_grants(
                    profile,
                    (everyday, static),
                    prior,
                    prior.controller,
                    prior.changeset,
                    {profile.address: prior.controller},
                    {},
                    {},
                    None,
                    True,
                    replace(scope, relays=False),
                )
                self.assertEqual(grants, [((static,), False), ((everyday,), False)])
            self.session.write_verified.assert_not_called()

    def test_named_routine_plan_uses_only_live_property_grants(self):
        setting = parameters_configuration.Setting
        first = setting("HC1_Betriebsart", 100, "A", "switch", True)
        second = replace(first, name="Test_B", index=200)
        sibling = replace(first, name="Test_C", index=300)
        profile = replace(parameters.PROFILES[0], settings=(first, second, sibling))
        changeset = profile.configuration_changeset
        self.session.read.return_value = changeset
        self.values.update(
            {setting.name: (setting.index, 0) for setting in profile.settings}
        )
        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            by_name = {
                cap.setting.name: uid for uid, cap in initial.configuration.items()
            }
            scope = parameters.RefreshScope(
                names=frozenset({first.name, second.name}), routine=True
            )
            # Exercise the real protocol observation implementation; no
            # test-double schema bypass and no cross-grant lookup cache.
            vbus = importlib.import_module(f"{PACKAGE}.vbus")
            session = vbus.VBusSession(Mock())
            indices = {
                "Schema": profile.schema_index,
                first.name: 100,
                second.name: 200,
            }
            session.resolve = Mock(side_effect=lambda address, name: indices[name])
            values = {0: changeset, profile.schema_index: 0, 100: 1, 200: 1}
            session.read = Mock(side_effect=lambda address, index: values[index])

            def run_grant(address, operation):
                with session.read_only_lookup_cache():
                    return operation(session)

            with (
                patch.object(
                    self.api, "_read_only_session", side_effect=run_grant
                ) as grants,
                patch.object(parameters, "SETTINGS_PER_GRANT", 1),
            ):
                current = self.api.discover(
                    telemetry(), previous=initial, scope=scope
                ).reconcile(initial)
                self.assertEqual(grants.call_count, 2)
                self.assertEqual(
                    [call.args[1] for call in session.resolve.call_args_list],
                    ["Schema", first.name, "Schema", second.name],
                )
                # Each property grant verifies its own exact Schema and
                # brackets the live value with changeset reads. No separate
                # redundant changeset read or cross-grant proof is needed.
                self.assertEqual(
                    [call.args[1] for call in session.read.call_args_list],
                    [0, profile.schema_index, 100, 0, 0, profile.schema_index, 200, 0],
                )
                for name in (first.name, second.name):
                    self.assertEqual(current.configuration[by_name[name]].raw, 1)
                self.assertEqual(
                    current.last_observation(by_name[sibling.name]),
                    initial.last_observation(by_name[sibling.name]),
                )
                # The read contract does not depend on the source of demand.
                expected_reads = session.read.call_args_list.copy()
                expected_lookups = session.resolve.call_args_list.copy()
                grants.reset_mock()
                session.read.reset_mock()
                session.resolve.reset_mock()
                explicit_scope = replace(scope, routine=False)
                explicit = self.api.discover(
                    telemetry(), previous=initial, scope=explicit_scope
                ).reconcile(initial)
                self.assertEqual(grants.call_count, 2)
                self.assertEqual(session.read.call_args_list, expected_reads)
                self.assertEqual(session.resolve.call_args_list, expected_lookups)
                self.assertEqual(current.configuration, explicit.configuration)
                self.assertEqual(
                    explicit.last_observation(by_name[sibling.name]),
                    initial.last_observation(by_name[sibling.name]),
                )
                # An unrelated failed Discovery object must not add another
                # grant before the same two verified property reads.
                unrelated = ("function", "unresolved_optional")
                incomplete = replace(
                    initial, incomplete=True, failed_objects=(unrelated,)
                )
                grants.reset_mock()
                session.read.reset_mock()
                session.resolve.reset_mock()
                recovered = self.api.discover(
                    telemetry(), previous=incomplete, scope=scope
                ).reconcile(incomplete)
                self.assertEqual(grants.call_count, 2)
                self.assertEqual(session.read.call_args_list, expected_reads)
                self.assertEqual(session.resolve.call_args_list, expected_lookups)
                self.assertEqual(recovered.configuration, current.configuration)
                self.assertEqual(recovered.failed_objects, (unrelated,))
                # An explicit demand with no property grant still verifies
                # layout once, without observing or renewing another property.
                grants.reset_mock()
                session.resolve.reset_mock()
                session.read.reset_mock()
                empty_scope = replace(explicit_scope, names=frozenset({"Missing"}))
                empty = self.api.discover(
                    telemetry(), previous=initial, scope=empty_scope
                ).reconcile(initial)
                self.assertEqual(grants.call_count, 1)
                session.resolve.assert_called_once_with(profile.address, "Schema")
                self.assertEqual(
                    [call.args[1] for call in session.read.call_args_list],
                    [0, 0, profile.schema_index, 0],
                )
                self.assertEqual(empty.configuration, initial.configuration)
                self.assertEqual(empty.observation_times, initial.observation_times)
                for demand in (scope, explicit_scope, empty_scope):
                    with self.subTest(demand=demand):
                        # A wrong live schema must prevent any property read.
                        session.read.reset_mock()
                        session.resolve.reset_mock()
                        indices["Schema"] = profile.schema_index + 1
                        with self.assertRaisesRegex(parameters.VBusError, "layout"):
                            self.api.discover(
                                telemetry(), previous=initial, scope=demand
                            )
                        self.assertEqual(
                            [call.args[1] for call in session.read.call_args_list],
                            # Empty demand uses an independent entry check
                            # and a strict Schema-only observation. A wrong
                            # Schema index is rejected after its closing guard.
                            [0, 0, 0] if demand == empty_scope else [],
                        )
                        session.resolve.assert_called_once_with(
                            profile.address, "Schema"
                        )
                        indices["Schema"] = profile.schema_index
                        session.resolve.reset_mock()
                        session.read.reset_mock()
                        values[0] = changeset + 1
                        with self.assertRaisesRegex(parameters.VBusError, "changeset"):
                            self.api.discover(
                                telemetry(), previous=initial, scope=demand
                            )
                        # Ordinary property grants resolve exact indices before
                        # the entry changeset check, but read no property value.
                        self.assertEqual(
                            [call.args[1] for call in session.read.call_args_list],
                            [0],
                        )
                        self.assertEqual(
                            [call.args[1] for call in session.resolve.call_args_list],
                            [] if demand == empty_scope else ["Schema", first.name],
                        )
                        values[0] = changeset
            self.session.write_verified.assert_not_called()

    def test_property_grants_require_observed_physical_owner_and_recover(self):
        setting = parameters_configuration.Setting
        shared = parameters_configuration.Dependency("Shared", 400, (1,))
        meter = setting(
            "A_Meter",
            100,
            "Meter",
            "switch",
            True,
            dependencies=(shared,),
            owner_address=0x7131,
        )
        main = setting(
            "Z_Controller", 200, "Controller", "switch", True, dependencies=(shared,)
        )
        profile = replace(parameters.PROFILES[0], settings=(meter, main))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update(
            {meter.name: (100, 0), main.name: (200, 1), shared.name: (400, 1)}
        )
        present = {
            **telemetry(),
            **telemetry(address="7131", source="DeltaSol BX Plus [HQM #1]"),
        }
        ambiguous = {
            **present,
            "00_0010_7131_0100__002_2_0": Mock(
                bus_src="Other meter", product_details={"serial": "gateway"}
            ),
        }
        foreign = {
            **telemetry(),
            "00_0010_7131_0100__000_2_0": Mock(
                bus_src="DeltaSol BX Plus [HQM #1]",
                product_details={"serial": "foreign"},
            ),
        }

        def read_names():
            return {
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            }

        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(parameters, "SETTINGS_PER_GRANT", 2),
        ):
            initial = self.api.discover(present)
            by_name = {
                cap.setting.name: uid for uid, cap in initial.configuration.items()
            }
            meter_uid, main_uid = by_name[meter.name], by_name[main.name]
            self.assertEqual(len(by_name), 2)
            for data in (telemetry(), ambiguous, foreign):
                with self.subTest(data=data):
                    self.session.read_parameter_observations.reset_mock()
                    before = self.api.transport_health()["sessions"]
                    fresh = self.api.discover(data)
                    self.assertEqual(set(fresh.configuration), {main_uid})
                    self.assertEqual(
                        self.api.transport_health()["sessions"], before + 2
                    )
                    self.assertNotIn(meter.name, read_names())
                    self.assertIn(shared.name, read_names())
                    self.session.read_parameter_observations.reset_mock()
                    before = self.api.transport_health()["sessions"]
                    scope = parameters.RefreshScope(
                        names=frozenset({meter.name}), routine=True
                    )
                    missing = self.api.discover(
                        data, previous=initial, scope=scope
                    ).reconcile(initial)
                    self.assertEqual(self.api.transport_health()["sessions"], before)
                    self.assertFalse(read_names())
                    self.assertEqual(set(missing.configuration), {main_uid})
                    self.assertEqual(
                        missing.last_observation(meter_uid),
                        initial.last_observation(meter_uid),
                    )
                    self.assertEqual(
                        missing.last_observation(main_uid),
                        initial.last_observation(main_uid),
                    )
                    self.assertEqual(
                        missing.property_quality(meter_uid),
                        "requirements_not_confirmed",
                    )
                    failed = replace(missing, failed_objects=(("device", 0x7131),))
                    self.session.read_parameter_observations.reset_mock()
                    recovered_queue = self.api.discover(
                        data,
                        previous=failed,
                        scope=replace(scope, objects=frozenset(failed.failed_objects)),
                    ).reconcile(failed)
                    self.assertFalse(recovered_queue.failed_objects)
                    self.assertNotIn(meter.name, read_names())
                    self.assertIn(meter.name, recovered_queue.restoration_read_names())
                    self.assertNotIn(
                        meter.name,
                        recovered_queue.restoration_read_names(
                            first_attempt=True,
                            inventory=parameters.device_inventory(data),
                        ),
                    )
                    admitted = recovered_queue.restoration_read_names(
                        first_attempt=True,
                        inventory=parameters.device_inventory(present),
                    )
                    self.assertEqual(admitted, {meter.name})
                    self.values[meter.name] = (100, 1)
                    self.session.read_parameter_observations.reset_mock()
                    priority = self.api.discover(
                        present,
                        previous=recovered_queue,
                        scope=parameters.RefreshScope(names=frozenset(admitted)),
                    ).reconcile(recovered_queue)
                    self.assertEqual(priority.configuration[meter_uid].raw, 1)
                    self.assertEqual(
                        priority.last_observation(main_uid),
                        initial.last_observation(main_uid),
                    )
                    self.session.read_parameter_observations.reset_mock()
                    returned = self.api.discover(
                        present,
                        previous=recovered_queue,
                        scope=parameters.RefreshScope(
                            rotate_inventory=True, routine=True
                        ),
                    ).reconcile(recovered_queue)
                    self.assertEqual(returned.configuration[meter_uid].raw, 1)
                    self.assertIn(meter.name, read_names())
                    self.assertIn(shared.name, read_names())
                    self.assertEqual(
                        returned.last_observation(main_uid),
                        initial.last_observation(main_uid),
                    )
            self.session.write_verified.assert_not_called()

    def test_relay_scope_uses_one_grant_and_preserves_configuration(self):
        setting = parameters_configuration.Setting("Test_A", 100, "A", "switch", True)
        profile = replace(parameters.PROFILES[0], settings=(setting,))
        self.session.read.return_value = profile.configuration_changeset
        self.values[setting.name] = (100, 0)
        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            (setting_uid,) = initial.configuration
            self.assertIn(UID, initial.capabilities)
            self.values[setting.name] = (100, 1)
            self.session.read_parameter_observations.reset_mock()
            before = self.api.transport_health()["sessions"]
            refreshed = self.api.discover(
                telemetry(),
                previous=initial,
                scope=parameters.RefreshScope(relays=True),
            ).reconcile(initial)
            self.assertEqual(self.api.transport_health()["sessions"], before + 1)
            self.assertEqual(
                refreshed.last_observation(setting_uid),
                initial.last_observation(setting_uid),
            )
            self.assertGreaterEqual(
                refreshed.last_observation(UID)[1], initial.last_observation(UID)[1]
            )
            read_names = {
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            }
            self.assertIn(NAME, read_names)
            self.assertNotIn(setting.name, read_names)
            del self.values[NAME]
            missing = self.api.discover(
                telemetry(),
                previous=refreshed,
                scope=parameters.RefreshScope(relays=True),
            ).reconcile(refreshed)
            self.assertNotIn(UID, missing.capabilities)
            self.assertEqual(
                missing.last_observation(UID), refreshed.last_observation(UID)
            )
            self.assertEqual(
                missing.last_observation(setting_uid),
                refreshed.last_observation(setting_uid),
            )

    def test_action_recovery_reads_only_target_and_retains_unverified_history(self):
        setting = parameters_configuration.Setting("Test_A", 100, "A", "switch", True)
        profile = replace(parameters.PROFILES[0], settings=(setting,))
        self.session.read.return_value = profile.configuration_changeset
        self.values[setting.name] = (100, 0)
        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            (setting_uid,) = initial.configuration
            self.values[NAME] = (2019, 0)
            self.session.read_parameter_observations.reset_mock()
            before = self.api.transport_health()["sessions"]
            recovered = self.api.discover(
                telemetry(),
                previous=initial,
                scope=parameters.RefreshScope(
                    recovery_relays=frozenset({UID}), control_recovery=True
                ),
            ).reconcile(initial)
            self.assertEqual(self.api.transport_health()["sessions"], before + 1)
            self.assertEqual(set(recovered.capabilities), {UID})
            self.assertEqual(recovered.capabilities[UID].current_option, "Off")
            self.assertFalse(recovered.configuration)
            self.assertEqual(
                recovered.last_observation(setting_uid),
                initial.last_observation(setting_uid),
            )
            read_names = {
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            }
            self.assertIn(NAME, read_names)
            self.assertNotIn(setting.name, read_names)
            self.session.write_verified.assert_not_called()

    def test_recovery_batch_bounds_auto_relays_and_keeps_manual_priority(self):
        self.activate_modules()
        data = {**telemetry(), **module(1), **module(2)}
        self.values[NAME] = (2019, 2)
        initial = self.api.discover(data)
        requested = set(initial.capabilities)
        self.assertEqual(requested, {UID, M1_UID, M2_UID})
        inventory = parameters.device_inventory(data)
        first = initial.recovery_relay_batch(requested, inventory)
        self.assertEqual(first, {UID})
        before = self.api.transport_health()["sessions"]
        recovered = self.api.discover(
            data,
            previous=initial,
            scope=parameters.RefreshScope(
                recovery_relays=frozenset(first), control_recovery=True
            ),
        ).reconcile(initial)
        self.assertEqual(self.api.transport_health()["sessions"], before + 1)
        self.assertEqual(set(recovered.capabilities), first)
        self.assertEqual(set(recovered.retained_relays), requested - first)
        second = recovered.recovery_relay_batch(requested - first, inventory)
        self.assertEqual(len(second), 1)
        resumed = self.api.discover(
            data,
            previous=recovered,
            scope=parameters.RefreshScope(recovery_relays=frozenset(second)),
        ).reconcile(recovered)
        self.assertEqual(set(resumed.capabilities), first | second)
        self.assertEqual(resumed.last_observation(UID), recovered.last_observation(UID))
        self.assertEqual(
            resumed.recovery_relay_batch(requested - first - second, inventory),
            requested - first - second,
        )
        manual = replace(
            initial,
            capabilities={
                **initial.capabilities,
                M1_UID: replace(initial.capabilities[M1_UID], value=1),
            },
        )
        self.assertEqual(manual.recovery_relay_batch(requested, inventory), {M1_UID})
        self.assertEqual(
            manual.recovery_relay_batch(
                requested, parameters.device_inventory(telemetry())
            ),
            {UID},
        )
        self.session.write_verified.assert_not_called()

    def test_later_relay_observation_reconciles_exact_pending_action(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name in ("_reconcile_relay_actions", "relay_recovery_observation")
        ]
        namespace = {"replace": replace, "datetime": datetime}
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        reconcile = namespace["_reconcile_relay_actions"]
        initial = self.api.discover(telemetry())
        prior = initial.capabilities[UID]
        stamp = datetime.now(UTC)
        action = {
            "_target": (UID, prior.changeset),
            "outcome": "dispatched_outcome_unconfirmed",
            "requested_mode": "Auto",
            "completed_at": stamp.isoformat(),
        }
        for scenario in ("stale", "changed_identity", "matching", "different"):
            with self.subTest(scenario=scenario):
                owner = SimpleNamespace(
                    _pending_relay_actions={UID: (prior, action)},
                    recent_relay_actions=(action,),
                    last_relay_action=action,
                )
                current = replace(prior, value=0 if scenario == "different" else 2)
                if scenario == "changed_identity":
                    current = replace(current, index=current.index + 1)
                snapshot = replace(
                    initial,
                    capabilities={UID: current},
                    observation_times={
                        UID: stamp
                        if scenario == "stale"
                        else stamp + timedelta(seconds=1)
                    },
                )
                reconcile(owner, snapshot)
                owner.data = snapshot
                projection = namespace["relay_recovery_observation"]
                if scenario in ("matching", "different"):
                    self.assertIsNot(owner.last_relay_action, action)
                    self.assertEqual(
                        owner.last_relay_action["initial_outcome"], action["outcome"]
                    )
                    expected = (
                        "requested_mode_observed_after_recovery"
                        if scenario == "matching"
                        else "different_mode_observed_after_recovery"
                    )
                    self.assertEqual(owner.last_relay_action["outcome"], expected)
                    self.assertEqual(
                        owner.recent_relay_actions, (owner.last_relay_action,)
                    )
                    self.assertEqual(
                        projection(owner, UID),
                        {
                            "outcome": expected,
                            "mode": current.current_option,
                            "observed_at": (stamp + timedelta(seconds=1)).isoformat(),
                        },
                    )
                    self.assertIsNone(projection(owner, M1_UID))
                    live = projection(owner, UID)
                    owner.data = replace(
                        snapshot,
                        capabilities={},
                        retained_relays={UID: (current, stamp)},
                    )
                    self.assertEqual(projection(owner, UID), live)
                    changed = replace(current, changeset=current.changeset + 1)
                    owner.data = replace(
                        snapshot, retained_relays={UID: (changed, stamp)}
                    )
                    self.assertEqual(projection(owner, UID), live)
                    owner.recent_relay_actions += ({**action, "outcome": "confirmed"},)
                    self.assertIsNone(projection(owner, UID))
                else:
                    self.assertIs(owner.last_relay_action, action)
                    self.assertIsNone(projection(owner, UID))
                self.assertEqual(
                    bool(owner._pending_relay_actions), scenario == "stale"
                )

    def test_local_relay_recovery_preserves_independent_observations(self):
        setting = parameters_configuration.Setting("Test_A", 100, "A", "switch", True)
        profile = replace(parameters.PROFILES[0], settings=(setting,))
        self.session.read.return_value = profile.configuration_changeset
        self.values[setting.name] = (100, 0)
        self.values["Relais_Regler_R1_Handbetrieb"] = (1977, 2)
        self.values["Relais_Regler_R1_ODrehzahl"] = (1973, 0)
        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            (setting_uid,) = initial.configuration
            sibling = next(uid for uid in initial.capabilities if uid != UID)
            self.values[NAME] = (2019, 0)
            self.session.read_parameter_observations.reset_mock()
            recovered = self.api.discover(
                telemetry(),
                previous=initial,
                scope=parameters.RefreshScope(recovery_relays=frozenset({UID})),
            ).reconcile(initial)
            self.assertEqual(recovered.capabilities[UID].current_option, "Off")
            self.assertEqual(
                recovered.last_observation(sibling), initial.last_observation(sibling)
            )
            self.assertEqual(
                recovered.last_observation(setting_uid),
                initial.last_observation(setting_uid),
            )
            self.assertIn(sibling, recovered.capabilities)
            self.assertIn(setting_uid, recovered.configuration)
            uncertain = recovered.invalidate_relay(UID, set())
            self.assertNotIn(UID, uncertain.capabilities)
            self.assertIn(sibling, uncertain.capabilities)
            self.assertIn(setting_uid, uncertain.configuration)
            self.assertEqual(
                uncertain.last_observation(sibling), recovered.last_observation(sibling)
            )
            self.assertEqual(
                uncertain.last_observation(UID), recovered.last_observation(UID)
            )
            read_names = {
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            }
            self.assertIn(NAME, read_names)
            self.assertNotIn("Relais_Regler_R1_Handbetrieb", read_names)
            self.session.write_verified.assert_not_called()

    def test_discovery_missing_controller_is_transient_not_replacement(self):
        initial = self.api.discover(telemetry())
        self.connect.reset_mock()
        with self.assertRaises(parameters.VBusTransientError) as raised:
            self.api.read_configuration_batch(
                module(1), initial.controller, {NAME: 2019}, initial.changeset
            )
        self.assertEqual(raised.exception.phase, "telemetry")
        self.connect.assert_not_called()
        different = telemetry(source="Different controller")
        with self.assertRaisesRegex(parameters.VBusError, "identity changed"):
            self.api.read_configuration_batch(
                different, initial.controller, {NAME: 2019}, initial.changeset
            )
        self.connect.assert_not_called()
        result = self.api.read_configuration_batch(
            telemetry(), initial.controller, {NAME: 2019}, initial.changeset
        )
        self.assertEqual(result[NAME].status, "read")

    def test_operational_index_reads_preserve_fresh_values_and_action_lookup(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        self.session.read.return_value = source.changeset
        definition = catalogue.Definition(
            "AutoSommerWinterzeit",
            56,
            "unspecified",
            "Boolean",
            {"type_chain": ["Boolean"], "rpt_storage": "preferences"},
        )
        trusted = catalogue.Catalog(source.digest, (definition,), source)
        data = telemetry()
        self.values[definition.name] = (56, 1)
        legacy = self.api.discover(data)
        self.session.read_parameter_observations.reset_mock()
        direct = self.api.discover(data, catalog=trusted)
        self.assertEqual(legacy.configuration, direct.configuration)
        calls = self.session.read_parameter_observations.call_args_list
        self.assertTrue(
            any(definition.name in call.kwargs.get("direct", ()) for call in calls)
        )
        self.assertFalse(
            any("Schema" in call.kwargs.get("direct", ()) for call in calls)
        )
        self.values[definition.name] = (56, 0)
        renewed = self.api.discover(data, catalog=trusted)
        cap = next(
            row
            for row in renewed.configuration.values()
            if row.setting.name == definition.name
        )
        self.assertFalse(cap.value)
        self.session.read_parameter_observations.reset_mock()
        # A no-op action independently verifies its current native contract.
        self.assertFalse(self.api.set_configuration(data, cap, False, trusted).value)
        self.assertFalse(
            any(
                call.kwargs.get("direct")
                for call in self.session.read_parameter_observations.call_args_list
            )
        )
        self.session.write_verified.assert_not_called()

    def test_zero_hash_capture_only_reads_reviewed_runtime_roles(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        self.session.read.return_value = source.changeset
        initial = self.api.discover(telemetry())
        role = catalogue.Definition(
            "Sensor_Virtuell_Hk1_Moeglich",
            1697,
            "volatile",
            "Boolean",
            {
                "type_chain": ("Boolean",),
                "rpt_storage": "volatile",
                "struct_ref": "Sensor_Virtuell_Hk1",
            },
        )
        unknown = replace(role, name="UnreviewedRuntime", index=1234)
        explicit = replace(
            role,
            name="HeatingStatus",
            index=1235,
            metadata={**role.metadata, "allow_parameterization": "true"},
        )
        trusted = catalogue.Catalog(source.digest, (role, unknown, explicit), source)
        names = {row.name: row.index for row in trusted.definitions}
        self.values.update(
            {role.name: (role.index, 1), explicit.name: (explicit.index, 0)}
        )
        self.session.read_parameter_observations.reset_mock()
        result = self.api.read_configuration_batch(
            telemetry(), initial.controller, names, source.changeset, catalog=trusted
        )
        call = self.session.read_parameter_observations.call_args
        self.assertEqual(set(call.args[1]), {role.name, explicit.name})
        self.assertEqual(set(call.kwargs["direct"]), {role.name})
        self.assertEqual(result[role.name].value, 1)
        self.assertEqual(result[explicit.name].value, 0)
        self.assertEqual(
            result[unknown.name],
            parameters.ParameterObservation(None, None, "not_resolved"),
        )
        capture = importlib.import_module(f"{PACKAGE}.discovery").ConfigurationCapture(
            trusted, initial.controller, source.changeset
        )
        capture.apply(capture.candidates, result)
        report = capture.export(True)["parameters"]
        self.assertEqual(report[unknown.name]["native_hash_addressability"], "absent")
        self.assertEqual(
            report[unknown.name]["read_evidence"], "native_hash_absent_no_live_value"
        )
        self.assertNotIn("raw_value", report[unknown.name])
        self.assertEqual(report[role.name]["raw_value"], 1)
        self.session.write_verified.assert_not_called()

    def test_capture_owner_selects_only_verified_catalogue_indices(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        self.session.read.return_value = source.changeset
        initial = self.api.discover(telemetry())
        definition = catalogue.Definition(
            "AutoSommerWinterzeit",
            56,
            "unspecified",
            "Boolean",
            {"type_chain": ["Boolean"], "rpt_storage": "preferences"},
        )
        self.values[definition.name] = (56, 1)
        names = {definition.name: 56}
        trusted = catalogue.Catalog(source.digest, (definition,), source)
        unverified = replace(trusted, source=None)
        for catalog, direct in ((trusted, {definition.name}), (unverified, set())):
            result = self.api.read_configuration_batch(
                telemetry(),
                initial.controller,
                names,
                source.changeset,
                catalog=catalog,
            )
            self.assertEqual(result[definition.name].value, 1)
            call = self.session.read_parameter_observations.call_args
            self.assertEqual(set(call.kwargs.get("direct", ())), direct)
        self.session.read_parameter_observations.reset_mock()
        with self.assertRaises(parameters.VBusError):
            self.api.read_configuration_batch(
                telemetry(),
                initial.controller,
                {definition.name: 57},
                source.changeset,
                catalog=trusted,
            )
        self.session.read_parameter_observations.assert_not_called()
        self.session.write_verified.assert_not_called()

    def test_bx_plus_packet_mapping_distinguishes_owners_and_commands(self):
        endpoint = SimpleNamespace(
            product_details={"serial": "gateway"}, bus_src="Controller", unit="°C"
        )
        controller = parameters.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        bind = parameters.PROFILES[0].telemetry_binding
        self.assertEqual(
            bind("00_0010_7113_0100__000_2_0", endpoint, controller),
            (0x6651, "input/S1/temperature"),
        )
        self.assertEqual(
            bind("00_0010_7E61_0100__000_2_0", endpoint, controller),
            (0x6651, "input/S1/temperature"),
        )
        self.assertEqual(
            bind("00_0010_7113_0100__012_2_0", endpoint, controller),
            (0x6652, "input/S1/temperature"),
        )
        endpoint.unit = "Ω"
        self.assertEqual(
            bind("00_7112_6651_0100__000_4_0", endpoint, controller),
            (0x6651, "input/S1/resistance"),
        )
        self.assertIsNone(bind("00_0010_6651_0100__000_4_0", endpoint, controller))
        endpoint.unit = "%"
        self.assertEqual(
            bind("00_6651_7112_0200__000_1_0", endpoint, controller),
            (0x6651, "command/R1/1/speed"),
        )
        self.assertEqual(
            bind("00_6654_7112_0200__000_1_0", endpoint, controller),
            (0x6654, "command/R1/1/speed"),
        )
        self.assertEqual(
            bind("00_0010_7E61_0100__012_1_0", endpoint, controller),
            (0x6651, "output/R1/actual_speed"),
        )
        self.assertIsNone(bind("00_0010_7E61_0100__000_2_0", endpoint, controller))
        self.assertIsNone(bind("01_0010_7E61_0100__012_1_0", endpoint, controller))
        endpoint.unit = "Wh"
        self.assertEqual(
            bind("00_0010_7131_0100__008_4_0", endpoint, controller),
            (0x7131, "energy/today"),
        )

    def test_documented_controller_and_heating_measurements_are_distinct(self):
        controller = parameters.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        bind = parameters.PROFILES[0].telemetry_binding
        endpoint = SimpleNamespace(
            product_details={"serial": "gateway"}, bus_src="Controller", unit=""
        )
        for field, unit, expected in (
            ("018_2_0", "W/m²", "input/S10/irradiance"),
            ("020_2_0", "°C", "input/S11/temperature"),
            ("022_2_0", "°F", "input/S12/temperature"),
            ("024_4_0", "L/h", "input/S9/flow"),
            ("028_4_0", "l/h", "input/S11/flow"),
            ("032_4_0", "L/h", "input/S12/flow"),
            ("036_2_0", "bar", "input/S11/pressure"),
            ("038_2_0", "bar", "input/S12/pressure"),
            ("048_4_0", "", "system/date"),
            ("052_4_0", "", "diagnostic/error_mask"),
            ("052_1_1024", "", "diagnostic/error_flag/1024"),
        ):
            endpoint.unit = unit
            self.assertEqual(
                bind(f"00_0010_7112_0100__{field}", endpoint, controller),
                (0x7112, expected),
            )
        endpoint.unit = ""
        self.assertIsNone(bind("00_0010_7112_0100__052_1_256", endpoint, controller))
        self.assertEqual(
            bind("00_0010_7112_0100__068_4_0", endpoint, controller),
            (0x7112, "diagnostic/warning_mask"),
        )
        self.assertEqual(
            bind("00_0010_7112_0100__068_1_2048", endpoint, controller),
            (0x7112, "diagnostic/warning_flag/2048"),
        )
        self.assertIsNone(bind("00_0010_7112_0100__068_1_2", endpoint, controller))
        self.assertEqual(
            bind("00_6654_7112_0200__045_1_0", endpoint, controller),
            (0x6654, "command/S6/output_type"),
        )
        self.assertIsNone(bind("00_0010_7112_0100__064_1_0", endpoint, controller))
        endpoint.unit = "%"
        self.assertEqual(
            bind("00_0010_7112_0100__064_1_0", endpoint, controller),
            (0x7112, "output/A/signal"),
        )
        self.assertEqual(
            bind("00_0010_7112_0100__065_1_0", endpoint, controller),
            (0x7112, "output/B/signal"),
        )
        for address in range(0x7121, 0x7128):
            endpoint.unit = "°C"
            self.assertEqual(
                bind(f"00_0010_{address:04X}_0100__000_2_0", endpoint, controller),
                (address, "flow/target_temperature"),
            )
            endpoint.unit = ""
            self.assertEqual(
                bind(f"00_0010_{address:04X}_0100__002_1_0", endpoint, controller),
                (address, "operating/status"),
            )
        endpoint.unit = "°C"
        self.assertIsNone(bind("00_0010_7112_0100__028_4_0", endpoint, controller))

    def test_semantic_identity_is_independent_of_packet_and_destination_labels(self):
        controller = telemetry()
        aggregate = "00_0010_7113_0100__000_2_0"
        direct = "00_0010_7E61_0100__000_2_0"
        command_one = "00_6651_7112_0200__000_1_0"
        command_four = "00_6654_7112_0200__000_1_0"
        endpoint = SimpleNamespace(
            product_details={"serial": "gateway"}, bus_src="Module", unit="°C"
        )
        command = SimpleNamespace(
            product_details={"serial": "gateway"},
            bus_src="DeltaSol BX Plus [Regler]",
            unit="%",
        )
        known = {
            **controller,
            aggregate: endpoint,
            direct: endpoint,
            command_one: command,
            command_four: command,
        }
        identities = parameters.telemetry_capability_identities(known, {})
        self.assertEqual(identities[aggregate], identities[direct])
        self.assertEqual(identities[direct], "gateway/00/6651/input/S1/temperature")
        self.assertNotEqual(identities[command_one], identities[command_four])
        self.assertEqual(
            parameters.telemetry_capability_identities({}, known), identities
        )

    def test_module_temperature_aliases_require_an_observed_physical_module(self):
        controller = telemetry()
        physical = module(1)
        aggregate = "00_0010_7113_0100__000_2_0"
        direct = "00_0010_7E61_0100__000_2_0"
        endpoint = SimpleNamespace(
            product_details={"serial": "gateway"}, bus_src="Module", unit="°C"
        )
        current = {**controller, **physical, aggregate: endpoint}
        group = parameters.module_temperature_groups(current, {direct: endpoint})
        self.assertEqual(group[aggregate], (direct, aggregate))
        self.assertEqual(group[direct], (direct, aggregate))
        self.assertEqual(
            parameters.module_temperature_groups(
                {**controller, aggregate: endpoint}, {direct: endpoint}
            ),
            {},
        )

    def test_profile_owned_route_roles_do_not_assume_bx_plus_addresses(self):
        def endpoint(source, unit="°C", serial="gateway"):
            return SimpleNamespace(
                product_details={"serial": serial}, bus_src=source, unit=unit
            )

        controller = "00_0010_7771_0100__000_2_0"
        physical = "00_7771_6661_0100__000_4_0"
        aggregate = "00_0010_7772_0100__000_2_0"
        local = "00_0010_7773_0100__000_2_0"
        command = "00_6661_7771_0200__000_1_0"

        def binding(key, row, owner):
            route = parameters.http_field_identity(key, row)
            if route is None:
                return None
            device, _ = route
            if device.serial != owner.serial or device.channel != owner.channel:
                return None
            if key in (aggregate, local) and row.unit == "°C":
                return 0x6661, "input/S1/temperature"
            if key == command and row.unit == "%":
                return 0x6661, "command/R1/1/speed"
            return None

        def role(binding, source):
            if binding == (0x6661, "input/S1/temperature"):
                return {
                    0x7772: "module_aggregate_temperature",
                    0x7773: "module_local_temperature",
                }.get(source)
            return None

        profile = replace(
            parameters.PROFILES[0],
            address=0x7771,
            telemetry_binding=binding,
            telemetry_route_role=role,
        )
        base = {
            controller: endpoint("Controller"),
            aggregate: endpoint("Aggregate"),
            local: endpoint("Local"),
            command: endpoint("Controller", "%"),
        }
        complete = {**base, physical: endpoint("Physical", "Ω")}
        with patch.object(parameters, "PROFILES", (profile,)):
            groups = parameters.module_temperature_groups(complete, {})
            self.assertEqual(groups[aggregate], (local, aggregate))
            self.assertEqual(groups[local], (local, aggregate))
            self.assertEqual(parameters.module_temperature_groups(base, {}), {})
            self.assertEqual(
                parameters.module_route_presence(base, {}),
                {aggregate: "not_observed", command: "not_observed"},
            )
            self.assertEqual(
                parameters.module_route_presence(complete, {}),
                {aggregate: "source_observed", command: "source_observed"},
            )
            self.assertEqual(
                parameters.module_route_presence(base, complete)[aggregate],
                "previously_observed_unavailable",
            )
            self.assertEqual(
                parameters.module_temperature_groups(
                    {**base, physical: endpoint("Physical", "Ω", "other")}, {}
                ),
                {},
            )
            self.assertEqual(
                parameters.module_temperature_groups(
                    {
                        **complete,
                        "01_7771_6661_0100__000_4_0": endpoint("Physical", "Ω"),
                    },
                    {},
                ),
                {},
            )

    def test_vsf_device_metadata_distinguishes_peer_and_ambiguity(self):
        import struct

        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        data = bytearray(120)
        struct.pack_into("<HHIII", data, 0, 0, 0, len(data), 1, 16)
        struct.pack_into("<11i", data, 16, 20240922, 3, 60, 1, 72, 0, 84, 1, 84, 0, 96)
        struct.pack_into("<3i", data, 60, 96, 100, 104)
        struct.pack_into("<3i", data, 72, 0, 1, 2)
        struct.pack_into("<HHHHi", data, 84, 0x7771, 0xFFFF, 0x0010, 0xFFFF, 0)
        data[96:108] = b"EN1\0DE1\0FR1\0"
        # Test fixture exercises the exact parser layout. Public acquisition
        # still requires the pinned complete file digest.
        parsed = catalogue._parse_verified_packet_catalog(bytes(data))
        self.assertEqual(parsed.device_name(0x7771, 0x0010), ("matched", "EN1"))
        self.assertEqual(parsed.device_name(0x7771, 0x0020), ("unknown", None))
        self.assertEqual(parsed.device_name(0x7772, 0x0010), ("unknown", None))
        duplicate = replace(parsed, device_templates=parsed.device_templates * 2)
        self.assertEqual(duplicate.device_name(0x7771, 0x0010), ("ambiguous", None))
        with self.assertRaises(catalogue.CatalogError):
            catalogue.parse_packet_catalog(bytes(data))
        struct.pack_into("<i", data, 92, 1)
        with self.assertRaises(catalogue.CatalogError):
            catalogue._parse_verified_packet_catalog(bytes(data))

    def test_profile_group_requires_unique_same_gateway_channel(self):
        profile = parameters.PROFILES[0]
        inventory = parameters.device_inventory({**telemetry(), **module(1)})
        _, controller = parameters.find_profile(inventory)
        device = parameters.find_device(inventory, 0x6651)
        group = parameters.profile_group_for_device
        self.assertEqual(
            group(profile, controller, inventory, device), profile.groups[1]
        )
        other = replace(device, serial="other")
        self.assertIsNone(group(profile, controller, {other: []}, other))
        channel = replace(device, channel=1)
        self.assertIsNone(group(profile, controller, {channel: []}, channel))
        self.assertIsNone(
            group(profile, controller, {**inventory, channel: []}, device)
        )
        unknown = replace(device, address=0x6653)
        self.assertIsNone(group(profile, controller, {unknown: []}, unknown))
        self.assertIsNone(group(None, controller, inventory, device))
        self.assertIsNone(group(profile, None, inventory, device))
        ambiguous = replace(profile, groups=(profile.groups[1], profile.groups[1]))
        self.assertIsNone(group(ambiguous, controller, inventory, device))

    def test_exact_controller_temperature_binding(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        key = "00_0010_7112_0100__000_2_0"
        endpoint = SimpleNamespace(
            product_details={"serial": "gateway"}, bus_src="BX Plus", unit="°C"
        )
        controller = parameters.http_field_identity(key, endpoint)[0]
        row = catalogue.Definition(
            "Sensor_Regler_S1_Wert_C",
            225,
            "volatile",
            "TemperatureCelsiusSensor",
            {
                "rpt_storage": "volatile",
                "compound_ref": "Sensor_Regler_S1_Wert",
                "storeFactor": "0.1",
                "type_chain": ["TemperatureCelsiusSensor"],
            },
        )
        vendor = catalogue.Catalog(source.digest, (row,), source)
        binding = parameters.temperature_binding
        self.assertEqual(
            binding(key, endpoint, controller, 0x2734DABC, vendor),
            ("Sensor_Regler_S1_Wert_C", 225),
        )
        for other in (
            "00_0010_7113_0100__000_2_0",
            "00_0010_7112_0100__040_1_0",
            "01_0010_7112_0100__000_2_0",
        ):
            self.assertIsNone(binding(other, endpoint, controller, 0x2734DABC, vendor))
        self.assertIsNone(binding(key, endpoint, controller, 0, vendor))
        # BX Plus terminal S9 uses native S13, not the generic MX S9.
        key9 = "00_0010_7112_0100__016_2_0"
        wrong = replace(
            row,
            name="Sensor_Regler_S9_Wert_C",
            index=361,
            metadata={**row.metadata, "compound_ref": "Sensor_Regler_S9_Wert"},
        )
        vendor = replace(vendor, definitions=(row, wrong))
        self.assertIsNone(binding(key9, endpoint, controller, 0x2734DABC, vendor))
        correct = replace(
            row,
            name="Sensor_Regler_S13_Wert_C",
            index=429,
            metadata={**row.metadata, "compound_ref": "Sensor_Regler_S13_Wert"},
        )
        vendor = replace(vendor, definitions=(row, wrong, correct))
        self.assertEqual(
            binding(key9, endpoint, controller, 0x2734DABC, vendor),
            ("Sensor_Regler_S13_Wert_C", 429),
        )
        # An exact typed word must also have a unique, nonsensitive index.
        for collision in (
            replace(row, name="UnrelatedTemperature"),
            replace(row, name="Password", excluded="sensitive"),
        ):
            invalid = replace(vendor, definitions=(*vendor.definitions, collision))
            self.assertIsNone(binding(key, endpoint, controller, 0x2734DABC, invalid))
            self.assertEqual(
                binding(key9, endpoint, controller, 0x2734DABC, invalid),
                ("Sensor_Regler_S13_Wert_C", 429),
            )
        invalid = replace(
            vendor,
            definitions=(replace(row, metadata={**row.metadata, "storeFactor": "1"}),),
        )
        self.assertIsNone(binding(key, endpoint, controller, 0x2734DABC, invalid))

    def test_telemetry_device_owner_uses_only_observed_exact_native_owner(self):
        controller = parameters.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        module_owner = parameters.DeviceIdentity(0, 0x6651, "EM #1", "gateway")
        profile = parameters.PROFILES[0]
        direct = "00_0010_7E61_0100__000_2_0"
        endpoint = SimpleNamespace(
            product_details={"serial": "gateway"}, bus_src="Module data", unit="°C"
        )
        source = parameters.http_field_identity(direct, endpoint)[0]
        resolve = parameters.telemetry_device_owner
        inventory = {controller: [], module_owner: [], source: []}
        self.assertEqual(
            resolve(direct, endpoint, inventory, profile, controller), module_owner
        )
        self.assertEqual(
            resolve(
                direct, endpoint, {controller: [], source: []}, profile, controller
            ),
            source,
        )
        self.assertEqual(
            resolve(
                direct,
                endpoint,
                {
                    **inventory,
                    parameters.DeviceIdentity(0, 0x6651, "Other", "gateway"): [],
                },
                profile,
                controller,
            ),
            source,
        )
        endpoint.unit = "%"
        self.assertEqual(
            resolve(direct, endpoint, inventory, profile, controller), source
        )
        endpoint.bus_src = "Controller"
        command = "00_6654_7112_0200__000_1_0"
        self.assertEqual(
            resolve(command, endpoint, inventory, profile, controller), controller
        )

    def test_exact_module_temperature_binding_requires_live_physical_owner(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        controller = parameters.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        bind = parameters.temperature_binding
        for module_number, base in ((1, 920), (2, 1022)):
            module_owner = parameters.DeviceIdentity(
                0, 0x6650 + module_number, "Module", "gateway"
            )
            for sensor_number in range(1, 7):
                for offset, unit, suffix, kind in (
                    (0, "°C", "C", "TemperatureCelsiusSensor"),
                    (1, "°F", "F", "TemperatureFahrenheitSensor"),
                ):
                    parent = f"Sensor_Modul{module_number}_S{sensor_number}_Wert"
                    name = f"{parent}_{suffix}"
                    index = base + 17 * (sensor_number - 1) + offset
                    row = catalogue.Definition(
                        name,
                        index,
                        "volatile",
                        kind,
                        {
                            "rpt_storage": "volatile",
                            "compound_ref": parent,
                            "storeFactor": "0.1",
                            "type_chain": [kind],
                        },
                    )
                    catalog = catalogue.Catalog(source.digest, (row,), source)
                    endpoint = SimpleNamespace(
                        product_details={"serial": "gateway"},
                        bus_src="Aggregate",
                        unit=unit,
                    )
                    aggregate = (
                        f"00_0010_7113_0100__"
                        f"{12 * (module_number - 1) + 2 * (sensor_number - 1):03d}_2_0"
                    )
                    direct = (
                        f"00_0010_7E6{module_number}_0100__"
                        f"{2 * (sensor_number - 1):03d}_2_0"
                    )
                    for key in (aggregate, direct):
                        self.assertEqual(
                            bind(
                                key,
                                endpoint,
                                controller,
                                0x2734DABC,
                                catalog,
                                {module_owner: []},
                            ),
                            (name, index),
                        )
                        self.assertIsNone(
                            bind(key, endpoint, controller, 0x2734DABC, catalog)
                        )
                        self.assertIsNone(
                            bind(
                                key,
                                endpoint,
                                controller,
                                0,
                                catalog,
                                {module_owner: []},
                            )
                        )

    def test_http_native_routes_preserve_keys_without_merging_distinct_devices(self):
        old = "00_0010_7112_0100__000_2_0"
        alias = "00_0010_7112_10_0100__000_2_0"
        em = "00_0010_6651_0100__000_2_0"
        endpoint = SimpleNamespace(
            product_details={"serial": "gateway"},
            bus_src="Controller",
            bus_dest="Broadcast",
            name="temperature_s1",
            unit="°C",
            value=20,
        )
        current = {alias: endpoint, em: endpoint}
        normalized, bindings = parameters.reconcile_http_routes(
            {old: endpoint}, current
        )
        self.assertEqual(set(normalized), {old, em})
        self.assertEqual(bindings, {old: alias, em: em})
        self.assertEqual(
            parameters.http_property_identity(old, endpoint),
            parameters.http_property_identity(alias, endpoint),
        )
        self.assertNotEqual(
            parameters.http_property_identity(old, endpoint),
            parameters.http_property_identity(em, endpoint),
        )
        self.assertIsNone(
            parameters.http_property_identity("00_XXXX_7112_0100__000_2_0", endpoint)
        )
        other = SimpleNamespace(**{**vars(endpoint), "unit": "bar"})
        for previous, incoming in (
            ({old: endpoint}, {alias: other}),
            ({old: endpoint, alias: endpoint}, {alias: endpoint}),
            ({old: endpoint}, {alias: endpoint, old: endpoint}),
        ):
            self.assertEqual(
                parameters.reconcile_http_routes(previous, incoming)[0], incoming
            )

    def test_vbus_source_metadata_uses_retained_absolute_observation(self):
        initial = self.api.discover(telemetry())
        known, stamp = initial.last_observation(UID)
        expected = {
            "source": "vbus",
            "source_mapping": (f"7112/{known.changeset & 0xFFFFFFFF:08X}/{NAME}/2019"),
            "property_identity": "gateway/00/7112/relay/4/manual_mode",
            "observed_at": stamp.isoformat(),
            "captured_at": None,
            "freshness": "unknown",
        }
        self.assertEqual(initial.source_attributes(UID, available=True), expected)
        historical = replace(initial, capabilities={}).reconcile(initial)
        self.assertEqual(
            historical.source_attributes(UID, available=False),
            {**expected, "freshness": "stale_last_known"},
        )
        self.assertEqual(
            historical.source_attributes("unknown", available=False),
            {
                "source": "vbus",
                "source_mapping": None,
                "property_identity": None,
                "observed_at": None,
                "captured_at": None,
                "freshness": "unavailable",
            },
        )

    def test_relay_scope_revalidates_external_mode_dependencies(self):
        dependency = parameters_configuration.Dependency(NAME, 2019, (2,))
        setting = parameters_configuration.Setting(
            "Test_A", 100, "A", "switch", True, dependencies=(dependency,)
        )
        profile = replace(parameters.PROFILES[0], settings=(setting,))
        self.session.read.return_value = profile.configuration_changeset
        self.values[setting.name] = (100, 0)
        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            (setting_uid,) = initial.configuration
            self.values[NAME] = (2019, 0)
            changed = self.api.discover(
                telemetry(),
                previous=initial,
                scope=parameters.RefreshScope(relays=True),
            ).reconcile(initial)
            self.assertEqual(changed.capabilities[UID].current_option, "Off")
            self.assertNotIn(setting_uid, changed.configuration)
            self.assertEqual(
                changed.last_observation(setting_uid),
                initial.last_observation(setting_uid),
            )
            self.values[NAME] = (2019, 2)
            self.values[setting.name] = (100, 1)
            recovered = self.api.discover(
                telemetry(),
                previous=changed,
                scope=parameters.RefreshScope(relays=True),
            ).reconcile(changed)
            self.assertEqual(recovered.capabilities[UID].current_option, "Auto")
            self.assertEqual(recovered.configuration[setting_uid].raw, 1)

    def test_external_scalar_change_withdraws_only_unverified_dependents(self):
        setting = parameters_configuration.Setting
        root = setting("Test_A", 100, "A", "switch", True)
        dependent = setting(
            "Test_B",
            200,
            "B",
            "switch",
            True,
            dependencies=(parameters_configuration.Dependency(root.name, 100, (1,)),),
        )
        sibling = setting("Test_C", 300, "C", "switch", True)
        profile = replace(parameters.PROFILES[0], settings=(root, dependent, sibling))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update(
            {row.name: (row.index, 1) for row in (root, dependent, sibling)}
        )
        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            ids = {cap.setting.name: uid for uid, cap in initial.configuration.items()}
            self.values[root.name] = (100, 0)
            changed = self.api.discover(
                telemetry(),
                previous=initial,
                scope=parameters.RefreshScope(
                    names=frozenset({root.name}), routine=True
                ),
            ).reconcile(initial)
            self.assertEqual(changed.configuration[ids[root.name]].raw, 0)
            uid = ids[dependent.name]
            self.assertNotIn(uid, changed.configuration)
            self.assertIn(uid, changed.unverified_bindings)
            self.assertIsNone(changed.command_binding(uid))
            self.assertEqual(
                changed.last_observation(uid), initial.last_observation(uid)
            )
            self.assertEqual(
                changed.last_observation(ids[sibling.name]),
                initial.last_observation(ids[sibling.name]),
            )
            self.assertIn(dependent.name, changed.restoration_read_names())
            recovered = self.api.discover(
                telemetry(),
                previous=changed,
                scope=parameters.RefreshScope(names=frozenset({dependent.name})),
            ).reconcile(changed)
            self.assertNotIn(uid, recovered.configuration)
            self.assertIsNone(recovered.command_binding(uid))
            self.session.write_verified.assert_not_called()

    def test_explicit_reconciliation_keeps_verified_earlier_grants(self):
        setting = parameters_configuration.Setting
        root = setting("Test_A", 100, "A", "switch", True)
        dependent = setting(
            "Test_B",
            200,
            "B",
            "switch",
            True,
            dependencies=(parameters_configuration.Dependency(root.name, 100, (0, 1)),),
        )
        profile = replace(parameters.PROFILES[0], settings=(root, dependent))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({row.name: (row.index, 1) for row in (root, dependent)})
        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            ids = {cap.setting.name: uid for uid, cap in initial.configuration.items()}
            names = frozenset({root.name, dependent.name})
            previous = initial.invalidate_configuration(names)
            self.values[root.name] = (100, 0)
            # Each grant verifies its own exact dependencies. Recovering a
            # historical selector in a later grant must not revoke the first.
            grants = [((dependent,), False), ((root,), False)]
            with patch.object(
                parameters, "planned_setting_grants", return_value=(grants, ())
            ):
                result = self.api.discover(
                    telemetry(),
                    previous=previous,
                    scope=parameters.RefreshScope(names=names),
                ).reconcile(previous)
            self.assertEqual(result.configuration[ids[root.name]].raw, 0)
            uid = ids[dependent.name]
            self.assertEqual(result.configuration[uid].raw, 1)
            self.assertIsNotNone(result.command_binding(uid))
            self.assertFalse(result.unresolved_control_reads(previous, names))
            self.session.write_verified.assert_not_called()

    def test_named_refresh_preserves_sibling_in_same_object(self):
        setting = parameters_configuration.Setting
        first = setting("Test_A", 100, "A", "switch", True)
        sibling = replace(first, name="Test_B", index=200)
        profile = replace(parameters.PROFILES[0], settings=(first, sibling))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({first.name: (100, 0), sibling.name: (200, 0)})
        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            sibling_uid = next(
                uid
                for uid, cap in initial.configuration.items()
                if cap.setting == sibling
            )
            self.values.update({first.name: (100, 1), sibling.name: (200, 1)})
            self.session.read_parameter_observations.reset_mock()
            result = self.api.discover(
                telemetry(),
                previous=initial,
                scope=parameters.RefreshScope(names=frozenset({first.name})),
            ).reconcile(initial)
            self.assertEqual(
                result.last_observation(sibling_uid),
                initial.last_observation(sibling_uid),
            )
            self.assertTrue(
                any(
                    cap.setting == first and cap.raw == 1
                    for cap in result.configuration.values()
                )
            )
            names = {
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            }
            self.assertNotIn(sibling.name, names)
            self.assertIn(first.name, names)

    def test_first_selector_observation_does_not_fan_out_known_properties(self):
        setting = parameters_configuration.Setting
        dependency = parameters_configuration.Dependency
        selector = dependency("Native_Type", 90, (1,))
        settings = tuple(
            setting(
                f"Test_{name}",
                100 + index,
                name,
                "switch",
                True,
                installed_by=selector,
            )
            for index, name in enumerate(("A", "B", "C"))
        )
        profile = replace(parameters.PROFILES[0], settings=settings)
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({s.name: (s.index, 0) for s in settings})
        self.values[selector.name] = (selector.index, 1)
        hints = {
            selector.name: parameters.ParameterObservation(selector.index, 1, "read")
        }
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(
                parameters.ControllerProfile, "settings_for", return_value=settings
            ),
            patch.object(parameters, "SETTINGS_PER_GRANT", 2),
        ):
            initial = self.api.discover(telemetry(), hints)
            self.assertEqual(len(initial.configuration), 3)
            self.assertFalse(initial.selector_hints)
            self.session.read_parameter_observations.reset_mock()
            result = self.api.discover(
                telemetry(),
                catalog=object(),
                previous=initial,
                scope=parameters.RefreshScope(rotate_inventory=True),
            ).reconcile(initial)
            self.assertEqual(set(result.configuration), set(initial.configuration))
            self.assertEqual(result.selector_hints, hints)
            observed = {
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            }
            self.assertEqual(len(observed & {s.name for s in settings}), 1)
            for uid, cap in initial.configuration.items():
                if cap.setting.name not in observed:
                    self.assertEqual(
                        result.last_observation(uid), initial.last_observation(uid)
                    )

    def test_inactive_history_is_not_polled_until_selector_changes(self):
        setting = parameters_configuration.Setting
        dependency = parameters_configuration.Dependency
        selector = dependency("Native_Type", 90, (1,))
        first = setting("Test_A", 100, "A", "switch", True, installed_by=selector)
        other = setting("Test_B", 101, "B", "switch", True)
        settings = (first, other)
        profile = replace(parameters.PROFILES[0], settings=settings)
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({first.name: (100, 1), other.name: (101, 0)})
        self.values[selector.name] = (90, 1)
        scope = parameters.RefreshScope(rotate_inventory=True)
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(
                parameters.ControllerProfile, "settings_for", return_value=settings
            ),
            patch.object(parameters, "SETTINGS_PER_GRANT", 2),
        ):
            snapshot = self.api.discover(telemetry(), catalog=object())
            uid = next(
                uid
                for uid, cap in snapshot.configuration.items()
                if cap.setting.name == first.name
            )
            retained = snapshot.last_observation(uid)
            self.values[selector.name] = (90, 0)
            snapshot = self.api.discover(
                telemetry(), catalog=object(), previous=snapshot, scope=scope
            ).reconcile(snapshot)
            self.assertNotIn(uid, snapshot.configuration)
            self.assertEqual(snapshot.property_quality(uid), "inactive")
            self.assertEqual(snapshot.last_observation(uid), retained)
            for _ in range(3):
                self.session.read_parameter_observations.reset_mock()
                snapshot = self.api.discover(
                    telemetry(), catalog=object(), previous=snapshot, scope=scope
                ).reconcile(snapshot)
                reads = [
                    name
                    for call in self.session.read_parameter_observations.call_args_list
                    for name in call.args[1]
                ]
                self.assertNotIn(first.name, reads)
                self.assertEqual(reads.count(selector.name), 1)
                self.assertIn(other.name, reads)
                self.assertEqual(snapshot.last_observation(uid), retained)
            self.values[selector.name] = (90, 1)
            snapshot = self.api.discover(
                telemetry(), catalog=object(), previous=snapshot, scope=scope
            ).reconcile(snapshot)
            self.assertIn(uid, snapshot.configuration)
            self.assertEqual(snapshot.configuration[uid].raw, 1)

    def test_disabled_static_leaf_retains_history_and_resumes_scoped_read(self):
        setting = parameters_configuration.Setting
        first = setting("Test_A", 100, "A", "switch", True)
        other = setting("Test_B", 101, "B", "switch", True)
        settings = (first, other)
        profile = replace(parameters.PROFILES[0], settings=settings)
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({first.name: (100, 1), other.name: (101, 0)})
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(parameters, "SETTINGS_PER_GRANT", 1),
        ):
            snapshot = self.api.discover(telemetry())
            uid = next(
                uid
                for uid, cap in snapshot.configuration.items()
                if cap.setting.name == first.name
            )
            retained = snapshot.last_observation(uid)
            disabled = frozenset({first.name})
            now = datetime.now(UTC) + timedelta(minutes=5)
            due = snapshot.due_scope(
                now,
                timedelta(seconds=5),
                timedelta(minutes=1),
                excluded_names=disabled,
            )
            self.assertNotIn(first.name, due.names)
            self.assertIn(other.name, due.names)
            scope = parameters.RefreshScope(
                rotate_inventory=True, monitoring_disabled=disabled
            )
            self.session.read_parameter_observations.reset_mock()
            snapshot = self.api.discover(
                telemetry(), previous=snapshot, scope=scope
            ).reconcile(snapshot)
            self.assertNotIn(uid, snapshot.configuration)
            self.assertEqual(snapshot.property_quality(uid), "monitoring_disabled")
            self.assertEqual(snapshot.last_observation(uid), retained)
            reads = {
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            }
            self.assertNotIn(first.name, reads)
            self.assertIn(other.name, reads)
            # Explicit action dependency/recovery demand remains authorized to
            # read a disabled projection; registry disable never blocks safety.
            self.values[first.name] = (100, 0)
            requested = parameters.RefreshScope(names=frozenset({first.name}))
            resumed = self.api.discover(
                telemetry(), previous=snapshot, scope=requested
            ).reconcile(snapshot)
            self.assertIn(uid, resumed.configuration)
            self.assertEqual(resumed.configuration[uid].raw, 0)
            self.assertEqual(resumed.property_quality(uid), "available")

    def test_periodic_rotation_preserves_live_values_and_visits_every_grant(self):
        setting = parameters_configuration.Setting
        settings = tuple(
            setting(f"Test_{name}", 100 + index, name, "switch", True)
            for index, name in enumerate(("A", "B", "C"))
        )
        profile = replace(parameters.PROFILES[0], settings=settings)
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({s.name: (s.index, 0) for s in settings})
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(parameters, "SETTINGS_PER_GRANT", 1),
        ):
            snapshot = self.api.discover(telemetry())
            self.values.update({s.name: (s.index, 1) for s in settings})
            scope = parameters.RefreshScope(rotate_inventory=True)
            batches = self.api.discovery_batches(
                telemetry(), previous=snapshot, scope=scope, progressive=True
            )
            try:
                planning = next(batches)
                preview = batches.send(planning())
                self.assertIsNone(preview.inventory_cursor)
            finally:
                # Cancellation/supersession before the grant must not skip A.
                batches.close()
            for index, setting in enumerate(settings):
                before = snapshot
                snapshot = self.api.discover(
                    telemetry(),
                    previous=before,
                    scope=scope,
                ).reconcile(before)
                self.assertEqual(len(snapshot.configuration), 3)
                values = {
                    cap.setting.name: cap.raw for cap in snapshot.configuration.values()
                }
                self.assertEqual(
                    values,
                    {s.name: int(i <= index) for i, s in enumerate(settings)},
                )
                self.assertEqual(
                    snapshot.inventory_cursor,
                    setting.name if index < 2 else None,
                )
                for uid, cap in snapshot.configuration.items():
                    if cap.setting.name != setting.name:
                        self.assertEqual(
                            snapshot.last_observation(uid), before.last_observation(uid)
                        )

    def test_selector_backlog_does_not_restart_property_rotation(self):
        setting = parameters_configuration.Setting
        settings = tuple(
            setting(f"Test_{name}", 100 + index, name, "switch", True)
            for index, name in enumerate(("A", "B", "C"))
        )
        profile = replace(parameters.PROFILES[0], settings=settings)
        snapshot = parameters.RelayDiscovery(profile, {}, {})
        scope = parameters.RefreshScope(rotate_inventory=True, routine=True)
        candidates = {row.name for row in settings}

        def plan(previous, new_names=(), *, backlog=True):
            return parameters.inventory_rotation(
                profile,
                settings,
                candidates,
                previous,
                scope,
                {},
                set(new_names),
                selector_backlog=backlog,
            )

        with patch.object(parameters, "SETTINGS_PER_GRANT", 1):
            self.assertEqual(plan(snapshot), (set(), None))
            self.assertEqual(
                plan(snapshot, {settings[1].name}), ({settings[1].name}, None)
            )
            self.assertEqual(
                plan(replace(snapshot, inventory_cursor=settings[0].name)),
                ({settings[1].name}, settings[1].name),
            )
            self.assertEqual(
                plan(replace(snapshot, inventory_cursor=settings[1].name)),
                ({settings[2].name}, None),
            )
            self.assertEqual(
                plan(snapshot, backlog=False),
                ({settings[0].name}, settings[0].name),
            )

    def test_full_cohort_does_not_repeat_attempted_properties_or_skip_earlier_names(
        self,
    ):
        setting = parameters_configuration.Setting
        settings = tuple(
            setting(f"Test_{name}", 100 + index, name, "switch", True)
            for index, name in enumerate(("A", "B", "C"))
        )
        profile = replace(parameters.PROFILES[0], settings=settings)
        snapshot = parameters.RelayDiscovery(profile, {}, {})
        scope = parameters.RefreshScope(rotate_inventory=True, routine=True)
        a, b, c = (row.name for row in settings)
        candidates = {a, b, c}

        def plan(cursor, attempted, new_names=()):
            return parameters.inventory_rotation(
                profile,
                settings,
                candidates,
                replace(snapshot, inventory_cursor=cursor),
                scope,
                {},
                set(new_names),
                attempted=set(attempted),
            )

        with patch.object(parameters, "SETTINGS_PER_GRANT", 1):
            self.assertEqual(plan(None, ()), ({a}, a))
            self.assertEqual(plan(a, (a,)), ({b}, b))
            self.assertEqual(plan(b, (a, b)), ({c}, None))
            self.assertEqual(plan(None, (a, b, c)), (set(), None))
            # New applicable names are visited even before the saved cursor.
            self.assertEqual(plan(b, (b,), (a,)), ({a}, b))
            self.assertEqual(plan(b, (a, b)), ({c}, None))
            self.assertEqual(plan(c, (c,)), ({a}, a))
            # Changed dependency evidence reopens an already attempted name.
            self.assertEqual(plan(None, (a, b, c), (b,)), ({b}, None))
            self.assertEqual(plan(None, ()), ({a}, a))

    def test_budget_deferred_rotation_resumes_without_repeating_planning(self):
        setting = parameters_configuration.Setting
        settings = tuple(
            setting(f"Test_{name}", 100 + index, name, "switch", True)
            for index, name in enumerate(("A", "B", "C"))
        )
        profile = replace(parameters.PROFILES[0], settings=settings)
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({row.name: (row.index, 0) for row in settings})
        scope = parameters.RefreshScope(rotate_inventory=True, routine=True)
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(parameters, "SETTINGS_PER_GRANT", 1),
        ):
            initial = self.api.discover(telemetry())
            self.values.update({row.name: (row.index, 1) for row in settings})
            before = self.api.transport_health()["sessions"]
            batches = self.api.discovery_batches(
                telemetry(), previous=initial, scope=scope, progressive=True
            )
            try:
                planning = next(batches)
                preview = batches.send(planning())
                self.assertEqual(preview.inventory_cursor, initial.inventory_cursor)
                batches.send(None)
                with self.assertRaises(StopIteration) as stopped:
                    batches.throw(parameters.ReadDeferred())
                paused = stopped.exception.value.reconcile(initial)
            finally:
                batches.close()
            self.assertEqual(self.api.transport_health()["sessions"], before + 1)
            self.assertFalse(paused.incomplete)
            self.assertFalse(paused.failed_objects)
            self.assertEqual(paused.configuration, initial.configuration)
            self.assertEqual(paused.observation_times, initial.observation_times)
            self.assertIsNone(paused.inventory_cursor)
            self.assertEqual(
                paused.inventory_pending,
                (frozenset({settings[0].name}), settings[0].name),
            )
            # An independently scheduled newer P1 observation survives resume.
            updated = self.api.discover(
                telemetry(),
                previous=paused,
                scope=parameters.RefreshScope(
                    names=frozenset({settings[1].name}), routine=True
                ),
            ).reconcile(paused)
            self.assertEqual(updated.inventory_pending, paused.inventory_pending)
            before = self.api.transport_health()["sessions"]
            cutoff = datetime.now(UTC)
            resumed = self.api.discover(
                telemetry(),
                previous=updated,
                scope=replace(scope, hardware_refresh_after=cutoff),
            ).reconcile(updated)
            self.assertEqual(self.api.transport_health()["sessions"], before + 1)
            self.assertIsNone(resumed.inventory_pending)
            self.assertEqual(resumed.inventory_cursor, settings[0].name)
            self.assertEqual(resumed.hardware_refresh_after, cutoff)
            self.assertTrue(resumed.hardware_pending)
            self.assertEqual(resumed.output_roles, updated.output_roles)
            self.assertEqual(
                {cap.setting.name: cap.raw for cap in resumed.configuration.values()},
                {settings[0].name: 1, settings[1].name: 1, settings[2].name: 0},
            )

    def test_selector_only_rotation_reuses_verified_planning_grant(self):
        c = parameters_configuration
        selector = c.Dependency("Native_Type", 90, (1,))
        setting = c.Setting(
            "Display", 100, "Display", "switch", True, installed_by=selector
        )
        profile = replace(parameters.PROFILES[0], settings=(setting,))
        catalog = object()
        self.session.read.return_value = profile.configuration_changeset
        self.values[selector.name] = (selector.index, 1)
        self.values[setting.name] = (setting.index, 0)
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(
                parameters.ControllerProfile,
                "settings_for",
                return_value=profile.settings,
            ),
        ):
            initial = self.api.discover(telemetry(), catalog=catalog)
            self.values[setting.name] = (setting.index, 1)
            scope = parameters.RefreshScope(rotate_inventory=True, routine=True)
            before = self.api.transport_health()["sessions"]
            independent = self.api.discover(
                telemetry(),
                catalog=catalog,
                previous=initial,
                scope=replace(scope, routine=False),
            ).reconcile(initial)
            self.assertEqual(self.api.transport_health()["sessions"], before + 2)
            before = self.api.transport_health()["sessions"]
            self.session.read_parameter_observations.reset_mock()
            combined = self.api.discover(
                telemetry(), catalog=catalog, previous=initial, scope=scope
            ).reconcile(initial)
            self.assertEqual(self.api.transport_health()["sessions"], before + 1)
            self.assertEqual(combined.configuration, independent.configuration)
            self.assertEqual(combined.selector_hints, independent.selector_hints)
            calls = self.session.read_parameter_observations.call_args_list
            self.assertEqual(sum("Schema" in call.args[1] for call in calls), 1)
            self.assertFalse(any(call.kwargs.get("schema") for call in calls))
            self.assertTrue(any(setting.name in call.args[1] for call in calls))
            self.session.write_verified.assert_not_called()

    def test_stable_rotation_combines_original_due_operating_grant(self):
        c = parameters_configuration
        selector = c.Dependency("Native_Type", 90, (1,))
        static = c.Setting(
            "Display", 100, "Display", "switch", True, installed_by=selector
        )
        operating = replace(
            static,
            name="HC1_Betriebsart",
            index=200,
            installed_by=None,
            dependencies=(c.Dependency("Mode", 400, (1,)),),
        )
        later = replace(static, name="Later", index=300, installed_by=None)
        profile = replace(parameters.PROFILES[0], settings=(static, operating, later))
        catalog = object()
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({row.name: (row.index, 0) for row in profile.settings})
        self.values["Mode"] = (400, 1)
        self.values[selector.name] = (selector.index, 1)
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(
                parameters.ControllerProfile,
                "settings_for",
                return_value=profile.settings,
            ),
            patch.object(parameters, "SETTINGS_PER_GRANT", 2),
        ):
            initial = self.api.discover(telemetry(), catalog=catalog)
            self.assertEqual(initial.selector_coverage["pending"], 0)
            by_name = {
                cap.setting.name: uid for uid, cap in initial.configuration.items()
            }
            self.values.update({row.name: (row.index, 1) for row in profile.settings})
            scope = parameters.RefreshScope(
                names=frozenset({operating.name}),
                relays=True,
                rotate_inventory=True,
                routine=True,
            )
            before = self.api.transport_health()["sessions"]
            explicit = self.api.discover(
                telemetry(),
                catalog=catalog,
                previous=initial,
                scope=replace(scope, routine=False),
            ).reconcile(initial)
            self.assertEqual(self.api.transport_health()["sessions"], before + 3)
            before = self.api.transport_health()["sessions"]
            batches = self.api.discovery_batches(
                telemetry(),
                catalog=catalog,
                previous=initial,
                scope=scope,
                progressive=True,
            )
            try:
                planning = next(batches)
                partial = batches.send(planning())
                self.assertEqual(self.api.transport_health()["sessions"], before + 1)
                self.assertEqual(partial.inventory_cursor, initial.inventory_cursor)
                self.assertEqual(partial.configuration[by_name[operating.name]].raw, 1)
                self.assertEqual(
                    partial.last_observation(by_name[static.name]),
                    initial.last_observation(by_name[static.name]),
                )
                operation = batches.send(None)
                with self.assertRaises(StopIteration) as done:
                    batches.send(operation())
                result = done.exception.value.reconcile(initial)
                self.assertEqual(self.api.transport_health()["sessions"], before + 2)
                self.assertEqual(result.configuration, explicit.configuration)
                self.assertEqual(result.inventory_cursor, explicit.inventory_cursor)
                self.assertEqual(
                    result.last_observation(by_name[later.name]),
                    initial.last_observation(by_name[later.name]),
                )
            finally:
                batches.close()
            # Bootstrap a previously unobserved, now installed static
            # property. Do not wait for global selector coverage before
            # renewing the already-live operating property.
            self.values[selector.name] = (selector.index, 0)
            bootstrap = self.api.discover(telemetry())
            bootstrap = replace(bootstrap, selector_total=1)
            self.assertEqual(bootstrap.selector_coverage["pending"], 1)
            self.assertNotIn(by_name[static.name], bootstrap.configuration)
            self.assertIn(by_name[operating.name], bootstrap.configuration)
            self.values[operating.name] = (operating.index, 0)
            self.values[selector.name] = (selector.index, 1)
            before = self.api.transport_health()["sessions"]
            batches = self.api.discovery_batches(
                telemetry(),
                catalog=catalog,
                previous=bootstrap,
                scope=scope,
                progressive=True,
            )
            try:
                planning = next(batches)
                partial = batches.send(planning())
                self.assertEqual(self.api.transport_health()["sessions"], before + 1)
                self.assertEqual(partial.configuration[by_name[operating.name]].raw, 0)
                self.assertNotIn(by_name[static.name], partial.configuration)
                self.assertEqual(partial.inventory_cursor, bootstrap.inventory_cursor)
                operation = batches.send(None)
                with self.assertRaises(StopIteration) as done:
                    batches.send(operation())
                result = done.exception.value.reconcile(bootstrap)
                self.assertEqual(self.api.transport_health()["sessions"], before + 2)
                self.assertEqual(result.selector_coverage["pending"], 0)
                self.assertEqual(result.configuration[by_name[static.name]].raw, 1)
                self.assertEqual(result.configuration[by_name[operating.name]].raw, 0)
                self.assertEqual(
                    result.last_observation(by_name[later.name]),
                    bootstrap.last_observation(by_name[later.name]),
                )
            finally:
                batches.close()
            self.values[operating.name] = (operating.index, 1)
            # A changed relay is not stable rotation, even without affected
            # settings. Its normal separate grants still run.
            self.values[NAME] = (2019, 0)
            before = self.api.transport_health()["sessions"]
            changed = self.api.discover(
                telemetry(), catalog=catalog, previous=initial, scope=scope
            ).reconcile(initial)
            self.assertEqual(self.api.transport_health()["sessions"], before + 3)
            self.assertNotEqual(changed.capabilities, initial.capabilities)
            self.assertEqual(changed.configuration, explicit.configuration)
            # Restore the relay, then change a real rotated selector. The
            # operating property must not be read inside this planning grant.
            self.values[NAME] = (2019, 2)
            self.values[selector.name] = (selector.index, 0)
            self.session.read_parameter_observations.reset_mock()
            batches = self.api.discovery_batches(
                telemetry(),
                catalog=catalog,
                previous=initial,
                scope=scope,
                progressive=True,
            )
            try:
                planning = next(batches)
                preview = batches.send(planning())
                self.assertEqual(preview.inventory_cursor, initial.inventory_cursor)
                names = {
                    name
                    for call in self.session.read_parameter_observations.call_args_list
                    for name in call.args[1]
                }
                self.assertIn(selector.name, names)
                self.assertNotIn(operating.name, names)
            finally:
                batches.close()
            result = self.api.discover(
                telemetry(), catalog=catalog, previous=initial, scope=scope
            ).reconcile(initial)
            self.assertNotIn(by_name[static.name], result.configuration)
            self.assertEqual(
                result.last_observation(by_name[static.name]),
                initial.last_observation(by_name[static.name]),
            )
            self.assertEqual(result.configuration[by_name[operating.name]].raw, 1)
            self.session.write_verified.assert_not_called()

    def test_full_refresh_prioritizes_known_adaptable_observations(self):
        setting = parameters_configuration.Setting
        static = setting("Display", 100, "A", "switch", True)
        operating = replace(static, name="HC1_Betriebsart", index=200)
        profile = replace(parameters.PROFILES[0], settings=(static, operating))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({static.name: (100, 0), operating.name: (200, 0)})
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(parameters, "SETTINGS_PER_GRANT", 1),
        ):
            initial = self.api.discover(telemetry())
            self.values.update({static.name: (100, 1), operating.name: (200, 1)})
            for older, younger in ((static, operating), (operating, static)):
                with self.subTest(older=older.name):
                    uid = next(
                        uid
                        for uid, cap in initial.configuration.items()
                        if cap.setting == older
                    )
                    prior = replace(
                        initial,
                        observation_times={
                            **initial.observation_times,
                            uid: initial.observed_at - timedelta(minutes=2),
                        },
                    )
                    batches = self.api.discovery_batches(
                        telemetry(), previous=prior, progressive=True
                    )
                    try:
                        planning = next(batches)
                        batches.send(planning())
                        operation = batches.send(None)
                        partial = batches.send(operation())
                        values = {
                            cap.setting.name: cap.raw
                            for cap in partial.configuration.values()
                        }
                        self.assertEqual(values, {older.name: 1, younger.name: 0})
                    finally:
                        batches.close()

    def test_progressive_grants_publish_values_without_renewing_pending(self):
        setting = parameters_configuration.Setting
        first = setting("Test_A", 100, "A", "switch", True)
        other = replace(first, name="Test_B", index=200)
        profile = replace(parameters.PROFILES[0], settings=(first, other))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({first.name: (100, 0), other.name: (200, 0)})
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(parameters, "SETTINGS_PER_GRANT", 1),
        ):
            initial = self.api.discover(telemetry())
            first_uid, other_uid = (
                next(
                    uid
                    for uid, cap in initial.configuration.items()
                    if cap.setting == s
                )
                for s in (first, other)
            )
            self.values.update({first.name: (100, 1), other.name: (200, 1)})
            batches = self.api.discovery_batches(
                telemetry(), previous=initial, progressive=True
            )
            with self.assertRaises(StopIteration) as done:
                planning = next(batches)
                preview = batches.send(planning())
                self.assertEqual(preview.configuration[first_uid].raw, 0)
                self.assertEqual(preview.configuration[other_uid].raw, 0)
                operation = batches.send(None)
                partial = batches.send(operation())
                self.assertEqual(partial.configuration[first_uid].raw, 1)
                self.assertEqual(
                    partial.last_observation(other_uid),
                    initial.last_observation(other_uid),
                )
                self.assertTrue(partial.incomplete)
                operation = batches.send(None)
                batches.send(operation())
            result = done.exception.value
            self.assertEqual(result.configuration[other_uid].raw, 1)
            self.assertFalse(result.incomplete)
            self.assertEqual(partial.configuration[other_uid].raw, 0)

    def test_refused_known_property_recovers_without_invalidating_sibling(self):
        setting = parameters_configuration.Setting
        first = setting("Test_A", 100, "A", "switch", True)
        sibling = replace(first, name="Test_B", index=200)
        profile = replace(parameters.PROFILES[0], settings=(first, sibling))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update({first.name: (100, 0), sibling.name: (200, 0)})

        def refuse(address, names, changeset, **kwargs):
            result = self.observe_parameters(address, names, changeset, **kwargs)
            if first.name in result:
                result[first.name] = parameters.ParameterObservation(
                    first.index, None, "read_refused"
                )
            return result

        with patch.object(parameters, "PROFILES", (profile,)):
            initial = self.api.discover(telemetry())
            first_uid, sibling_uid = (
                next(
                    uid
                    for uid, cap in initial.configuration.items()
                    if cap.setting.name == selected.name
                )
                for selected in (first, sibling)
            )
            self.session.read_parameter_observations.side_effect = refuse
            failed = self.api.discover(
                telemetry(),
                previous=initial,
                scope=parameters.RefreshScope(names=frozenset({first.name})),
            ).reconcile(initial)
            self.assertNotIn(first_uid, failed.configuration)
            self.assertEqual(failed.property_quality(first_uid), "read_refused")
            self.assertEqual(
                failed.unresolved_control_reads(initial, {first.name}), {first.name}
            )
            self.assertEqual(
                failed.last_observation(first_uid), initial.last_observation(first_uid)
            )
            self.assertEqual(
                failed.last_observation(sibling_uid),
                initial.last_observation(sibling_uid),
            )
            self.assertEqual(
                failed.failed_objects, (first.object_key(profile.address),)
            )
            self.assertEqual(failed.restoration_read_names(), {first.name})
            objects, names = failed.failed_recovery_scope()
            self.assertEqual(names, {first.name})
            scope = parameters.RefreshScope(objects=objects, names=names)
            again = self.api.discover(
                telemetry(), previous=failed, scope=scope
            ).reconcile(failed)
            self.assertEqual(again.failed_objects, failed.failed_objects)
            self.assertEqual(again.restoration_read_names(), {first.name})
            self.assertEqual(
                again.unresolved_control_reads(failed, {first.name}), {first.name}
            )
            self.assertIn(sibling_uid, again.configuration)
            self.assertEqual(failed.retry_counts[first.name], 1)
            self.assertEqual(again.retry_counts[first.name], 2)
            suspended = self.api.discover(
                telemetry(), previous=again, scope=scope
            ).reconcile(again)
            self.assertEqual(suspended.retry_counts[first.name], 3)
            self.assertTrue(suspended.discovery_suspended(first.name))
            self.assertEqual(suspended.property_quality(first_uid), "read_refused")
            self.assertEqual(
                suspended.source_attributes(first_uid, available=False)["retry_count"],
                3,
            )
            self.assertEqual(
                suspended.source_attributes(first_uid, available=False)[
                    "discovery_status"
                ],
                "suspended",
            )
            self.assertFalse(suspended.failed_objects)
            self.assertFalse(suspended.restoration_read_names())
            self.assertFalse(suspended.unresolved_control_reads(again, {first.name}))
            self.assertEqual(suspended.failed_recovery_scope(), (set(), set()))
            # Recovery of an entire native object may also renew its healthy
            # sibling. It must not withdraw or penalize that sibling.
            self.assertIn(sibling_uid, suspended.configuration)
            self.assertEqual(
                suspended.configuration[sibling_uid].raw,
                initial.configuration[sibling_uid].raw,
            )
            self.assertNotIn(sibling.name, suspended.retry_counts)
            self.session.read_parameter_observations.side_effect = (
                self.observe_parameters
            )
            self.values[first.name] = (100, 1)
            # Periodic inventory, not immediate recovery, re-admits the property.
            recovered = self.api.discover(
                telemetry(),
                previous=suspended,
                scope=parameters.RefreshScope(rotate_inventory=True),
            ).reconcile(suspended)
            self.assertFalse(recovered.discovery_suspended(first.name))
            self.assertEqual(
                recovered.source_attributes(first_uid, available=True)["retry_count"], 0
            )
            self.assertEqual(recovered.configuration[first_uid].raw, 1)
            self.assertFalse(recovered.failed_objects)
            self.assertFalse(recovered.restoration_read_names())
            self.assertEqual(recovered.property_quality(first_uid), "available")
            self.assertFalse(recovered.unresolved_control_reads(again, {first.name}))
            self.session.write_verified.assert_not_called()

    def test_scoped_weekly_owner_reads_preserve_exact_coverage_without_catalogue(self):
        c = parameters_configuration
        dependency = c.Dependency("Native_Type", 90, (1,))
        setting = c.Setting(
            "Native_A", 100, "A", "switch", True, installed_by=dependency
        )
        owners = (c.WeeklyOwner("Timer1", 91, ()), c.WeeklyOwner("Timer2", 92, ()))
        profile = replace(
            parameters.PROFILES[0], settings=(setting,), weekly_owners=owners
        )
        self.session.read.return_value = profile.configuration_changeset
        self.values.update(
            {
                "Native_Type": (90, 1),
                "Native_A": (100, 0),
                "Timer1": (91, 0),
                "Timer2": (92, 0),
            }
        )
        with patch.object(parameters, "PROFILES", (profile,)):
            snapshot = self.api.discover(telemetry())
            self.assertFalse(snapshot.selector_hints)
            for name, count in (("Timer1", 1), ("Timer2", 2), ("Timer1", 2)):
                with self.subTest(name=name, count=count):
                    self.session.read_parameter_observations.reset_mock()
                    prior = snapshot
                    snapshot = self.api.discover(
                        telemetry(),
                        previous=prior,
                        scope=parameters.RefreshScope(owners=frozenset({name})),
                    )
                    self.assertEqual(snapshot.selector_coverage["attempted"], count)
                    self.assertEqual(snapshot.selector_coverage["total"], count + 1)
                    self.assertEqual(snapshot.selector_coverage["pending"], 1)
                    self.assertIsNotNone(snapshot.selector_plan)
                    if prior.selector_plan is not None:
                        self.assertIs(snapshot.selector_plan, prior.selector_plan)
                    self.assertFalse(snapshot.unresolved_weekly_owners(prior, {name}))
                    self.assertTrue(
                        any(
                            name in call.args[1]
                            for call in self.session.read_parameter_observations.call_args_list
                        )
                    )
                    self.assertNotIn("Native_Type", snapshot.selector_hints)
            self.session.write_verified.assert_not_called()

    def test_scoped_refresh_preserves_other_object_and_timestamp(self):
        setting = parameters_configuration.Setting
        dependency = parameters_configuration.Dependency
        first = setting(
            "Heizung_Heizkreis1_A",
            100,
            "A",
            "switch",
            True,
            installed_by=dependency("Heizung_Heizkreis1_Type", 101, (1,)),
        )
        other = replace(
            first,
            name="Heizung_Heizkreis2_A",
            index=200,
            installed_by=dependency("Heizung_Heizkreis2_Type", 201, (1,)),
        )
        absent = replace(
            first,
            name="Heizung_Heizkreis3_A",
            index=300,
            installed_by=dependency("Heizung_Heizkreis3_Type", 301, (1,)),
        )
        profile = replace(parameters.PROFILES[0], settings=(first, other, absent))
        self.session.read.return_value = profile.configuration_changeset
        self.values.update(
            {
                first.name: (100, 0),
                first.installed_by.name: (101, 1),
                other.name: (200, 0),
                other.installed_by.name: (201, 1),
            }
        )
        hints = {
            s.installed_by.name: parameters.ParameterObservation(
                s.installed_by.index, 1, "read"
            )
            for s in (first, other)
        }
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(parameters, "SETTINGS_PER_GRANT", 2),
        ):
            initial = self.api.discover(telemetry(), hints)
            self.assertEqual(len(initial.configuration), 2)
            dependents, objects, owners = initial.affected_configuration(
                first.installed_by.name
            )
            self.assertEqual(dependents, {first.name})
            self.assertEqual(objects, {first.object_key(profile.address)})
            self.assertEqual(
                owners,
                {
                    "Heizung_Heizkreis1_SchaltuhrNr",
                    *(
                        f"Heizung_Heizkreis1_Raumthermostat{number}_SchaltuhrNr"
                        for number in range(1, 6)
                    ),
                },
            )
            previous_other = next(
                cap for cap in initial.configuration.values() if cap.setting == other
            )
            self.values[first.name] = (100, 1)
            self.values[other.name] = (200, 1)
            self.session.read_parameter_observations.reset_mock()
            result = self.api.discover(
                telemetry(),
                hints,
                previous=initial,
                scope=parameters.RefreshScope(
                    objects=frozenset(
                        {
                            first.object_key(profile.address),
                            absent.object_key(profile.address),
                        }
                    )
                ),
            ).reconcile(initial)
            self.assertEqual(result.configuration[previous_other.unique_id].raw, 0)
            self.assertEqual(
                result.last_observation(previous_other.unique_id),
                initial.last_observation(previous_other.unique_id),
            )
            self.assertTrue(any(cap.raw == 1 for cap in result.configuration.values()))
            read_names = {
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            }
            self.assertNotIn(other.name, read_names)
            self.assertNotIn(other.installed_by.name, read_names)
            self.assertNotIn(absent.name, read_names)
            self.assertNotIn(absent.installed_by.name, read_names)
            self.assertNotIn(NAME, read_names)
            # A late read failure must not erase the other successful object.

            def observe(address, names, changeset, **kwargs):
                if other.name in names:
                    raise parameters.VBusTransientError("failed", "response")
                return self.observe_parameters(address, names, changeset, **kwargs)

            self.session.read_parameter_observations.side_effect = observe
            # A packed grant is atomic; both objects become historical.
            # Its next recovery separates them even with the normal budget.
            with patch.object(parameters, "SETTINGS_PER_GRANT", 32):
                packed = self.api.discover(telemetry(), hints).reconcile(initial)
                self.assertEqual(
                    set(packed.failed_objects),
                    {
                        first.object_key(profile.address),
                        other.object_key(profile.address),
                    },
                )
                self.assertFalse(packed.configuration)
                isolated = self.api.discover(
                    telemetry(),
                    hints,
                    previous=packed,
                    scope=parameters.RefreshScope(
                        objects=frozenset(packed.failed_objects)
                    ),
                ).reconcile(packed)
                self.assertEqual(
                    isolated.failed_objects, (other.object_key(profile.address),)
                )
                self.assertTrue(
                    any(cap.setting == first for cap in isolated.configuration.values())
                )
            partial_result = self.api.discover(telemetry(), hints).reconcile(initial)
            self.assertTrue(partial_result.incomplete)
            self.assertEqual(
                partial_result.failed_objects, (other.object_key(profile.address),)
            )
            self.assertNotIn(previous_other.unique_id, partial_result.configuration)
            self.assertEqual(
                partial_result.property_quality(previous_other.unique_id),
                "parameter_unavailable",
            )
            self.assertEqual(
                partial_result.last_observation(previous_other.unique_id),
                initial.last_observation(previous_other.unique_id),
            )
            self.assertTrue(
                any(
                    cap.setting == first and cap.raw == 1
                    for cap in partial_result.configuration.values()
                )
            )
            self.session.read_parameter_observations.side_effect = (
                self.observe_parameters
            )
            self.session.read_parameter_observations.reset_mock()
            recovered = self.api.discover(
                telemetry(),
                hints,
                previous=partial_result,
                scope=parameters.RefreshScope(
                    objects=frozenset(partial_result.failed_objects)
                ),
            ).reconcile(partial_result)
            self.assertFalse(recovered.incomplete)
            self.assertFalse(recovered.failed_objects)
            self.assertEqual(recovered.configuration[previous_other.unique_id].raw, 1)
            first_uid = next(
                uid
                for uid, cap in partial_result.configuration.items()
                if cap.setting == first
            )
            self.assertEqual(
                recovered.last_observation(first_uid),
                partial_result.last_observation(first_uid),
            )
            read_names = {
                name
                for call in self.session.read_parameter_observations.call_args_list
                for name in call.args[1]
            }
            self.assertNotIn(first.name, read_names)
            self.values[other.installed_by.name] = (201, 0)
            inactive = self.api.discover(
                telemetry(),
                hints,
                previous=recovered,
                scope=parameters.RefreshScope(
                    objects=frozenset({other.object_key(profile.address)})
                ),
            ).reconcile(recovered)
            self.assertEqual(
                inactive.property_quality(previous_other.unique_id), "inactive"
            )
            self.assertNotIn(previous_other.unique_id, inactive.configuration)
            self.assertEqual(
                inactive.last_observation(previous_other.unique_id),
                recovered.last_observation(previous_other.unique_id),
            )
            self.values[other.installed_by.name] = (201, 1)

            # An interruption of the first object must not prevent the
            # later object from getting a turn on the next cycle.
            def interrupt(address, names, changeset, **kwargs):
                if first.name in names:
                    raise parameters.VBusTransientError("failed", "connect")
                return self.observe_parameters(address, names, changeset, **kwargs)

            self.session.read_parameter_observations.side_effect = interrupt
            interrupted = self.api.discover(telemetry(), hints).reconcile(initial)
            self.assertEqual(
                interrupted.failed_objects,
                (other.object_key(profile.address), first.object_key(profile.address)),
            )
            next_cycle = self.api.discover(
                telemetry(), hints, previous=interrupted
            ).reconcile(interrupted)
            self.assertEqual(next_cycle.configuration[previous_other.unique_id].raw, 1)
            self.assertEqual(
                next_cycle.failed_objects, (first.object_key(profile.address),)
            )
        self.session.write_verified.assert_not_called()

    def test_warm_bootstrap_restores_native_seed_before_optional_inventory(self):
        c = parameters_configuration
        seed = c.Setting("Display", 100, "Display", "switch", True)
        static = replace(
            seed,
            name="Static",
            index=200,
            dependencies=(c.Dependency("Mode", 400, (1,)),),
        )
        operating = replace(static, name="HC1_Betriebsart", index=300)
        unseen = replace(static, name="Later", index=500)
        profile = replace(
            parameters.PROFILES[0], settings=(seed, static, operating, unseen)
        )
        catalog = object()
        self.session.read.return_value = profile.configuration_changeset
        self.values.update(
            {
                seed.name: (seed.index, 0),
                static.name: (static.index, 0),
                operating.name: (operating.index, 0),
                "Mode": (400, 1),
            }
        )
        with (
            patch.object(parameters, "PROFILES", (profile,)),
            patch.object(
                parameters.ControllerProfile,
                "settings_for",
                return_value=profile.settings,
            ),
        ):
            prior = self.api.discover(telemetry(), catalog=catalog)
            names = {cap.setting.name: uid for uid, cap in prior.configuration.items()}
            self.assertEqual(set(names), {seed.name, static.name, operating.name})
            self.assertTrue(prior.capabilities)
            historical = replace(
                prior,
                capabilities={},
                configuration={},
                observation_times={},
                retained_relays={
                    uid: prior.last_observation(uid) for uid in prior.capabilities
                },
                retained_settings={
                    uid: prior.last_observation(uid) for uid in prior.configuration
                },
            )
            self.values.update(
                {setting.name: (setting.index, 1) for setting in profile.settings}
            )
            self.session.read_parameter_observations.reset_mock()
            ready = self.api.discover(
                telemetry(), catalog=catalog, previous=historical, bootstrap=True
            ).reconcile(historical)
            self.assertEqual(ready.capabilities.keys(), prior.capabilities.keys())
            self.assertEqual(
                set(ready.configuration), {names[seed.name], names[operating.name]}
            )
            self.assertTrue(all(cap.raw == 1 for cap in ready.configuration.values()))
            self.assertEqual(
                ready.last_observation(names[static.name]),
                historical.last_observation(names[static.name]),
            )
            calls = self.session.read_parameter_observations.call_args_list
            self.assertFalse(any(static.name in call.args[1] for call in calls))
            self.assertFalse(any(unseen.name in call.args[1] for call in calls))
            demand = ready.restoration_read_names(
                first_attempt=True,
                inventory=parameters.device_inventory(telemetry()),
                catalog=catalog,
            )
            self.assertEqual(demand, {static.name})
            restored = self.api.discover(
                telemetry(),
                catalog=catalog,
                previous=ready,
                scope=parameters.RefreshScope(names=frozenset(demand)),
            ).reconcile(ready)
            self.assertEqual(restored.configuration[names[static.name]].raw, 1)
            self.assertGreater(
                restored.last_observation(names[static.name])[1],
                historical.last_observation(names[static.name])[1],
            )
            for _ in range(8):
                discovered = self.api.discover(
                    telemetry(),
                    catalog=catalog,
                    previous=restored,
                    scope=parameters.RefreshScope(rotate_inventory=True, routine=True),
                ).reconcile(restored)
                restored = discovered
                if any(
                    cap.setting.name == unseen.name
                    for cap in restored.configuration.values()
                ):
                    break
            self.assertEqual(
                {cap.setting.name for cap in restored.configuration.values()},
                {setting.name for setting in profile.settings},
            )
            # Explicit complete discovery retains its full semantics.
            full = self.api.discover(
                telemetry(), catalog=catalog, previous=historical
            ).reconcile(historical)
            self.assertEqual(full.configuration, restored.configuration)
            self.session.write_verified.assert_not_called()

    def test_native_inventory_checkpoint_restores_only_historical_controls(self):
        self.session.read.return_value = 0x2734DABC
        self.values["AutoSommerWinterzeit"] = (56, 1)
        first = self.api.discover(telemetry())
        self.assertTrue(first.capabilities)
        self.assertTrue(first.configuration)
        # JSON storage converts tuples to lists; exercise the actual format.
        stored = json.loads(json.dumps(first.inventory_checkpoint()))
        restored = parameters.RelayDiscovery.restore_inventory(
            stored, first.profile, first.controller, first.changeset, None
        )
        self.assertFalse(restored.capabilities)
        self.assertFalse(restored.configuration)
        self.assertEqual(restored.known_relays, first.capabilities)
        self.assertEqual(set(restored.known_settings), set(first.configuration))
        for uid in first.capabilities.keys() | first.configuration.keys():
            cap, stamp = restored.last_observation(uid)
            self.assertIsNotNone(cap)
            self.assertEqual(stamp, first.last_observation(uid)[1])
        stored["relays"][0]["index"] += 1
        stored["settings"][0]["index"] += 1
        rejected = parameters.RelayDiscovery.restore_inventory(
            stored, first.profile, first.controller, first.changeset, None
        )
        self.assertFalse(rejected.known_relays)
        self.assertLess(len(rejected.known_settings), len(first.configuration))
        self.session.write_verified.assert_not_called()

    def test_inventory_checkpoint_rebinds_exact_contract_variant(self):
        first = self.api.discover(telemetry())
        setting = parameters_configuration.Setting(
            "Heizung_Heizkreis1_A",
            100,
            "A",
            "switch",
            True,
            installed_by=parameters_configuration.Dependency(
                "Heizung_Heizkreis1_Type", 101, (1,)
            ),
        )
        variant = replace(
            setting, installed_by=replace(setting.installed_by, allowed=(2,))
        )
        profile = replace(first.profile, settings=(setting, variant))
        changeset = profile.configuration_changeset
        cap = parameters_configuration.ConfigurationCapability(
            variant, first.controller, first.controller, changeset, 1
        )
        snapshot = replace(
            first,
            profile=profile,
            changeset=changeset,
            configuration={cap.unique_id: cap},
        )
        stored = json.loads(json.dumps(snapshot.inventory_checkpoint()))

        def restore(candidate_profile):
            return parameters.RelayDiscovery.restore_inventory(
                stored, candidate_profile, first.controller, changeset, None
            )

        restored = restore(profile)
        self.assertFalse(restored.configuration)
        self.assertEqual(restored.known_settings[cap.unique_id].setting, variant)
        renamed = replace(variant, label="Translated")
        self.assertEqual(
            restore(replace(profile, settings=(setting, renamed)))
            .known_settings[cap.unique_id]
            .setting,
            renamed,
        )
        self.assertFalse(restore(replace(profile, settings=(setting,))).known_settings)
        del stored["settings"][0]["contract"]
        self.assertFalse(restore(profile).known_settings)
        self.assertIn(
            cap.unique_id, restore(replace(profile, settings=(variant,))).known_settings
        )
        self.session.write_verified.assert_not_called()

    def test_verified_actions_share_snapshot_invalidation(self):
        first = self.api.discover(telemetry())
        setting = parameters.Setting("Dependent", 10, "Dependent", "switch", True)
        dependent = parameters.ConfigurationCapability(
            setting, first.controller, first.controller, first.changeset, 0
        )
        other = replace(dependent, setting=replace(setting, name="Other"))
        first = replace(
            first,
            configuration={dependent.unique_id: dependent, other.unique_id: other},
            property_reasons={"Dependent": "inactive", "Unknown": "read_refused"},
        )
        relay = replace(first.capabilities[UID], value=4)
        updated = first.after_action(relay, {"Dependent"})
        self.assertEqual(updated.capabilities[UID], relay)
        self.assertNotIn(dependent.unique_id, updated.configuration)
        self.assertEqual(
            updated.last_observation(dependent.unique_id),
            first.last_observation(dependent.unique_id),
        )
        self.assertEqual(
            updated.last_observation(other.unique_id),
            first.last_observation(other.unique_id),
        )
        self.assertEqual(updated.property_reasons, {"Unknown": "read_refused"})
        verified = replace(other, raw=1)
        changed = first.after_action(verified, {"Dependent"})
        self.assertEqual(changed.configuration, {other.unique_id: verified})
        self.assertEqual(changed.capabilities, first.capabilities)
        self.assertEqual(changed.last_observation(UID), first.last_observation(UID))
        self.assertEqual(changed.retained_settings, updated.retained_settings)
        self.session.write_verified.assert_not_called()

    def test_relay_readback_disproves_only_exact_inactive_dependencies(self):
        profile = parameters.PROFILES[0]
        group = profile.groups[1]
        identity = parameters.DeviceIdentity(0, 0x7112, "controller", "gateway")
        device = parameters.DeviceIdentity(0, group.address, "EM1", "gateway")
        minimum, maximum = bx_plus.BX_PLUS_PUMP_SETTINGS[10:12]
        prior = parameters.RelayCapability(
            group,
            1,
            group.indices[0],
            profile.configuration_changeset,
            identity,
            device,
            True,
            2,
        )
        settings = {}
        for setting, raw in ((minimum, 30), (maximum, 80)):
            cap = parameters.ConfigurationCapability(
                setting, identity, device, prior.changeset, raw
            )
            settings[cap.unique_id] = cap
        snapshot = parameters.RelayDiscovery(
            profile,
            {prior.unique_id: prior},
            {},
            controller=identity,
            changeset=prior.changeset,
            configuration=settings,
            observed_at=datetime.now(UTC),
        )
        names, _, _ = snapshot.affected_configuration(prior.name)
        self.assertEqual(names, {minimum.name, maximum.name})
        for speed, mode, inactive in (
            (False, 4, True),
            (False, 2, True),
            (True, 0, True),
            (True, 2, False),
        ):
            with self.subTest(speed=speed, mode=mode):
                current = snapshot.after_action(
                    replace(prior, speed_control=speed, value=mode), names
                )
                self.assertEqual(current.configuration, {})
                for uid, cap in settings.items():
                    self.assertEqual(
                        current.last_observation(uid), snapshot.last_observation(uid)
                    )
                    self.assertEqual(
                        current.property_reasons.get(cap.setting.name),
                        "inactive" if inactive else None,
                    )
                    if inactive:
                        self.assertIsNone(current.command_binding(uid))
        # A second variant not disproved by this exact relay read must remain
        # a read demand; absent evidence is not a negative observation.
        alternative = replace(minimum, dependencies=())
        ambiguous = replace(
            snapshot,
            profile=replace(profile, settings=(*profile.settings, alternative)),
        )
        result = ambiguous.after_action(replace(prior, speed_control=False), names)
        self.assertNotIn(minimum.name, result.property_reasons)
        self.assertEqual(result.property_reasons[maximum.name], "inactive")
        # A same-name dependency at a different index is not evidence.
        mismatched = replace(
            minimum,
            dependencies=tuple(
                replace(dep, index=dep.index + 1)
                if dep.name in (prior.name, group.parameter(1, "ODrehzahl"))
                else dep
                for dep in minimum.dependencies
            ),
        )
        uncertain = replace(
            snapshot,
            profile=replace(profile, settings=(*profile.settings, mismatched)),
        )
        result = uncertain.after_action(replace(prior, speed_control=False), names)
        self.assertNotIn(minimum.name, result.property_reasons)
        self.assertEqual(result.property_reasons[maximum.name], "inactive")

    def test_batch_invalidation_preserves_static_and_observed_dependencies(self):
        identity = parameters.DeviceIdentity(0, 0x7112, "controller", "gateway")
        profile = parameters.PROFILES[0]
        changeset = profile.configuration_changeset
        setting = parameters.Setting("Dependent", 100, "Dependent", "switch", True)
        first = replace(
            setting,
            dependencies=(parameters_configuration.Dependency("Changed_A", 101, (1,)),),
        )
        linked = replace(setting, name="Linked", index=102)
        unrelated = replace(setting, name="Unrelated", index=103)
        profile = replace(profile, settings=(first, linked, unrelated))
        caps = [
            parameters.ConfigurationCapability(s, identity, identity, changeset, 0)
            for s in (first, linked, unrelated)
        ]
        observed = replace(caps[1], reference_context=(("Changed_B", 1),))
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=identity,
            changeset=changeset,
            configuration={caps[0].unique_id: caps[0], caps[2].unique_id: caps[2]},
            retained_settings={observed.unique_id: (observed, None)},
        )
        first_names, first_objects, first_owners = snapshot.affected_configuration(
            "Changed_A"
        )
        other_names, other_objects, other_owners = snapshot.affected_configuration(
            "Changed_B"
        )
        self.assertEqual(first_names, {"Dependent"})
        self.assertEqual(other_names, {"Linked"})
        self.assertEqual(
            snapshot.affected_configuration("Changed_A", "Changed_B"),
            (
                first_names | other_names,
                first_objects | other_objects,
                first_owners | other_owners,
            ),
        )
        self.assertEqual(
            snapshot.affected_configuration("Changed_A", "Dependent")[0], set()
        )
        self.assertEqual(
            snapshot.last_observation(observed.unique_id), (observed, None)
        )

    def test_write_invalidation_retains_evidence_without_refreshing_other_times(self):
        first = self.api.discover(telemetry())
        dependent = parameters.ConfigurationCapability(
            parameters.Setting("Dependent", 100, "Dependent", "switch", True),
            first.controller,
            first.controller,
            first.changeset,
            1,
        )
        uid = dependent.unique_id
        first = replace(first, configuration={uid: dependent})
        updated = replace(first, configuration={}).reconcile(first, verified_uid=UID)
        self.assertEqual(updated.retained_settings[uid][1], first.observed_at)
        self.assertGreaterEqual(updated.observation_times[UID], first.observed_at)
        self.assertLessEqual(updated.observation_times[UID], datetime.now(UTC))
        self.assertNotIn(uid, updated.configuration)

    def test_unknown_and_ambiguous_controller(self):
        self.assertEqual(self.discover(telemetry(address="1234")), {})
        self.assertEqual(self.discover(telemetry(channel="01")), {})
        self.assertEqual(self.discover({**telemetry(), **telemetry(channel="01")}), {})
        self.connect.assert_not_called()

    def test_unknown_layout_is_rejected(self):
        self.values[NAME] = (1321, 2)
        with self.assertRaises(parameters.VBusError):
            self.discover()
        self.session.write_verified.assert_not_called()

    def test_unknown_mode_and_missing_speed_not_enabled(self):
        self.values[NAME] = (2019, 42)
        self.assertEqual(self.discover(), {})
        self.values[NAME] = (2019, 2)
        del self.values[SPEED]
        self.assertEqual(self.discover(), {})

    def test_fixed_relay_on_is_four_and_readback(self):
        cap = self.discover()[UID]
        self.assertEqual(cap.options, ("Auto", "Off", "On"))
        self.session.write_verified.return_value = 4
        updated = self.api.set_mode(telemetry(), cap, "On")
        self.session.write_verified.assert_called_once_with(0x7112, 2019, 4, 12345)
        self.assertEqual(updated.current_option, "On")
        self.assertEqual(updated.unique_id, UID)

    def test_speed_control_has_distinct_min_and_max(self):
        self.values[SPEED] = (2015, 1)
        self.values[NAME] = (2019, 3)
        cap = self.discover()[UID]
        self.assertEqual(cap.current_option, "Max")
        self.assertEqual(cap.options, ("Auto", "Off", "Min", "Max"))
        with self.assertRaises(parameters.VBusError):
            self.api.set_mode(telemetry(), cap, "On")
        self.session.write_verified.return_value = 1
        self.assertEqual(
            self.api.set_mode(telemetry(), cap, "Min").current_option, "Min"
        )
        self.session.write_verified.assert_called_once_with(0x7112, 2019, 1, 12345)

    def test_actual_ein_mode_is_on(self):
        self.values[NAME] = (2019, 4)
        self.assertEqual(self.discover()[UID].current_option, "On")

    def test_write_rejects_unknown_option_and_stale_identity(self):
        cap = self.discover()[UID]
        with self.assertRaises(parameters.VBusError):
            self.api.set_mode(telemetry(), cap, "invalid")
        with self.assertRaises(parameters.VBusError):
            self.api.set_mode(telemetry(channel="01"), cap, "Off")
        self.session.write_verified.assert_not_called()

    def test_write_rejects_changed_changeset(self):
        cap = self.discover()[UID]
        self.session.read.return_value = 12346
        with self.assertRaises(parameters.VBusError):
            self.api.set_mode(telemetry(), cap, "Off")
        self.session.write_verified.assert_not_called()

    def test_write_rejects_disappeared_parameter(self):
        cap = self.discover()[UID]
        del self.values[NAME]
        with self.assertRaises(parameters.VBusError):
            self.api.set_mode(telemetry(), cap, "Off")
        self.session.write_verified.assert_not_called()

    def test_write_rejects_unknown_layout(self):
        cap = self.discover()[UID]
        self.values["Schema"] = (1, 0)
        with self.assertRaises(parameters.VBusError):
            self.api.set_mode(telemetry(), cap, "Off")
        self.session.write_verified.assert_not_called()

    def test_relay_write_combines_schema_with_first_live_preconditions(self):
        for module_relay in (False, True):
            with self.subTest(module=module_relay):
                data = telemetry()
                uid = UID
                if module_relay:
                    self.activate_modules()
                    data = {**data, **module(1)}
                    uid = M1_UID
                cap = self.discover(data)[uid]
                self.session.read_parameter_observations.reset_mock()
                self.session.write_verified.reset_mock()
                self.session.write_verified.return_value = 0
                self.assertEqual(self.api.set_mode(data, cap, "Off").value, 0)
                calls = self.session.read_parameter_observations.call_args_list
                self.assertEqual(len(calls), 2 if module_relay else 1)
                self.assertEqual(calls[0].kwargs["schema"], 86)
                self.assertEqual(calls[0].args[1]["Schema"], 86)
                if module_relay:
                    self.assertIn("Modul1_Aktiviert", calls[0].args[1])
                    self.assertNotIn("Schema", calls[1].args[1])
                    self.assertIn(M1_NAME, calls[1].args[1])
                else:
                    self.assertIn(NAME, calls[0].args[1])
                self.session.write_verified.assert_called_once()

    def test_auto_noop_uses_observed_value(self):
        cap = self.discover()[UID]
        self.assertEqual(self.api.set_mode(telemetry(), cap, "Auto").value, 2)
        self.session.write_verified.assert_not_called()

    def test_out_of_scope_mode_can_be_restored_to_auto(self):
        self.values[NAME] = (2019, 1)
        cap = self.discover()[UID]
        self.assertIsNone(cap.current_option)
        self.session.write_verified.return_value = 2
        self.assertEqual(
            self.api.set_mode(telemetry(), cap, "Auto").current_option, "Auto"
        )

    def test_write_rechecks_speed_setting(self):
        cap = self.discover()[UID]
        self.values[SPEED] = (2015, 1)
        with self.assertRaises(parameters.VBusError):
            self.api.set_mode(telemetry(), cap, "On")
        self.session.write_verified.assert_not_called()

    def test_no_module_or_ambiguous_module_never_probed(self):
        self.activate_modules()
        self.assertEqual(set(self.discover()), {UID})
        calls = self.session.read_parameters.call_args_list
        self.assertFalse(any("Modul1_Aktiviert" in call.args[1] for call in calls))
        data = {**telemetry(), **module(1), **telemetry("01", "6651", "EM #1")}
        self.assertEqual(set(self.discover(data)), {UID})

    def test_one_and_two_modules_use_existing_physical_devices(self):
        self.activate_modules()
        one = {**telemetry(), **module(1)}
        self.assertEqual(set(self.discover(one)), {UID, M1_UID})
        data = {**one, **module(2), **telemetry(address="7113", source="Module #1")}
        result = self.discover(data)
        self.assertEqual(set(result), {UID, M1_UID, M2_UID})
        self.assertEqual(result[M1_UID].device.source, "EM #1")
        self.assertEqual(result[M2_UID].device.address, 0x6652)
        self.assertEqual(result[M1_UID].options, ("Auto", "Off", "Min", "Max"))
        self.assertEqual(result[M2_UID].options, ("Auto", "Off", "On"))
        self.session.write_verified.return_value = 3
        self.assertEqual(self.api.set_mode(data, result[M1_UID], "Max").value, 3)
        self.session.write_verified.assert_called_once_with(0x7112, 2173, 3, 12345)

    def test_unregistered_or_missing_module_never_writable(self):
        self.activate_modules()
        data = {**telemetry(), **module(1), **module(2)}
        cap = self.discover(data)[M1_UID]
        self.values["Modul1_Aktiviert"] = (191, 0)
        self.values["Modul2_Vorhanden"] = (199, 0)
        result = self.api.discover(data)
        self.assertEqual(set(result.capabilities), {UID})
        self.assertEqual(result.group_status["M1"], "not_registered_or_present")
        self.assertEqual(result.group_status["M2"], "not_registered_or_present")
        with self.assertRaises(parameters.VBusError):
            self.api.set_mode(data, cap, "Off")
        self.session.write_verified.assert_not_called()
        self.values["Modul1_Aktiviert"] = (191, 1)
        with self.assertRaises(parameters.VBusError):
            self.api.set_mode(telemetry(), cap, "Off")
        self.assertEqual(self.discover(data)[M1_UID].unique_id, cap.unique_id)

    def test_unknown_device_is_inventory_only(self):
        data = {**telemetry(), **telemetry(address="7777", source="Other")}
        self.assertEqual(len(parameters.device_inventory(data)), 2)
        self.assertEqual(set(self.discover(data)), {UID})

    def test_read_only_resync_reacquires_on_a_fresh_authenticated_connection(self):
        transport = importlib.import_module(f"{PACKAGE}.vbus")
        connection = Mock()
        offer = transport.Datagram(0, 0x7112, 0x0500).encode()
        reply = transport.Datagram(0x20, 0x7112, 0x0100, 2019, 2).encode()
        changeset = transport.Datagram(0x20, 0x7112, 0x0100, 0, 12345).encode()
        connection.recv.side_effect = [
            offer,
            changeset,
            TimeoutError(),
            TimeoutError(),
            TimeoutError(),
            offer,
        ]
        recovered = Mock()
        recovered.recv.side_effect = [offer, changeset, reply, offer]
        self.ctx.__enter__.side_effect = [
            transport.VBusSession(connection),
            transport.VBusSession(recovered),
        ]
        result = self.api._read_only_session(
            0x7112, lambda active: active.read(0x7112, 2019)
        )
        self.assertEqual(result, 2)
        self.assertEqual(self.connect.call_count, 2)
        commands = [
            transport.Datagram.decode(call.args[0]).command
            for conn in (connection, recovered)
            for call in conn.sendall.call_args_list
        ]
        self.assertEqual(
            commands,
            [0x0300, 0x0300, 0x0300, 0x0300, 0x0600, 0x0300, 0x0300, 0x0600],
        )
        health = self.api.transport_health()
        self.assertEqual(health["sessions"], 2)
        self.assertEqual(health["failed_sessions"], 1)
        self.assertEqual(health["successful_sessions"], 1)
        self.assertEqual(health["tcp_connections"], 2)
        self.assertEqual(health["read_resync_attempts"], 1)
        self.assertEqual(health["read_resync_successes"], 1)
        self.assertEqual(health["release_attempts"], 2)
        self.assertEqual(health["read_requests"], 6)
        self.assertEqual(health["lookup_requests"], 0)
        self.assertEqual(health["lookup_cache_hits"], 0)

    def test_read_only_resync_requires_confirmed_release_and_new_offer(self):
        transport = importlib.import_module(f"{PACKAGE}.vbus")
        offer = transport.Datagram(0, 0x7112, 0x0500).encode()
        for confirmed in (False, True):
            with self.subTest(confirmed=confirmed):
                connection = Mock()
                changeset = transport.Datagram(0x20, 0x7112, 0x0100, 0, 12345).encode()
                connection.recv.side_effect = [
                    offer,
                    changeset,
                    TimeoutError(),
                    TimeoutError(),
                    TimeoutError(),
                    *(
                        [offer]
                        if confirmed
                        else [TimeoutError(), TimeoutError(), TimeoutError()]
                    ),
                ]
                session = transport.VBusSession(connection)
                fresh = Mock()
                fresh.recv.side_effect = TimeoutError()
                self.ctx.__enter__.side_effect = [
                    session,
                    transport.VBusSession(fresh),
                ]
                api = parameters.RelayParameters("gateway", "secret")
                with self.assertRaises(parameters.VBusTransientError):
                    api._read_only_session(
                        0x7112, lambda active: active.read(0x7112, 2019)
                    )
                fresh.sendall.assert_not_called()
                commands = [
                    transport.Datagram.decode(call.args[0]).command
                    for call in connection.sendall.call_args_list
                ]
                self.assertEqual(
                    commands,
                    [0x0300, 0x0300, 0x0300, 0x0300, 0x0600]
                    if confirmed
                    else [0x0300, 0x0300, 0x0300, 0x0300, 0x0600, 0x0600],
                )
                self.assertEqual(
                    api.transport_health()["read_resync_attempts"], int(confirmed)
                )
                self.assertEqual(api.transport_health()["read_resync_successes"], 0)

    def test_fresh_grants_keep_one_independent_passive_reader(self):
        self.api.keep_connected = True
        self.api.fresh_grants = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        first, second = MagicMock(), MagicMock()
        receive = Mock(return_value=(1, 0, ("live",)))
        replacement = Mock(return_value=(2, 0, ("renewed",)))
        first.__enter__.return_value = receive
        second.__enter__.return_value = replacement
        with patch.object(
            parameters, "open_passive_vbus", side_effect=[first, second]
        ) as passive:
            try:
                self.api.refresh_passive_connection()
                self.api.refresh_passive_connection()
                passive.assert_called_once_with(
                    "gateway", "secret", broadcast=True, on_activity=None
                )
                for _ in range(2):
                    self.assertEqual(
                        self.api._read_only_session(0x7112, lambda session: 42),
                        42,
                    )
                    self.assertEqual(self.api.broadcast_snapshot(), (1, 0, ("live",)))
                with self.api._session(0x7112, reuse=True, mutation=True):
                    pass
                self.assertEqual(self.connect.call_count, 1)
                for call in self.connect.call_args_list:
                    self.assertTrue(call.kwargs["post_data_crlf"])
                self.assertEqual(self.ctx.__exit__.call_count, 0)
                self.assertEqual(self.session.prepare_for_grant.call_count, 2)
                first.__exit__.assert_not_called()
                self.assertEqual(
                    self.api.timing()["connection_retention"], "until_fault_or_unload"
                )
                receive.return_value = None
                self.assertIsNone(self.api.broadcast_snapshot())
                self.api.refresh_passive_connection()
                first.__exit__.assert_called_once()
                self.assertEqual(self.api.broadcast_snapshot(), (2, 0, ("renewed",)))
                self.api.suspend_passive()
                self.api.refresh_passive_connection()
                second.__exit__.assert_called_once()
                self.assertIsNone(self.api.broadcast_snapshot())
                self.assertEqual(passive.call_count, 2)
                self.api.close_passive()
                self.api.resume_passive()
                self.api.refresh_passive_connection()
                self.assertEqual(passive.call_count, 2)
            finally:
                self.api.close()
                self.api.close_passive()

    def test_passive_handshake_failure_never_blocks_active_grant(self):
        self.api.fresh_grants = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        ctx = MagicMock()
        ctx.__enter__.side_effect = parameters.VBusTransientError(
            "VBus gateway handshake failed", "handshake"
        )
        with patch.object(parameters, "open_passive_vbus", return_value=ctx):
            self.api.refresh_passive_connection()
            self.assertIsNone(self.api.broadcast_snapshot())
            self.assertEqual(
                self.api._read_only_session(0x7112, lambda session: 42), 42
            )
            self.ctx.__exit__.assert_not_called()
            self.api.close()
            self.ctx.__exit__.assert_called_once()

    def test_km2_explicit_fresh_grants_still_close_each_socket(self):
        self.api.fresh_grants = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        for _ in range(2):
            with self.api._session(0x7112, reuse=False, test_trace={}):
                pass
        self.assertEqual(self.connect.call_count, 2)
        self.assertEqual(self.ctx.__exit__.call_count, 2)
        self.session.prepare_for_grant.assert_not_called()

    def test_post_write_recovery_survives_fault_and_clears_after_released_read(self):
        self.api.fresh_grants = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        self.session.mutation_requests = 0
        self.session.phase_seconds = {"acquire": 4.0, "release": 2.0}
        for metric in (
            "read_requests",
            "lookup_requests",
            "lookup_cache_hits",
            "release_attempts",
            "release_deadline_misses",
            "release_recoveries",
            "read_resync_attempts",
            "read_resync_successes",
            "other_live_packets",
            "other_release_offers",
        ):
            setattr(self.session, metric, 0)

        with self.api._session(0x7112, reuse=True, mutation=True):
            self.assertFalse(self.session.post_write_recovery)
        self.assertFalse(self.api.transport_health()["post_write_recovery"])

        with self.api._session(0x7112, reuse=True, mutation=True):
            self.session.mutation_requests = 1
        self.assertTrue(self.api.transport_health()["post_write_recovery"])

        self.session.mutation_requests = 0
        self.session.bus.return_value.__enter__.side_effect = (
            parameters.VBusTransientError("VBus bus acquisition failed", "acquire")
        )
        with (
            self.assertRaises(parameters.VBusTransientError),
            self.api._session(0x7112, reuse=True),
        ):
            self.fail("An unconfirmed grant must not execute a command")
        self.assertTrue(self.session.post_write_recovery)
        self.assertTrue(self.api.transport_health()["post_write_recovery"])
        self.ctx.__exit__.assert_called_once()

        self.session.bus.return_value.__enter__.side_effect = None
        with self.api._session(0x7112, reuse=True):
            self.assertTrue(self.session.post_write_recovery)
        self.assertFalse(self.api.transport_health()["post_write_recovery"])
        self.assertEqual(self.connect.call_count, 2)

        with self.api._session(0x7112, reuse=True):
            self.assertFalse(self.session.post_write_recovery)

    def test_native_read_only_recovery_clears_flag_after_positive_release(self):
        self.api.fresh_grants = True
        self.api._post_write_recovery = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        self.session.mutation_requests = 0
        self.session.phase_seconds = {"acquire": 4.0, "release": 2.0}
        for metric in (
            "read_requests",
            "lookup_requests",
            "lookup_cache_hits",
            "release_attempts",
            "release_deadline_misses",
            "release_recoveries",
            "read_resync_attempts",
            "read_resync_successes",
            "other_live_packets",
            "other_release_offers",
        ):
            setattr(self.session, metric, 0)

        def observe(session):
            self.assertTrue(session.post_write_recovery)
            return 42

        self.session.phase_seconds = {"acquire": 23.813, "release": 12.063}
        self.assertEqual(self.api._read_only_session(0x7112, observe), 42)
        self.assertTrue(self.api.transport_health()["post_write_recovery"])
        self.session.phase_seconds = {"acquire": 4.0, "release": 2.0}
        self.assertEqual(self.api._read_only_session(0x7112, observe), 42)
        self.assertFalse(self.api.transport_health()["post_write_recovery"])
        with self.api._session(0x7112, reuse=True):
            self.assertFalse(self.session.post_write_recovery)

    def test_keep_connected_reuses_confirmed_read_and_relay_write_grants(self):
        self.api.keep_connected = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        try:
            for _ in range(3):
                self.api._read_only_session(0x7112, lambda session: 42)
            self.connect.assert_called_once()
            self.assertEqual(self.session.prepare_for_grant.call_count, 2)
            health = self.api.transport_health()
            self.assertEqual(health["sessions"], 3)
            self.assertEqual(health["tcp_connections"], 1)
            self.assertEqual(health["reused_connections"], 2)
            with self.api._session(0x7112, reuse=True, mutation=True):
                pass
            self.connect.assert_called_once()
            self.assertFalse(self.api._last_read_released)
            # Persistent save verification deliberately opens a fresh socket.
            with self.api._session(0x7112):
                pass
            self.assertEqual(self.connect.call_count, 2)
            self.assertEqual(self.ctx.__exit__.call_count, 2)
        finally:
            self.api.close()

    def test_km2_auto_after_module_packet_loss_rechecks_live_registration(self):
        self.api.fresh_grants = True
        self.api.keep_connected = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        self.activate_modules()
        self.values[M1_SPEED] = (2169, 0)
        data = {**telemetry(), **module(1)}
        cap = self.discover(data)[M1_UID]

        def ack(_address, index, wanted):
            self.assertEqual(index, 2173)
            self.values[M1_NAME] = (index, wanted)

        self.session.write_ack.side_effect = ack
        on = self.api.set_mode(data, cap, "On")
        self.assertEqual(on.value, 4)
        observations = {
            key: (endpoint, datetime.now(UTC)) for key, endpoint in data.items()
        }
        binding = parameters.identity_telemetry(telemetry(), observations, on)
        self.assertIsNotNone(binding)
        auto = self.api.set_mode(binding, on, "Auto")
        self.assertEqual(auto.value, 2)
        self.assertEqual(self.session.write_ack.call_count, 2)
        self.values["Modul1_Aktiviert"] = (191, 0)
        with self.assertRaises(parameters.VBusError):
            self.api.set_mode(binding, auto, "On")
        self.assertEqual(self.session.write_ack.call_count, 2)

    def test_km2_relay_set_auto_uses_separate_released_grants_on_one_socket(self):
        self.api.fresh_grants = True
        self.api.keep_connected = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        self.activate_modules()
        self.values[M1_SPEED] = (2169, 0)
        data = {**telemetry(), **module(1)}
        for uid, name, index in (
            (UID, NAME, 2019),
            (M1_UID, M1_NAME, 2173),
        ):
            cap = self.discover(data)[uid]
            for option, value in (("On", 4), ("Auto", 2), ("Off", 0), ("Auto", 2)):
                with self.subTest(uid=uid, option=option):
                    self.connect.reset_mock()
                    self.ctx.__exit__.reset_mock()
                    self.session.bus.return_value.__exit__.reset_mock()
                    self.session.write_ack.reset_mock()
                    self.session.read_parameter_observations.reset_mock()

                    def ack(address, actual_index, wanted, *, name=name, index=index):
                        self.assertEqual((address, actual_index), (0x7112, index))
                        self.connect.assert_not_called()
                        self.session.bus.return_value.__exit__.assert_not_called()
                        self.ctx.__exit__.assert_not_called()
                        self.values[name] = (index, wanted)

                    def observe(address, names, changeset, **kwargs):
                        if self.session.write_ack.called:
                            self.connect.assert_not_called()
                            self.ctx.__exit__.assert_not_called()
                            self.session.bus.return_value.__exit__.assert_called_once()
                        return self.observe_parameters(
                            address, names, changeset, **kwargs
                        )

                    self.session.write_ack.side_effect = ack
                    self.session.read_parameter_observations.side_effect = observe
                    cap = self.api.set_mode(data, cap, option)
                    self.assertEqual(cap.current_option, option)
                    self.assertEqual(cap.value, value)
                    self.connect.assert_not_called()
                    self.ctx.__exit__.assert_not_called()
                    self.assertEqual(
                        self.session.bus.return_value.__exit__.call_count, 2
                    )
                    self.session.write_ack.assert_called_once_with(0x7112, index, value)
                    self.session.write_verified.assert_not_called()
                    self.session.read_parameter_observations.side_effect = (
                        self.observe_parameters
                    )
            self.connect.reset_mock()
            self.session.write_ack.reset_mock()
            self.assertEqual(self.api.set_mode(data, cap, "Auto").value, 2)
            self.connect.assert_not_called()
            self.session.write_ack.assert_not_called()

    def test_fresh_relay_readback_failure_never_replays_write(self):
        self.api.fresh_grants = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        cap = self.discover()[UID]
        self.connect.reset_mock()
        self.ctx.__exit__.reset_mock()
        # The write ACK alone cannot establish the requested mode.
        with self.assertRaisesRegex(parameters.VBusError, "readback differs"):
            self.api.set_mode(telemetry(), cap, "On")
        self.connect.assert_not_called()
        self.ctx.__exit__.assert_called_once()
        self.session.write_ack.assert_called_once_with(0x7112, 2019, 4)
        self.session.write_verified.assert_not_called()

    def test_fresh_relay_unconfirmed_release_prevents_readback(self):
        self.api.fresh_grants = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        cap = self.discover()[UID]
        self.connect.reset_mock()
        self.ctx.__exit__.reset_mock()
        self.session.bus.reset_mock()
        self.session.bus.return_value.__exit__.side_effect = (
            parameters.VBusTransientError("VBus release not confirmed", "release")
        )
        with self.assertRaisesRegex(parameters.VBusError, "release not confirmed"):
            self.api.set_mode(telemetry(), cap, "On")
        self.connect.assert_not_called()
        self.ctx.__exit__.assert_called_once()
        self.session.bus.assert_called_once()
        self.session.write_ack.assert_called_once_with(0x7112, 2019, 4)

    def test_keep_connected_repeated_relay_set_and_auto(self):
        self.api.keep_connected = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        try:
            cap = self.discover()[UID]
            for _ in range(10):
                self.session.write_verified.return_value = 4
                cap = self.api.set_mode(telemetry(), cap, "On")
                self.assertEqual(cap.current_option, "On")
                self.values[NAME] = (2019, 4)
                self.session.write_verified.return_value = 2
                cap = self.api.set_mode(telemetry(), cap, "Auto")
                self.assertEqual(cap.current_option, "Auto")
                self.values[NAME] = (2019, 2)
            self.connect.assert_called_once()
            self.assertEqual(self.session.write_verified.call_count, 20)
        finally:
            self.api.close()

    def test_em1_immediate_on_auto_reuses_confirmed_grants(self):
        self.api.keep_connected = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        self.activate_modules()
        self.values[M1_SPEED] = (2169, 0)
        data = {**telemetry(), **module(1)}
        try:
            cap = self.discover(data)[M1_UID]
            self.assertEqual(cap.options, ("Auto", "Off", "On"))
            for _ in range(10):
                for option, value in (("On", 4), ("Auto", 2), ("Off", 0), ("Auto", 2)):
                    self.session.write_verified.return_value = value
                    cap = self.api.set_mode(data, cap, option)
                    self.values[M1_NAME] = (2173, value)
                    self.assertEqual(cap.current_option, option)
            self.connect.assert_called_once()
            self.assertEqual(self.session.write_verified.call_count, 40)
        finally:
            self.api.close()

    def test_keep_connected_retains_healthy_idle_socket_and_recovers_stale_socket(self):
        self.api.keep_connected = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        try:
            self.api._read_only_session(0x7112, lambda session: 42)
            with patch.object(parameters, "monotonic", return_value=111.0):
                self.api._read_only_session(0x7112, lambda session: 42)
            self.connect.assert_called_once()
            self.ctx.__exit__.assert_not_called()
            self.session.prepare_for_grant.side_effect = parameters.VBusTransientError(
                "VBus connection closed", "receive"
            )
            self.api._read_only_session(0x7112, lambda session: 42)
            self.assertEqual(self.connect.call_count, 2)
            self.ctx.__exit__.assert_called_once()
        finally:
            self.api.close()
        self.assertEqual(self.ctx.__exit__.call_count, 2)
        self.assertIsNone(self.api._connection_session)

    def test_keep_connected_closes_on_unconfirmed_release(self):
        self.api.keep_connected = True
        self.session.release_failed = False
        self.session.release_confirmation = "controller_live_packet"
        try:
            self.api._read_only_session(0x7112, lambda session: 42)
            self.session.bus.return_value.__exit__.side_effect = (
                parameters.VBusTransientError("VBus release not confirmed", "release")
            )
            with self.assertRaises(parameters.VBusTransientError):
                self.api._read_only_session(0x7112, lambda session: 43)
            self.assertIsNone(self.api._connection_session)
            self.ctx.__exit__.assert_called_once()
            self.session.bus.return_value.__exit__.side_effect = None
            self.api._read_only_session(0x7112, lambda session: 44)
            self.assertEqual(self.connect.call_count, 2)
        finally:
            self.api.close()

    def test_session_gap_applies_to_reads_and_writes(self):
        cap = self.discover()[UID]
        self.sleep.assert_not_called()
        self.api.set_mode(telemetry(), cap, "Auto")
        self.sleep.assert_called_once_with(parameters.SESSION_GAP_SECONDS)

    def test_session_gap_applies_after_failed_session(self):
        self.ctx.__enter__.side_effect = parameters.VBusError("connection failed")
        with self.assertRaises(parameters.VBusError):
            self.discover()
        self.ctx.__enter__.side_effect = None
        self.discover()
        self.sleep.assert_called_once_with(parameters.SESSION_GAP_SECONDS)

    def test_transport_session_timing_is_visible_without_another_session(self):
        before = self.api.transport_health()
        with self.api._session(0x7112) as session:
            self.assertIs(session, self.session)
            active = self.api.transport_health()
            self.assertIsNotNone(active["active_session_started_at"])
            self.assertEqual(active["sessions"], before["sessions"])
        finished = self.api.transport_health()
        self.assertIsNone(finished["active_session_started_at"])
        self.assertEqual(
            finished["last_session_started_at"], active["active_session_started_at"]
        )
        self.assertIsNotNone(finished["last_session_finished_at"])
        self.assertEqual(finished["sessions"], before["sessions"] + 1)
        self.assertIsNone(before["active_session_started_at"])

    def test_measured_timing_preserves_existing_cooldown_and_rejects_fault(self):
        profile = {"gap": 1.8, "idle": 3, "report": "verified"}
        self.api.configure_timing(profile)
        self.assertEqual(self.api.timing()["background_gap_seconds"], 1.8)
        with self.api._session(0x7112):
            pass
        self.assertAlmostEqual(self.api.cooldown_remaining(), 1.8)
        self.api.configure_timing(None)
        self.assertAlmostEqual(self.api.cooldown_remaining(), 1.8)
        self.api.configure_timing(profile)
        self.ctx.__enter__.side_effect = parameters.VBusTransientError(
            "VBus bus acquisition failed", "acquire"
        )
        with (
            self.assertRaises(parameters.VBusTransientError),
            self.api._session(0x7112),
        ):
            pass
        self.assertEqual(self.api.timing()["rejected_report"], "verified")
        self.assertIsNone(self.api.timing()["background_gap_seconds"])
        self.assertEqual(self.api.timing()["cooldown_seconds"], 2)
        self.api.configure_timing(profile)
        self.assertIsNone(self.api.timing()["background_gap_seconds"])
        self.api.configure_timing({**profile, "report": "new-verified"})
        self.assertEqual(self.api.timing()["background_gap_seconds"], 1.8)
        self.assertEqual(self.api.timing()["cooldown_seconds"], 2)

    def test_measured_timing_and_user_load_cap_preserve_transport_safety(self):
        owner = parameters.RelayParameters(
            "gateway", "password", keep_connected=True, maximum_load=50
        )
        owner.configure_timing(
            {"report": "verified", "gap": 0, "idle": 2, "load_fraction": 0.8}
        )
        timing = owner.timing()
        self.assertEqual(timing["cooldown_seconds"], 0)
        self.assertEqual(timing["background_gap_seconds"], 0)
        self.assertIsNone(timing["idle_seconds"])
        self.assertEqual(timing["verified_reuse_window_seconds"], 2)
        self.assertEqual(timing["connection_retention"], "until_fault_or_unload")
        self.assertEqual(timing["communication_load"]["target_percent"], 50)
        self.assertEqual(timing["communication_load"]["benchmark_percent"], 80)
        owner._failure_streak = 3
        self.assertEqual(owner.timing()["cooldown_seconds"], 10)
        owner.configure_timing(None)
        self.assertIsNone(owner.timing()["background_gap_seconds"])
        self.assertEqual(owner.timing()["communication_load"]["target_percent"], 50)
        owner._failure_streak = 0
        self.assertEqual(owner.timing()["cooldown_seconds"], 1.5)
        self.assertIsNone(owner.timing()["idle_seconds"])

    def test_scalar_occupancy_does_not_limit_larger_automatic_grants(self):
        profile = {"report": "verified", "gap": 0, "idle": 2, "load_fraction": 0.0226}
        owner = parameters.RelayParameters("gateway", "password")
        owner.configure_timing(profile)
        with patch.object(parameters, "monotonic", return_value=100):
            owner._load_started = 0
            owner._load_observation = (((90, 91.345),), 0.03)
            load = owner.communication_load()
            self.assertEqual(load["benchmark_percent"], 2.26)
            self.assertIsNone(load["target_percent"])
            self.assertEqual(owner.load_wait(), 0)
            self.assertEqual(owner.timing()["background_gap_seconds"], 0)

            limited = parameters.RelayParameters("gateway", "password", maximum_load=10)
            limited.configure_timing(profile)
            limited._load_observation = (((90, 91.345),), 0.03)
            self.assertEqual(limited.communication_load()["target_percent"], 10)
            self.assertEqual(limited.load_wait(), 0)
            limited._load_observation = (((90, 96),), 1)
            self.assertGreater(limited.load_wait(), 0)
            limited.configure_timing(None)
            self.assertGreater(limited.load_wait(), 0)

    def test_transport_phase_totals_preserve_previous_snapshot(self):
        self.api._record_session(None, None, 1.25, 0.25, 0.5)
        previous = self.api.transport_health()
        self.api._record_session(None, None, 2.5, 0.75, 1.0)
        phases = self.api.transport_health()["phase_timings"]
        self.assertEqual(phases["session"]["total_seconds"], 3.75)
        self.assertEqual(phases["connect_and_auth"]["total_seconds"], 1.0)
        self.assertEqual(phases["cooldown_wait"]["total_seconds"], 1.5)
        self.assertEqual(phases["session"]["count"], 2)
        self.assertEqual(previous["phase_timings"]["session"]["total_seconds"], 1.25)

    def test_adaptive_transport_cooldown_and_health(self):
        failure = parameters.VBusTransientError(
            "VBus bus acquisition failed", "acquire"
        )
        self.ctx.__enter__.side_effect = failure
        for _ in range(2):
            with self.assertRaises(parameters.VBusTransientError):
                self.discover()
        self.assertEqual(
            self.api.transport_health()["failure_counts"], {"bus_acquisition": 2}
        )
        self.assertEqual(self.api.transport_health()["cooldown_seconds"], 5)
        self.ctx.__enter__.side_effect = None
        self.discover()
        self.assertEqual(self.api.transport_health()["cooldown_seconds"], 1.5)
        self.assertEqual(self.api.transport_health()["successful_sessions"], 1)

    def test_profile_specific_unresolved_presence_uses_positive_live_evidence(self):
        self.activate_modules()
        self.session.read.return_value = 0x2734DABC
        del self.values["Modul1_Vorhanden"]
        data = {**telemetry(), **module(1)}
        cap = self.discover(data)[M1_UID]
        self.assertEqual(cap.registration_source, "activation_and_observed_module")
        self.session.write_verified.return_value = 3
        self.assertEqual(self.api.set_mode(data, cap, "Max").value, 3)
        self.session.write_verified.assert_called_once_with(0x7112, 2173, 3, 0x2734DABC)
        self.session.write_verified.reset_mock()
        self.values["Modul1_Vorhanden"] = (193, 0)
        self.assertNotIn(M1_UID, self.discover(data))
        with self.assertRaises(parameters.VBusError):
            self.api.set_mode(data, cap, "Off")
        del self.values["Modul1_Vorhanden"]
        self.values["Modul1_Aktiviert"] = (191, 0)
        self.assertNotIn(M1_UID, self.discover(data))
        self.values["Modul1_Aktiviert"] = (191, 1)
        self.assertNotIn(M1_UID, self.discover(telemetry()))
        with self.assertRaises(parameters.VBusError):
            self.api.set_mode(telemetry(), cap, "Off")
        self.session.write_verified.assert_not_called()

    def test_module_flag_evidence_preserves_controller_controls(self):
        self.activate_modules()
        del self.values["Modul1_Vorhanden"]
        data = {**telemetry(), **module(1)}
        result = self.api.discover(data)
        self.assertEqual(set(result.capabilities), {UID})
        self.assertEqual(result.group_status["M1"], "registration_unknown")
        flags = result.module_flags["M1"]
        self.assertEqual(flags["Modul1_Aktiviert"].value, 1)
        self.assertEqual(flags["Modul1_Vorhanden"].status, "not_resolved")
        self.values["Modul1_Vorhanden"] = (193, 3)
        result = self.api.discover(data)
        self.assertEqual(
            result.module_flags["M1"]["Modul1_Vorhanden"].status, "invalid_value"
        )
        self.values["Modul1_Vorhanden"] = (192, 1)
        result = self.api.discover(data)
        self.assertEqual(
            result.module_flags["M1"]["Modul1_Vorhanden"].status, "layout_mismatch"
        )
        self.assertEqual(set(result.capabilities), {UID})
        self.session.write_verified.assert_not_called()


class ConfigurationChangeTests(unittest.TestCase):
    def test_exact_original_and_previous_context_survive_json_roundtrip(self):
        setting = parameters_configuration.Setting(
            "Example", 100, "Example", "switch", True
        )
        identity = parameters.DeviceIdentity(0, 0x7112, "controller", "gateway")
        original = parameters_configuration.ConfigurationCapability(
            setting, identity, identity, 123, 0
        )
        current = replace(original, raw=1)
        observe = parameters_configuration.change_observation
        view = parameters_configuration.configuration_change_view
        record = {
            "original": observe(original),
            "previous": observe(original),
            "confirmed": observe(current),
            "pending": False,
        }
        record = json.loads(json.dumps(record))
        result = view(record, current)
        self.assertTrue(result["restore"])
        self.assertTrue(result["undo"])
        self.assertEqual(result["original"], False)
        self.assertEqual(result["current"], True)
        self.assertEqual(result["status"], "change_confirmed")
        self.assertEqual(view(record, None)["status"], "change_unavailable")
        self.assertIsNone(view(record, None)["token"])
        incompatible = view(record, replace(current, changeset=124))
        self.assertEqual(incompatible["status"], "change_incompatible")
        self.assertFalse(incompatible["restore"])
        self.assertFalse(incompatible["undo"])
        record["pending"] = True
        self.assertEqual(view(record, current)["status"], "change_uncertain")
        self.assertTrue(view(record, current)["restore"])
        self.assertNotEqual(view(record, current)["token"], result["token"])


class WeeklyReviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_review_is_checked_inside_existing_coordinator_lock(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        tree = ast.parse(path.read_text(encoding="utf-8"))
        method = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "_async_set_configuration"
        )
        # Exercise the real guard with a controlled stop at the native I/O boundary.
        namespace = {
            "HomeAssistantError": ValueError,
            "VBusError": parameters.VBusError,
            "encode_action": Mock(side_effect=RuntimeError("reached native I/O")),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        cap = SimpleNamespace(
            unique_id="week",
            setting=SimpleNamespace(weekly_slot=1),
            value="08:00-10:00",
            weekly_review_token="owners",
        )
        coordinator = SimpleNamespace(
            _lock=asyncio.Lock(),
            closing=False,
            last_update_success=True,
            telemetry=SimpleNamespace(last_update_success=True),
            data=SimpleNamespace(
                configuration={"week": cap},
                known_settings={"week": cap},
                command_binding=lambda uid: cap if uid == "week" else None,
            ),
            _async_post_write_recovery=AsyncMock(),
        )
        review = parameters_configuration.WeeklyReview("week", "08:00-10:00", "owners")
        async with coordinator._lock:
            task = asyncio.create_task(
                namespace["_async_set_configuration"](
                    coordinator, "week", "09:00-10:00", review=review
                )
            )
            await asyncio.sleep(0)
            cap.value = "07:00-10:00"
        with self.assertRaisesRegex(ValueError, "review again"):
            await task
        namespace["encode_action"].assert_not_called()

    def test_review_rejects_changed_ownership_and_accepts_same_context(self):
        review = parameters_configuration.WeeklyReview("week", "", "owners")
        cap = SimpleNamespace(
            unique_id="week",
            setting=SimpleNamespace(weekly_slot=1),
            value="",
            weekly_review_token="owners",
        )
        review.validate(cap)
        cap.weekly_review_token = "different"
        with self.assertRaisesRegex(ValueError, "review again"):
            review.validate(cap)


class ActionCompletionTests(unittest.IsolatedAsyncioTestCase):
    async def test_protocol_run_retains_evidence_for_reconnected_owner(self):
        from uuid import uuid4

        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "start_protocol_test",
            "protocol_test_status",
            "protocol_test_evidence",
            "stop_protocol_test",
        }
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef) and node.name in names
        ]
        namespace = {
            "asyncio": asyncio,
            "datetime": datetime,
            "UTC": UTC,
            "Event": Event,
            "uuid4": uuid4,
            "HomeAssistantError": ValueError,
            "VBusError": parameters.VBusError,
            "_LOGGER": Mock(),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        owner = type("Owner", (), {name: namespace[name] for name in names})()
        owner._check_open = Mock()
        owner.hass = SimpleNamespace(
            async_create_task=lambda coro, **kwargs: asyncio.create_task(coro)
        )
        owner._protocol_test_stop = owner._protocol_test_task = None
        owner._protocol_test_user = owner._protocol_test_result = None
        owner._protocol_test_run_id = owner._protocol_test_guard = None
        guard = Mock()
        entered, release = asyncio.Event(), asyncio.Event()
        trace = {"active": {"frames": [{"direction": "rx", "hex": "aaff"}]}}
        passive = {"frames": [{"direction": "rx", "hex": "aa00"}]}

        async def operation(check, *, stop):
            check()
            entered.set()
            await release.wait()
            self.assertTrue(stop.is_set())
            return {"status": "stopped", "steps": [trace], "passive_final": passive}

        accepted = owner.start_protocol_test("owner", guard, operation)
        self.assertEqual(accepted["status"], "running")
        run_id = accepted["run_id"]
        await asyncio.wait_for(entered.wait(), 1)
        self.assertEqual(owner.protocol_test_status("other"), {"status": "busy"})
        with self.assertRaises(ValueError):
            owner.start_protocol_test("owner", guard, operation)
        with self.assertRaises(ValueError):
            owner.protocol_test_evidence("owner", run_id, 0)
        self.assertTrue(owner.stop_protocol_test())
        task = owner._protocol_test_task
        release.set()
        await asyncio.wait_for(task, 1)
        status = owner.protocol_test_status("owner")
        self.assertEqual(status["run_id"], run_id)
        self.assertEqual(status["status"], "stopped")
        self.assertEqual(status["step_count"], 1)
        self.assertNotIn("steps", status["result"])
        self.assertEqual(owner.protocol_test_evidence("owner", run_id, 0), trace)
        self.assertEqual(owner.protocol_test_evidence("owner", run_id, -1), passive)
        self.assertEqual(owner.protocol_test_status("other"), {"status": "idle"})
        with self.assertRaises(ValueError):
            owner.protocol_test_evidence("other", run_id, 0)
        with self.assertRaises(ValueError):
            owner.protocol_test_evidence("owner", "old-run", 0)
        guard.side_effect = ValueError("permission revoked")
        with self.assertRaises(ValueError):
            owner.protocol_test_status("owner")

    async def test_retiring_owner_rejects_new_and_queued_actions(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {"_async_set_mode", "_async_set_configuration"}
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef) and node.name in names
        ]
        namespace = {"HomeAssistantError": ValueError}
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        for name in sorted(names):
            with self.subTest(method=name):
                action = namespace[name]
                owner = SimpleNamespace(
                    closing=False,
                    _lock=asyncio.Lock(),
                    telemetry=Mock(),
                )
                async with owner._lock:
                    queued = asyncio.create_task(action(owner, "uid", True))
                    await asyncio.sleep(0)
                    self.assertFalse(queued.done())
                    owner.closing = True
                    with self.assertRaisesRegex(ValueError, "unavailable"):
                        await asyncio.wait_for(action(owner, "uid", True), 1)
                with self.assertRaisesRegex(ValueError, "unavailable"):
                    await queued
                owner.telemetry.assert_not_called()

    async def test_configuration_readback_has_one_commit_boundary(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "async_set_configuration",
            "_async_set_configuration",
            "_async_mutation_job",
            "_async_action_failed",
            "_publish_verified_action",
            "_invalidate_uncertain_control",
            "_parameter_grant_failed",
        }
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in names
        ]
        identity = parameters.DeviceIdentity(0, 0x7112, "controller", "gateway")
        setting = parameters_configuration.Setting(
            "Example", 100, "Example", "switch", True
        )
        capability = parameters_configuration.ConfigurationCapability(
            setting, identity, identity, 123, 0
        )
        confirmed = replace(capability, raw=1)
        sibling = replace(
            capability, setting=replace(setting, name="Sibling", index=101)
        )
        uid = capability.unique_id
        snapshot = parameters.RelayDiscovery(
            None,
            {},
            {},
            controller=identity,
            changeset=123,
            configuration={uid: capability, sibling.unique_id: sibling},
            observed_at=datetime.now(UTC),
        )
        for success, observed, current, streak, cancelled in (
            (True, confirmed, True, 0, False),
            (False, confirmed, True, 0, False),
            (False, confirmed, False, 0, False),
            (False, None, True, 0, False),
            (False, None, True, 1, False),
            (False, None, True, 0, True),
        ):
            with self.subTest(
                success=success, current=current, streak=streak, cancelled=cancelled
            ):
                error = parameters.ConfigurationWriteUncertain(
                    "partial" if observed else "unavailable", observed
                )
                error.__cause__ = parameters.VBusTransientError("Lost ack", "response")
                if not observed and not streak:
                    error.__cause__ = parameters.VBusError("Local rejection")
                run = AsyncMock(
                    return_value=confirmed,
                    side_effect=(
                        asyncio.CancelledError()
                        if cancelled
                        else None
                        if success
                        else error
                    ),
                )
                namespace = {
                    "asyncio": asyncio,
                    "HomeAssistantError": ValueError,
                    "VBusError": parameters.VBusError,
                    "VBusTransientError": parameters.VBusTransientError,
                    "ConfigurationWriteUncertain": parameters.ConfigurationWriteUncertain,
                    "ConfigurationConstraintRejected": parameters.ConfigurationConstraintRejected,
                    "encode_action": parameters.encode_action,
                    "run_parameter_job": run,
                    "ERROR_CODES": parameters.ERROR_CODES,
                    "find_profile": Mock(
                        return_value=(None, identity if current else None)
                    ),
                }
                exec(  # noqa: S102
                    compile(
                        ast.Module(body=methods, type_ignores=[]), str(path), "exec"
                    ),
                    namespace,
                )
                live = telemetry()
                coordinator = SimpleNamespace(
                    _lock=asyncio.Lock(),
                    closing=False,
                    last_update_success=True,
                    data=snapshot,
                    runtime=SimpleNamespace(closing=False, configuration_changes={}),
                    telemetry=SimpleNamespace(
                        last_update_success=True,
                        data=live,
                        observed_inventory={},
                        async_action_telemetry=AsyncMock(return_value=live),
                        has_action_identity=Mock(return_value=current),
                        post_write_packet_baseline=Mock(return_value={}),
                    ),
                    api=SimpleNamespace(
                        set_configuration=Mock(),
                        parameter_transport_health=Mock(
                            return_value={"consecutive_transport_failures": streak}
                        ),
                    ),
                    hass=object(),
                    _configuration_catalog=Mock(return_value=None),
                    _async_save_change=AsyncMock(),
                    _async_post_write_recovery=AsyncMock(),
                    _publish_action=Mock(),
                    _async_confirm_action_dependencies=AsyncMock(),
                    _pending_names=set(),
                    _pending_weekly_owners=set(),
                    _prioritize_control_recovery=Mock(),
                    _request_control_recovery=Mock(),
                    async_set_update_error=Mock(),
                    async_update_listeners=Mock(),
                    async_refresh=AsyncMock(),
                )
                for name in names - {"_parameter_grant_failed"}:
                    setattr(
                        coordinator,
                        name,
                        types.MethodType(namespace[name], coordinator),
                    )
                if success:
                    await coordinator.async_set_configuration(uid, True)
                elif cancelled:
                    with self.assertRaises(asyncio.CancelledError):
                        await coordinator.async_set_configuration(uid, True)
                else:
                    with self.assertRaisesRegex(ValueError, str(error)):
                        await coordinator.async_set_configuration(uid, True)
                run.assert_awaited_once()
                coordinator.telemetry.async_action_telemetry.assert_awaited_once_with(
                    capability
                )
                coordinator._async_save_change.assert_not_called()
                if observed and current:
                    coordinator._publish_action.assert_called_once()
                    published = coordinator._publish_action.call_args.args[0]
                    self.assertEqual(published.configuration[uid], confirmed)
                    self.assertEqual(
                        published.configuration[sibling.unique_id], sibling
                    )
                    coordinator.async_set_update_error.assert_not_called()
                    coordinator._async_confirm_action_dependencies.assert_awaited_once()
                elif current:
                    coordinator._publish_action.assert_called_once()
                    published = coordinator._publish_action.call_args.args[0]
                    self.assertNotIn(uid, published.configuration)
                    self.assertEqual(
                        published.configuration[sibling.unique_id], sibling
                    )
                    self.assertEqual(
                        published.last_observation(sibling.unique_id),
                        snapshot.last_observation(sibling.unique_id),
                    )
                    self.assertEqual(published.last_observation(uid)[0], capability)
                    coordinator.async_set_update_error.assert_not_called()
                    coordinator._async_confirm_action_dependencies.assert_not_called()
                else:
                    coordinator._publish_action.assert_not_called()
                    coordinator.async_set_update_error.assert_called_once_with(error)
                    coordinator._async_confirm_action_dependencies.assert_not_called()
                coordinator.async_refresh.assert_not_awaited()
                coordinator._prioritize_control_recovery.assert_not_called()
                if not observed:
                    coordinator._request_control_recovery.assert_called_once_with(
                        scoped=True
                    )
                elif not current:
                    coordinator._request_control_recovery.assert_called_once_with()
                else:
                    coordinator._request_control_recovery.assert_not_called()
                self.assertEqual(
                    coordinator._pending_names,
                    {"Example"} if not observed or not current else set(),
                )
                if not current:
                    # Same canonical property/UID, retained readback only.
                    self.assertEqual(
                        coordinator.data.last_observation(uid)[0], confirmed
                    )
                    coordinator.async_update_listeners.assert_called_once()
                else:
                    coordinator.async_update_listeners.assert_not_called()

    async def test_shared_mutation_gate_requires_actual_released_write(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "_async_mutation_job"
        )
        for requests, success, release in (
            (1, True, "controller_offer"),
            (1, True, "controller_live_packet"),
            (0, True, "controller_offer"),
            (1, False, "controller_offer"),
            (1, True, None),
        ):
            with self.subTest(requests=requests, success=success, release=release):
                capability = object()
                result = object()
                job = AsyncMock(return_value=result)
                namespace = {"run_parameter_job": job, "datetime": datetime}
                exec(  # noqa: S102
                    compile(
                        ast.Module(body=[method], type_ignores=[]), str(path), "exec"
                    ),
                    namespace,
                )
                stamp = datetime.now(UTC)
                owner = SimpleNamespace(
                    api=SimpleNamespace(
                        parameter_transport_health=Mock(
                            side_effect=[
                                {"sessions": 1},
                                {
                                    "sessions": 2,
                                    "recent_sessions": (
                                        {
                                            "mutation_requests": requests,
                                            "success": success,
                                            "release_confirmation": release,
                                            "finished_at": stamp.isoformat(),
                                        },
                                    ),
                                },
                            ]
                        )
                    ),
                    telemetry=SimpleNamespace(
                        post_write_packet_baseline=Mock(
                            side_effect=[
                                {"source": {"packet": 1}},
                                {"source": {"packet": 2}},
                            ]
                        )
                    ),
                    hass=object(),
                    _post_write=None,
                    post_write_status=None,
                )
                operation = Mock()
                actual = await namespace["_async_mutation_job"](
                    owner, capability, operation, "value"
                )
                self.assertIs(actual, result)
                job.assert_awaited_once_with(owner.hass, operation, "value")
                if requests and success and release:
                    self.assertEqual(
                        owner._post_write,
                        (capability, {"source": {"packet": 2}}, stamp),
                    )
                    self.assertEqual(
                        owner.post_write_status["status"], "waiting_for_renewal"
                    )
                else:
                    self.assertIsNone(owner._post_write)

    async def test_auto_reset_ignores_prior_renewal_and_completes_dependencies(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "_async_set_mode"
        )
        identity = parameters.DeviceIdentity(0, 0x7112, "controller", "gateway")
        group = parameters.PROFILES[0].groups[1]
        device = parameters.DeviceIdentity(0, group.address, "EM1", "gateway")
        prior = parameters.RelayCapability(
            group,
            1,
            group.indices[0],
            123,
            identity,
            device,
            False,
            4,
            "activation_and_observed_module",
        )
        verified = replace(prior, value=2)
        uid = prior.unique_id
        owner = SimpleNamespace(
            _lock=asyncio.Lock(),
            closing=False,
            last_update_success=True,
            data=SimpleNamespace(
                capabilities={uid: verified},
                affected_configuration=Mock(return_value=({"dependent"}, set(), set())),
                property_reasons={},
            ),
            runtime=SimpleNamespace(closing=False),
            telemetry=SimpleNamespace(
                last_update_success=True,
                async_action_telemetry=AsyncMock(return_value=telemetry()),
            ),
            api=SimpleNamespace(set_relay_mode=Mock()),
            hass=SimpleNamespace(async_create_task=Mock()),
            _pending_names=set(),
            _pending_weekly_owners=set(),
            _publish_verified_action=Mock(),
            _async_confirm_action_dependencies=AsyncMock(),
        )

        owner.data.known_relays = owner.data.capabilities
        owner.data.command_binding = owner.data.capabilities.get

        def publish(uid, capability, *_args, **_kwargs):
            owner.data.capabilities[uid] = capability

        owner._publish_verified_action.side_effect = publish

        async def confirm(names, owners):
            self.assertTrue(owner._lock.locked())
            self.assertEqual(names, {"dependent"})
            self.assertEqual(owners, set())
            owner._publish_verified_action.assert_called_with(
                uid, verified, {"dependent"}, owners=set()
            )

        owner._async_confirm_action_dependencies.side_effect = confirm
        job = AsyncMock(side_effect=[prior, verified])
        owner._async_mutation_job = job
        owner._async_post_write_recovery = AsyncMock(
            side_effect=AssertionError("Prior write must not gate a command")
        )
        namespace = {"run_parameter_job": job}
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        await namespace["_async_set_mode"](owner, uid, "On")
        self.assertEqual(owner._pending_names, {"dependent"})
        owner._async_confirm_action_dependencies.assert_not_awaited()
        owner.hass.async_create_task.assert_not_called()

        await namespace["_async_set_mode"](owner, uid, "Auto")
        self.assertEqual(owner.telemetry.async_action_telemetry.await_count, 2)
        owner.telemetry.async_action_telemetry.assert_awaited_with(prior)
        owner._async_confirm_action_dependencies.assert_awaited_once()
        self.assertEqual(job.await_count, 2)
        owner._async_post_write_recovery.assert_not_awaited()
        owner.hass.async_create_task.assert_not_called()

    async def test_relay_readback_uses_same_current_owner_boundary(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "_async_set_mode",
            "_publish_verified_action",
            "_invalidate_uncertain_control",
        }
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in names
        ]
        identity = parameters.DeviceIdentity(0, 0x7112, "controller", "gateway")
        capability = parameters.RelayCapability(
            parameters.PROFILES[0].groups[0], 4, 2019, 123, identity, identity, False, 2
        )
        group = parameters.PROFILES[0].groups[1]
        module_identity = parameters.DeviceIdentity(0, group.address, "EM1", "gateway")
        module_relay = parameters.RelayCapability(
            group,
            1,
            group.indices[0],
            123,
            identity,
            module_identity,
            False,
            2,
            "activation_and_observed_module",
        )
        controller_relay = capability
        for fault in (
            None,
            "identity",
            "closing",
            "layout",
            "telemetry",
            "preflight",
            "cancel",
            "transport",
            "refused",
            "module",
        ):
            with self.subTest(fault=fault):
                capability = module_relay if fault == "module" else controller_relay
                sibling = controller_relay if fault == "module" else module_relay
                verified = replace(capability, value=4)
                uid = capability.unique_id
                snapshot = parameters.RelayDiscovery(
                    None,
                    {uid: capability, sibling.unique_id: sibling},
                    {},
                    controller=identity,
                    changeset=123,
                    observed_at=datetime.now(UTC),
                )
                live = telemetry()
                owner = SimpleNamespace(
                    _lock=asyncio.Lock(),
                    closing=False,
                    last_update_success=True,
                    data=snapshot,
                    runtime=SimpleNamespace(closing=False),
                    telemetry=SimpleNamespace(
                        last_update_success=True,
                        data=live,
                        observed_inventory={},
                        async_action_telemetry=AsyncMock(return_value=live),
                        has_action_identity=Mock(return_value=True),
                    ),
                    api=SimpleNamespace(set_relay_mode=Mock()),
                    hass=object(),
                    _publish_action=Mock(),
                    async_set_update_error=Mock(),
                    async_update_listeners=Mock(),
                    _pending_names=set(),
                    _pending_weekly_owners=set(),
                    _pending_relay_recovery=set(),
                    _request_control_recovery=Mock(),
                )
                if fault == "preflight":
                    owner.telemetry.async_action_telemetry.side_effect = ValueError(
                        "Controller telemetry is unavailable"
                    )

                async def run(
                    *_, fault=fault, owner=owner, snapshot=snapshot, verified=verified
                ):
                    if fault in ("identity", "module"):
                        owner.telemetry.has_action_identity.return_value = False
                    elif fault == "closing":
                        owner.runtime.closing = True
                    elif fault == "layout":
                        owner.data = replace(snapshot, changeset=124)
                    elif fault == "telemetry":
                        owner.telemetry.last_update_success = False
                        owner.telemetry.has_action_identity.return_value = False
                    elif fault == "cancel":
                        raise asyncio.CancelledError
                    elif fault == "transport":
                        raise parameters.VBusTransientError(
                            "VBus release not confirmed", "release"
                        )
                    elif fault == "refused":
                        raise parameters.VBusError("Controller refused parameter read")
                    return verified

                job = AsyncMock(side_effect=run)
                owner._async_mutation_job = job
                owner._async_post_write_recovery = AsyncMock()
                namespace = {
                    "asyncio": asyncio,
                    "HomeAssistantError": ValueError,
                    "VBusError": parameters.VBusError,
                    "VBusTransientError": parameters.VBusTransientError,
                    "ERROR_CODES": parameters.ERROR_CODES,
                    "find_profile": Mock(
                        return_value=(None, None if fault == "identity" else identity)
                    ),
                    "find_device": Mock(return_value=identity),
                    "run_parameter_job": job,
                }
                exec(  # noqa: S102
                    compile(
                        ast.Module(body=methods, type_ignores=[]), str(path), "exec"
                    ),
                    namespace,
                )
                for name in names:
                    setattr(owner, name, types.MethodType(namespace[name], owner))
                if fault is None:
                    await owner._async_set_mode(uid, "On")
                    owner._publish_action.assert_called_once()
                    published = owner._publish_action.call_args.args[0]
                    self.assertEqual(published.capabilities[uid], verified)
                    owner.async_set_update_error.assert_not_called()
                elif fault == "preflight":
                    with self.assertRaisesRegex(ValueError, "telemetry is unavailable"):
                        await owner._async_set_mode(uid, "On")
                    owner._publish_action.assert_not_called()
                    owner.async_set_update_error.assert_not_called()
                    self.assertEqual(owner._pending_relay_recovery, {uid})
                    owner._request_control_recovery.assert_called_once_with(scoped=True)
                    job.assert_not_awaited()
                    continue
                elif fault in ("cancel", "transport", "refused", "module"):
                    expected = (
                        asyncio.CancelledError
                        if fault == "cancel"
                        else ValueError
                        if fault == "module"
                        else parameters.VBusError
                    )
                    with self.assertRaises(expected):
                        await owner._async_set_mode(uid, "On")
                    owner._publish_action.assert_called_once()
                    published = owner._publish_action.call_args.args[0]
                    self.assertNotIn(uid, published.capabilities)
                    self.assertEqual(
                        published.last_observation(uid)[0],
                        verified if fault == "module" else capability,
                    )
                    self.assertEqual(published.capabilities[sibling.unique_id], sibling)
                    self.assertEqual(
                        published.last_observation(sibling.unique_id),
                        snapshot.last_observation(sibling.unique_id),
                    )
                    owner.async_set_update_error.assert_not_called()
                    self.assertEqual(owner._pending_relay_recovery, {uid})
                    owner._request_control_recovery.assert_called_once_with(scoped=True)
                else:
                    with self.assertRaisesRegex(
                        ValueError, "identity no longer current"
                    ):
                        await owner._async_set_mode(uid, "On")
                    owner._publish_action.assert_not_called()
                    owner.async_set_update_error.assert_called_once()
                    if fault in ("identity", "telemetry"):
                        self.assertEqual(owner.data.last_observation(uid)[0], verified)
                        self.assertEqual(owner._pending_relay_recovery, {uid})
                        owner._request_control_recovery.assert_called_once()
                    else:
                        self.assertFalse(owner._pending_relay_recovery)
                        owner._request_control_recovery.assert_not_called()
                job.assert_awaited_once()

    async def test_verified_mutation_reports_failed_dependency_read(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "_async_confirm_action_dependencies"
        )
        identity = object()
        snapshot = SimpleNamespace(controller=identity, changeset=123)
        refresh = AsyncMock(side_effect=parameters.VBusError("read failed"))
        observed = Mock(return_value=(None, identity))
        namespace = {
            "asyncio": asyncio,
            "HomeAssistantError": ValueError,
            "VBusError": parameters.VBusError,
            "VBusTransientError": parameters.VBusTransientError,
            "ERROR_CODES": parameters.ERROR_CODES,
            "RefreshScope": parameters.RefreshScope,
            "find_profile": observed,
            "refresh_relay_modes": refresh,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        for fault in (
            "same",
            "missing",
            "http_lost",
            "replacement",
            "transient",
            "refused",
            "cancelled",
        ):
            with self.subTest(fault=fault):
                current = identity
                if fault == "missing":
                    current = None
                elif fault == "replacement":
                    current = object()
                observed.return_value = (None, current)
                refresh.reset_mock()
                refresh.side_effect = (
                    parameters.VBusTransientError("read failed", "read")
                    if fault == "transient"
                    else parameters.VBusError("read failed")
                )
                if fault == "refused":
                    refresh.side_effect = parameters.VBusError(
                        "Controller refused parameter read"
                    )
                if fault == "cancelled":
                    refresh.side_effect = asyncio.CancelledError()
                coordinator = SimpleNamespace(
                    closing=False,
                    hass=SimpleNamespace(async_create_task=asyncio.create_task),
                    async_request_refresh=AsyncMock(),
                    data=snapshot,
                    telemetry=SimpleNamespace(
                        last_update_success=fault != "http_lost", observed_inventory={}
                    ),
                    runtime=SimpleNamespace(closing=False),
                    last_update_success=True,
                    _check_open=Mock(),
                    _configuration_hints=Mock(return_value={}),
                    _configuration_catalog=Mock(return_value=None),
                    _pending_names=set(),
                    _pending_weekly_owners=set(),
                    _request_control_recovery=Mock(),
                    async_set_update_error=Mock(),
                    _publish_action=Mock(),
                )
                if fault == "cancelled":
                    with self.assertRaises(asyncio.CancelledError):
                        await namespace["_async_confirm_action_dependencies"](
                            coordinator, {"dependent"}, {"weekly"}
                        )
                    await asyncio.sleep(0)
                    coordinator.async_request_refresh.assert_awaited_once()
                else:
                    with self.assertRaisesRegex(ValueError, "Mutation verified"):
                        await namespace["_async_confirm_action_dependencies"](
                            coordinator, {"dependent"}, {"weekly"}
                        )
                    coordinator.async_request_refresh.assert_not_called()
                self.assertEqual(
                    coordinator._pending_names,
                    set() if fault == "replacement" else {"dependent"},
                )
                self.assertEqual(
                    coordinator._pending_weekly_owners,
                    set() if fault == "replacement" else {"weekly"},
                )
                self.assertIs(coordinator.data, snapshot)
                self.assertEqual(
                    coordinator.async_set_update_error.call_count,
                    int(fault not in ("transient", "refused", "cancelled")),
                )
                self.assertEqual(
                    coordinator._request_control_recovery.call_count,
                    int(fault in ("missing", "http_lost", "transient", "refused")),
                )
                coordinator._publish_action.assert_not_called()
                refresh.assert_awaited_once()

    async def test_auto_dependency_reconciliation_requires_fresh_readback(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "_async_confirm_action_dependencies"
        )
        identity = parameters.DeviceIdentity(0, 0x7112, "controller", "gateway")
        setting = parameters_configuration.Setting(
            "Target", 100, "Target", "switch", True
        )
        target = parameters_configuration.ConfigurationCapability(
            setting, identity, identity, 123, 0
        )
        sibling = replace(target, setting=replace(setting, name="Sibling", index=101))
        uid = target.unique_id
        stamp = datetime.now(UTC) - timedelta(seconds=1)
        initial = parameters.RelayDiscovery(
            replace(
                parameters.PROFILES[0],
                weekly_owners=(parameters_configuration.WeeklyOwner("weekly", 99, ()),),
            ),
            {},
            {},
            controller=identity,
            changeset=123,
            configuration={uid: target, sibling.unique_id: sibling},
            observed_at=stamp,
            selector_hints={"weekly": parameters.ParameterObservation(99, 1, "read")},
            selector_observation_times={"weekly": stamp},
        )
        previous = initial.invalidate_configuration({"Target"})
        refresh = AsyncMock()
        namespace = {
            "asyncio": asyncio,
            "HomeAssistantError": ValueError,
            "VBusError": parameters.VBusError,
            "VBusTransientError": parameters.VBusTransientError,
            "ERROR_CODES": parameters.ERROR_CODES,
            "RefreshScope": parameters.RefreshScope,
            "find_profile": Mock(return_value=(None, identity)),
            "refresh_relay_modes": refresh,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        for fault in ("unresolved", "cached_owner", None):
            with self.subTest(fault=fault):
                if fault == "unresolved":
                    result = replace(
                        previous,
                        property_reasons={"Target": "requirements_not_confirmed"},
                    )
                else:
                    result = replace(
                        previous,
                        configuration={uid: target, sibling.unique_id: sibling},
                        observation_times={
                            uid: datetime.now(UTC),
                            sibling.unique_id: stamp,
                        },
                        cached_selectors=(
                            frozenset({"weekly"}) if fault else frozenset()
                        ),
                        selector_observation_times={"weekly": datetime.now(UTC)},
                    )
                refresh.reset_mock()
                refresh.return_value = result
                coordinator = SimpleNamespace(
                    closing=False,
                    runtime=SimpleNamespace(closing=False),
                    data=previous,
                    last_update_success=True,
                    telemetry=SimpleNamespace(
                        last_update_success=True, observed_inventory={}
                    ),
                    api=SimpleNamespace(
                        parameter_transport_health=Mock(return_value={})
                    ),
                    _check_open=Mock(),
                    _configuration_hints=Mock(return_value={}),
                    _configuration_catalog=Mock(return_value=None),
                    _pending_names={"Target", "Unrelated"},
                    _pending_weekly_owners={"weekly"},
                    _request_control_recovery=Mock(),
                    async_set_update_error=Mock(),
                    _publish_action=Mock(),
                    _async_wait_action_entities=AsyncMock(),
                )
                confirm = namespace["_async_confirm_action_dependencies"]
                if fault:
                    with self.assertRaisesRegex(ValueError, "Mutation verified"):
                        await confirm(coordinator, {"Target"}, {"weekly"})
                    coordinator._request_control_recovery.assert_called_once_with(
                        scoped=True
                    )
                    coordinator._async_wait_action_entities.assert_not_awaited()
                    self.assertEqual(coordinator._pending_weekly_owners, {"weekly"})
                else:
                    await confirm(coordinator, {"Target"}, {"weekly"})
                    coordinator._request_control_recovery.assert_not_called()
                    coordinator._async_wait_action_entities.assert_awaited_once()
                    self.assertFalse(coordinator._pending_weekly_owners)
                self.assertEqual(
                    coordinator._pending_names,
                    {"Target", "Unrelated"} if fault == "unresolved" else {"Unrelated"},
                )
                published = coordinator._publish_action.call_args.args[0]
                self.assertEqual(
                    published.last_observation(sibling.unique_id),
                    previous.last_observation(sibling.unique_id),
                )
                coordinator.async_set_update_error.assert_not_called()
                refresh.assert_awaited_once()


class RelayRecoveryTests(unittest.IsolatedAsyncioTestCase):
    def coordinator(self, operation):
        async def execute(function, *args):
            return function(*args)

        def batches(*args):
            return (yield lambda: operation(*args))

        return SimpleNamespace(
            last_update_success=True,
            data=telemetry(),
            hass=SimpleNamespace(async_add_executor_job=execute),
            api=SimpleNamespace(
                relay_discovery_batches=batches,
                parameter_cooldown_remaining=Mock(return_value=0.0),
            ),
        )

    async def test_command_only_after_bootstrap_never_opens_background_grant(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "_async_update_data",
            "_async_confirm_action_dependencies",
            "_async_refresh_missing_measurements",
            "async_commission",
            "_async_performance_step",
            "async_read_configuration_batch",
        }
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef) and node.name in names
        ]
        identity = parameters.DeviceIdentity(0, 0x7112, "controller", "gateway")
        namespace = {
            "UpdateFailed": RuntimeError,
            "VBusError": parameters.VBusError,
            "find_profile": Mock(return_value=(None, identity)),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        snapshot = SimpleNamespace(controller=identity)
        owner = SimpleNamespace(
            runtime=SimpleNamespace(closing=False, command_only=True),
            closing=False,
            _command_only_bootstrapped=True,
            _lock=asyncio.Lock(),
            last_update_success=True,
            telemetry=SimpleNamespace(last_update_success=True, observed_inventory=()),
            data=snapshot,
            _pending_names={"existing"},
            _pending_weekly_owners=set(),
            _pending_relay_recovery={"uncertain"},
            api=Mock(),
        )
        # No discovery, recovery, timing, fallback or API calls after bootstrap,
        # even with pending control debt. Do not clear the retained debt.
        for _ in range(3):
            self.assertIs(await namespace["_async_update_data"](owner), snapshot)
        await namespace["_async_refresh_missing_measurements"](owner, identity)
        await namespace["async_commission"](owner)
        await namespace["_async_performance_step"](owner, snapshot, snapshot)
        await namespace["_async_confirm_action_dependencies"](
            owner, {"dependent"}, {"weekly"}
        )
        with self.assertRaises(parameters.VBusError):
            await namespace["async_read_configuration_batch"](owner, None, ())
        self.assertEqual(owner._pending_names, {"existing", "dependent"})
        self.assertEqual(owner._pending_weekly_owners, {"weekly"})
        self.assertEqual(owner._pending_relay_recovery, {"uncertain"})
        owner.api.assert_not_called()
        self.assertEqual(owner.api.mock_calls, [])
        owner.last_update_success = False
        with self.assertRaises(RuntimeError):
            await namespace["_async_update_data"](owner)
        owner.last_update_success = True
        owner.telemetry.last_update_success = False
        with self.assertRaises(RuntimeError):
            await namespace["_async_update_data"](owner)
        owner.telemetry.last_update_success = True
        namespace["find_profile"].return_value = (None, None)
        with self.assertRaises(RuntimeError):
            await namespace["_async_update_data"](owner)
        self.assertEqual(owner.api.mock_calls, [])

    async def test_refresh_uses_completed_action_health(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "_async_update_data",
            "withdraw_parameter_fallbacks",
            "_parameter_grant_failed",
            "has_priority_control_work",
            "_calibration_block_reason",
            "RefreshSuperseded",
        }
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and node.name in names
        ]
        identity = parameters.DeviceIdentity(0, 0x7112, "controller", "gateway")
        snapshot = SimpleNamespace(
            controller=identity,
            changeset=123,
            cached_selectors=frozenset(),
            cached_hardware=frozenset(),
            selector_coverage={"pending": 0},
            inventory_cursor=None,
            inventory_pending=None,
            hardware_pending=False,
            failed_objects=(),
            property_reasons={},
            configuration={},
            capabilities={},
            known_relays={},
            group_status={},
            restoration_read_names=Mock(return_value=set()),
            failed_recovery_scope=Mock(return_value=(frozenset(), frozenset())),
            due_scope=Mock(return_value=parameters.RefreshScope()),
        )
        snapshot.reconcile = Mock(return_value=snapshot)
        newer = SimpleNamespace(controller=identity)
        namespace = {
            "asyncio": asyncio,
            "datetime": datetime,
            "UTC": UTC,
            "timedelta": timedelta,
            "monotonic": lambda: 100,
            "replace": replace,
            "MIN_SCAN_INTERVAL": 5,
            "OPERATIONAL_REFRESH_INTERVAL": timedelta(seconds=30),
            "INVENTORY_REFRESH_INTERVAL": timedelta(seconds=60),
            "STATIC_PROPERTY_REFRESH_INTERVAL": timedelta(seconds=60),
            "DISCOVERY_BATCH_GAP_SECONDS": 5,
            "FAILED_OBJECTS_PER_REFRESH": 1,
            "RefreshScope": parameters.RefreshScope,
            "VBusError": parameters.VBusError,
            "VBusTransientError": parameters.VBusTransientError,
            "ConfigurationWriteUncertain": parameters.ConfigurationWriteUncertain,
            "UpdateFailed": RuntimeError,
            "find_profile": Mock(return_value=(None, identity)),
            "disabled_static_setting_names": Mock(return_value=frozenset()),
            "performance_parameters": Mock(return_value=(("Schema", 86),)),
            "er": Mock(),
            "dr": Mock(),
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        refresh = namespace["_async_update_data"]

        class RelayOwner(SimpleNamespace):
            has_priority_control_work = namespace["has_priority_control_work"]
            _calibration_block_reason = namespace["_calibration_block_reason"]

            def _notify_progress(self, _previous):
                # This ordering fixture observes the immediate control callback;
                # the concrete read-only deferral is tested separately.
                self.async_update_listeners()

        class TelemetryOwner(SimpleNamespace):
            withdraw_parameter_fallbacks = namespace["withdraw_parameter_fallbacks"]

        for phase in (
            "planning",
            "after_fallback",
            "real_fault",
            "http_outage_idle",
            "http_outage_relay",
            "http_outage_dependencies",
            "http_outage_no_owner",
            "recovered_http_same_owner",
            "identity_missing",
            "identity_lost_during_recovery",
            "replacement",
            "recovered_inventory",
            "recovered_startup",
            "recovered_relay",
            "recovered_exact_relay",
            "recovered_relay_batch",
            "local_refusal",
            "local_refusal_with_dependencies",
            "recovered_parameter_only",
            "recovered_changed_layout",
            "priority_partial",
            "priority_confirmed",
            "restored_controls",
            "inventory_cursor_pending",
            "hardware_pending",
            "hardware_cycle_with_failed_object",
            "hardware_cycle_with_resync",
            "timed_startup",
            "timed_queued",
            "timed_pending_discovery",
            "timed_active_discovery",
            "timed_active_cached",
            "timed_startup_discovery",
            "timed_commissioning_idle",
            "timed_commissioning_measurement",
            "timed_commissioning_inventory",
            "timed_active",
            "timed_capture",
            "timed_manual",
            "timed_budget",
            "timed_budget_recovered",
            "timed_verified",
            "timed_mixed_fallback",
            "timed_mixed_fallback_verified",
            "timed_missing_context",
            "capture_handoff",
            "capture_arrives_during_p2",
            "recovery_arrives_during_p2",
            "operating_deadline_during_p2",
            "operating_deadline_during_p3",
            "p1_publish_before_p2",
            "static_only",
            "mixed_static",
            "mixed_static_rotation",
            "mixed_static_resume",
            "post_write_pending",
        ):
            with self.subTest(phase=phase):
                snapshot.operational_deadline = Mock(return_value=30)
                owner = RelayOwner(
                    _lock=asyncio.Lock(),
                    closing=False,
                    runtime=SimpleNamespace(
                        closing=False,
                        capture_task=None,
                        performance_test=SimpleNamespace(
                            active=False, live_timing_context=None
                        ),
                    ),
                    telemetry=TelemetryOwner(
                        last_update_success=True,
                        http_timing=SimpleNamespace(active=False),
                        observed_inventory=(),
                        entry_id="test",
                        fallback_keys=set(),
                        async_update_listeners=Mock(),
                        data={},
                    ),
                    api=SimpleNamespace(
                        parameter_transport_health=Mock(),
                        parameter_load_wait=Mock(return_value=0),
                    ),
                    hass=object(),
                    data=snapshot,
                    last_update_success=True,
                    last_exception=None,
                    initial_refresh=False,
                    _observations_restored=True,
                    _routine_priority=None,
                    _capture_waiting=False,
                    _post_write=None,
                    _post_write_ready=Mock(return_value=True),
                    _capture_turn=asyncio.Event(),
                    _commissioning=False,
                    _inventory_revision=0,
                    _last_full_attempt=99,
                    _last_reconciled_at=None,
                    _hardware_refresh_after=None,
                    _pending_names=set(),
                    _pending_weekly_owners=set(),
                    _pending_relay_recovery=set(),
                    _control_recovery=False,
                    _configuration_catalog=Mock(return_value=object()),
                    _due_measurement_plans=Mock(return_value=({}, {}, None)),
                    async_update_listeners=Mock(),
                    _async_restore_initial_observations=AsyncMock(),
                    _async_performance_step=AsyncMock(),
                    _async_performance_cycle=AsyncMock(),
                    _check_open=Mock(),
                    _prioritize_control_recovery=Mock(),
                    _next_refresh_interval=Mock(return_value=timedelta(seconds=5)),
                    _sync_transport_timing=Mock(),
                    _observe_operating_timing=Mock(),
                    _background_read_gap=Mock(return_value=5),
                    _operational_refresh_interval=Mock(
                        return_value=timedelta(seconds=30)
                    ),
                    _operational_refresh_lead=Mock(return_value=timedelta(0)),
                )
                health = owner.api.parameter_transport_health
                health.return_value = {"consecutive_transport_failures": 1}
                owner._async_refresh_missing_measurements = AsyncMock()
                if phase == "capture_handoff":
                    owner._capture_waiting = True
                    owner._capture_turn.set()
                    self.assertIs(await refresh(owner), snapshot)
                    owner._async_refresh_missing_measurements.assert_not_awaited()
                    continue
                if phase in (
                    "capture_arrives_during_p2",
                    "recovery_arrives_during_p2",
                    "operating_deadline_during_p2",
                    "operating_deadline_during_p3",
                    "p1_publish_before_p2",
                    "static_only",
                    "mixed_static",
                    "mixed_static_rotation",
                    "mixed_static_resume",
                ):
                    # Each new boundary case starts with its own clean cohort;
                    # prior timing scenarios mutate their shared fixture.
                    baseline = SimpleNamespace(
                        controller=identity,
                        changeset=123,
                        cached_selectors=frozenset(),
                        selector_coverage={"pending": 0},
                        inventory_cursor=None,
                        inventory_pending=None,
                        hardware_pending=False,
                        failed_objects=(),
                        property_reasons={},
                        configuration={},
                        capabilities={},
                        known_relays={},
                        group_status={},
                        restoration_read_names=Mock(return_value=set()),
                        failed_recovery_scope=Mock(
                            return_value=(frozenset(), frozenset())
                        ),
                        due_scope=Mock(return_value=parameters.RefreshScope()),
                        operational_deadline=Mock(return_value=30),
                    )
                    baseline.reconcile = Mock(return_value=baseline)
                    owner.data = baseline
                if phase in (
                    "capture_arrives_during_p2",
                    "recovery_arrives_during_p2",
                ):
                    health.return_value = {"consecutive_transport_failures": 0}
                    owner._last_full_attempt = 0
                    owner._configuration_hints = Mock(return_value={})
                    owner._recovery_interval = Mock(return_value=timedelta(seconds=1))
                    capture = phase == "capture_arrives_during_p2"

                    async def arrive(_identity, owner=owner, capture=capture):
                        if capture:
                            owner._capture_waiting = True
                        else:
                            owner._pending_names.add("target")

                    owner._async_refresh_missing_measurements.side_effect = arrive
                    read = AsyncMock(return_value=baseline)
                    namespace["refresh_relay_modes"] = read
                    self.assertIs(await refresh(owner), baseline)
                    read.assert_not_awaited()
                    owner._async_performance_cycle.assert_not_awaited()
                    self.assertEqual(owner._last_full_attempt, 0)
                    self.assertEqual(owner._capture_turn.is_set(), capture)
                    self.assertEqual(
                        owner._pending_names, set() if capture else {"target"}
                    )
                    continue
                if phase in (
                    "operating_deadline_during_p2",
                    "operating_deadline_during_p3",
                ):
                    health.return_value = {"consecutive_transport_failures": 0}
                    owner._last_full_attempt = 0
                    owner._configuration_hints = Mock(return_value={})
                    owner._recovery_interval = Mock(return_value=timedelta(seconds=1))
                    # An unfinished native inventory is not a new scan after
                    # a due operational read. Preserve its exact cursor.
                    baseline.inventory_cursor = "remaining"
                    during_p2 = phase == "operating_deadline_during_p2"

                    async def measure(*_, during_p2=during_p2, baseline=baseline):
                        if during_p2:
                            baseline.operational_deadline.return_value = 0

                    async def inventory(*_, baseline=baseline, **kwargs):
                        self.assertTrue(kwargs["scope"].rotate_inventory)
                        self.assertTrue(kwargs["admission"]())
                        self.assertTrue(kwargs["admission"](wait=29))
                        # A released P3 grant consumed the remaining time.
                        # No additional grant may enter on the stale plan.
                        baseline.operational_deadline.return_value = 0
                        self.assertFalse(kwargs["admission"]())
                        kwargs["grant_metrics"]["deferred"] = True
                        return baseline

                    owner._async_refresh_missing_measurements.side_effect = measure
                    read = AsyncMock(side_effect=inventory)
                    namespace["refresh_relay_modes"] = read
                    self.assertIs(await refresh(owner), baseline)
                    self.assertEqual(read.await_count, 0 if during_p2 else 1)
                    self.assertEqual(baseline.inventory_cursor, "remaining")
                    self.assertEqual(owner._last_full_attempt, 0)
                    self.assertFalse(owner._control_recovery)
                    owner._async_performance_cycle.assert_not_awaited()
                    # The normal next turn serves the now-due P1 cohort.
                    baseline.due_scope.return_value = parameters.RefreshScope(
                        names=frozenset({"operating"})
                    )
                    owner._async_refresh_missing_measurements.side_effect = None

                    async def renew(*_, baseline=baseline, **kwargs):
                        selected = kwargs["scope"]
                        self.assertEqual(selected.names, {"operating"})
                        self.assertFalse(selected.rotate_inventory)
                        return baseline

                    read.side_effect = renew
                    read.reset_mock()
                    self.assertIs(await refresh(owner), baseline)
                    read.assert_awaited_once()
                    self.assertEqual(baseline.inventory_cursor, "remaining")
                    continue
                if phase in (
                    "static_only",
                    "mixed_static",
                    "mixed_static_rotation",
                    "mixed_static_resume",
                ):
                    health.return_value = {"consecutive_transport_failures": 0}
                    owner._configuration_hints = Mock(return_value={})
                    mixed = phase != "static_only"
                    rotate = phase in ("mixed_static_rotation", "mixed_static_resume")
                    resume = phase == "mixed_static_resume"
                    if rotate:
                        owner._last_full_attempt = 0
                        baseline.inventory_cursor = "remaining"
                    if resume:
                        baseline.inventory_pending = (frozenset({"deferred"}), "next")
                    operating = {"operating"} if mixed else set()
                    baseline.due_scope.return_value = parameters.RefreshScope(
                        names=frozenset(operating | {"static"}),
                        static_names=frozenset({"static"}),
                    )
                    order = []

                    async def measure(*_, order=order):
                        order.append("P2")

                    async def read_static(
                        *_,
                        order=order,
                        baseline=baseline,
                        rotate=rotate,
                        resume=resume,
                        **kwargs,
                    ):
                        selected = kwargs["scope"]
                        if selected.names == {"operating"}:
                            self.assertFalse(selected.rotate_inventory)
                            self.assertNotIn("admission", kwargs)
                            order.append("P1")
                        else:
                            self.assertEqual(
                                selected.names, set() if resume else {"static"}
                            )
                            self.assertEqual(selected.rotate_inventory, rotate)
                            if resume:
                                self.assertEqual(
                                    baseline.inventory_pending,
                                    (frozenset({"deferred"}), "next"),
                                )
                            self.assertTrue(kwargs["admission"]())
                            order.append("P3")
                        return baseline

                    owner._async_refresh_missing_measurements.side_effect = measure
                    read = AsyncMock(side_effect=read_static)
                    namespace["refresh_relay_modes"] = read
                    self.assertIs(await refresh(owner), baseline)
                    self.assertEqual(
                        order, ["P1", "P2", "P3"] if mixed else ["P2", "P3"]
                    )
                    if mixed:
                        owner._observe_operating_timing.assert_called_once()
                        self.assertEqual(
                            owner._observe_operating_timing.call_args.args[2].names,
                            {"operating"},
                        )
                    else:
                        owner._observe_operating_timing.assert_not_called()
                    if rotate:
                        self.assertEqual(baseline.inventory_cursor, "remaining")
                        self.assertEqual(owner._last_full_attempt, 0)
                    continue
                if phase == "p1_publish_before_p2":
                    health.return_value = {"consecutive_transport_failures": 0}
                    owner._configuration_hints = Mock(return_value={})
                    baseline.due_scope.return_value = parameters.RefreshScope(
                        names=frozenset({"operating"})
                    )
                    updated = SimpleNamespace(**vars(baseline))
                    updated.reconcile = Mock(return_value=updated)
                    owner.data = baseline

                    async def measure(_identity, owner=owner, updated=updated):
                        self.assertIs(owner.data, updated)
                        owner.async_update_listeners.assert_called_once()

                    owner._async_refresh_missing_measurements.side_effect = measure
                    read = AsyncMock(return_value=updated)
                    namespace["refresh_relay_modes"] = read
                    self.assertIs(await refresh(owner), updated)
                    self.assertEqual(read.await_count, 1)
                    owner._async_refresh_missing_measurements.assert_awaited_once()
                    continue
                if phase.startswith("http_outage"):
                    owner.telemetry.last_update_success = False
                    owner.telemetry.async_refresh = AsyncMock()
                    if phase in ("http_outage_relay", "http_outage_dependencies"):
                        owner._control_recovery = True
                    if phase == "http_outage_relay":
                        owner._pending_relay_recovery.add("relay")
                    if phase == "http_outage_dependencies":
                        owner._pending_names.add("dependent")
                        owner._pending_weekly_owners.add("weekly")
                    if phase == "http_outage_no_owner":
                        owner.data = None
                    demand = (
                        owner._control_recovery,
                        set(owner._pending_relay_recovery),
                        set(owner._pending_names),
                        set(owner._pending_weekly_owners),
                    )

                    async def observe_outage(_identity, *, http_failed, owner=owner):
                        self.assertTrue(http_failed)
                        self.assertFalse(owner._lock.locked())

                    fallback = owner._async_refresh_missing_measurements
                    fallback.side_effect = observe_outage
                    with self.assertRaisesRegex(RuntimeError, "telemetry"):
                        await refresh(owner)
                    if owner.data is None:
                        fallback.assert_not_awaited()
                    else:
                        fallback.assert_awaited_once_with(identity, http_failed=True)
                    owner.telemetry.async_refresh.assert_not_awaited()
                    self.assertEqual(
                        demand,
                        (
                            owner._control_recovery,
                            owner._pending_relay_recovery,
                            owner._pending_names,
                            owner._pending_weekly_owners,
                        ),
                    )
                    self.assertEqual(owner.update_interval, timedelta(seconds=5))
                    owner._prioritize_control_recovery.assert_not_called()
                    continue
                if phase == "recovered_http_same_owner":
                    owner.last_update_success = False
                    owner.last_exception = RuntimeError(
                        "Controller telemetry is unavailable"
                    )
                    owner.last_exception.__cause__ = parameters.VBusTransientError(
                        "Controller telemetry is unavailable", "telemetry"
                    )
                    owner._configuration_hints = Mock(return_value={})
                    owner._recovery_interval = Mock(return_value=timedelta(seconds=1))
                    relay = SimpleNamespace(current_option="On")
                    baseline = SimpleNamespace(
                        **{**vars(snapshot), "known_relays": {"relay": relay}}
                    )
                    owner.data = baseline
                    result = SimpleNamespace(
                        **{**vars(baseline), "capabilities": {"relay": relay}}
                    )
                    result.reconcile = Mock(return_value=result)

                    def prioritize(*, request_telemetry, owner=owner):
                        self.assertFalse(request_telemetry)
                        owner._control_recovery = True
                        owner._pending_relay_recovery.add("relay")

                    owner._prioritize_control_recovery.side_effect = prioritize
                    health.return_value = {"consecutive_transport_failures": 0}
                    read = AsyncMock(return_value=result)
                    namespace["refresh_relay_modes"] = read
                    self.assertIs(await refresh(owner), result)
                    scope = read.call_args.kwargs["scope"]
                    self.assertTrue(scope.control_recovery)
                    self.assertEqual(scope.recovery_relays, {"relay"})
                    self.assertFalse(scope.rotate_inventory)
                    self.assertEqual(owner._last_full_attempt, 99)
                    owner._prioritize_control_recovery.assert_called_once_with(
                        request_telemetry=False
                    )
                    continue
                if phase in (
                    "identity_missing",
                    "identity_lost_during_recovery",
                    "replacement",
                ):
                    owner._pending_names.add("dependent")
                    owner._pending_weekly_owners.add("weekly")
                    owner._pending_relay_recovery.add("relay")
                    owner._control_recovery = True
                    owner._configuration_hints = Mock(return_value={})
                    owner._recovery_interval = Mock(return_value=timedelta(seconds=1))
                    observed = namespace["find_profile"]

                    async def interrupted(*args, observed=observed, **kwargs):
                        observed.return_value = (None, None)
                        kwargs["guard"]()
                        self.fail("A missing identity must stop the read plan")

                    read = AsyncMock(side_effect=interrupted)
                    namespace["refresh_relay_modes"] = read
                    try:
                        if phase == "identity_missing":
                            observed.return_value = (None, None)
                        elif phase == "replacement":
                            other = replace(identity, serial="other")
                            observed.return_value = (None, other)

                            async def replaced(*args, owner=owner, **kwargs):
                                self.assertIsNone(kwargs["scope"])
                                self.assertFalse(owner._pending_relay_recovery)
                                self.assertFalse(owner._pending_names)
                                self.assertFalse(owner._pending_weekly_owners)
                                raise parameters.VBusError("Replacement observed")

                            read.side_effect = replaced
                        with self.assertRaises(RuntimeError):
                            await refresh(owner)
                        if phase == "replacement":
                            self.assertFalse(owner._pending_relay_recovery)
                            self.assertFalse(owner._pending_names)
                            self.assertFalse(owner._pending_weekly_owners)
                        else:
                            self.assertEqual(owner._pending_relay_recovery, {"relay"})
                            self.assertEqual(owner._pending_names, {"dependent"})
                            self.assertEqual(owner._pending_weekly_owners, {"weekly"})
                            owner._prioritize_control_recovery.assert_called()
                            self.assertEqual(
                                owner.update_interval, timedelta(seconds=5)
                            )
                            if phase == "identity_missing":
                                read.assert_not_awaited()
                            else:
                                self.assertEqual(
                                    read.call_args.kwargs["scope"].recovery_relays,
                                    frozenset({"relay"}),
                                )
                    finally:
                        observed.return_value = (None, identity)
                    continue
                if phase in ("recovered_parameter_only", "recovered_changed_layout"):
                    owner.last_update_success = False
                    owner._control_recovery = True
                    owner._pending_names.add("dependent")
                    owner._pending_weekly_owners.add("weekly")
                    owner._configuration_hints = Mock(return_value={})
                    owner._recovery_interval = Mock(return_value=timedelta(seconds=1))
                    health.return_value = {"consecutive_transport_failures": 0}
                    result = snapshot
                    if phase == "recovered_changed_layout":
                        result = SimpleNamespace(controller=identity, changeset=124)
                        result.reconcile = Mock(return_value=result)
                    read = AsyncMock(return_value=result)
                    namespace["refresh_relay_modes"] = read
                    self.assertIs(await refresh(owner), result)
                    # No stale scoped authorization while the channel is down.
                    self.assertIsNone(read.call_args.kwargs["scope"])
                    same_layout = phase == "recovered_parameter_only"
                    self.assertEqual(
                        owner._pending_names, {"dependent"} if same_layout else set()
                    )
                    self.assertEqual(
                        owner._pending_weekly_owners,
                        {"weekly"} if same_layout else set(),
                    )
                    self.assertEqual(
                        owner.update_interval,
                        timedelta(seconds=1 if same_layout else 5),
                    )
                    self.assertFalse(owner._control_recovery)
                    continue
                if phase.startswith("recovered_"):
                    owner._control_recovery = True
                    owner._configuration_hints = Mock(return_value={})
                    owner._recovery_interval = Mock(return_value=timedelta(seconds=1))
                    snapshot.recovery_setting_names = Mock(return_value={"operating"})
                    snapshot.recovery_inventory_names = Mock(return_value={"missing"})
                    if phase == "recovered_startup":
                        owner._last_full_attempt = None
                    if phase in ("recovered_relay", "recovered_exact_relay"):
                        owner._pending_relay_recovery.add("relay")
                    if phase == "recovered_relay_batch":
                        owner._pending_relay_recovery.update({"relay", "other"})
                        snapshot.recovery_relay_batch = Mock(return_value={"relay"})
                    health.return_value = {"consecutive_transport_failures": 0}
                    result = snapshot
                    if phase in ("recovered_exact_relay", "recovered_relay_batch"):
                        relay = SimpleNamespace(current_option="On")
                        result = SimpleNamespace(
                            **{
                                **vars(snapshot),
                                "capabilities": {"relay": relay},
                                "known_relays": {"relay": relay},
                            }
                        )
                        result.reconcile = Mock(return_value=result)
                    read = AsyncMock(return_value=result)
                    namespace["refresh_relay_modes"] = read
                    self.assertIs(await refresh(owner), result)
                    self.assertEqual(
                        owner._last_full_attempt,
                        None if phase == "recovered_startup" else 99,
                    )
                    # Broad restoration is P1, not a queued P0 command.
                    self.assertFalse(owner._pending_names)
                    snapshot.recovery_inventory_names.assert_not_called()
                    if phase == "recovered_relay_batch":
                        snapshot.recovery_relay_batch.assert_called_once_with(
                            {"relay", "other"}, owner.telemetry.observed_inventory
                        )
                        self.assertEqual(
                            read.call_args.kwargs["scope"].recovery_relays, {"relay"}
                        )
                        self.assertEqual(owner._pending_relay_recovery, {"other"})
                        self.assertTrue(owner._control_recovery)
                    elif phase in ("recovered_relay", "recovered_exact_relay"):
                        self.assertEqual(
                            read.call_args.kwargs["scope"].recovery_relays,
                            frozenset({"relay"}),
                        )
                        self.assertIsNone(read.call_args.kwargs["background_gap"])
                        self.assertEqual(
                            owner._control_recovery, phase == "recovered_relay"
                        )
                        if phase == "recovered_exact_relay":
                            self.assertFalse(owner._pending_relay_recovery)
                    else:
                        self.assertTrue(read.call_args.kwargs["scope"].control_recovery)
                        self.assertIs(
                            read.call_args.kwargs["background_gap"],
                            owner._background_read_gap,
                        )
                        self.assertFalse(owner._control_recovery)
                    continue
                if phase in ("local_refusal", "local_refusal_with_dependencies"):
                    health.return_value = {"consecutive_transport_failures": 0}
                    owner._pending_relay_recovery.add("refused")
                    dependencies = phase == "local_refusal_with_dependencies"
                    if dependencies:
                        owner._pending_names.update({"target", "unresolved"})
                        owner._pending_weekly_owners.add("weekly")
                    owner._recovery_interval = Mock(return_value=timedelta(seconds=1))
                    owner._configuration_hints = Mock(return_value={})
                    target = SimpleNamespace(group=SimpleNamespace(key="group"))
                    sibling = SimpleNamespace(group=SimpleNamespace(key="group"))
                    initial = SimpleNamespace(
                        **{
                            **vars(snapshot),
                            "capabilities": {"sibling": sibling},
                            "known_relays": {"refused": target, "sibling": sibling},
                        }
                    )
                    owner.data = initial
                    result = SimpleNamespace(
                        **{
                            **vars(initial),
                            "group_status": {"group": "supported"},
                            "due_scope": Mock(
                                return_value=parameters.RefreshScope(
                                    names=frozenset({"operating"}), relays=True
                                )
                            ),
                        }
                    )
                    result.reconcile = Mock(return_value=result)
                    result.unresolved_control_reads = Mock(
                        return_value={"unresolved"} if dependencies else set()
                    )
                    result.unresolved_weekly_owners = Mock(return_value=set())
                    read = AsyncMock(side_effect=[result] * (3 if dependencies else 2))
                    namespace["refresh_relay_modes"] = read
                    self.assertIs(await refresh(owner), result)
                    first, *middle, second = read.await_args_list
                    if dependencies:
                        self.assertEqual(len(middle), 1)
                        exact = middle[0].kwargs["scope"]
                        self.assertEqual(exact.names, {"target", "unresolved"})
                        self.assertEqual(exact.owners, {"weekly"})
                        self.assertFalse(exact.routine)
                        self.assertEqual(owner._pending_names, {"unresolved"})
                        self.assertFalse(owner._pending_weekly_owners)
                    else:
                        self.assertFalse(middle)
                    self.assertEqual(first.kwargs["scope"].recovery_relays, {"refused"})
                    self.assertIsNone(first.kwargs["background_gap"])
                    self.assertEqual(second.kwargs["scope"].names, {"operating"})
                    self.assertTrue(second.kwargs["scope"].relays)
                    self.assertTrue(second.kwargs["scope"].routine)
                    self.assertFalse(second.kwargs["scope"].rotate_inventory)
                    self.assertIs(
                        second.kwargs["background_gap"], owner._background_read_gap
                    )
                    self.assertEqual(owner._pending_relay_recovery, {"refused"})
                    self.assertFalse(owner._control_recovery)
                    self.assertTrue(owner.last_update_success)
                    owner._async_refresh_missing_measurements.assert_awaited_once()
                    attempt = owner._async_refresh_missing_measurements.call_args.kwargs
                    self.assertIs(attempt["baseline"], result)
                    self.assertEqual(attempt["attempted"].recovery_relays, {"refused"})
                    self.assertEqual(
                        attempt["attempted"].names,
                        {"target", "unresolved"} if dependencies else set(),
                    )
                    owner._async_performance_cycle.assert_not_awaited()
                    continue
                if phase in (
                    "priority_partial",
                    "priority_confirmed",
                    "post_write_pending",
                ):
                    if phase == "post_write_pending":
                        owner._post_write_ready.return_value = False
                    health.return_value = {"consecutive_transport_failures": 0}
                    owner._pending_names.add("target")
                    owner._pending_weekly_owners.add("weekly")
                    owner._recovery_interval = Mock(return_value=timedelta(seconds=1))
                    owner._configuration_hints = Mock(return_value={})
                    partial = phase == "priority_partial"
                    snapshot.incomplete = False
                    snapshot.selector_hints = {}
                    snapshot.due_scope.return_value = parameters.RefreshScope()
                    snapshot.unresolved_control_reads = Mock(
                        return_value={"target"} if partial else set()
                    )
                    snapshot.unresolved_weekly_owners = Mock(
                        return_value={"weekly"} if partial else set()
                    )

                    async def read_priority(*_, owner=owner, **kwargs):
                        self.assertEqual(kwargs["scope"].names, {"target"})
                        self.assertEqual(kwargs["scope"].owners, {"weekly"})
                        self.assertTrue(owner.has_priority_control_work())
                        self.assertIsNone(kwargs["background_gap"])
                        owner._async_refresh_missing_measurements.assert_not_awaited()
                        return snapshot

                    namespace["refresh_relay_modes"] = AsyncMock(
                        side_effect=read_priority
                    )
                    self.assertIs(await refresh(owner), snapshot)
                    self.assertEqual(
                        owner._pending_names, {"target"} if partial else set()
                    )
                    self.assertEqual(
                        owner._pending_weekly_owners, {"weekly"} if partial else set()
                    )
                    owner._async_performance_cycle.assert_not_awaited()
                    continue
                if phase == "restored_controls":
                    health.return_value = {"consecutive_transport_failures": 0}
                    owner._last_full_attempt = None
                    owner._configuration_hints = Mock(return_value={})
                    owner._recovery_interval = Mock(return_value=timedelta(seconds=1))
                    snapshot.restoration_read_names.return_value = {
                        "target",
                        "disabled",
                    }
                    namespace["disabled_static_setting_names"].return_value = {
                        "disabled"
                    }

                    async def restore(*_, owner=owner, **kwargs):
                        scope = kwargs["scope"]
                        self.assertEqual(scope.names, {"target"})
                        self.assertEqual(scope.monitoring_disabled, {"disabled"})
                        self.assertFalse(scope.rotate_inventory)
                        self.assertFalse(owner._pending_names)
                        self.assertIsNone(kwargs["background_gap"])
                        owner._async_refresh_missing_measurements.assert_not_awaited()
                        snapshot.restoration_read_names.return_value = set()
                        return snapshot

                    namespace["refresh_relay_modes"] = AsyncMock(side_effect=restore)
                    try:
                        self.assertIs(await refresh(owner), snapshot)
                    finally:
                        namespace[
                            "disabled_static_setting_names"
                        ].return_value = frozenset()
                    self.assertIsNone(owner._last_full_attempt)
                    owner._async_performance_cycle.assert_not_awaited()
                    # A following admitted inventory turn must restore P2
                    # before P3, not force a fallback during P1 restoration.
                    owner._last_full_attempt = 0.0
                    snapshot.due_scope.return_value = parameters.RefreshScope()
                    order = []

                    async def measure(*_, order=order):
                        order.append("P2")

                    async def inventory(*_, order=order, **kwargs):
                        self.assertTrue(kwargs["scope"].routine)
                        self.assertTrue(kwargs["scope"].rotate_inventory)
                        order.append("P3")
                        return snapshot

                    owner._async_refresh_missing_measurements.side_effect = measure
                    namespace["refresh_relay_modes"] = AsyncMock(side_effect=inventory)
                    self.assertIs(await refresh(owner), snapshot)
                    self.assertEqual(order, ["P2", "P3"])
                    owner._async_refresh_missing_measurements.assert_awaited_once()
                    continue
                if phase == "inventory_cursor_pending":
                    snapshot.incomplete = False
                    snapshot.inventory_cursor = "remaining"
                    health.return_value = {"consecutive_transport_failures": 0}
                    owner._configuration_hints = Mock(return_value={})
                    snapshot.due_scope.return_value = parameters.RefreshScope()
                    owner.telemetry.update_interval = timedelta(seconds=60)

                    async def finish_inventory(*_, **kwargs):
                        self.assertTrue(kwargs["scope"].rotate_inventory)
                        snapshot.inventory_cursor = None
                        return snapshot

                    namespace["refresh_relay_modes"] = AsyncMock(
                        side_effect=finish_inventory
                    )
                    self.assertIs(await refresh(owner), snapshot)
                    self.assertEqual(owner._last_full_attempt, 100)
                    owner._async_refresh_missing_measurements.assert_awaited_once()
                    continue
                if phase in (
                    "hardware_cycle_with_failed_object",
                    "hardware_cycle_with_resync",
                ):
                    # Coverage and completion are distinct: a local refusal
                    # or completed transport resync cannot keep the cutoff.
                    snapshot.hardware_pending = True
                    faulted = phase == "hardware_cycle_with_resync"
                    snapshot.failed_objects = () if faulted else (("device", 0x7112),)
                    owner._hardware_refresh_after = datetime.now(UTC)
                    owner._configuration_hints = Mock(return_value={})
                    health.return_value = {"consecutive_transport_failures": 0}
                    snapshot.due_scope.return_value = parameters.RefreshScope()

                    async def finish_hardware(
                        *_, owner=owner, faulted=faulted, **kwargs
                    ):
                        self.assertTrue(kwargs["scope"].hardware_only)
                        kwargs["grant_metrics"]["faulted"] = faulted
                        self.assertEqual(
                            kwargs["scope"].hardware_refresh_after,
                            owner._hardware_refresh_after,
                        )
                        snapshot.hardware_pending = False
                        return snapshot

                    namespace["refresh_relay_modes"] = AsyncMock(
                        side_effect=finish_hardware
                    )
                    try:
                        self.assertIs(await refresh(owner), snapshot)
                        self.assertIsNone(owner._hardware_refresh_after)
                        self.assertIsNone(owner._last_reconciled_at)
                        self.assertEqual(owner._last_full_attempt, 99)
                    finally:
                        snapshot.hardware_pending = False
                        snapshot.failed_objects = ()
                    continue
                if phase == "hardware_pending":
                    snapshot.hardware_pending = True
                    snapshot.incomplete = False
                    health.return_value = {"consecutive_transport_failures": 0}
                    owner._configuration_hints = Mock(return_value={})
                    snapshot.due_scope.return_value = parameters.RefreshScope(
                        names=frozenset({"operating"})
                    )
                    order = []

                    async def hardware_read(*_, order=order, **kwargs):
                        scope = kwargs["scope"]
                        self.assertFalse(scope.rotate_inventory)
                        self.assertFalse(scope.relays)
                        if scope.hardware_only:
                            self.assertFalse(scope.names)
                            order.append("hardware")
                            snapshot.hardware_pending = False
                        else:
                            self.assertEqual(scope.names, {"operating"})
                            order.append("control")
                        return snapshot

                    namespace["refresh_relay_modes"] = AsyncMock(
                        side_effect=hardware_read
                    )
                    try:
                        self.assertIs(await refresh(owner), snapshot)
                        self.assertEqual(order, ["control", "hardware"])
                        self.assertEqual(owner._last_full_attempt, 99)
                        self.assertIsNotNone(owner._last_reconciled_at)
                        self.assertFalse(snapshot.hardware_pending)
                    finally:
                        snapshot.hardware_pending = False
                        snapshot.due_scope.return_value = parameters.RefreshScope()
                    continue
                if phase.startswith("timed_"):
                    snapshot.incomplete = False
                    snapshot.known_relays = {
                        "relay": SimpleNamespace(
                            current_option="Min" if phase == "timed_manual" else "Auto"
                        )
                    }
                    snapshot.inventory_cursor = None
                    snapshot.due_scope.reset_mock()
                    owner._last_full_attempt = None
                    owner._configuration_hints = Mock(return_value={})
                    owner.telemetry.data = {}
                    owner.telemetry.update_interval = timedelta(seconds=10)
                    test = owner.runtime.performance_test
                    test.live_timing_context = (
                        None if phase == "timed_missing_context" else "owner"
                    )
                    test.commissioning_status = (
                        "not_started"
                        if phase in ("timed_startup", "timed_startup_discovery")
                        else "deferred"
                    )
                    test.due = Mock(
                        return_value=phase
                        not in ("timed_verified", "timed_mixed_fallback_verified")
                    )
                    # A stale wait reason is evidence, not a new admission rule.
                    test.wait_reason = (
                        "communication_load_limit"
                        if phase in ("timed_budget", "timed_budget_recovered")
                        else None
                    )
                    owner.api.parameter_load_wait.return_value = (
                        10 if phase == "timed_budget" else 0
                    )
                    if phase == "timed_capture":
                        owner.runtime.capture_task = Mock()
                        owner.runtime.capture_task.done.return_value = False
                    owner._commissioning = phase in (
                        "timed_active",
                        "timed_active_discovery",
                    ) or phase.startswith("timed_commissioning_")
                    # An ordinary active benchmark need not be commissioning.
                    test.active = owner._commissioning or phase == "timed_active_cached"
                    # Commissioning must yield when the early P1 deadline
                    # is reached. The subsequent optional grant sees the
                    # simulated renewed cohort's full observation interval.
                    snapshot.operational_deadline = Mock(
                        side_effect=lambda *_, **kw: 0 if "lead" in kw else 30
                    )
                    health.return_value = {"consecutive_transport_failures": 0}
                    # A necessary due read must survive the optional reservation.
                    snapshot.due_scope.return_value = parameters.RefreshScope(
                        names=frozenset({"operating"})
                    )
                    if phase.startswith("timed_commissioning_"):
                        # P1 is current; distinguish real optional work from
                        # a harmless handoff to the commissioning probe.
                        snapshot.operational_deadline = Mock(return_value=30)
                        snapshot.due_scope.return_value = parameters.RefreshScope()
                        owner._last_full_attempt = 99
                        measurement_due = phase == "timed_commissioning_measurement"
                        inventory_due = phase == "timed_commissioning_inventory"
                        owner._due_measurement_plans.return_value = (
                            {},
                            {"T": 1} if measurement_due else {},
                            None,
                        )
                        snapshot.selector_coverage = {"pending": int(inventory_due)}
                        snapshot.capabilities = {
                            "relay": snapshot.known_relays["relay"]
                        }
                        read = AsyncMock(return_value=snapshot)
                        namespace["refresh_relay_modes"] = read
                        try:
                            self.assertIs(await refresh(owner), snapshot)
                            if measurement_due or inventory_due:
                                owner._async_refresh_missing_measurements.assert_awaited_once()
                            else:
                                owner._async_refresh_missing_measurements.assert_not_awaited()
                            if inventory_due:
                                self.assertTrue(
                                    read.call_args.kwargs["scope"].rotate_inventory
                                )
                            else:
                                read.assert_not_awaited()
                            owner._async_performance_cycle.assert_not_awaited()
                        finally:
                            snapshot.selector_coverage = {"pending": 0}
                            snapshot.capabilities = {}
                        continue
                    if phase in (
                        "timed_pending_discovery",
                        "timed_active_discovery",
                        "timed_active_cached",
                        "timed_startup_discovery",
                    ):
                        # Keep the mock's coverage consistent with the actual
                        # retained-name set. An empty set and nonzero cached
                        # count cannot occur in RelayDiscovery.
                        cached = phase == "timed_active_cached"
                        snapshot.cached_selectors = (
                            frozenset({"first", "second"}) if cached else frozenset()
                        )
                        snapshot.selector_coverage = {
                            "pending": 0 if cached else 2,
                            "cached": len(snapshot.cached_selectors),
                        }
                        snapshot.capabilities = {
                            "relay": snapshot.known_relays["relay"]
                        }
                        order = []

                        async def pending_read(*_, order=order, **kwargs):
                            selected = kwargs["scope"]
                            if selected.rotate_inventory:
                                order.append("P3")
                                self.assertFalse(selected.relays)
                                if snapshot.cached_selectors:
                                    snapshot.cached_selectors -= {"first"}
                                else:
                                    snapshot.selector_coverage["pending"] -= 1
                                snapshot.selector_coverage["cached"] = len(
                                    snapshot.cached_selectors
                                )
                            elif "operating" in selected.names:
                                order.append("P1")
                            return snapshot

                        namespace["refresh_relay_modes"] = AsyncMock(
                            side_effect=pending_read
                        )
                        try:
                            self.assertIs(await refresh(owner), snapshot)
                            self.assertIn("P1", order)
                            self.assertIn("P3", order)
                            self.assertLess(order.index("P1"), order.index("P3"))
                            self.assertEqual(
                                snapshot.selector_coverage["pending"]
                                + snapshot.selector_coverage["cached"],
                                1,
                            )
                            self.assertIsNone(owner._last_full_attempt)
                            if owner._commissioning:
                                owner._async_performance_cycle.assert_not_awaited()
                            else:
                                owner._async_performance_cycle.assert_awaited_once()
                        finally:
                            snapshot.selector_coverage = {"pending": 0}
                            snapshot.cached_selectors = frozenset()
                            snapshot.capabilities = {}
                        continue
                    if phase.startswith("timed_mixed_fallback"):
                        # No published fallback value yet: an admitted P2 read
                        # must defeat a pending optional timing reservation.
                        self.assertFalse(owner.telemetry.fallback_keys)
                        order = []
                        owner._due_measurement_plans.return_value = ({}, {"T": 1}, None)

                        async def mixed_read(*_, owner=owner, order=order, **kwargs):
                            selected = kwargs["scope"]
                            order.append("P3" if selected.rotate_inventory else "P1")
                            kwargs["grant_metrics"]["sessions"] += (
                                3 if selected.rotate_inventory else 1
                            )
                            self.assertEqual(
                                selected.names,
                                set() if selected.rotate_inventory else {"operating"},
                            )
                            self.assertEqual(
                                owner.has_priority_control_work(),
                                not selected.rotate_inventory,
                            )
                            return snapshot

                        async def measurement(_identity, owner=owner, order=order):
                            order.append("P2")
                            self.assertTrue(owner.has_priority_control_work())
                            self.assertFalse(
                                owner.has_priority_control_work(allow_measurements=True)
                            )

                        def observe_timing(
                            _previous, _result, scope, metrics, order=order
                        ):
                            self.assertFalse(scope.rotate_inventory)
                            self.assertEqual(metrics["sessions"], 1)
                            order.append("P1 timing")

                        namespace["refresh_relay_modes"] = AsyncMock(
                            side_effect=mixed_read
                        )
                        owner._observe_operating_timing.side_effect = observe_timing
                        owner._async_refresh_missing_measurements.side_effect = (
                            measurement
                        )
                        self.assertIs(await refresh(owner), snapshot)
                        self.assertEqual(order, ["P1", "P1 timing", "P2", "P3"])
                        self.assertEqual(
                            snapshot.due_scope.call_args.kwargs["lead"], timedelta(0)
                        )
                        if phase == "timed_mixed_fallback":
                            owner._due_measurement_plans.assert_called_once()
                        else:
                            owner._due_measurement_plans.assert_not_called()
                        self.assertEqual(owner._last_full_attempt, 100)
                        self.assertIsNone(owner._routine_priority)
                        owner._async_performance_cycle.assert_awaited_once()
                        continue
                    read = AsyncMock(return_value=snapshot)
                    namespace["refresh_relay_modes"] = read
                    self.assertIs(await refresh(owner), snapshot)
                    scope = read.call_args.kwargs["scope"]
                    if phase == "timed_missing_context":
                        # No timing context is not a reason to repeat bootstrap.
                        # Due P1 and bounded P3 work still use the same owner.
                        self.assertTrue(scope.routine)
                        self.assertTrue(scope.rotate_inventory)
                        self.assertEqual(read.await_count, 2)
                        first = read.call_args_list[0].kwargs["scope"]
                        self.assertEqual(first.names, {"operating"})
                        self.assertFalse(first.rotate_inventory)
                        self.assertEqual(owner._last_full_attempt, 100)
                        owner._async_performance_cycle.assert_awaited_once()
                    else:
                        reserve = phase in (
                            "timed_startup",
                            "timed_queued",
                            "timed_active",
                            "timed_budget_recovered",
                        )
                        self.assertTrue(scope.routine)
                        self.assertEqual(scope.rotate_inventory, not reserve)
                        self.assertEqual(
                            scope.names, {"operating"} if reserve else set()
                        )
                        if not reserve:
                            self.assertEqual(read.await_count, 2)
                            first = read.call_args_list[0].kwargs["scope"]
                            self.assertEqual(first.names, {"operating"})
                            self.assertFalse(first.rotate_inventory)
                            owner._observe_operating_timing.assert_called_once()
                            self.assertIs(
                                owner._observe_operating_timing.call_args.args[2], first
                            )
                        else:
                            self.assertEqual(read.await_count, 1)
                        self.assertEqual(
                            snapshot.due_scope.call_args.kwargs["lead"],
                            timedelta(seconds=5 if reserve else 0),
                        )
                        self.assertEqual(
                            owner._last_full_attempt, None if reserve else 100
                        )
                        if phase == "timed_active":
                            owner._async_performance_cycle.assert_not_awaited()
                        else:
                            owner._async_performance_cycle.assert_awaited_once()
                    continue
                if phase == "real_fault":
                    with self.assertRaisesRegex(RuntimeError, "parameter access"):
                        await refresh(owner)
                    owner._prioritize_control_recovery.assert_called_once()
                    continue
                if phase == "planning":
                    async with owner._lock:
                        task = asyncio.create_task(refresh(owner))
                        await asyncio.sleep(0)
                        try:
                            owner._async_restore_initial_observations.assert_not_awaited()
                            health.assert_not_called()
                        finally:
                            health.return_value = {"consecutive_transport_failures": 0}
                    self.assertIs(await task, snapshot)
                else:
                    fallback_started = asyncio.Event()
                    action_started = asyncio.Event()
                    finish_action = asyncio.Event()

                    async def no_grant(
                        _identity, started=fallback_started, action=action_started
                    ):
                        started.set()
                        await action.wait()

                    async def action(
                        owner=owner,
                        health=health,
                        started=action_started,
                        finish=finish_action,
                    ):
                        async with owner._lock:
                            started.set()
                            await finish.wait()
                            owner.data = newer
                            health.return_value = {"consecutive_transport_failures": 0}

                    owner._async_refresh_missing_measurements.side_effect = no_grant
                    task = asyncio.create_task(refresh(owner))
                    await fallback_started.wait()
                    command = asyncio.create_task(action())
                    await action_started.wait()
                    try:
                        await asyncio.sleep(0)
                        health.assert_not_called()
                        self.assertFalse(task.done())
                    finally:
                        finish_action.set()
                        await command
                    self.assertIs(await task, newer)
                owner._prioritize_control_recovery.assert_not_called()

    def test_attempted_local_scope_does_not_hide_new_priority_work(self):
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
        pending = namespace["has_priority_control_work"]
        attempted = parameters.RefreshScope(
            names=frozenset({"target"}),
            owners=frozenset({"weekly"}),
            recovery_relays=frozenset({"relay"}),
        )
        owner = SimpleNamespace(
            _routine_priority="measurement",
            _control_recovery=False,
            _pending_names={"target"},
            _pending_weekly_owners={"weekly"},
            _pending_relay_recovery={"relay"},
            _observations_restored=True,
            data=SimpleNamespace(restoration_read_names=Mock(return_value={"target"})),
            telemetry=SimpleNamespace(observed_inventory=()),
            _configuration_catalog=Mock(return_value=None),
        )
        self.assertTrue(pending(owner))
        self.assertFalse(pending(owner, allow_measurements=True, attempted=attempted))
        self.assertTrue(pending(owner, attempted=attempted))
        owner._routine_priority = None
        self.assertTrue(pending(owner, allow_measurements=True, attempted=attempted))
        owner._routine_priority = "measurement"
        for field in (
            "_pending_names",
            "_pending_weekly_owners",
            "_pending_relay_recovery",
        ):
            with self.subTest(field=field):
                getattr(owner, field).add("new")
                self.assertTrue(
                    pending(owner, allow_measurements=True, attempted=attempted)
                )
                getattr(owner, field).remove("new")
        owner._control_recovery = True
        self.assertTrue(pending(owner, allow_measurements=True, attempted=attempted))
        owner._control_recovery = False
        owner.data.restoration_read_names.return_value = {"new"}
        self.assertTrue(pending(owner, allow_measurements=True, attempted=attempted))

    def test_operating_timing_uses_completed_scoped_evidence(self):
        from math import ceil

        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "_operating_ids",
            "_operating_timing_key",
            "_reset_operating_timing",
            "_observe_operating_timing",
        }
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef) and node.name in names
        ]
        namespace = {
            "ceil": ceil,
            "is_operating_control": parameters.is_operating_control,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        owner_type = type(
            "TimingOwner",
            (SimpleNamespace,),
            {name: namespace[name] for name in names},
        )
        owner = owner_type(
            api=SimpleNamespace(
                parameter_timing=lambda: {"cooldown_seconds": 2},
            ),
            _operating_timing_context=None,
            _operating_timing_pending=set(),
            _operating_timing_cycles=[],
            _operating_timing_elapsed=0,
            _operating_timing_occupied=0,
        )
        now = datetime.now(UTC)
        previous = SimpleNamespace(
            controller="same",
            changeset=1,
            capabilities={"relay": None},
            configuration={
                "control": SimpleNamespace(
                    setting=SimpleNamespace(
                        name="HC1_Betriebsart", save=True, kind="select"
                    )
                )
            },
            observation_times=dict.fromkeys(("relay", "control"), now),
            incomplete=True,
            failed_objects=(("device", 0x7132),),
        )
        scope = parameters.RefreshScope(
            names=frozenset({"HC1_Betriebsart"}), relays=True, routine=True
        )
        metrics = {
            "sessions": 1,
            "elapsed_seconds": 3,
            "occupied_seconds": 2,
            "spacing_seconds": 2,
            "faulted": False,
            "deferred": False,
        }
        for kind in (
            "missing",
            "older",
            "deferred",
            "faulted",
            "changed",
            "controller",
            "layout",
            "unselected",
            "setting_only",
            "complete",
        ):
            with self.subTest(kind=kind):
                owner._reset_operating_timing()
                result = SimpleNamespace(**vars(previous))
                result.observation_times = dict.fromkeys(
                    ("relay", "control"), now + timedelta(seconds=1)
                )
                measured = dict(metrics)
                active_scope = scope
                if kind == "missing":
                    result.observation_times["relay"] = now
                elif kind == "older":
                    result.observation_times["relay"] = now - timedelta(seconds=1)
                elif kind in ("deferred", "faulted"):
                    measured[kind] = True
                elif kind == "changed":
                    result.capabilities = {}
                elif kind == "controller":
                    result.controller = "replacement"
                elif kind == "layout":
                    result.changeset = 2
                elif kind == "unselected":
                    active_scope = parameters.RefreshScope(routine=True)
                elif kind == "setting_only":
                    active_scope = replace(scope, relays=False)
                owner._observe_operating_timing(
                    previous, result, active_scope, measured
                )
                if kind in ("unselected", "setting_only"):
                    self.assertEqual(
                        owner._operating_timing_pending,
                        {"relay", "control"} if kind == "unselected" else {"relay"},
                    )
                    self.assertEqual(
                        owner._operating_timing_elapsed,
                        0 if kind == "unselected" else 5,
                    )
                self.assertEqual(
                    owner._operating_timing_cycles,
                    [(6, 5)] if kind == "complete" else [],
                )

    async def test_http_only_interruption_is_not_a_failed_bus_grant(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.parse(path.read_text(encoding="utf-8")).body
            if isinstance(node, ast.FunctionDef)
            and node.name == "_parameter_grant_failed"
        )
        namespace = {
            "VBusTransientError": parameters.VBusTransientError,
            "ConfigurationWriteUncertain": parameters.ConfigurationWriteUncertain,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        failed = namespace["_parameter_grant_failed"]
        for phase in ("telemetry", "acquisition", "response", "release"):
            with self.subTest(phase=phase):
                error = parameters.VBusTransientError("Interrupted", phase)
                wrapped = RuntimeError("Refresh failed")
                wrapped.__cause__ = error
                self.assertEqual(failed(error), phase != "telemetry")
                self.assertEqual(failed(wrapped), phase != "telemetry")
        self.assertFalse(failed(None))
        self.assertFalse(failed(parameters.VBusError("Identity changed")))
        for observed in (None, object()):
            error = parameters.ConfigurationWriteUncertain("partial", observed)
            error.__cause__ = parameters.VBusTransientError("Lost ack", "response")
            self.assertEqual(failed(error), observed is None)

    def recovery_owner(self, **fields):
        """Bind the actual interdependent recovery methods to one test owner."""
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "_known_manual_relays",
            "_prioritize_restored_overrides",
            "_prioritize_control_recovery",
        }
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef) and node.name in names
        ]
        self.assertEqual({method.name for method in methods}, names)
        namespace = {"OBSERVED_MODES": parameters.OBSERVED_MODES}
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        owner = type(
            "RecoveryOwner",
            (SimpleNamespace,),
            {name: namespace[name] for name in names},
        )
        return owner(**fields)

    async def test_scoped_recovery_does_not_expand_pending_demand(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name == "_request_control_recovery"
        )
        namespace = {}
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        coordinator = self.recovery_owner(
            _control_recovery=False,
            _pending_relay_recovery=set(),
            _pending_names={"target"},
            last_update_success=True,
            data=SimpleNamespace(
                known_relays={"manual": SimpleNamespace(current_option="Min", value=1)}
            ),
            _recovery_interval=Mock(return_value=timedelta(seconds=10)),
            runtime=SimpleNamespace(closing=False),
            hass=SimpleNamespace(async_create_task=Mock()),
            telemetry=SimpleNamespace(async_request_refresh=Mock()),
            async_request_refresh=Mock(),
        )
        request = namespace["_request_control_recovery"]
        request(coordinator, scoped=True)
        self.assertFalse(coordinator._control_recovery)
        self.assertEqual(coordinator._pending_names, {"target"})
        self.assertFalse(coordinator._pending_relay_recovery)
        coordinator.telemetry.async_request_refresh.assert_not_called()
        coordinator.async_request_refresh.assert_called_once()
        self.assertEqual(coordinator.update_interval, timedelta(seconds=10))
        # A real shared fault still enters normal transport recovery.
        request(coordinator)
        self.assertTrue(coordinator._control_recovery)
        self.assertEqual(coordinator._pending_relay_recovery, {"manual"})

    async def test_later_recovery_fault_does_not_restart_manual_pass(self):
        coordinator = self.recovery_owner(
            _control_recovery=False,
            _pending_relay_recovery=set(),
            last_update_success=True,
            data=SimpleNamespace(
                known_relays={
                    "manual": SimpleNamespace(current_option="Min", value=1),
                    "auto": SimpleNamespace(current_option="Auto", value=2),
                }
            ),
            _recovery_interval=Mock(return_value=timedelta(seconds=10)),
            runtime=SimpleNamespace(closing=False),
            hass=SimpleNamespace(async_create_task=Mock()),
            telemetry=SimpleNamespace(async_request_refresh=Mock()),
        )
        coordinator._prioritize_control_recovery()
        self.assertTrue(coordinator._control_recovery)
        self.assertEqual(coordinator._pending_relay_recovery, {"manual"})
        coordinator._pending_relay_recovery.clear()
        # The manual pass has succeeded; a later grant failed. Keep its
        # observations and continue the operational recovery plan.
        coordinator._prioritize_control_recovery()
        self.assertFalse(coordinator._pending_relay_recovery)
        coordinator._pending_relay_recovery.add("uncertain")
        coordinator._prioritize_control_recovery()
        self.assertEqual(coordinator._pending_relay_recovery, {"uncertain"})
        # Complete channel loss requires manual priority again.
        coordinator.last_update_success = False
        coordinator._prioritize_control_recovery()
        self.assertEqual(coordinator._pending_relay_recovery, {"manual", "uncertain"})
        coordinator.hass.async_create_task.assert_called_once()
        self.assertEqual(coordinator.update_interval, timedelta(seconds=10))

    async def test_restored_manual_priority_is_read_demand_only(self):
        snapshot = SimpleNamespace(
            known_relays={
                "manual": SimpleNamespace(current_option="Min", value=1),
                "off": SimpleNamespace(current_option="Off", value=0),
                "auto": SimpleNamespace(current_option="Auto", value=2),
                "unknown": SimpleNamespace(current_option=None, value=None),
                "fixed_min": SimpleNamespace(current_option=None, value=1),
            },
            known_settings={
                "target": SimpleNamespace(
                    setting=SimpleNamespace(name="Target"), owners=("timer",)
                ),
                "confirmed": SimpleNamespace(
                    setting=SimpleNamespace(name="Confirmed"), owners=()
                ),
            },
            capabilities={},
            configuration={},
        )
        coordinator = self.recovery_owner(
            data=snapshot,
            _control_recovery=False,
            _pending_relay_recovery=set(),
            _pending_names=set(),
            _pending_weekly_owners=set(),
            runtime=SimpleNamespace(
                configuration_changes={
                    "target": {"pending": True},
                    "confirmed": {"pending": False},
                    "foreign": {"pending": True},
                }
            ),
            last_update_success=False,
        )
        coordinator._prioritize_restored_overrides()
        self.assertEqual(
            coordinator._pending_relay_recovery, {"manual", "off", "fixed_min"}
        )
        self.assertEqual(coordinator._pending_names, {"Target"})
        self.assertEqual(coordinator._pending_weekly_owners, {"timer"})
        self.assertTrue(coordinator._control_recovery)
        self.assertFalse(coordinator.last_update_success)
        self.assertIs(coordinator.data, snapshot)
        self.assertFalse(snapshot.capabilities)
        self.assertFalse(snapshot.configuration)
        # No known override: normal first live refresh owns readiness.
        snapshot.known_relays = {
            "auto": SimpleNamespace(current_option="Auto", value=2)
        }
        coordinator._pending_relay_recovery.clear()
        coordinator._control_recovery = False
        coordinator._prioritize_restored_overrides()
        self.assertFalse(coordinator._pending_relay_recovery)
        self.assertFalse(coordinator._control_recovery)

    async def test_initial_observations_restore_once(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "_async_restore_initial_observations"
        )
        restore = AsyncMock()
        namespace = {"_async_restore_observations": restore}
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        owner = SimpleNamespace(
            _observations_restored=False, hass=object(), runtime=object()
        )
        initialize = namespace[method.name]
        await initialize(owner)
        self.assertTrue(owner._observations_restored)
        await initialize(owner)
        restore.assert_awaited_once_with(owner.hass, owner.runtime)

    async def test_runtime_options_preserve_existing_owner(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {"_reload_config", "_async_reload_entry"}
        methods = [
            node
            for node in ast.parse(path.read_text(encoding="utf-8")).body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in names
        ]
        self.assertEqual({method.name for method in methods}, names)
        namespace = {
            "CONF_VBUS_PASSWORD": "vbus_password",
            "CONF_KEEP_CONNECTED": "keep_connected",
            "CONF_VBUS_MAX_LOAD": "vbus_maximum_load",
            "CONF_VBUS_COMMAND_ONLY": importlib.import_module(
                f"{PACKAGE}.const"
            ).CONF_VBUS_COMMAND_ONLY,
            "CONF_SCAN_INTERVAL": "scan_interval",
            "DEFAULT_HTTP_MINIMUM_INTERVAL": 0,
            "communication_options": importlib.import_module(
                f"{PACKAGE}.const"
            ).communication_options,
            "TIMING_OPTIONS": importlib.import_module(
                f"{PACKAGE}.const"
            ).TIMING_OPTIONS,
            "datetime": datetime,
            "UTC": UTC,
            "CONF_DASHBOARD": "enable_dashboard",
            "CONF_VBUS_PERFORMANCE": "periodic_vbus_performance_test",
            "CONF_ENGINEERING": "show_engineering",
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        reload_config = namespace["_reload_config"]
        normalize = namespace["communication_options"]
        listener = namespace["_async_reload_entry"]
        # Published 1.3.3 options must survive startup without new keys.
        legacy = {
            "vbus_password": "local-test",
            "keep_connected": True,
            "enable_dashboard": False,
            "show_engineering": False,
            "periodic_vbus_performance_test": False,
        }
        self.assertEqual(normalize(legacy), legacy)
        self.assertEqual(normalize({}), {})
        for key, value, expected in (
            ("vbus_operational_minimum_seconds", 0, 0),
            ("vbus_operational_minimum_seconds", 2, 0),
            ("vbus_operational_minimum_seconds", 30, 30),
            ("static_refresh_seconds", 900, 900),
            ("structural_refresh_seconds", 900, 900),
            ("structural_refresh_seconds", 0, 900),
            ("structural_refresh_seconds", 60, 60),
            ("performance_recalibration_days", 30, 30),
            ("performance_recalibration_days", True, 7),
            ("http_packet_freshness_seconds", 0, 0),
            ("http_packet_freshness_seconds", 60, 60),
            ("http_packet_freshness_seconds", 3601, 0),
        ):
            self.assertEqual(normalize({key: value}), {key: expected})
        explicit = {**legacy, "vbus_maximum_load": 20}
        self.assertEqual(normalize(explicit), explicit)
        self.assertEqual(
            normalize({**legacy, "vbus_maximum_load": 99}),
            {**legacy, "vbus_maximum_load": 0},
        )
        self.assertEqual(normalize({**legacy, "automatic_timing": True}), legacy)
        # Missing and explicit automatic load are the same effective config.
        base = SimpleNamespace(data={"scan_interval": 60}, options=legacy)
        automatic = SimpleNamespace(
            data=base.data, options={**legacy, "vbus_maximum_load": 0}
        )
        self.assertEqual(reload_config(base), reload_config(automatic))
        for key, (default, _, _) in namespace["TIMING_OPTIONS"].items():
            same = SimpleNamespace(data=base.data, options={**legacy, key: default})
            self.assertEqual(reload_config(base), reload_config(same))
        command_only_off = SimpleNamespace(
            data=base.data, options={**legacy, "vbus_command_only_test": False}
        )
        self.assertEqual(reload_config(base), reload_config(command_only_off))
        reload_entry = AsyncMock()
        hass = SimpleNamespace(
            config_entries=SimpleNamespace(async_reload=reload_entry)
        )
        entry = SimpleNamespace(
            entry_id="resol",
            data={"host": "gateway", "scan_interval": 60},
            options={},
        )
        report = {"status": "complete"}
        performance = SimpleNamespace(periodic=False, latest=report, active=True)
        discovery = importlib.import_module(f"{PACKAGE}.discovery")
        http_timing = discovery.HttpTiming(minimum_interval=60)
        http_timing.start("gateway", 2, datetime.now(UTC))
        telemetry = SimpleNamespace(
            http_timing=http_timing,
            data={},
            http_timing_evidence=Mock(return_value=("gateway", 2, 0)),
            _apply_http_timing=Mock(),
        )
        runtime = SimpleNamespace(
            coordinator=telemetry,
            closing=False,
            reload_config=reload_config(entry),
            performance_test=performance,
            notify_capture=Mock(),
        )
        entry.runtime_data = runtime
        entry.options = {
            "vbus_password": "",
            "keep_connected": True,
            "enable_dashboard": False,
            "show_engineering": True,
            "periodic_vbus_performance_test": True,
            "automatic_timing": True,
        }
        await listener(hass, entry)
        self.assertIs(entry.runtime_data, runtime)
        self.assertIs(runtime.performance_test, performance)
        self.assertIs(performance.latest, report)
        self.assertTrue(performance.active)
        self.assertTrue(performance.periodic)
        self.assertTrue(http_timing.periodic)
        self.assertTrue(http_timing.active)
        runtime.notify_capture.assert_called_once()
        reload_entry.assert_not_awaited()
        entry.options["periodic_vbus_performance_test"] = False
        await listener(hass, entry)
        self.assertFalse(performance.periodic)
        self.assertTrue(performance.active)
        self.assertFalse(http_timing.periodic)
        self.assertTrue(http_timing.active)
        self.assertEqual(http_timing.interval("gateway"), 60)
        telemetry._apply_http_timing.assert_not_called()
        reload_entry.assert_not_awaited()
        for key, value in (
            ("automatic_timing", False),
            ("vbus_minimum_cooldown", 2),
            ("vbus_background_gap", 6),
            ("vbus_idle_timeout", 20),
            ("operational_refresh_interval", 45),
        ):
            with self.subTest(obsolete=key):
                entry.options = {key: value}
                reload_entry.reset_mock()
                await listener(hass, entry)
                reload_entry.assert_not_awaited()
        for key, value in (
            ("vbus_password", "changed"),
            ("keep_connected", False),
            ("vbus_maximum_load", 20),
            ("vbus_command_only_test", True),
            ("scan_interval", 90),
            ("enable_dashboard", True),
            ("future_option", True),
            ("vbus_operational_minimum_seconds", 30),
            ("static_refresh_seconds", 300),
            ("structural_refresh_seconds", 1200),
            ("performance_recalibration_days", 14),
            ("http_packet_freshness_seconds", 60),
        ):
            with self.subTest(key=key):
                entry.options = {key: value}
                reload_entry.reset_mock()
                await listener(hass, entry)
                reload_entry.assert_awaited_once_with(entry.entry_id)
        entry.options = {}
        entry.data["scan_interval"] = 120
        reload_entry.reset_mock()
        await listener(hass, entry)
        reload_entry.assert_awaited_once_with(entry.entry_id)

    async def test_command_identity_reuses_only_exact_retained_binding(self):
        current = telemetry()
        previous = module(1)
        inventory = parameters.device_inventory({**current, **previous})
        controller = parameters.find_profile(inventory)[1]
        target = parameters.find_device(inventory, 0x6651)
        cap = SimpleNamespace(controller=controller, device=target)
        observations = {
            key: (endpoint, datetime.now(UTC)) for key, endpoint in previous.items()
        }
        merged = parameters.identity_telemetry(current, observations, cap)
        self.assertEqual(merged, {**current, **previous})
        cap.registration_source = "activation_and_observed_module"
        self.assertIsNone(parameters.identity_telemetry(current, observations, cap))
        self.assertEqual(
            parameters.identity_telemetry(merged, observations, cap), merged
        )
        cap.registration_source = "controller_flags"
        self.assertIsNone(parameters.identity_telemetry({}, observations, cap))
        self.assertIsNone(parameters.identity_telemetry(current, {}, cap))
        for conflict in (
            telemetry(channel="01", source="Other controller"),
            telemetry(address="6651", source="Other module"),
        ):
            self.assertIsNone(
                parameters.identity_telemetry(
                    {**current, **conflict}, observations, cap
                )
            )

    async def test_capture_distinguishes_control_wait_from_http_outage(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        method = next(
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "_async_capture_grant"
        )
        read = AsyncMock()
        namespace = {
            "asyncio": asyncio,
            "DISCOVERY_BATCH_GAP_SECONDS": 1,
            "VBusError": parameters.VBusError,
            "VBusTransientError": parameters.VBusTransientError,
            "run_parameter_job": read,
            "partial": partial,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"),
            namespace,
        )
        telemetry = SimpleNamespace(last_update_success=True)
        checks = 0

        async def wait():
            nonlocal checks
            checks += 1
            if checks == 2:
                telemetry.last_update_success = False

        coordinator = SimpleNamespace(
            runtime=SimpleNamespace(
                stop_capture=False, capture_wakeup=SimpleNamespace(wait=wait)
            ),
            telemetry=telemetry,
            _control_recovery=True,
            _pending_relay_recovery={"manual"},
            _capture_turn=SimpleNamespace(wait=wait, clear=Mock()),
            has_priority_control_work=Mock(return_value=True),
            async_refresh=AsyncMock(),
        )
        with self.assertRaisesRegex(
            parameters.VBusTransientError, "Controller telemetry is unavailable"
        ):
            await asyncio.wait_for(
                namespace["_async_capture_grant"](coordinator, None, ()),
                timeout=2,
            )
        self.assertEqual(checks, 2)
        read.assert_not_awaited()
        coordinator.async_refresh.assert_not_awaited()

        # A completed ordinary turn wakes the exact waiting grant immediately,
        # without waiting for the old periodic priority recheck.
        namespace["parameter_read_slot"] = parameters.parameter_read_slot
        coordinator._capture_turn = asyncio.Event()
        coordinator.runtime.capture_wakeup = asyncio.Event()
        coordinator.telemetry.last_update_success = True
        coordinator.telemetry.data = {}
        coordinator.last_update_success = True
        coordinator._lock = asyncio.Lock()
        coordinator._check_open = Mock()
        coordinator._background_read_gap = Mock(return_value=0)
        coordinator.hass = object()
        coordinator.api = SimpleNamespace(
            parameter_cooldown_remaining=Mock(return_value=0),
            parameter_load_wait=Mock(return_value=0),
            read_configuration_batch=Mock(),
        )
        capture = SimpleNamespace(
            controller="owner", changeset=1, packed_days={}, catalog=None
        )
        read.return_value = {"value": 1}
        task = asyncio.create_task(
            namespace["_async_capture_grant"](coordinator, capture, {"value": 1})
        )
        await asyncio.sleep(0)
        read.assert_not_awaited()
        coordinator.has_priority_control_work.return_value = False
        coordinator._capture_turn.set()
        self.assertEqual(await asyncio.wait_for(task, timeout=1), {"value": 1})
        read.assert_awaited_once()

        # Stop remains distinct from granting permission to do a read.
        read.reset_mock()
        coordinator.has_priority_control_work.return_value = True
        task = asyncio.create_task(
            namespace["_async_capture_grant"](coordinator, capture, {"value": 1})
        )
        await asyncio.sleep(0)
        coordinator.runtime.stop_capture = True
        coordinator._capture_turn.set()
        self.assertIsNone(await asyncio.wait_for(task, timeout=1))
        read.assert_not_awaited()

    async def test_cancelled_executor_drains_before_releasing_ownership(self):
        started = asyncio.Event()
        finish = asyncio.Event()

        async def execute(*args):
            started.set()
            await finish.wait()
            return "read"

        hass = SimpleNamespace(async_add_executor_job=execute)
        task = asyncio.create_task(parameters.run_parameter_job(hass, Mock()))
        await started.wait()
        task.cancel()
        await asyncio.sleep(0)
        self.assertFalse(task.done())
        finish.set()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_background_slot_waits_without_holding_foreground_lock(self):
        lock = asyncio.Lock()
        api = SimpleNamespace(parameter_cooldown_remaining=Mock(side_effect=(5, 3, 0)))
        waits = []

        async def normal_traffic(delay):
            self.assertFalse(lock.locked())
            async with lock:
                waits.append(delay)

        with patch.object(parameters.asyncio, "sleep", side_effect=normal_traffic):
            async with parameters.parameter_read_slot(lock, api, 5):
                self.assertTrue(lock.locked())
                self.assertEqual(waits, [5, 3])
        self.assertFalse(lock.locked())
        self.assertEqual(api.parameter_cooldown_remaining.call_count, 3)
        async with parameters.parameter_read_slot(lock, api):
            self.assertTrue(lock.locked())
        self.assertEqual(api.parameter_cooldown_remaining.call_count, 3)

    async def test_optional_read_slot_does_not_wait_past_operating_deadline(self):
        lock = asyncio.Lock()
        api = SimpleNamespace(parameter_cooldown_remaining=Mock(return_value=10))
        remaining = 5

        def admit(delay):
            self.assertTrue(lock.locked())
            return delay < remaining

        with patch.object(parameters.asyncio, "sleep", new_callable=AsyncMock) as sleep:
            async with parameters.parameter_read_slot(
                lock, api, 5, admission=admit
            ) as admitted:
                self.assertFalse(admitted)
            sleep.assert_not_awaited()

        # A legal wait can become obsolete while a foreground owner uses
        # the bus. Recheck at the next boundary instead of taking the grant.
        api.parameter_cooldown_remaining.side_effect = (3, 0)
        remaining = 5

        async def elapse(delay):
            nonlocal remaining
            self.assertFalse(lock.locked())
            self.assertEqual(delay, 3)
            remaining = 0

        with patch.object(parameters.asyncio, "sleep", side_effect=elapse):
            async with parameters.parameter_read_slot(
                lock, api, 5, admission=admit
            ) as admitted:
                self.assertFalse(admitted)

        remaining = 5
        api.parameter_cooldown_remaining.side_effect = None
        api.parameter_cooldown_remaining.return_value = 0
        async with parameters.parameter_read_slot(
            lock, api, 5, admission=admit
        ) as admitted:
            self.assertTrue(admitted)
            self.assertTrue(lock.locked())
        self.assertFalse(lock.locked())

    async def test_optional_read_slot_can_stop_without_consuming_grant(self):
        lock = asyncio.Lock()
        wakeup = asyncio.Event()
        waiting = asyncio.Event()
        api = SimpleNamespace(parameter_cooldown_remaining=Mock(return_value=30))

        original_wait = wakeup.wait

        async def wait_for_stop():
            waiting.set()
            await original_wait()

        async def capture():
            async with parameters.parameter_read_slot(
                lock, api, 5, wakeup=wakeup
            ) as admitted:
                self.assertFalse(admitted)

        with patch.object(wakeup, "wait", side_effect=wait_for_stop):
            task = asyncio.create_task(capture())
            await asyncio.wait_for(waiting.wait(), timeout=1)
            async with lock:
                wakeup.set()
            await asyncio.wait_for(task, timeout=1)
        api.parameter_cooldown_remaining.assert_called_once_with(5)
        self.assertFalse(lock.locked())

    def test_background_gap_preserves_transport_failure_backoff(self):
        owner = parameters.RelayParameters("gateway", "password")
        with (
            patch.object(parameters, "monotonic", return_value=100),
            patch.object(parameters, "SESSION_GAP_SECONDS", 1.5),
        ):
            self.assertEqual(owner.cooldown_remaining(5), 0)
            owner._next_session = 101.5
            self.assertEqual(owner.cooldown_remaining(), 1.5)
            self.assertEqual(owner.cooldown_remaining(5), 5)
            owner._failure_streak = 3
            owner._next_session = 110
            self.assertEqual(owner.cooldown_remaining(5), 10)

    def test_partial_http_loss_recovers_only_commissioned_controller(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name in ("http_recovery_reason", "_update_http_cadence")
        ]
        namespace = {
            "find_profile": parameters.find_profile,
            "device_inventory": parameters.device_inventory,
            "timedelta": timedelta,
            "MIN_SCAN_INTERVAL": 5,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        reason = namespace["http_recovery_reason"]
        cadence = namespace["_update_http_cadence"]
        controller = telemetry()
        identity = parameters.find_profile(parameters.device_inventory(controller))[1]
        self.assertIsNotNone(identity)
        module_only = module(1)
        self.assertIsNone(reason(module_only))
        self.assertIsNone(reason(controller, identity))
        self.assertIsNone(reason({**controller, **module_only}, identity))
        self.assertEqual(reason({}, identity), "empty_snapshot")
        self.assertEqual(
            reason(module_only, identity), "controller_identity_unconfirmed"
        )
        self.assertEqual(
            reason({**controller, **telemetry(channel="01")}, identity),
            "controller_identity_unconfirmed",
        )
        # The existing HTTP owner remains independent, retains its configured
        # cadence and never promotes the missing controller to live authority.
        owner = SimpleNamespace(
            update_interval=timedelta(seconds=33),
            _normal_http_interval=None,
            http_recovery_reason=None,
        )
        for _ in range(2):
            cadence(owner, reason(module_only, identity))
            self.assertEqual(owner.update_interval, timedelta(seconds=5))
            self.assertEqual(owner._normal_http_interval, timedelta(seconds=33))
        cadence(owner, reason(controller, identity))
        self.assertEqual(owner.update_interval, timedelta(seconds=33))
        self.assertIsNone(owner._normal_http_interval)
        self.assertIsNone(owner.http_recovery_reason)

    async def test_command_preflight_uses_binding_without_http_wait(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "custom_components/deltasol/__init__.py"
        )
        names = {
            "_has_current_module_presence",
            "action_binding",
            "has_action_identity",
            "async_action_telemetry",
        }
        methods = [
            node
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in names
        ]
        namespace = {
            "identity_telemetry": parameters.identity_telemetry,
            "HomeAssistantError": ValueError,
        }
        exec(  # noqa: S102
            compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"),
            namespace,
        )
        current, previous = telemetry(), module(1)
        full = {**current, **previous}
        inventory = parameters.device_inventory(full)
        capability = SimpleNamespace(
            controller=parameters.find_profile(inventory)[1],
            device=parameters.find_device(inventory, 0x6651),
        )
        owner = SimpleNamespace(
            data=current,
            telemetry_observations={
                key: (endpoint, datetime.now(UTC)) for key, endpoint in previous.items()
            },
            observed_inventory=parameters.device_inventory(current),
            last_update_success=True,
            async_refresh=AsyncMock(),
        )
        for name in names:
            setattr(owner, name, types.MethodType(namespace[name], owner))
        owner.action_binding = Mock(wraps=owner.action_binding)
        self.assertTrue(owner.has_action_identity(capability))
        self.assertTrue(owner.has_action_identity(capability))
        owner.action_binding.assert_called_once_with(capability)
        previous_observations = owner.telemetry_observations
        owner.telemetry_observations = {}
        self.assertFalse(owner.has_action_identity(capability))
        owner.telemetry_observations = previous_observations
        self.assertTrue(owner.has_action_identity(capability))
        self.assertFalse(owner.has_action_identity(capability, current))
        self.assertEqual(await owner.async_action_telemetry(capability), full)
        owner.async_refresh.assert_not_awaited()
        capability.registration_source = "activation_and_observed_module"
        owner.action_telemetry = current
        namespace["device_inventory"] = parameters.device_inventory
        self.assertFalse(owner.has_action_identity(capability))
        with self.assertRaisesRegex(ValueError, "unavailable"):
            await owner.async_action_telemetry(capability)
        owner.async_refresh.assert_awaited_once()
        owner.data = full
        owner.observed_inventory = inventory
        # A cached module row is insufficient when presence lookup is absent.
        self.assertFalse(owner.has_action_identity(capability))
        owner.action_telemetry = full
        self.assertTrue(owner.has_action_identity(capability))
        self.assertEqual(await owner.async_action_telemetry(capability), full)
        self.assertEqual(owner.async_refresh.await_count, 2)
        # Independent direct wire presence may admit the existing live
        # registration/changeset check; old or wrong-source packets may not.
        owner.action_telemetry = current
        key = inventory[capability.device][0]
        _, (destination, _, command, _) = parameters.http_field_identity(key, full[key])
        packet = SimpleNamespace(
            source=capability.device.address,
            destination=destination,
            command=command,
        )
        namespace.update(
            find_device=parameters.find_device,
            http_field_identity=parameters.http_field_identity,
            monotonic=lambda: 100.0,
            MIN_SCAN_INTERVAL=5,
        )
        owner.api = SimpleNamespace(
            dedicated_passive_stream=True,
            product_details={"serial": capability.device.serial},
            passive_broadcast_snapshot=Mock(
                return_value=(1, 0, [(packet, 99.0, 1)], ())
            ),
        )
        self.assertTrue(owner.has_action_identity(capability))
        owner.api.passive_broadcast_snapshot.return_value = (
            1,
            0,
            [(packet, 89.0, 1)],
            (),
        )
        self.assertFalse(owner.has_action_identity(capability))
        owner.api.passive_broadcast_snapshot.return_value = (
            1,
            0,
            [(packet, 99.0, 1)],
            (),
        )
        owner.data = current
        owner.observed_inventory = parameters.device_inventory(current)
        self.assertFalse(owner.has_action_identity(capability))
        owner.data = full
        owner.observed_inventory = inventory
        capability.registration_source = "controller_flags"
        owner.async_refresh.reset_mock()
        owner.last_update_success = False
        with self.assertRaisesRegex(ValueError, "unavailable"):
            await owner.async_action_telemetry(capability)
        owner.last_update_success = True
        owner.data = {**current, **telemetry(address="6651", source="Other")}
        owner.observed_inventory = parameters.device_inventory(owner.data)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            await owner.async_action_telemetry(capability)
        owner.async_refresh.assert_not_awaited()

    async def test_foreground_action_runs_between_discovery_grants(self):
        lock = asyncio.Lock()
        first_started = asyncio.Event()
        finish_first = asyncio.Event()
        order = []

        async def execute(function, *args):
            if not order:
                first_started.set()
                await finish_first.wait()
            return function(*args)

        source = self.coordinator(Mock())
        source.hass.async_add_executor_job = execute
        health = {"sessions": 0, "occupied_grant_seconds": 0.0}

        def measured_batches(*args):
            def read(name):
                order.append(name)
                health["sessions"] += 1
                health["occupied_grant_seconds"] += 2

            yield lambda: read("first")
            yield lambda: read("second")
            return "verified"

        source.api.relay_discovery_batches = measured_batches
        source.api.parameter_transport_health = lambda: dict(health)
        metrics = {
            "sessions": 0,
            "elapsed_seconds": 0.0,
            "occupied_seconds": 0.0,
            "faulted": False,
        }

        async def action():
            async with lock:
                order.append("action")
                health["sessions"] += 1
                health["occupied_grant_seconds"] += 10

        refresh = asyncio.create_task(
            parameters.refresh_relay_modes(source, lock, grant_metrics=metrics)
        )
        await first_started.wait()
        foreground = asyncio.create_task(action())
        await asyncio.sleep(0)
        finish_first.set()
        self.assertEqual(await refresh, "verified")
        await foreground
        self.assertEqual(order, ["first", "action", "second"])
        self.assertEqual(metrics["occupied_seconds"], 4)
        self.assertEqual(metrics["sessions"], 2)
        self.assertEqual(health["occupied_grant_seconds"], 14)
        self.assertFalse(metrics["faulted"])

    async def test_read_plan_cannot_commit_during_foreground_action(self):
        async def exercise(checkpoint):
            lock = asyncio.Lock()
            grant_started = asyncio.Event()
            finish_grant = asyncio.Event()
            action_started = asyncio.Event()
            finish_action = asyncio.Event()
            committed = False
            published = Mock()
            snapshot = parameters.RelayDiscovery(None, {}, {})

            async def execute(function, *args):
                grant_started.set()
                await finish_grant.wait()
                return function(*args)

            def batches(*args, **kwargs):
                yield lambda: None
                if checkpoint:
                    yield snapshot
                return snapshot

            def guard():
                if committed:
                    raise parameters.VBusError("superseded")

            async def action():
                nonlocal committed
                async with lock:
                    action_started.set()
                    await finish_action.wait()
                    committed = True

            source = self.coordinator(Mock())
            source.hass.async_add_executor_job = execute
            source.api.relay_discovery_batches = batches
            refresh = asyncio.create_task(
                parameters.refresh_relay_modes(
                    source, lock, guard=guard, progress=published
                )
            )
            await grant_started.wait()
            foreground = asyncio.create_task(action())
            await asyncio.sleep(0)
            finish_grant.set()
            await action_started.wait()
            try:
                await asyncio.sleep(0)
                await asyncio.sleep(0)
                self.assertFalse(refresh.done())
                published.assert_not_called()
            finally:
                finish_action.set()
                await foreground
            with self.assertRaisesRegex(parameters.VBusError, "superseded"):
                await refresh
            published.assert_not_called()

        for checkpoint in (False, True):
            with self.subTest(checkpoint=checkpoint):
                await exercise(checkpoint)

    async def test_progress_respects_guard_before_publishing(self):
        source = self.coordinator(Mock())
        snapshot = parameters.RelayDiscovery(None, {}, {})
        published = Mock()
        superseded = False

        def first():
            nonlocal superseded
            superseded = True

        def batches(*args, **kwargs):
            self.assertTrue(kwargs["progressive"])
            yield first
            yield snapshot
            return snapshot

        def guard():
            if superseded:
                raise parameters.VBusError("superseded")

        source.api.relay_discovery_batches = batches
        with self.assertRaisesRegex(parameters.VBusError, "superseded"):
            await parameters.refresh_relay_modes(
                source, guard=guard, progress=published
            )
        published.assert_not_called()

    async def test_progress_is_published_before_next_grant(self):
        source = self.coordinator(Mock())
        snapshot = parameters.RelayDiscovery(None, {}, {})
        order = []

        def batches(*args, **kwargs):
            self.assertTrue(kwargs["progressive"])
            yield lambda: order.append("first")
            yield snapshot
            yield lambda: order.append("second")
            return snapshot

        source.api.relay_discovery_batches = batches
        result = await parameters.refresh_relay_modes(
            source, progress=lambda data: order.append(data)
        )
        self.assertIs(result, snapshot)
        self.assertEqual(order, ["first", snapshot, "second"])

    async def test_budget_deferral_does_not_wait_or_consume_a_grant(self):
        source = self.coordinator(Mock())
        snapshot = parameters.RelayDiscovery(None, {}, {})
        source.api.parameter_load_wait = Mock(return_value=45)
        source.hass.async_add_executor_job = AsyncMock()

        def batches(*args, **kwargs):
            try:
                yield lambda: None
            except parameters.ReadDeferred:
                return snapshot

        source.api.relay_discovery_batches = batches
        metrics = {"deferred": False}
        result = await parameters.refresh_relay_modes(
            source,
            asyncio.Lock(),
            previous=snapshot,
            scope=parameters.RefreshScope(routine=True),
            progress=Mock(),
            background_gap=0,
            grant_metrics=metrics,
        )
        self.assertIs(result, snapshot)
        self.assertTrue(metrics["deferred"])
        source.hass.async_add_executor_job.assert_not_awaited()

    async def test_inventory_admission_rechecked_before_each_grant(self):
        source = self.coordinator(Mock())
        snapshot = parameters.RelayDiscovery(None, {}, {})
        order = []
        allowed = True

        def batches(*args, **kwargs):
            yield lambda: order.append("first")
            yield snapshot
            try:
                yield lambda: order.append("second")
            except parameters.ReadDeferred:
                return snapshot

        def progress(data):
            nonlocal allowed
            self.assertIs(data, snapshot)
            allowed = False

        source.api.relay_discovery_batches = batches
        source.api.parameter_transport_health = Mock(return_value={})
        metrics = {"deferred": False, "faulted": False}
        result = await parameters.refresh_relay_modes(
            source,
            asyncio.Lock(),
            previous=snapshot,
            scope=parameters.RefreshScope(routine=True),
            progress=progress,
            grant_metrics=metrics,
            admission=lambda *, wait: allowed,
        )
        self.assertIs(result, snapshot)
        self.assertEqual(order, ["first"])
        self.assertTrue(metrics["deferred"])

    async def test_stopped_refresh_does_not_retry_failed_grant(self):
        closing = False

        def operation(*args):
            nonlocal closing
            closing = True
            raise parameters.VBusTransientError("Connection failed", "connect")

        def guard():
            if closing:
                raise parameters.VBusError("Parameter owner is unloading")

        read = Mock(side_effect=operation)
        with (
            patch.object(parameters.asyncio, "sleep", new_callable=AsyncMock) as sleep,
            self.assertRaisesRegex(parameters.VBusError, "owner is unloading"),
        ):
            await parameters.refresh_relay_modes(self.coordinator(read), guard=guard)
        read.assert_called_once()
        sleep.assert_not_awaited()

    async def test_commissioned_refresh_interrupts_first_failed_grant(self):
        failure = parameters.VBusTransientError(
            "VBus bus acquisition failed", "acquire"
        )
        operation = Mock(side_effect=failure)
        source = self.coordinator(operation)

        def batches(*args, **kwargs):
            self.assertTrue(kwargs["interrupt_on_failure"])
            yield lambda: operation()
            self.fail("Started an optional grant after a channel fault")

        source.api.relay_discovery_batches = batches
        with self.assertRaises(parameters.VBusTransientError):
            await parameters.refresh_relay_modes(source, interrupt_on_failure=True)
        operation.assert_called_once()
        source.api.parameter_cooldown_remaining.assert_called_once_with()

    async def test_initial_refresh_attempts_only_once(self):
        operation = Mock(
            side_effect=parameters.VBusTransientError(
                "VBus bus acquisition failed", "acquire"
            )
        )
        with self.assertRaises(parameters.VBusTransientError):
            await parameters.refresh_relay_modes(
                self.coordinator(operation), initial=True
            )
        operation.assert_called_once()

    async def test_relay_read_recovers_before_update_failure(self):
        failure = parameters.VBusTransientError(
            "VBus parameter response failed", "response"
        )
        operation = Mock(side_effect=[failure, failure, "verified"])
        source = self.coordinator(operation)
        with patch.object(parameters, "RELAY_READ_ATTEMPTS", 3):
            result = await parameters.refresh_relay_modes(source)
        self.assertEqual(result, "verified")
        self.assertEqual(operation.call_count, 3)

    async def test_relay_outage_remains_a_failure(self):
        failure = parameters.VBusTransientError(
            "VBus gateway connection failed", "connect"
        )
        operation = Mock(side_effect=failure)
        with (
            patch.object(parameters, "RELAY_READ_ATTEMPTS", 3),
            self.assertRaises(parameters.VBusTransientError),
        ):
            await parameters.refresh_relay_modes(self.coordinator(operation))
        self.assertEqual(operation.call_count, 3)

    async def test_relay_authoritative_negative_is_not_retried(self):
        operation = Mock(return_value={})
        result = await parameters.refresh_relay_modes(self.coordinator(operation))
        self.assertEqual(result, {})
        operation.assert_called_once()

    async def test_relay_authentication_failure_is_not_retried(self):
        operation = Mock(
            side_effect=parameters.VBusError(
                "VBus gateway rejected connection or credentials"
            )
        )
        with self.assertRaises(parameters.VBusError):
            await parameters.refresh_relay_modes(self.coordinator(operation))
        operation.assert_called_once()


class NativeFunctionInventoryTests(unittest.TestCase):
    def test_topology_and_weekly_allocation_without_editable_settings(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        values = {
            "Solar_SystemId": (3416, 20201),
            "Solar_Kol1_Sensor1_Nr": (3536, 0),
            "Solar_Kol2_Sensor1_Nr": (3550, 3),
            "Solar_Kol3_Sensor1_Nr": (3564, 4),
            "Solar_Sp1_Sensor1_Nr": (3576, 2),
            "Solar_Sp1_Aktiviert_Modus": (3604, 0),
            "Wsu1_Belegt": (18414, 1),
            "Wsu1_Schaltuhr_Woche_Initialisiert": (18418, 0),
            "Wsu2_Belegt": (18427, 0),
            "Wsu2_Schaltuhr_Woche_Initialisiert": (18431, 1),
        }
        definitions = tuple(
            catalog.Definition(
                name,
                index,
                "unspecified",
                "Number",
                {"type_chain": ["Number"], "rpt_storage": "preferences"},
            )
            for name, (index, _) in values.items()
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        profile = replace(parameters.PROFILES[0], settings=(), weekly_owners=())
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        layout = dict(parameters.selector_layout(profile, (), vendor))
        self.assertEqual(layout, {name: index for name, (index, _) in values.items()})
        hints = {
            name: parameters.ParameterObservation(index, raw, "read")
            for name, (index, raw) in values.items()
        }
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            selector_hints=hints,
            selector_total=len(layout),
        )
        functions = snapshot.native_functions(vendor)
        # Menu-backed exact read-only preference, not a writer contract.
        name = "Solar_Kol1_TestPreference"
        preference = catalog.Definition(
            name,
            40001,
            "unspecified",
            "Number",
            {
                "type_chain": ["Number"],
                "rpt_storage": "preferences",
                "menu_refs": [{"menu": "Solar_Kol1"}],
                "struct_ref": "Solar_Kol1",
                "storeFactor": "0.1",
                "displayFactor": "0.1",
            },
        )
        proxy_name = "Solar_Kol1_TestTemperature"
        proxy = catalog.Definition(
            proxy_name,
            40010,
            "abstract",
            "TemperatureProxy",
            {
                "type_chain": ["TemperatureProxy"],
                "rpt_storage": "abstract",
                "menu_refs": [{"menu": "Solar_Kol1"}],
                "struct_ref": "Solar_Kol1",
                "selector_ref": "TemperatureHysteresisSelector",
                "compound_parent_read_candidate": True,
            },
            "non_value_definition",
        )
        unit = catalog.Definition(
            "TemperatureHysteresisSelector",
            60,
            "unspecified",
            "VtTemperatureHysteresisSelector",
            {
                "type_chain": ["VtTemperatureHysteresisSelector"],
                "rpt_storage": "preferences",
                "value_text": [
                    {"value": None, "id": "Celsius", "label": "°C"},
                    {"value": None, "id": "Fahrenheit", "label": "°F"},
                ],
            },
        )
        child = catalog.Definition(
            proxy_name + "_C",
            40011,
            "unspecified",
            "TemperatureCelsiusShort",
            {
                "type_chain": ["TemperatureCelsiusShort", "Number"],
                "rpt_storage": "preferences",
                "struct_ref": "Solar_Kol1",
                "compound_ref": proxy_name,
                "storeFactor": "0.1",
                "displayFactor": "0.1",
                "unit": "°C",
            },
        )
        readable_catalog = catalog.Catalog(
            source.digest, (*definitions, preference, proxy, unit, child), source
        )
        readonly = replace(
            snapshot,
            selector_hints={
                **hints,
                name: parameters.ParameterObservation(40001, 125, "read"),
                proxy_name: parameters.ParameterObservation(40010, 650, "read"),
                unit.name: parameters.ParameterObservation(60, 0, "read"),
                child.name: parameters.ParameterObservation(40011, 650, "read"),
            },
        )
        plan = dict(
            parameters.reference_selector_layout(
                (), readable_catalog, readonly.selector_hints, profile=profile
            )
        )
        self.assertEqual(plan[name], 40001)
        self.assertEqual(plan[proxy_name], 40010)
        self.assertEqual(plan[unit.name], 60)
        self.assertEqual(plan[child.name], 40011)
        general = catalog.Definition(
            "GeneralDuration",
            40020,
            "unspecified",
            "Time",
            {
                "type_chain": ["Time"],
                "rpt_storage": "preferences",
                "menu_refs": [{"menu": "SDKarte"}],
            },
        )
        general_catalog = catalog.Catalog(
            source.digest, (*readable_catalog.definitions, general), source
        )
        self.assertIn(
            general.name,
            dict(
                parameters.reference_selector_layout(
                    (), general_catalog, readonly.selector_hints, profile=profile
                )
            ),
        )
        general_snapshot = replace(
            readonly,
            selector_hints={
                **readonly.selector_hints,
                general.name: parameters.ParameterObservation(40020, 60, "read"),
            },
        )
        self.assertEqual(
            general_snapshot.native_readable_controller_settings(general_catalog)[
                general.name
            ]["raw"],
            60,
        )
        self.assertEqual(
            general_snapshot.native_readable_hardware_settings(
                general_catalog, (controller,)
            )["controller"][general.name]["raw"],
            60,
        )
        self.assertEqual(
            general_snapshot.native_readable_hardware_settings(general_catalog, ()),
            {},
        )
        controller_rows = general_snapshot.native_readable_controller_settings(
            general_catalog
        )
        expected_hardware = general_snapshot.native_readable_hardware_settings(
            general_catalog, (controller,)
        )
        # Membership must agree with the full native projection without
        # evaluating values; diagnostic reuse must not mutate the source rows.
        with patch.object(
            parameters.RelayDiscovery,
            "native_readable_preferences",
            side_effect=AssertionError("registry must not decode preferences"),
        ):
            self.assertEqual(
                general_snapshot.native_readable_hardware_groups(
                    general_catalog, (controller,)
                ),
                set(expected_hardware),
            )
            self.assertEqual(
                general_snapshot.native_readable_hardware_groups(general_catalog, ()),
                set(),
            )
        before = dict(controller_rows)
        with patch.object(
            parameters.RelayDiscovery,
            "native_readable_controller_settings",
            side_effect=AssertionError("controller rows already projected"),
        ):
            self.assertEqual(
                general_snapshot.native_readable_hardware_settings(
                    general_catalog, (controller,), controller_settings=controller_rows
                ),
                expected_hardware,
            )
        self.assertEqual(controller_rows, before)
        input_type = catalog.Definition(
            "Sensor_Modul1_S1_Type",
            41000,
            "unspecified",
            "Number",
            {
                "type_chain": ["Number"],
                "rpt_storage": "preferences",
                "struct_ref": "Sensor_Modul1_S1",
                "menu_refs": [{"menu": "EingaengeAusgaenge_Eingaenge_Modul1_S1"}],
            },
        )
        input_offset = replace(input_type, name="Sensor_Modul1_S1_Offset", index=41001)
        hardware_catalog = catalog.Catalog(
            source.digest,
            (*general_catalog.definitions, input_type, input_offset),
            source,
        )
        input_registry_calls = []

        def input_registry(bound_catalog):
            input_registry_calls.append(bound_catalog)
            return {input_type.name: ("M1/S1", 41000, ("M1", "input/S1"), "Number", {})}

        hardware_profile = replace(profile, native_input_registry=input_registry)
        self.assertEqual(
            parameters.native_hardware_preference_layout(
                hardware_profile, hardware_catalog, {"controller"}
            ),
            {},
        )
        hardware_fields = parameters.native_hardware_preference_layout(
            hardware_profile, hardware_catalog, {"M1"}
        )["M1"]
        self.assertTrue(hardware_fields[input_type.name][2])
        self.assertFalse(hardware_fields[input_offset.name][2])
        self.assertIs(
            parameters.native_hardware_preference_layout(
                hardware_profile, hardware_catalog, {"M1"}
            )["M1"],
            hardware_fields,
        )
        self.assertEqual(len(input_registry_calls), 1)
        self.assertIs(input_registry_calls[0], hardware_catalog)
        replacement = replace(hardware_catalog)
        self.assertIsNot(
            parameters.native_hardware_preference_layout(
                hardware_profile, replacement, {"M1"}
            )["M1"],
            hardware_fields,
        )
        self.assertIsNot(
            parameters.native_hardware_preference_layout(
                replace(hardware_profile), hardware_catalog, {"M1"}
            )["M1"],
            hardware_fields,
        )
        self.assertEqual(len(input_registry_calls), 3)
        # Exact identity of the input layout matters even for read-only
        # configuration. A foreign catalogue must not supply a cached value.
        role_layout = hardware_profile.native_input_registry(hardware_catalog)
        input_snapshot = replace(
            general_snapshot,
            profile=hardware_profile,
            input_layout=role_layout,
            input_catalog_status="catalog_verified",
            input_catalog_digest=hardware_catalog.digest,
            input_roles={
                input_type.name: (
                    parameters.ParameterObservation(41000, 2, "read"),
                    None,
                )
            },
        )

        def input_row(state):
            return state.native_readable_preferences(
                hardware_catalog,
                {input_type.name: input_type},
                {},
                input_fields={input_type.name},
            )[input_type.name]

        self.assertEqual(input_row(input_snapshot)["quality"], "read")
        self.assertEqual(input_row(input_snapshot)["value"], 2)
        retained = replace(
            input_snapshot,
            cached_hardware=frozenset({("input", input_type.name)}),
        )
        self.assertEqual(input_row(retained)["quality"], "cached")
        for incompatible in (
            replace(input_snapshot, input_catalog_digest=None),
            replace(input_snapshot, input_catalog_digest="foreign"),
            replace(input_snapshot, input_catalog_status="not_confirmed"),
            replace(input_snapshot, input_layout={}),
            replace(
                input_snapshot,
                input_layout={
                    input_type.name: ("M1/S1", 41001, ("M1", "input/S1"), "Number", {})
                },
            ),
        ):
            row = input_row(incompatible)
            self.assertEqual(row["quality"], "not_confirmed")
            self.assertIsNone(row["value"])
            self.assertIsNone(row["raw"])
        hardware_plan = dict(
            parameters.reference_selector_layout(
                (),
                hardware_catalog,
                readonly.selector_hints,
                profile=hardware_profile,
                hardware_groups={"M1"},
            )
        )
        self.assertIn(input_offset.name, hardware_plan)
        self.assertNotIn(input_type.name, hardware_plan)
        settings = readonly.native_readable_function_settings(
            readable_catalog, functions
        )["Solar_Kol1"]
        self.assertEqual(settings[proxy_name]["value"], 65)
        self.assertEqual(settings[proxy_name]["source_parameter"], child.name)
        self.assertEqual(settings[proxy_name]["unit"], "°C")
        self.assertNotIn(child.name, settings)
        planned = replace(
            readonly, selector_plan=SimpleNamespace(catalog=readable_catalog)
        )
        projected = planned.native_readable_function_settings(
            readable_catalog, functions
        )
        self.assertEqual(projected["Solar_Kol1"], settings)
        projected["Solar_Kol1"][proxy_name]["value"] = -1
        with patch.object(
            parameters.RelayDiscovery,
            "native_readable_preferences",
            side_effect=AssertionError("identical snapshot must reuse projection"),
        ):
            self.assertEqual(
                planned.native_readable_function_settings(
                    readable_catalog, {"Solar_Kol1": functions["Solar_Kol1"]}
                )["Solar_Kol1"],
                settings,
            )
        renewed = replace(
            planned,
            selector_hints={
                **planned.selector_hints,
                child.name: parameters.ParameterObservation(40011, 660, "read"),
            },
        )
        self.assertEqual(
            renewed.native_readable_function_settings(readable_catalog, functions)[
                "Solar_Kol1"
            ][proxy_name]["quality"],
            "value_conflict",
        )
        for missing in (unit.name, child.name):
            incomplete = replace(
                readonly,
                selector_hints={
                    field: observation
                    for field, observation in readonly.selector_hints.items()
                    if field != missing
                },
            )
            unresolved = incomplete.native_readable_function_settings(
                readable_catalog, functions
            )["Solar_Kol1"][proxy_name]
            self.assertIsNone(unresolved["value"])
            self.assertIsNone(unresolved["unit"])
            self.assertEqual(unresolved["raw"], 650)
            self.assertEqual(unresolved["quality"], "raw_only")
        conflicted = replace(
            readonly,
            selector_hints={
                **readonly.selector_hints,
                child.name: parameters.ParameterObservation(40011, 660, "read"),
            },
        )
        self.assertEqual(
            conflicted.native_readable_function_settings(readable_catalog, functions)[
                "Solar_Kol1"
            ][proxy_name]["quality"],
            "value_conflict",
        )
        cached_variant = replace(readonly, cached_selectors=frozenset({unit.name}))
        self.assertEqual(
            cached_variant.native_readable_function_settings(
                readable_catalog, functions
            )["Solar_Kol1"][proxy_name]["quality"],
            "cached",
        )
        self.assertIn(
            proxy_name,
            parameters.invalidate_native_function_context(
                readable_catalog,
                readonly.selector_hints,
                {unit.name: parameters.ParameterObservation(60, 1, "read")},
                frozenset(),
                profile=profile,
            ),
        )
        row = readonly.native_readable_function_settings(readable_catalog, functions)[
            "Solar_Kol1"
        ][name]
        self.assertEqual(row["value"], 12.5)
        self.assertEqual(row["quality"], "read")
        self.assertEqual(row["write_access"], "not_confirmed")
        self.assertEqual(row["applicability"], "not_confirmed")
        condition = config.Dependency("Solar_Kol1_Sensor1_Nr", 3536, (1,))
        contract = config.Setting(
            name,
            40001,
            "Test preference",
            "number",
            True,
            limits=("0", "100", "0.1", "0.1"),
            installed_by=condition,
        )
        self.assertEqual(
            readonly.native_preference_applicability(
                readable_catalog, preference, (contract,)
            ),
            "inactive",
        )
        enabled = replace(
            readonly,
            selector_hints={
                **readonly.selector_hints,
                condition.name: parameters.ParameterObservation(3536, 1, "read"),
            },
        )
        self.assertEqual(
            enabled.native_preference_applicability(
                readable_catalog, preference, (contract,)
            ),
            "applicable",
        )
        self.assertEqual(
            replace(
                enabled, cached_selectors=frozenset({condition.name})
            ).native_preference_applicability(
                readable_catalog, preference, (contract,)
            ),
            "not_confirmed",
        )
        cached = replace(readonly, cached_selectors=frozenset({name}))
        self.assertEqual(
            cached.native_readable_function_settings(readable_catalog, functions)[
                "Solar_Kol1"
            ][name]["quality"],
            "cached",
        )
        structural = [("structure", 1)]
        preference = [(f"preference{index}", 100 + index) for index in range(20)]
        batch, cursor = parameters.selector_read_turn(
            structural,
            [*structural, *preference],
            None,
            {},
            frozenset(),
            {},
            profile,
            0,
        )
        self.assertEqual(list(batch.items()), [*structural, *preference[:15]])
        self.assertEqual(cursor, 0)
        batch, cursor = parameters.selector_read_turn(
            structural,
            [*structural, *preference],
            None,
            {"structure": parameters.ParameterObservation(1, 1, "read")},
            frozenset(),
            {},
            profile,
            cursor,
        )
        self.assertIn("structure", batch)
        self.assertEqual(len(batch), parameters.INITIAL_SELECTORS_PER_REFRESH)
        self.assertEqual(functions["Solar_Kol1"]["status"], "configured")
        self.assertEqual(functions["Solar_Kol1"]["primary_reference"], 0)
        self.assertEqual(functions["Solar_Kol3"]["status"], "unused")
        self.assertEqual(functions["Solar_Sp1"]["activity_mode"], "disabled")
        self.assertEqual(functions["Wsu1"]["status"], "configured")
        self.assertFalse(functions["Wsu1"]["initialized"])
        flags, days = config.WeeklyProgram.layout(1)
        day_name, day_index = next(iter(days.items()))
        weekly_definitions = tuple(
            catalog.Definition(
                field,
                index,
                "unspecified",
                "Boolean",
                {"type_chain": ["Boolean"], "rpt_storage": "preferences"},
            )
            for field, index in flags.items()
        ) + (
            catalog.Definition(
                day_name,
                day_index,
                "unspecified",
                "Blob",
                {
                    "type_chain": ["Blob"],
                    "size_bytes": 12,
                    "rpt_storage": "preferences",
                },
            ),
        )
        weekly_catalog = catalog.Catalog(
            source.digest,
            tuple(d for d in definitions if d.name not in flags) + weekly_definitions,
            source,
        )
        selected, packed, stable = parameters.prepare_selector_read_batch(
            {day_name: day_index}, weekly_catalog
        )
        self.assertEqual(selected, {**flags, day_name: day_index})
        self.assertEqual(packed, {day_name: flags})
        self.assertEqual(stable, {flag: [day_name] for flag in flags})
        words = config.parse_weekly_day("08:00-10:00")
        weekly_snapshot = replace(
            snapshot,
            selector_hints={
                **hints,
                **{
                    field: parameters.ParameterObservation(index, 1, "read")
                    for field, index in flags.items()
                },
                day_name: parameters.ParameterObservation(
                    day_index, words[0], "read", words
                ),
            },
        )
        week = weekly_snapshot.native_functions(weekly_catalog)["Wsu1"]
        self.assertTrue(week["initialized"])
        self.assertIn(
            day_name,
            dict(
                parameters.reference_selector_layout(
                    (), weekly_catalog, weekly_snapshot.selector_hints, profile=profile
                )
            ),
        )
        self.assertEqual(
            weekly_snapshot.native_readable_weekly_days(weekly_catalog, week)[day_name][
                "value"
            ],
            "08:00-10:00",
        )
        self.assertEqual(
            replace(
                weekly_snapshot, cached_selectors=frozenset({day_name})
            ).native_readable_weekly_days(weekly_catalog, week)[day_name]["quality"],
            "cached",
        )
        self.assertEqual(
            weekly_snapshot.native_readable_weekly_days(
                weekly_catalog, {**week, "initialized": False}
            ),
            {},
        )
        # A retained editor at a different wire index must not hide a
        # verified read-only day in the current native weekly layout.
        stale_editor = config.Setting(
            day_name,
            day_index + 1,
            "Monday",
            "text",
            True,
            weekly_slot=1,
        )
        stale_cap = config.ConfigurationCapability(
            stale_editor, controller, controller, 0x2734DABC, words
        )
        stale_week = replace(
            weekly_snapshot, configuration={stale_cap.unique_id: stale_cap}
        )
        self.assertEqual(
            stale_week.native_readable_weekly_days(weekly_catalog, week)[day_name][
                "value"
            ],
            "08:00-10:00",
        )
        self.assertEqual(functions["Wsu2"]["status"], "unused")
        self.assertIsNone(functions["Wsu2"]["initialized"])
        self.assertNotIn("Wsu0", functions)
        references = snapshot.native_reference_observations(vendor, functions)
        self.assertIn(
            ("sensor_reference", "Solar_Kol1_Sensor1_Nr", 0),
            references["Solar_Kol1"],
        )
        verified = snapshot.native_verified_references(vendor, functions, references)
        self.assertNotIn("Solar_Kol1", verified)
        self.assertEqual(
            verified["Solar_Kol2"], {("sensor_reference", "Solar_Kol2_Sensor1_Nr", 3)}
        )
        unknown = replace(
            snapshot,
            cached_selectors=frozenset({"Solar_SystemId", "Wsu1_Belegt"}),
        ).native_functions(vendor)
        self.assertEqual(unknown["Solar_Kol1"]["status"], "unknown")
        self.assertEqual(unknown["Wsu1"]["status"], "unknown")
        self.assertIsNone(unknown["Wsu1"]["initialized"])
        empty = replace(
            snapshot,
            selector_hints={
                **hints,
                "Solar_SystemId": parameters.ParameterObservation(3416, 1, "read"),
            },
        ).native_functions(vendor)
        self.assertEqual(empty["Solar_Kol1"]["status"], "unused")
        self.assertEqual(empty["Solar_Sp1"]["status"], "unused")

        # A newly configured object must not inherit a previously read
        # sensor assignment, store mode or weekly initialization.
        old_hints = {
            **hints,
            "Solar_SystemId": parameters.ParameterObservation(3416, 1, "read"),
        }
        fresh = {
            "Solar_SystemId": parameters.ParameterObservation(3416, 20201, "read"),
            "Wsu2_Belegt": parameters.ParameterObservation(18427, 1, "read"),
            "Solar_Kol1_Sensor1_Nr": hints["Solar_Kol1_Sensor1_Nr"],
        }
        cached = parameters.invalidate_native_function_context(
            vendor, old_hints, fresh, frozenset(), profile=profile
        )
        self.assertIn("Solar_Kol2_Sensor1_Nr", cached)
        self.assertIn("Solar_Sp1_Aktiviert_Modus", cached)
        self.assertIn("Wsu2_Schaltuhr_Woche_Initialisiert", cached)
        self.assertNotIn("Wsu1_Schaltuhr_Woche_Initialisiert", cached)
        self.assertNotIn("Solar_Kol1_Sensor1_Nr", cached)
        reconfigured = replace(
            snapshot,
            selector_hints={**old_hints, **fresh},
            cached_selectors=cached,
        )
        functions = reconfigured.native_functions(vendor)
        self.assertEqual(functions["Solar_Kol1"]["primary_reference"], 0)
        self.assertIsNone(functions["Solar_Kol2"]["primary_reference"])
        self.assertIsNone(functions["Solar_Sp1"]["activity_mode"])
        self.assertEqual(functions["Wsu2"]["status"], "configured")
        self.assertIsNone(functions["Wsu2"]["initialized"])
        references = reconfigured.native_reference_observations(vendor, functions)
        verified = reconfigured.native_verified_references(
            vendor, functions, references
        )
        self.assertNotIn("Solar_Kol2", verified)

        reread = {
            "Solar_Kol2_Sensor1_Nr": parameters.ParameterObservation(3550, 4, "read"),
            "Wsu2_Schaltuhr_Woche_Initialisiert": parameters.ParameterObservation(
                18431, 0, "read"
            ),
        }
        recovered = replace(
            reconfigured,
            selector_hints={**reconfigured.selector_hints, **reread},
            cached_selectors=parameters.invalidate_native_function_context(
                vendor, reconfigured.selector_hints, reread, cached, profile=profile
            ),
        )
        functions = recovered.native_functions(vendor)
        self.assertEqual(functions["Solar_Kol2"]["primary_reference"], 4)
        self.assertFalse(functions["Wsu2"]["initialized"])
        references = recovered.native_reference_observations(vendor, functions)
        self.assertEqual(
            recovered.native_verified_references(vendor, functions, references)[
                "Solar_Kol2"
            ],
            {("sensor_reference", "Solar_Kol2_Sensor1_Nr", 4)},
        )

    def test_solar_instance_uses_native_number_not_registration_position(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        root = "Solar_Wf4"
        alias = "Solar_Wf2_Bypass"
        other = "Solar_Wf4_ExtWT_Sensor1_Nr"
        definitions = (
            catalog.Definition(
                root + "_Type",
                4769,
                "unspecified",
                "Solar_WfX_Type",
                {
                    "type_chain": ["Solar_WfX_Type"],
                    "rpt_storage": "preferences",
                    "value_text": [{"id": "Frei"}, {"id": "Bypass"}],
                },
            ),
            catalog.Definition(
                root + "_Nr",
                4770,
                "unspecified",
                "Number",
                {"type_chain": ["Number"], "rpt_storage": "preferences"},
            ),
            catalog.Definition(
                alias + "_Sensor1_Nr",
                3927,
                "unspecified",
                "SensorNr",
                {"type_chain": ["SensorNr"], "rpt_storage": "preferences"},
            ),
            catalog.Definition(
                other,
                4241,
                "unspecified",
                "SensorNr",
                {"type_chain": ["SensorNr"], "rpt_storage": "preferences"},
            ),
            catalog.Definition(
                alias + "_Aktiviert_Modus",
                3919,
                "unspecified",
                "ActivityMode",
                {"type_chain": ["ActivityMode"], "rpt_storage": "preferences"},
            ),
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        profile = replace(parameters.PROFILES[0], settings=(), weekly_owners=())
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        hints = {
            definition.name: parameters.ParameterObservation(
                definition.index, value, "read"
            )
            for definition, value in zip(definitions, (1, 2, 4, 8, 2), strict=True)
        }
        layout = parameters.selector_layout(profile, (), vendor)
        self.assertEqual(
            parameters.reference_selector_layout(
                layout, vendor, hints, profile=profile
            ),
            [
                *layout,
                (alias + "_Aktiviert_Modus", 3919),
                (alias + "_Sensor1_Nr", 3927),
            ],
        )
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            selector_hints=hints,
            selector_total=len(hints),
        )
        functions = snapshot.native_functions(vendor)
        self.assertEqual(functions[root]["native_alias"], alias)
        self.assertEqual(functions[root]["activity_mode"], "switch_controlled")
        historical = replace(
            snapshot, cached_selectors=frozenset({alias + "_Aktiviert_Modus"})
        ).native_functions(vendor)
        self.assertIsNone(historical[root]["activity_mode"])
        self.assertEqual(
            snapshot.native_reference_observations(vendor, functions),
            {root: {("sensor_reference", alias + "_Sensor1_Nr", 4)}},
        )
        fresh = {root + "_Nr": parameters.ParameterObservation(4770, 1, "read")}
        invalidated = parameters.invalidate_native_function_context(
            vendor, hints, fresh, frozenset(), profile=profile
        )
        self.assertIn(alias + "_Sensor1_Nr", invalidated)
        self.assertNotIn(other, invalidated)

        generic = catalog.Definition(
            root + "_Aktiviert_Modus",
            4775,
            "unspecified",
            "ActivityMode",
            {"type_chain": ["ActivityMode"], "rpt_storage": "preferences"},
        )
        with_generic = catalog.Catalog(source.digest, (*definitions, generic), source)
        live = replace(
            snapshot,
            selector_hints={
                **hints,
                generic.name: parameters.ParameterObservation(4775, 1, "read"),
            },
        )
        self.assertEqual(
            live.native_functions(with_generic)[root]["activity_mode"],
            "switch_controlled",
        )
        for unresolved in (
            replace(live, cached_selectors=frozenset({root + "_Nr"})),
            replace(live, cached_selectors=frozenset({alias + "_Aktiviert_Modus"})),
            replace(
                live,
                selector_hints={
                    **live.selector_hints,
                    root + "_Nr": parameters.ParameterObservation(4770, 4, "read"),
                },
            ),
        ):
            self.assertIsNone(
                unresolved.native_functions(with_generic)[root]["activity_mode"]
            )
        no_alias_activity = catalog.Catalog(
            source.digest,
            tuple(
                d
                for d in (*definitions, generic)
                if d.name != alias + "_Aktiviert_Modus"
            ),
            source,
        )
        self.assertIsNone(
            live.native_functions(no_alias_activity)[root]["activity_mode"]
        )

    def test_dedicated_solar_aliases_cover_exact_instance_limits(self):
        for kind, limit in (
            ("Roehrenkollektor", 3),
            ("Bypass", 3),
            ("CsBypass", 1),
            ("Frostschutz", 3),
            ("ExtWT", 5),
            ("Zieltemperatur", 1),
            ("Bereitschaft", 1),
            ("DrainBack", 1),
        ):
            for number in range(1, limit + 1):
                self.assertEqual(
                    bx_plus.bx_plus_function_alias("solar_optional", kind, number),
                    f"Solar_Wf{number}_{kind}",
                )
            for number in (None, 0, limit + 1):
                self.assertIsNone(
                    bx_plus.bx_plus_function_alias("solar_optional", kind, number)
                )
            self.assertIsNone(bx_plus.bx_plus_function_alias("arrangement", kind, 1))
        self.assertEqual(
            bx_plus.bx_plus_function_alias("solar_optional", "Drainback", 1),
            "Solar_Wf1_DrainBack",
        )
        self.assertIsNone(
            bx_plus.bx_plus_function_alias("solar_optional", "Drainback", 2)
        )

    def test_inventory_without_settings_and_cached_or_mismatched_selectors(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        root = "Anlage_Wf7"
        source = catalog.source_for(0x7112, 0x2734DABC)
        definitions = (
            catalog.Definition(
                root + "_Type",
                8065,
                "unspecified",
                "Anlage_WfX_Type",
                {
                    "type_chain": ["Anlage_WfX_Type"],
                    "rpt_storage": "preferences",
                    "value_text": [
                        {"id": "Frei"},
                        {"id": "Parallelrelais"},
                        {"id": "Mischer"},
                        {"id": "Boilerladung"},
                        {"id": "Fehlerrelais"},
                        {"id": "Waermeaustausch"},
                        {"id": "Feststoffkessel"},
                        {"id": "ZirkulationDeprecated"},
                        {"id": "Ruecklaufanhebung"},
                        {"id": "Funktionsblock"},
                    ],
                },
            ),
            catalog.Definition(
                root + "_Nr",
                8066,
                "unspecified",
                "Number",
                {"type_chain": ["Number"], "rpt_storage": "preferences"},
            ),
            catalog.Definition(
                root + "_Aktiviert_Modus",
                8072,
                "unspecified",
                "ActivityMode",
                {"type_chain": ["ActivityMode"], "rpt_storage": "preferences"},
            ),
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        profile = replace(parameters.PROFILES[0], settings=(), weekly_owners=())
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        layout = parameters.selector_layout(profile, (), vendor)
        self.assertEqual(layout, [(d.name, d.index) for d in definitions])
        hints = {
            d.name: parameters.ParameterObservation(d.index, raw, "read")
            for d, raw in zip(definitions, (9, 4, 2), strict=True)
        }
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            selector_hints=hints,
            selector_total=len(layout),
        )
        expected = {
            "slot": 7,
            "family": "arrangement",
            "type": "Funktionsblock",
            "type_index": 8065,
            "type_value": 9,
            "status": "configured",
            "number": 4,
            "activity_mode": "switch_controlled",
        }
        self.assertEqual(snapshot.native_functions(vendor), {root: expected})
        cached = replace(
            snapshot, cached_selectors=frozenset({root + "_Type"})
        ).native_functions(vendor)[root]
        self.assertEqual(cached["status"], "unknown")
        self.assertIsNone(cached["activity_mode"])
        self.assertIsNone(cached["number"])
        for value, index, state, status in (
            (0, 8065, "read", "unused"),
            (9, 8064, "read", "unknown"),
            (None, 8065, "read_refused", "unknown"),
            (99, 8065, "read", "unknown"),
        ):
            with self.subTest(value=value, index=index, state=state):
                item = replace(
                    snapshot,
                    selector_hints={
                        **hints,
                        root + "_Type": parameters.ParameterObservation(
                            index, value, state
                        ),
                    },
                ).native_functions(vendor)[root]
                self.assertEqual(item["status"], status)
                self.assertIsNone(item["activity_mode"])
                self.assertIsNone(item["number"])
        self.assertEqual(replace(snapshot, changeset=0).native_functions(vendor), {})
        changed = {root + "_Type": parameters.ParameterObservation(8065, 1, "read")}
        cached = parameters.invalidate_native_function_context(
            vendor, hints, changed, frozenset()
        )
        self.assertEqual(cached, {root + "_Nr", root + "_Aktiviert_Modus"})
        current = replace(
            snapshot,
            selector_hints={**hints, **changed},
            cached_selectors=cached,
        ).native_functions(vendor)[root]
        self.assertEqual(current["type"], "Parallelrelais")
        self.assertIsNone(current["number"])
        self.assertIsNone(current["activity_mode"])
        changed[root + "_Nr"] = parameters.ParameterObservation(8066, 2, "read")
        self.assertEqual(
            parameters.invalidate_native_function_context(
                vendor, hints, changed, frozenset()
            ),
            {root + "_Aktiviert_Modus"},
        )
        reference = catalog.Definition(
            root + "_Sensor1_Nr",
            8076,
            "unspecified",
            "SensorNr",
            {"type_chain": ["SensorNr"], "rpt_storage": "preferences"},
        )
        vendor = catalog.Catalog(source.digest, (*definitions, reference), source)
        self.assertEqual(
            parameters.reference_selector_layout(layout, vendor, {}),
            layout,
        )
        self.assertEqual(
            parameters.reference_selector_layout(layout, vendor, hints),
            [*layout, (reference.name, reference.index)],
        )
        self.assertEqual(
            parameters.reference_selector_layout(
                layout,
                vendor,
                {root + "_Type": parameters.ParameterObservation(8065, 0, "read")},
            ),
            layout,
        )
        snapshot = replace(
            snapshot,
            selector_hints={
                **hints,
                reference.name: parameters.ParameterObservation(8076, 3, "read"),
            },
        )
        functions = snapshot.native_functions(vendor)
        self.assertEqual(
            snapshot.native_reference_observations(vendor, functions),
            {root: {("sensor_reference", reference.name, 3)}},
        )
        for row, cached_names, quality in (
            (None, frozenset(), "not_confirmed"),
            (
                parameters.ParameterObservation(8076, None, "read_refused"),
                frozenset(),
                "read_refused",
            ),
            (
                parameters.ParameterObservation(8075, 3, "read"),
                frozenset(),
                "layout_mismatch",
            ),
            (
                parameters.ParameterObservation(8076, 3, "read"),
                frozenset({reference.name}),
                "cached",
            ),
        ):
            with self.subTest(quality=quality):
                current = replace(
                    snapshot,
                    selector_hints={
                        **hints,
                        **({reference.name: row} if row is not None else {}),
                    },
                    cached_selectors=cached_names,
                )
                observed = current.native_reference_observations(vendor, functions)
                self.assertEqual(
                    observed, {root: {("sensor_reference", reference.name, None)}}
                )
                self.assertEqual(
                    current.native_reference_quality(vendor, observed[root]),
                    {reference.name: quality},
                )
        expanded = parameters.reference_selector_layout(
            layout, vendor, snapshot.selector_hints, profile=profile
        )
        snapshot = replace(snapshot, selector_total=len(expanded))
        stored = snapshot.inventory_checkpoint()
        restored = parameters.RelayDiscovery.restore_inventory(
            stored, profile, controller, snapshot.changeset, vendor
        )
        self.assertEqual(restored.selector_hints, snapshot.selector_hints)
        self.assertEqual(restored.cached_selectors, snapshot.selector_hints.keys())
        self.assertEqual(restored.selector_coverage["observed"], 0)
        self.assertEqual(restored.selector_coverage["pending"], 0)
        self.assertEqual(restored.native_functions(vendor)[root]["status"], "unknown")
        stored["selectors"][reference.name][0] += 1
        restored = parameters.RelayDiscovery.restore_inventory(
            stored, profile, controller, snapshot.changeset, vendor
        )
        self.assertNotIn(reference.name, restored.selector_hints)
        self.assertEqual(restored.selector_coverage["pending"], 1)
        cached = parameters.invalidate_native_function_context(
            vendor, snapshot.selector_hints, changed, frozenset()
        )
        self.assertIn(reference.name, cached)
        self.assertEqual(
            replace(snapshot, cached_selectors=cached).native_reference_observations(
                vendor, functions
            ),
            {root: {("sensor_reference", reference.name, None)}},
        )
        self.assertEqual(
            replace(snapshot, changeset=0).native_reference_observations(
                vendor, functions
            ),
            {},
        )

    def test_field_arrangement_identity_during_warm_revalidation(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalog.source_for(0x7112, 0x2734DABC)
        profile = replace(parameters.PROFILES[0], settings=(), weekly_owners=())
        controller = parameters_configuration.DeviceIdentity(
            0, 0x7112, "Controller", "gateway"
        )
        kinds = (
            "Frei",
            "Parallelrelais",
            "Mischer",
            "Boilerladung",
            "Fehlerrelais",
            "Waermeaustausch",
            "Feststoffkessel",
            "ZirkulationDeprecated",
            "Ruecklaufanhebung",
            "Funktionsblock",
        )
        # Independent native capture of the mixed installed arrangement;
        # slot 8 is free despite a retained instance number.
        records = (
            (6, 1, 1),
            (9, 1, 1),
            (1, 1, 1),
            (1, 2, 1),
            (9, 2, 1),
            (9, 3, 2),
            (9, 4, 1),
            (0, 5, 2),
        )
        definitions = []
        hints = {}
        for slot, (kind, number, activity) in enumerate(records, 1):
            root = f"Anlage_Wf{slot}"
            index = 6559 + (slot - 1) * 251
            for suffix, offset, raw, native_type in (
                ("Type", 0, kind, "Anlage_WfX_Type"),
                ("Nr", 1, number, "Number"),
                ("Aktiviert_Modus", 7, activity, "ActivityMode"),
            ):
                name = root + "_" + suffix
                metadata = {
                    "type_chain": [native_type],
                    "rpt_storage": "preferences",
                }
                if suffix == "Type":
                    metadata["value_text"] = [{"id": item} for item in kinds]
                definitions.append(
                    catalog.Definition(
                        name, index + offset, "unspecified", native_type, metadata
                    )
                )
                hints[name] = parameters.ParameterObservation(
                    index + offset, raw, "read"
                )
        # Extend the same layout with the field assignment ordinals and
        # exact native sensor roles. Reciprocal role words are independent
        # fixture values, not a claim of captured live actuator evidence.
        words = {}

        def add_word(name, index, value, native_type="Number"):
            words[name] = (index, value)
            definitions.append(
                catalog.Definition(
                    name,
                    index,
                    "unspecified",
                    native_type,
                    {"type_chain": [native_type], "rpt_storage": "preferences"},
                )
            )

        output_roles = {}
        for slot, relay in enumerate((1, 2, 3, 4, 16, 15, 17), 1):
            root = f"Anlage_Wf{slot}"
            offset = (slot - 1) * 251
            role = 19 | (slot << 8)
            add_word(root + "_Relais1_Nr", 6592 + offset, slot, "AktorNr")
            add_word(root + "_Relais1_Funktion", 6593 + offset, role)
            base = 2660 + (slot - 1) * 5
            add_word(f"Aktor{slot}_Funktion", base, role)
            add_word(f"Aktor{slot}_RelaisNr", base + 1, relay)
            add_word(f"Aktor{slot}_AusgangNr", base + 2, 0)
            output_slot = f"controller/R{relay}" if relay < 15 else f"M1/R{relay - 14}"
            index = 1971 + 14 * (relay - 1) if relay < 15 else 2167 + 14 * (relay - 15)
            output_roles[output_slot] = (
                parameters.ParameterObservation(index, role, "read"),
                None,
            )
        for slot, sensor, raw in (
            (1, 1, 1),
            (1, 2, 2),
            (6, 1, 22),
            (6, 2, 22),
            (6, 3, 1),
            (6, 4, 22),
            (7, 1, 6),
        ):
            offset = (slot - 1) * 251
            add_word(
                f"Anlage_Wf{slot}_Sensor{sensor}_Nr",
                6576 + offset + 4 * (sensor - 1),
                raw,
                "SensorNr",
            )
        for slot, flag, index, value in (
            (6, "OThermostat1", 6705, 1),
            (6, "OThermostat2", 6706, 0),
            (6, "ODifferenz", 6704, 1),
            (7, "OThermostat1", 6705, 1),
        ):
            add_word(
                f"Anlage_Wf{slot}_Funktionsblock_{flag}",
                index + (slot - 1) * 251,
                value,
            )
        add_word(
            "Anlage_Wf6_Aktiviert_SensorSchalter_Nr", 6568 + 5 * 251, 24, "SensorNr"
        )
        hints.update(
            {
                name: parameters.ParameterObservation(index, value, "read")
                for name, (index, value) in words.items()
            }
        )
        vendor = catalog.Catalog(source.digest, tuple(definitions), source)
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            selector_hints=hints,
            selector_total=len(hints),
            cached_selectors=frozenset(hints),
            output_roles=output_roles,
            module_flags={
                "M1": {
                    "Modul1_Aktiviert": parameters.ParameterObservation(191, 1, "read"),
                    "Modul1_Vorhanden": parameters.ParameterObservation(193, 1, "read"),
                }
            },
        )
        expected = (
            ("Feststoffkessel", 1),
            ("Funktionsblock", 1),
            ("Parallelrelais", 1),
            ("Parallelrelais", 2),
            ("Funktionsblock", 2),
            ("Funktionsblock", 3),
            ("Funktionsblock", 4),
        )
        retained = snapshot.native_functions(vendor)
        for slot, (kind, number) in enumerate(expected, 1):
            function = retained[f"Anlage_Wf{slot}"]
            self.assertEqual(function["status"], "unknown")
            self.assertIsNone(function["type"])
            self.assertIsNone(function["number"])
            self.assertIsNone(function["activity_mode"])
            self.assertEqual(
                function["retained_identity"], {"type": kind, "number": number}
            )
        self.assertNotIn("retained_identity", retained["Anlage_Wf8"])
        self.assertEqual(snapshot.native_reference_observations(vendor, retained), {})
        # A newly read changed type must not borrow the old instance number.
        changed = "Anlage_Wf6_Type"
        partial = replace(
            snapshot,
            selector_hints={
                **hints,
                changed: parameters.ParameterObservation(7814, 1, "read"),
            },
            cached_selectors=frozenset(hints) - {changed},
        ).native_functions(vendor)["Anlage_Wf6"]
        self.assertEqual(partial["type"], "Parallelrelais")
        self.assertIsNone(partial["number"])
        self.assertNotIn("retained_identity", partial)
        current = replace(snapshot, cached_selectors=frozenset())
        live = current.native_functions(vendor)
        for slot, (kind, number) in enumerate(expected, 1):
            function = live[f"Anlage_Wf{slot}"]
            self.assertEqual((function["type"], function["number"]), (kind, number))
            self.assertEqual(function["status"], "configured")
            self.assertNotIn("retained_identity", function)
        self.assertEqual(live["Anlage_Wf8"]["status"], "unused")
        self.assertIsNone(live["Anlage_Wf8"]["number"])
        observations = current.native_reference_observations(vendor, live)
        verified = current.native_verified_references(vendor, live, observations)
        for slot, relay in enumerate((1, 2, 3, 4, 16, 15, 17), 1):
            root = f"Anlage_Wf{slot}"
            self.assertIn(
                ("relay_assignment", root + "_Relais1_Nr", relay), verified[root]
            )
        for slot, sensor, raw in (
            (1, 1, 1),
            (1, 2, 2),
            (6, 1, 22),
            (6, 3, 1),
            (6, 4, 22),
            (7, 1, 6),
        ):
            root = f"Anlage_Wf{slot}"
            self.assertIn(
                ("sensor_reference", root + f"_Sensor{sensor}_Nr", raw),
                verified[root],
            )
        self.assertNotIn(
            ("sensor_reference", "Anlage_Wf6_Sensor2_Nr", 22),
            verified["Anlage_Wf6"],
        )
        self.assertIn(
            ("sensor_reference", "Anlage_Wf6_Aktiviert_SensorSchalter_Nr", 24),
            verified["Anlage_Wf6"],
        )
        self.assertNotIn("Anlage_Wf8", verified)
        # A conflicting live instance number withdraws only the two
        # affected arrangement identities, never a different native type.
        duplicate = replace(
            current,
            selector_hints={
                **hints,
                "Anlage_Wf7_Nr": parameters.ParameterObservation(
                    6560 + 6 * 251, 3, "read"
                ),
            },
        )
        ambiguous = duplicate.native_functions(vendor)
        self.assertEqual(
            {slot for slot, fn in ambiguous.items() if fn.get("identity_conflict")},
            {"Anlage_Wf6", "Anlage_Wf7"},
        )
        self.assertEqual(
            duplicate.native_verified_references(
                vendor,
                ambiguous,
                duplicate.native_reference_observations(vendor, ambiguous),
            ),
            {
                slot: rows
                for slot, rows in verified.items()
                if slot not in {"Anlage_Wf6", "Anlage_Wf7"}
            },
        )
        # The switch and the temperature reference share the generic
        # SensorNr type; even a real temperature route on M1/S3 cannot
        # establish the external switch state.
        module = next(group for group in profile.groups if group.key == "M1")
        module_key = controller.key_for_address(module.address)
        mapped = replace(
            current,
            input_catalog_status="catalog_verified",
            input_catalog_digest=vendor.digest,
            input_layout={
                "Sensor_Modul1_S1_Wert_C": (
                    "M1/S1",
                    920,
                    ("M1", "input/S1"),
                    "TemperatureCelsiusSensor",
                    None,
                ),
                "Sensor_Modul1_S3_Wert_C": (
                    "M1/S3",
                    954,
                    ("M1", "input/S3"),
                    "TemperatureCelsiusSensor",
                    None,
                ),
            },
        )
        sources = parameters.native_reference_sources(
            verified["Anlage_Wf6"],
            mapped,
            vendor,
            {
                f"{module_key}/input/S1/temperature": {
                    ("module", "sensor.shared_temperature")
                },
                f"{module_key}/input/S3/temperature": {
                    ("module", "sensor.unrelated_temperature")
                },
            },
        )
        switch = ("sensor_reference", "Anlage_Wf6_Aktiviert_SensorSchalter_Nr", 24)
        self.assertEqual(sources[switch], {"source_slot": "M1/S3"})
        for number in (1, 4):
            source = sources[("sensor_reference", f"Anlage_Wf6_Sensor{number}_Nr", 22)]
            self.assertEqual(source["source_entity"], "sensor.shared_temperature")
            self.assertEqual(source["source_port"], "input/S1")
        # Losing module evidence withdraws only the module assignments.
        missing = replace(current, module_flags={})
        renewed = missing.native_verified_references(vendor, live, observations)
        for slot in (5, 6, 7):
            self.assertFalse(
                any(
                    row[0] == "relay_assignment"
                    for row in renewed.get(f"Anlage_Wf{slot}", ())
                )
            )
        for slot in (1, 2, 3, 4):
            self.assertIn(
                ("relay_assignment", f"Anlage_Wf{slot}_Relais1_Nr", slot),
                renewed[f"Anlage_Wf{slot}"],
            )

    def test_arrangement_read_preferences_follow_native_options_not_editor_guards(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        root = "Anlage_Wf6"
        offset = 5 * 251
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        profile = replace(parameters.PROFILES[0], settings=(), weekly_owners=())
        for kind, ordinal, field, index, option, option_index in (
            (
                "Parallelrelais",
                1,
                "Parallelrelais_dtNachlauf",
                6622,
                "Parallelrelais_ONachlauf",
                6621,
            ),
            (
                "Feststoffkessel",
                6,
                "Feststoffkessel_Mischer_dtIntervall",
                6692,
                "Feststoffkessel_OMischer",
                6685,
            ),
            (
                "Funktionsblock",
                9,
                "Funktionsblock_dtMindestausschaltzeit",
                6744,
                "Funktionsblock_OMindestausschaltzeit",
                6743,
            ),
            (
                "RLBeimischung",
                11,
                "RLBeimischung_Mischerlaufzeit",
                6771,
                "RLBeimischung_OHeizkreisIntern",
                6782,
            ),
        ):
            name, flag = f"{root}_{field}", f"{root}_{option}"
            definition = catalog.Definition(
                name,
                index + offset,
                "preferences",
                "Number",
                {
                    "type_chain": ["Number"],
                    "rpt_storage": "preferences",
                    "menu_refs": [{"menu": f"{root}_{kind}", "mask": "Indented1"}],
                },
            )
            condition = catalog.Definition(
                flag,
                option_index + offset,
                "preferences",
                "Boolean",
                {"type_chain": ["Boolean"], "rpt_storage": "preferences"},
            )
            vendor = catalog.Catalog(source.digest, (definition, condition), source)
            function = {
                "status": "configured",
                "type": kind,
                "type_value": ordinal,
                "family": "arrangement",
                "activity_mode": "disabled",
            }
            enabled_value = 0 if ordinal == 11 else 1
            hints = {
                name: parameters.ParameterObservation(definition.index, 5, "read"),
                flag: parameters.ParameterObservation(
                    condition.index, enabled_value, "read"
                ),
            }
            snapshot = parameters.RelayDiscovery(
                profile,
                {},
                {},
                controller=controller,
                changeset=0x2734DABC,
                selector_hints=hints,
            )

            def row(state, vendor=vendor, root=root, function=function, name=name):
                return state.native_readable_function_settings(
                    vendor, {root: function}
                )[root][name]

            with patch.object(
                parameters.RelayDiscovery,
                "native_preference_applicability",
                autospec=True,
                side_effect=parameters.RelayDiscovery.native_preference_applicability,
            ) as fallback:
                self.assertEqual(row(snapshot)["applicability"], "applicable")
                self.assertNotIn(
                    name, [call.args[2].name for call in fallback.call_args_list]
                )
            self.assertEqual(row(snapshot)["value"], 5)
            self.assertEqual(row(snapshot)["write_access"], "not_confirmed")
            disabled = replace(
                snapshot,
                selector_hints={
                    **hints,
                    flag: parameters.ParameterObservation(
                        condition.index, 1 - enabled_value, "read"
                    ),
                },
            )
            self.assertEqual(row(disabled)["applicability"], "inactive")
            self.assertEqual(row(disabled)["value"], 5)
            for unknown in (
                replace(snapshot, cached_selectors=frozenset({flag})),
                replace(snapshot, selector_hints={name: hints[name]}),
                replace(
                    snapshot,
                    selector_hints={
                        **hints,
                        flag: parameters.ParameterObservation(
                            condition.index + 1, 1, "read"
                        ),
                    },
                ),
            ):
                self.assertEqual(row(unknown)["applicability"], "not_confirmed")
            self.assertIsNone(
                bx_plus.bx_plus_reference_conditions(
                    root,
                    ordinal,
                    name,
                    catalog=replace(
                        vendor,
                        definitions=(
                            replace(definition, index=definition.index + 1),
                            condition,
                        ),
                    ),
                )
            )

    def test_native_function_block_roles_do_not_require_registered_setting(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        profile = parameters.PROFILES[0]
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        root = "Anlage_Wf6"
        offset = 5 * 251
        words = {
            root + "_Sensor1_Nr": (6576 + offset, 22),
            root + "_Sensor2_Nr": (6580 + offset, 22),
            root + "_Sensor3_Nr": (6584 + offset, 1),
            root + "_Sensor4_Nr": (6588 + offset, 22),
            root + "_Funktionsblock_OThermostat1": (6705 + offset, 1),
            root + "_Funktionsblock_OThermostat2": (6706 + offset, 0),
            root + "_Funktionsblock_ODifferenz": (6704 + offset, 1),
        }
        definitions = tuple(
            catalog.Definition(
                name,
                index,
                "unspecified",
                "Number",
                {"type_chain": ["Number"], "rpt_storage": "preferences"},
            )
            for name, (index, _) in words.items()
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        hints = {
            name: parameters.ParameterObservation(index, raw, "read")
            for name, (index, raw) in words.items()
        }
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            selector_hints=hints,
        )
        fn = {root: {"status": "configured", "type": "Funktionsblock", "type_value": 9}}
        stored = {
            root: {
                ("sensor_reference", root + f"_Sensor{n}_Nr", raw)
                for n, raw in ((1, 22), (2, 22), (3, 1), (4, 22))
            }
        }
        self.assertIs(
            snapshot.native_sensor_role_applicability(
                vendor, root, fn[root], root + "_Sensor2_Nr"
            ),
            False,
        )
        self.assertIsNone(
            replace(
                snapshot,
                cached_selectors=frozenset({root + "_Funktionsblock_OThermostat2"}),
            ).native_sensor_role_applicability(
                vendor, root, fn[root], root + "_Sensor2_Nr"
            )
        )
        expected = stored[root] - {("sensor_reference", root + "_Sensor2_Nr", 22)}
        self.assertEqual(
            snapshot.native_verified_references(vendor, fn, stored),
            {root: expected},
        )
        stale = replace(
            snapshot,
            cached_selectors=frozenset({root + "_Funktionsblock_ODifferenz"}),
        )
        self.assertEqual(
            stale.native_verified_references(vendor, fn, stored),
            {root: {("sensor_reference", root + "_Sensor1_Nr", 22)}},
        )
        self.assertEqual(
            replace(snapshot, changeset=0).native_verified_references(
                vendor, fn, stored
            ),
            {},
        )

    def test_heating_outdoor_role_preserves_unknown_alternative(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        root = "Heizung_Heizkreis7"
        offset = 6 * 495
        name = root + "_Sensor2_Nr"
        system = root + "_System"
        heating = root + "_Heizsystem"
        cooling = root + "_Kuehlung_Modus"
        summer = root + "_OHeizgrenze"
        curve = root + "_Kuehlung_Kuehlsystem"
        frost = root + "_OFrostschutz"
        frost_source = root + "_Frostschutz_Sensor"
        indices = {
            name: 13800 + offset,
            system: 13697 + offset,
            heating: 13978 + offset,
            cooling: 14066 + offset,
            summer: 13739 + offset,
            curve: 14075 + offset,
            frost: 13722 + offset,
            frost_source: 13723 + offset,
        }
        definitions = tuple(
            catalog.Definition(
                field,
                index,
                "unspecified",
                "Number",
                {"type_chain": ["Number"], "rpt_storage": "preferences"},
            )
            for field, index in indices.items()
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        fn = {"status": "configured", "type_value": 1}
        stored = {root: {("sensor_reference", name, 22)}}
        snapshot = parameters.RelayDiscovery(
            parameters.PROFILES[0],
            {},
            {},
            controller=config.DeviceIdentity(0, 0x7112, "Controller", "gateway"),
            changeset=0x2734DABC,
        )
        for mode, heat, cool, cutoff, linear, expected in (
            (0, 1, None, 0, 0, True),
            (0, 2, 0, 0, 0, False),
            (0, 2, None, 1, None, True),
            (0, 2, None, None, None, None),
            (1, None, 2, 0, 0, True),
            (1, 1, 1, 0, 0, False),
            (1, None, 1, None, 1, True),
            (2, 2, None, 0, 0, None),
            (2, 1, None, 0, 0, True),
            (2, 2, 1, 0, 0, False),
            (None, 1, 2, 0, 0, None),
        ):
            with self.subTest(
                mode=mode, heat=heat, cool=cool, cutoff=cutoff, linear=linear
            ):
                hints = {
                    field: parameters.ParameterObservation(
                        indices[field], value, "read"
                    )
                    for field, value in (
                        (name, 22),
                        (system, mode),
                        (heating, heat),
                        (cooling, cool),
                        (summer, cutoff),
                        (curve, linear),
                        (frost, 0),
                    )
                    if value is not None
                }
                live = replace(snapshot, selector_hints=hints)
                self.assertIs(
                    live.native_sensor_role_applicability(vendor, root, fn, name),
                    expected,
                )
                self.assertEqual(
                    live.native_verified_references(vendor, {root: fn}, stored),
                    stored if expected is True else {},
                )
        # An independently enabled outdoor frost input remains applicable
        # even with neither a weather curve nor a summer cutoff configured.
        for enabled, source_value, expected in (
            (1, 1, True),
            (1, 0, False),
            (1, None, None),
            (None, 1, None),
            (0, None, False),
        ):
            with self.subTest(frost=enabled, source=source_value):
                hints = {
                    field: parameters.ParameterObservation(indices[field], raw, "read")
                    for field, raw in (
                        (name, 22),
                        (system, 0),
                        (heating, 2),
                        (summer, 0),
                        (frost, enabled),
                        (frost_source, source_value),
                    )
                    if raw is not None
                }
                live = replace(snapshot, selector_hints=hints)
                self.assertIs(
                    live.native_sensor_role_applicability(vendor, root, fn, name),
                    expected,
                )
                self.assertEqual(
                    live.native_verified_references(vendor, {root: fn}, stored),
                    stored if expected is True else {},
                )

    def test_conditional_demand_remote_and_booster_roles(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        profile = parameters.PROFILES[0]
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        cases = (
            (
                "Solar_Sp4",
                None,
                None,
                "Aktiviert_SensorSchalter_Nr",
                3606 + 3 * 36,
                (("Aktiviert_Modus", 3604 + 3 * 36, 2),),
            ),
            (
                "Heizung_Heizkreis7",
                None,
                1,
                "Nachheizung_Aktiviert_SensorSchalter_Nr",
                13710 + 6 * 495,
                (
                    ("System", 13697 + 6 * 495, 0),
                    ("ONachheizung", 13705 + 6 * 495, 1),
                    ("Nachheizung_Aktiviert_Modus", 13708 + 6 * 495, 2),
                ),
            ),
            (
                "Heizung_Heizkreis7",
                None,
                1,
                "Fernzugriff_SensorBAS_Nr",
                14047 + 6 * 495,
                (
                    ("OFernzugriff", 14044 + 6 * 495, 1),
                    ("Fernzugriff_Modus", 14045 + 6 * 495, 0),
                ),
            ),
            (
                "Heizung_Heizkreis7",
                None,
                1,
                "Fernzugriff_SensorFV_Nr",
                14051 + 6 * 495,
                (
                    ("OFernzugriff", 14044 + 6 * 495, 1),
                    ("Fernzugriff_Modus", 14045 + 6 * 495, 1),
                ),
            ),
            (
                "Heizung_RelaisAnforderung2",
                None,
                1,
                "ARelais1_Nr",
                10737 + 221,
                (("ORelais1", 10734 + 221, 1),),
            ),
            (
                "Heizung_RelaisAnforderung2",
                None,
                1,
                "AAusgang1_Nr",
                10747 + 221,
                (("OAusgang1", 10744 + 221, 1),),
            ),
            (
                "Solar_Wf8",
                "Solar_Wf1_DrainBack",
                10,
                "Relais1_Nr",
                4397,
                (("OBooster", 4392, 1),),
            ),
            (
                "Heizung_Wf16",
                None,
                2,
                "SensorBetriebsartenschalter1_Nr",
                11307 + 15 * 151,
                (("OBetriebsartenschalterAus", 11287 + 15 * 151, 1),),
            ),
            (
                "Heizung_Wf16",
                None,
                2,
                "SensorSchalter1_Nr",
                11311 + 15 * 151,
                (("ThBwErwaermung_OManuelleAufheizung", 11387 + 15 * 151, 1),),
            ),
        )
        for slot, alias, kind, suffix, index, flags in cases:
            with self.subTest(slot=slot, suffix=suffix):
                root = alias or slot
                name = root + "_" + suffix
                values = {
                    root + "_" + field: (position, raw)
                    for field, position, raw in flags
                }
                observations = {name: (index, 1), **values}
                if alias == "Solar_Wf1_DrainBack":
                    observations["Solar_SystemId"] = (3416, 20101)
                definitions = tuple(
                    catalog.Definition(
                        field,
                        position,
                        "unspecified",
                        "Number",
                        {"type_chain": ["Number"], "rpt_storage": "preferences"},
                    )
                    for field, (position, _) in observations.items()
                )
                vendor = catalog.Catalog(source.digest, definitions, source)
                fn = {
                    "status": "configured",
                    "type_value": kind,
                    "native_alias": alias,
                }
                hints = {
                    field: parameters.ParameterObservation(position, raw, "read")
                    for field, (position, raw) in observations.items()
                }
                snapshot = parameters.RelayDiscovery(
                    profile,
                    {},
                    {},
                    controller=controller,
                    changeset=0x2734DABC,
                    selector_hints=hints,
                )
                self.assertIs(
                    snapshot.native_sensor_role_applicability(vendor, slot, fn, name),
                    True,
                )
                if alias == "Solar_Wf1_DrainBack":
                    missing_topology = replace(
                        snapshot, cached_selectors=frozenset({"Solar_SystemId"})
                    )
                    self.assertIsNone(
                        missing_topology.native_sensor_role_applicability(
                            vendor, slot, fn, name
                        )
                    )
                    no_store = replace(
                        snapshot,
                        selector_hints={
                            **hints,
                            "Solar_SystemId": parameters.ParameterObservation(
                                3416, 0, "read"
                            ),
                        },
                    )
                    self.assertIs(
                        no_store.native_sensor_role_applicability(
                            vendor, slot, fn, name
                        ),
                        False,
                    )
                sensor_role = suffix in (
                    "SensorBetriebsartenschalter1_Nr",
                    "SensorSchalter1_Nr",
                    "Aktiviert_SensorSchalter_Nr",
                    "Nachheizung_Aktiviert_SensorSchalter_Nr",
                )
                stored = {slot: {("sensor_reference", name, 1)}}
                if sensor_role:
                    self.assertEqual(
                        snapshot.native_verified_references(vendor, {slot: fn}, stored),
                        stored,
                    )
                for flag, (position, raw) in values.items():
                    cached = replace(snapshot, cached_selectors=frozenset({flag}))
                    self.assertIsNone(
                        cached.native_sensor_role_applicability(vendor, slot, fn, name)
                    )
                    changed = replace(
                        snapshot,
                        selector_hints={
                            **hints,
                            flag: parameters.ParameterObservation(
                                position, 0 if raw else 1, "read"
                            ),
                        },
                    )
                    self.assertIs(
                        changed.native_sensor_role_applicability(
                            vendor, slot, fn, name
                        ),
                        False,
                    )
                    if sensor_role:
                        for inactive in (cached, changed):
                            self.assertEqual(
                                inactive.native_verified_references(
                                    vendor, {slot: fn}, stored
                                ),
                                {},
                            )

    def test_native_meter_and_solar_alias_roles(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        profile = parameters.PROFILES[0]
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        cases = (
            ("Wmz7", None, 1, "Sensor3_Nr", 18165, "OVolumenstromSensor", 18068),
            (
                "Wmz1",
                None,
                1,
                "Aktiviert_SensorSchalter_Nr",
                17265,
                "Aktiviert_Modus",
                17263,
            ),
            (
                "Wmz7",
                None,
                2,
                "Aktiviert_SensorSchalter_Nr",
                18063,
                "Aktiviert_Modus",
                18061,
            ),
            (
                "Solar_Wf8",
                "Solar_Wf5_ExtWT",
                1,
                "Sensor2_Nr",
                4294,
                "OZieltemperatur",
                4287,
            ),
            (
                "Solar_Wf8",
                "Solar_Wf3_Bypass",
                1,
                "Aktiviert_SensorSchalter_Nr",
                3952,
                "Aktiviert_Modus",
                3950,
            ),
        )
        for slot, alias, kind, suffix, index, flag, flag_index in cases:
            with self.subTest(slot=slot, alias=alias):
                root = alias or slot
                name = root + "_" + suffix
                condition = root + "_" + flag
                enabled = 2 if suffix == "Aktiviert_SensorSchalter_Nr" else 1
                definitions = tuple(
                    catalog.Definition(
                        field,
                        position,
                        "unspecified",
                        "Number",
                        {"type_chain": ["Number"], "rpt_storage": "preferences"},
                    )
                    for field, position in ((name, index), (condition, flag_index))
                )
                vendor = catalog.Catalog(source.digest, definitions, source)
                fn = {
                    "status": "configured",
                    "type_value": kind,
                    "native_alias": alias,
                }
                stored = {slot: {("sensor_reference", name, 22)}}
                snapshot = parameters.RelayDiscovery(
                    profile,
                    {},
                    {},
                    controller=controller,
                    changeset=0x2734DABC,
                    selector_hints={
                        name: parameters.ParameterObservation(index, 22, "read"),
                        condition: parameters.ParameterObservation(
                            flag_index, enabled, "read"
                        ),
                    },
                )
                self.assertEqual(
                    snapshot.native_verified_references(vendor, {slot: fn}, stored),
                    stored,
                )
                for inactive in (
                    replace(snapshot, cached_selectors=frozenset({condition})),
                    replace(
                        snapshot,
                        selector_hints={
                            **snapshot.selector_hints,
                            condition: parameters.ParameterObservation(
                                flag_index, 0, "read"
                            ),
                        },
                    ),
                ):
                    self.assertEqual(
                        inactive.native_verified_references(vendor, {slot: fn}, stored),
                        {},
                    )
                self.assertEqual(
                    snapshot.native_verified_references(
                        vendor, {slot: {**fn, "identity_conflict": True}}, stored
                    ),
                    {},
                )
                if alias:
                    self.assertIsNone(
                        snapshot.native_sensor_role_applicability(
                            vendor, slot, {**fn, "native_alias": None}, name
                        )
                    )

    def test_arrangement_configured_links_do_not_require_active_writer(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        root = "Anlage_Wf1"
        name = root + "_RLBeimischung_HeizkreisInternMaske"
        option = root + "_RLBeimischung_OHeizkreisIntern"
        selection = config.FunctionSelection(name, 6783, heating=True)
        setting = config.Setting(
            option,
            6782,
            "Internal circuit",
            "switch",
            True,
            installed_by=config.Dependency(root + "_Type", 6559, (11,)),
            dependencies=(config.Dependency(root + "_Aktiviert_Modus", 6566, (1, 2)),),
            requested_conditions=(config.RequestedCondition(1, (selection,)),),
        )
        profile = replace(parameters.PROFILES[0], settings=(setting,))
        layout = {**selection.expected, **setting.expected}
        layout.update({root + "_SchaltuhrNr": 6620, root + "_OSchaltuhr": 6574})
        definitions = tuple(
            catalog.Definition(
                field,
                index,
                "preferences",
                "Number",
                {
                    "type_chain": ["HeizkreisMaske", "InstanzMaske"]
                    if field == name
                    else ["Number"],
                    "rpt_storage": "preferences",
                    **(
                        {
                            "type_chain": ["Anlage_WfX_Type"],
                            "value_text": [
                                {"id": kind}
                                for kind in (
                                    "Frei",
                                    "Parallelrelais",
                                    "Mischer",
                                    "Boilerladung",
                                    "Fehlerrelais",
                                    "Waermeaustausch",
                                    "Feststoffkessel",
                                    "ZirkulationDeprecated",
                                    "Ruecklaufanhebung",
                                    "Funktionsblock",
                                    "Strahlungsschalter",
                                    "RLBeimischung",
                                    "Volumenstromueberwachung",
                                )
                            ],
                        }
                        if field == root + "_Type"
                        else {}
                    ),
                },
            )
            for field, index in layout.items()
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        raw = {field: 0 for field in layout}
        raw.update(
            {
                name: 1,
                option: 1,
                root + "_Type": 11,
                "Heizung_Heizkreis1_Type": 1,
                "Heizung_Heizkreis1_Nr": 1,
                "Heizung_Heizkreis1_System": 0,
                root + "_SchaltuhrNr": 1,
                root + "_OSchaltuhr": 1,
            }
        )

        def snapshot(values):
            return parameters.RelayDiscovery(
                profile,
                {},
                {},
                controller=controller,
                changeset=0x2734DABC,
                selector_hints={
                    field: parameters.ParameterObservation(index, values[field], "read")
                    for field, index in layout.items()
                },
            )

        fn = {
            root: {
                "family": "arrangement",
                "status": "configured",
                "type": "RLBeimischung",
                "type_value": 11,
                "activity_mode": "disabled",
            }
        }
        current = snapshot(raw)
        self.assertEqual(current.native_functions(vendor)[root]["type_value"], 11)
        self.assertEqual(selection.selected_slots(raw), ())
        self.assertEqual(
            current.native_function_targets(vendor, name, 1),
            ("Heizung_Heizkreis1",),
        )
        self.assertEqual(
            parameters.native_reference_sources(
                (("function_reference", name, 1),), current, vendor, {}
            )[("function_reference", name, 1)]["source_slots"],
            ["Heizung_Heizkreis1"],
        )
        self.assertEqual(
            current.native_function_targets(vendor, name, 1, functions=fn),
            ("Heizung_Heizkreis1",),
        )
        for field, value in (
            (option, 0),
            ("Heizung_Heizkreis1_Nr", 2),
            ("Heizung_Heizkreis1_System", 1),
        ):
            self.assertEqual(
                snapshot({**raw, field: value}).native_function_targets(
                    vendor, name, 1, functions=fn
                ),
                (),
            )
        self.assertEqual(
            replace(
                current, cached_selectors=frozenset({option})
            ).native_function_targets(vendor, name, 1, functions=fn),
            (),
        )
        timer = ("weekly_reference", root + "_SchaltuhrNr", 1)
        for ordinal, kind in (
            (3, "Boilerladung"),
            (5, "Waermeaustausch"),
            (9, "Funktionsblock"),
        ):
            functions = {
                root: {**fn[root], "type_value": ordinal, "type": kind},
                "Wsu1": {"status": "configured", "initialized": True},
            }
            timer_snapshot = snapshot({**raw, root + "_Type": ordinal})
            self.assertEqual(
                timer_snapshot.native_verified_references(
                    vendor, functions, {root: {timer}}
                ),
                {root: {timer}},
            )
            for invalid in (
                snapshot({**raw, root + "_Type": ordinal, root + "_OSchaltuhr": 0}),
                replace(
                    timer_snapshot, cached_selectors=frozenset({root + "_OSchaltuhr"})
                ),
            ):
                self.assertEqual(
                    invalid.native_verified_references(
                        vendor, functions, {root: {timer}}
                    ),
                    {},
                )

    def test_native_arrangement_flow_monitor_consumes_reference_without_actor(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        profile = replace(parameters.PROFILES[0], settings=())
        for number in range(1, 17):
            slot = f"Anlage_Wf{number}"
            offset = (number - 1) * 251
            ref_name = slot + "_Bezugsrelais1_Nr"
            sensor_name = slot + "_Volumenstromueberwachung_Sensor1_Nr"
            menu = slot + "_Volumenstromueberwachung"
            definitions = (
                catalog.Definition(
                    slot + "_Type",
                    6559 + offset,
                    "preferences",
                    "Anlage_WfX_Type",
                    {
                        "type_chain": ["Anlage_WfX_Type"],
                        "rpt_storage": "preferences",
                        "value_text": [
                            {"id": kind}
                            for kind in (
                                "Frei",
                                "Parallelrelais",
                                "Mischer",
                                "Boilerladung",
                                "Fehlerrelais",
                                "Waermeaustausch",
                                "Feststoffkessel",
                                "ZirkulationDeprecated",
                                "Ruecklaufanhebung",
                                "Funktionsblock",
                                "Strahlungsschalter",
                                "RLBeimischung",
                                "Volumenstromueberwachung",
                            )
                        ],
                    },
                ),
                catalog.Definition(
                    ref_name,
                    6616 + offset,
                    "preferences",
                    "RelaisOderAusgangAlleNr",
                    {
                        "type_chain": ["RelaisOderAusgangAlleNr"],
                        "rpt_storage": "preferences",
                        "menu_refs": [{"menu": menu}],
                    },
                ),
                catalog.Definition(
                    sensor_name,
                    6793 + offset,
                    "preferences",
                    "SensorVolumenstromNr",
                    {
                        "type_chain": ["SensorVolumenstromNr"],
                        "rpt_storage": "preferences",
                        "menu_refs": [{"menu": menu}],
                    },
                ),
            )
            vendor = catalog.Catalog(source.digest, definitions, source)
            function = {
                "family": "arrangement",
                "status": "configured",
                "type": "Volumenstromueberwachung",
                "type_value": 12,
            }

            def observation(index, value):
                return parameters.ParameterObservation(index, value, "read")

            hints = {
                slot + "_Type": observation(6559 + offset, 12),
                ref_name: observation(6616 + offset, 513),
                sensor_name: observation(6793 + offset, 13),
            }
            snapshot = parameters.RelayDiscovery(
                profile,
                {},
                {},
                controller=controller,
                changeset=0x2734DABC,
                selector_hints=hints,
                output_roles={"analog/A1": (observation(2602, 2), None)},
            )
            reference = ("output_reference", ref_name, 513)
            sensor = ("sensor_reference", sensor_name, 13)
            stored = {slot: {reference, sensor}}
            live = snapshot.native_functions(vendor)
            self.assertEqual(live[slot]["type_value"], 12)
            self.assertEqual(
                snapshot.native_reference_observations(vendor, live), stored
            )
            self.assertEqual(
                snapshot.native_verified_references(vendor, live, stored),
                stored,
            )
            for invalid in (
                replace(snapshot, output_roles={}),
                replace(snapshot, cached_hardware=frozenset({("output", "analog/A1")})),
                replace(snapshot, cached_selectors=frozenset({ref_name})),
                replace(
                    snapshot,
                    selector_hints={
                        **hints,
                        ref_name: observation(6617 + offset, 513),
                    },
                ),
            ):
                self.assertEqual(
                    invalid.native_verified_references(
                        vendor, {slot: function}, stored
                    ),
                    {slot: {sensor}},
                )
            self.assertFalse(
                snapshot.native_output_reference_verified(
                    vendor, slot, {**function, "type_value": 1}, ref_name, 513
                )
            )

    def test_independent_hqm_reference_requires_current_native_relay_role(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        for meter in (1, 7):
            slot = f"Wmz{meter}"
            base = 17260 + (meter - 1) * 133
            name = slot + "_Bezugsrelais1_Nr"
            flag = slot + "_OBezugsrelais1"
            flow = slot + "_OVolumenstromSensor"
            # The pinned RPT descriptor establishes this exact ordinal field.
            ref_index = base + 113
            vendor = catalog.Catalog(
                source.digest,
                (
                    catalog.Definition(
                        slot + "_Type",
                        base,
                        "unspecified",
                        "WmzX_Type",
                        {
                            "type_chain": ["WmzX_Type"],
                            "rpt_storage": "preferences",
                            "value_text": [
                                {"id": "Frei"},
                                {"id": "Meter"},
                                {"id": "Impulse"},
                            ],
                        },
                    ),
                    catalog.Definition(
                        name,
                        ref_index,
                        "unspecified",
                        "RelaisAllNr",
                        {
                            "type_chain": ["RelaisAllNr"],
                            "minimum": "0",
                            "maximum": "45",
                            "rpt_storage": "preferences",
                        },
                    ),
                    catalog.Definition(
                        flow,
                        base + 10,
                        "preferences",
                        "Boolean",
                        {"type_chain": ["Boolean"], "rpt_storage": "preferences"},
                    ),
                    catalog.Definition(
                        flag,
                        base + 111,
                        "unspecified",
                        "Number",
                        {"type_chain": ["Number"], "rpt_storage": "preferences"},
                    ),
                ),
                source,
            )
            function = {
                "family": "heat_meter",
                "status": "configured",
                "type_value": 1,
            }

            def observation(index, value):
                return parameters.ParameterObservation(index, value, "read")

            hints = {
                name: observation(ref_index, 15),
                flag: observation(base + 111, 1),
                flow: observation(base + 10, 1),
            }
            snapshot = parameters.RelayDiscovery(
                parameters.PROFILES[0],
                {},
                {},
                controller=controller,
                changeset=0x2734DABC,
                selector_hints=hints,
                output_roles={"M1/R1": (observation(2167, 2), None)},
                module_flags={
                    "M1": {
                        "Modul1_Aktiviert": observation(191, 1),
                        "Modul1_Vorhanden": observation(193, 1),
                    }
                },
            )
            relation = ("output_reference", name, 15)
            stored = {slot: {relation}}
            self.assertEqual(
                snapshot.native_verified_references(vendor, {slot: function}, stored),
                stored,
            )
            # A fixed-flow HQM requires the reference relay regardless of
            # the measured-flow optional relay flag.
            fixed = replace(
                snapshot,
                selector_hints={
                    **hints,
                    flow: observation(base + 10, 0),
                    flag: observation(base + 111, 0),
                },
            )
            self.assertEqual(
                fixed.native_verified_references(vendor, {slot: function}, stored),
                stored,
            )
            self.assertEqual(
                replace(
                    snapshot, cached_selectors=frozenset({flow, flag})
                ).native_verified_references(vendor, {slot: function}, stored),
                {},
            )
            for raw in (0, 46, 257, 271, 513):
                invalid = replace(
                    snapshot,
                    selector_hints={**hints, name: observation(ref_index, raw)},
                )
                candidate = {slot: {("output_reference", name, raw)}}
                self.assertEqual(
                    invalid.native_verified_references(
                        vendor, {slot: function}, candidate
                    ),
                    {},
                )
                if raw:
                    self.assertEqual(
                        invalid.native_reference_quality(vendor, candidate[slot])[name],
                        "invalid_value",
                    )
                    self.assertEqual(
                        parameters.native_reference_sources(
                            candidate[slot], invalid, vendor, {}
                        ),
                        {},
                    )
            for invalid in (
                replace(snapshot, cached_selectors=frozenset({name})),
                replace(snapshot, cached_selectors=frozenset({flag})),
                replace(
                    snapshot,
                    selector_hints={**hints, flag: observation(base + 111, 0)},
                ),
                replace(
                    snapshot,
                    cached_hardware=frozenset({("output", "M1/R1")}),
                ),
                replace(snapshot, module_flags={}),
                replace(
                    snapshot,
                    output_roles={"M1/R1": (observation(2168, 2), None)},
                ),
            ):
                self.assertEqual(
                    invalid.native_verified_references(
                        vendor, {slot: function}, stored
                    ),
                    {},
                )
            self.assertEqual(
                snapshot.native_verified_references(
                    vendor, {slot: {**function, "type_value": 2}}, stored
                ),
                {},
            )

    def test_native_optional_roles_follow_current_exact_profile_conditions(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        profile = parameters.PROFILES[0]
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        cases = (
            (
                "Solar_Wf",
                120,
                6,
                "Aktiviert_SensorSchalter_Nr",
                4417,
                "Aktiviert_Modus",
                4415,
                (2,),
                (0, 1),
            ),
            (
                "Solar_Wf",
                120,
                7,
                "Aktiviert_SensorSchalter_Nr",
                4417,
                "Aktiviert_Modus",
                4415,
                (2,),
                (0, 1),
            ),
            (
                "Anlage_Wf",
                251,
                8,
                "Sensor3_Nr",
                6584,
                "Ruecklaufanhebung_OSommerAus",
                6694,
                (1,),
                (0,),
            ),
            (
                "Heizung_Wf",
                151,
                2,
                "Sensor2_Nr",
                11294,
                "ThBwErwaermung_Modus",
                11378,
                (1,),
                (0,),
            ),
            (
                "Heizung_Wf",
                151,
                3,
                "Sensor2_Nr",
                11294,
                "BwVorerwaermung_ODifferenz",
                11398,
                (1,),
                (0,),
            ),
            (
                "Heizung_Wf",
                151,
                3,
                "Sensor3_Nr",
                11298,
                "BwVorerwaermung_ODifferenz",
                11398,
                (1,),
                (0,),
            ),
            (
                "Heizung_Wf",
                151,
                4,
                "Sensor1_Nr",
                11290,
                "Zirkulation_Variante",
                11405,
                (0, 2),
                (1, 3, 4),
            ),
            (
                "Heizung_Wf",
                151,
                4,
                "SensorSchalter1_Nr",
                11311,
                "Zirkulation_Variante",
                11405,
                (3, 4),
                (0, 1, 2),
            ),
        )
        for family, stride, kind, suffix, index, flag, flag_index, yes, no in cases:
            for slot in (1, 16):
                with self.subTest(family=family, slot=slot, kind=kind, suffix=suffix):
                    root = f"{family}{slot}"
                    name = root + "_" + suffix
                    condition = root + "_" + flag
                    offset = stride * (slot - 1)
                    definitions = tuple(
                        catalog.Definition(
                            field,
                            position + offset,
                            "unspecified",
                            "Number",
                            {"type_chain": ["Number"], "rpt_storage": "preferences"},
                        )
                        for field, position in ((name, index), (condition, flag_index))
                    )
                    vendor = catalog.Catalog(source.digest, definitions, source)
                    fn = {root: {"status": "configured", "type_value": kind}}
                    relation = ("sensor_reference", name, 22)
                    stored = {root: {relation}}
                    snapshot = parameters.RelayDiscovery(
                        profile,
                        {},
                        {},
                        controller=controller,
                        changeset=0x2734DABC,
                        selector_hints={
                            name: parameters.ParameterObservation(
                                index + offset, 22, "read"
                            )
                        },
                    )
                    for raw in (*yes, *no):
                        live = replace(
                            snapshot,
                            selector_hints={
                                **snapshot.selector_hints,
                                condition: parameters.ParameterObservation(
                                    flag_index + offset, raw, "read"
                                ),
                            },
                        )
                        self.assertIs(
                            live.native_sensor_role_applicability(
                                vendor, root, fn[root], name
                            ),
                            raw in yes,
                        )
                        self.assertEqual(
                            live.native_verified_references(vendor, fn, stored),
                            stored if raw in yes else {},
                        )
                        cached = replace(live, cached_selectors=frozenset({condition}))
                        self.assertIsNone(
                            cached.native_sensor_role_applicability(
                                vendor, root, fn[root], name
                            )
                        )
                        self.assertEqual(
                            cached.native_verified_references(vendor, fn, stored), {}
                        )
                    self.assertIsNone(
                        snapshot.native_sensor_role_applicability(
                            vendor, root, fn[root], name
                        )
                    )

    def test_warm_selector_order_restores_installed_roles_before_free_slots(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalog.source_for(0x7112, 0x2734DABC)
        profile = parameters.PROFILES[0]
        root = "Anlage_Wf1"
        free = "Anlage_Wf2"
        definitions = (
            catalog.Definition(
                free + "_Type",
                6810,
                "unspecified",
                "Anlage_WfX_Type",
                {
                    "type_chain": ["Anlage_WfX_Type"],
                    "rpt_storage": "preferences",
                    "value_text": [{"id": "Frei"}, {"id": "Feststoffkessel"}],
                },
            ),
            catalog.Definition(
                root + "_Type",
                6559,
                "unspecified",
                "Anlage_WfX_Type",
                {
                    "type_chain": ["Anlage_WfX_Type"],
                    "rpt_storage": "preferences",
                    "value_text": [{"id": "Frei"}, {"id": "Feststoffkessel"}],
                },
            ),
            catalog.Definition(
                root + "_Sensor1_Nr",
                6576,
                "unspecified",
                "SensorNr",
                {"type_chain": ["SensorNr"], "rpt_storage": "preferences"},
            ),
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        hints = {
            definitions[0].name: parameters.ParameterObservation(6810, 0, "read"),
            definitions[1].name: parameters.ParameterObservation(6559, 1, "read"),
            definitions[2].name: parameters.ParameterObservation(6576, 1, "read"),
        }
        layout = [(d.name, d.index) for d in definitions]
        cached = frozenset(hints)
        ordered = parameters.pending_selector_batch(
            layout, vendor, hints, cached, profile
        )
        self.assertEqual(list(ordered.items()), [*layout[1:], layout[0]])
        self.assertEqual(
            list(
                parameters.pending_selector_batch(
                    layout, vendor, hints, cached - {definitions[1].name}, profile
                ).items()
            ),
            [layout[2], layout[0]],
        )
        self.assertEqual(
            parameters.pending_selector_batch(
                layout, vendor, hints, frozenset(), profile
            ),
            {},
        )
        # A partial archive contains both historical and unattempted
        # selectors. Recover installed roles within the same initial budget.
        extra = [(f"Pending{i}", 20000 + i) for i in range(20)]
        partial_hints = {
            name: value for name, value in hints.items() if name != root + "_Sensor1_Nr"
        }
        batch = parameters.pending_selector_batch(
            [*extra, *layout], vendor, partial_hints, frozenset(partial_hints), profile
        )
        self.assertEqual(
            list(batch.items()),
            [
                layout[1],
                layout[2],
                *extra[: parameters.INITIAL_SELECTORS_PER_REFRESH - 2],
            ],
        )
        self.assertEqual(len(batch), parameters.INITIAL_SELECTORS_PER_REFRESH)
        self.assertEqual(batch.keys() & partial_hints.keys(), {root + "_Type"})
        refused = {
            **hints,
            definitions[0].name: parameters.ParameterObservation(
                6810, None, "read_refused"
            ),
        }
        self.assertEqual(
            list(
                parameters.pending_selector_batch(
                    layout, vendor, refused, cached, profile
                ).items()
            ),
            [*layout[1:], layout[0]],
        )
        self.assertEqual(
            parameters.pending_selector_batch(
                [*layout, *extra], vendor, refused, cached, profile
            ),
            dict([*layout[1:], *extra[: parameters.INITIAL_SELECTORS_PER_REFRESH - 2]]),
        )
        # A complete historical cohort still needs live verification; drain
        # it with the first-pass budget, including refused/unknown rows.
        retained = {
            **refused,
            **{
                name: parameters.ParameterObservation(index, None, "read_refused")
                for name, index in extra
            },
        }
        retained_names = frozenset(retained)
        all_layout = [*layout, *extra]
        first = parameters.pending_selector_batch(
            all_layout, vendor, retained, retained_names, profile
        )
        self.assertEqual(len(first), parameters.INITIAL_SELECTORS_PER_REFRESH)
        self.assertEqual(list(first.items())[:2], layout[1:])
        second = parameters.pending_selector_batch(
            all_layout, vendor, retained, retained_names - first.keys(), profile
        )
        self.assertFalse(first.keys() & second.keys())
        self.assertEqual(first.keys() | second.keys(), retained_names)
        # With a single missing selector, restore the preferred installed
        # roles first, then use otherwise empty slots for ordinary history.
        self.assertEqual(
            list(
                parameters.pending_selector_batch(
                    [*layout, extra[0]], vendor, hints, cached, profile
                ).items()
            ),
            [*layout[1:], extra[0], layout[0]],
        )
        mixed = parameters.pending_selector_batch(
            all_layout, vendor, retained, retained_names - {extra[0][0]}, profile
        )
        # An already observed, current row never gets renewed in this turn.
        self.assertNotIn(extra[0][0], mixed)
        self.assertEqual(len(mixed), parameters.INITIAL_SELECTORS_PER_REFRESH)
        self.assertEqual(
            parameters.pending_selector_batch(
                layout, vendor, hints, frozenset({definitions[0].name}), profile
            ),
            dict(layout[:1]),
        )

    def test_reference_rotation_excludes_only_proven_other_types(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        root = "Anlage_Wf1"
        selector = catalog.Definition(
            root + "_Type",
            6559,
            "unspecified",
            "Anlage_WfX_Type",
            {
                "type_chain": ["Anlage_WfX_Type"],
                "rpt_storage": "preferences",
                "value_text": [
                    {"id": "Frei"},
                    {"id": "Parallelrelais"},
                    {"id": "Mischer"},
                ],
            },
        )
        references = tuple(
            catalog.Definition(
                f"{root}_Sensor{number}_Nr",
                6572 + 4 * number,
                "unspecified",
                "SensorNr",
                {
                    "type_chain": ["SensorNr"],
                    "rpt_storage": "preferences",
                    "menu_refs": menus,
                },
            )
            for number, menus in enumerate(
                (
                    [{"menu": root + "_Mischer"}],
                    [{"menu": root + "_Parallelrelais"}],
                    [
                        {"menu": root + "_Parallelrelais"},
                        {"menu": root + "_Mischer"},
                    ],
                    [{"menu": root + "_Mischer"}, {"menu": root}],
                    [{"menu": root + "_Parallelrelais", "mask": "1"}],
                    [],
                ),
                1,
            )
        )
        vendor = catalog.Catalog(source.digest, (selector, *references), source)
        profile = replace(parameters.PROFILES[0], settings=(), weekly_owners=())
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        layout = parameters.selector_layout(profile, (), vendor)
        hints = {
            selector.name: parameters.ParameterObservation(6559, 1, "read"),
            **{
                row.name: parameters.ParameterObservation(row.index, 3, "read")
                for row in references
            },
        }
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            selector_hints=hints,
            selector_total=len(hints),
        )
        for raw, excluded in (
            (1, {references[0].name}),
            (2, {references[1].name, references[4].name}),
        ):
            with self.subTest(raw=raw):
                current = replace(
                    snapshot,
                    selector_hints={
                        **hints,
                        selector.name: parameters.ParameterObservation(
                            6559, raw, "read"
                        ),
                    },
                )
                expected = {row.name for row in references} - excluded
                planned = dict(
                    parameters.reference_selector_layout(
                        layout, vendor, current.selector_hints, profile=profile
                    )
                )
                self.assertEqual(set(planned) - {selector.name}, expected)
                observed = current.native_reference_observations(
                    vendor, current.native_functions(vendor)
                )
                self.assertEqual({name for _, name, _ in observed[root]}, expected)
                self.assertEqual(
                    current.native_verified_references(
                        vendor, current.native_functions(vendor), observed
                    ),
                    {root: {("sensor_reference", references[0].name, 3)}}
                    if raw == 2
                    else {},
                )

    def test_shared_heating_registry_inventory_preserves_physical_controls(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        profile = replace(parameters.PROFILES[0], settings=(), weekly_owners=())
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        definitions = []
        values = {}
        roots = {}
        for family, base, stride, kind in (
            ("Anforderung", 10724, 221, 1),
            ("Pumpe", 11166, 29, 2),
            ("Ventil", 11224, 21, 3),
        ):
            for slot in (1, 2):
                root = f"Heizung_Relais{family}{slot}"
                index = base + stride * (slot - 1)
                roots[root] = kind
                for suffix, offset, raw in (
                    ("Type", 0, kind),
                    ("Aktiviert_Modus", 3, 1 if slot == 1 else 0),
                ):
                    name = f"{root}_{suffix}"
                    definitions.append(
                        catalog.Definition(
                            name,
                            index + offset,
                            "unspecified",
                            "Number",
                            {"type_chain": ["Number"], "rpt_storage": "preferences"},
                        )
                    )
                    values[name] = parameters.ParameterObservation(
                        index + offset, raw, "read"
                    )
        vendor = catalog.Catalog(source.digest, tuple(definitions), source)
        layout = dict(parameters.selector_layout(profile, (), vendor))
        self.assertEqual(layout, {row.name: row.index for row in definitions})
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            selector_hints=values,
        )
        functions = snapshot.native_functions(vendor)
        self.assertEqual(functions.keys(), roots.keys())
        for root, kind in roots.items():
            current = functions[root]
            self.assertEqual(current["type_value"], kind)
            self.assertEqual(
                current["status"], "configured" if root.endswith("1") else "unused"
            )
            self.assertEqual(
                current["activity_mode"],
                "enabled" if root.endswith("1") else "disabled",
            )
            setting = next(
                setting
                for setting in parameters.PROFILES[0].settings
                if setting.name == root + "_Handbetrieb"
            )
            self.assertEqual(setting.native_slot[0], root)
            self.assertEqual(setting.object_key(controller.address), ("device", 0x7112))
        root = "Heizung_RelaisPumpe1"
        for raw, status, cached in (
            (0, "unused", frozenset()),
            (2, "unknown", frozenset()),
            (1, "unknown", frozenset({root + "_Type"})),
            (1, "unknown", frozenset({root + "_Aktiviert_Modus"})),
        ):
            changed = replace(
                snapshot,
                selector_hints={
                    **values,
                    root + "_Aktiviert_Modus": parameters.ParameterObservation(
                        11169, raw, "read"
                    ),
                },
                cached_selectors=cached,
            )
            self.assertEqual(changed.native_functions(vendor)[root]["status"], status)

    def test_independent_shared_function_mask_uses_native_instances(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        root = "Heizung_Wf1"
        mask = config.FunctionSelection(root + "_FeststoffkesselMaske", 11286)
        setting = config.Setting(
            root + "_OFeststoffkesselAus",
            11285,
            "Solid fuel suppression",
            "switch",
            True,
            installed_by=config.Dependency(root + "_Type", 11266, (2,)),
            requested_conditions=(config.RequestedCondition(1, (mask,)),),
        )
        profile = replace(parameters.PROFILES[0], settings=(setting,), weekly_owners=())
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        values = {name: 0 for name in setting.expected}
        values.update(
            {
                setting.name: 1,
                root + "_Type": 2,
                mask.name: 5,
                "Anlage_Wf4_Type": 6,
                "Anlage_Wf4_Nr": 1,
                "Anlage_Wf9_Type": 6,
                "Anlage_Wf9_Nr": 3,
            }
        )
        definitions = tuple(
            catalog.Definition(
                name,
                index,
                "unspecified",
                "Number",
                {
                    "type_chain": ["Number"],
                    "rpt_storage": "preferences",
                    **(
                        {
                            "type_chain": ["Heizung_WfX_Type"],
                            "value_text": [
                                {"id": "Frei"},
                                {"id": "ThDesinfektion"},
                                {"id": "ThBwErwaermung"},
                            ],
                        }
                        if name == root + "_Type"
                        else {}
                    ),
                },
            )
            for name, index in setting.expected.items()
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        hints = {
            name: parameters.ParameterObservation(index, values[name], "read")
            for name, index in setting.expected.items()
        }
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            selector_hints=hints,
        )
        planned = dict(
            parameters.reference_selector_layout(
                parameters.selector_layout(profile, (setting,), vendor),
                vendor,
                hints,
                profile=profile,
            )
        )
        self.assertEqual(planned, setting.expected)
        functions = snapshot.native_functions(vendor)
        stored = snapshot.native_reference_observations(vendor, functions)
        relation = ("function_reference", mask.name, 5)
        self.assertEqual(stored[root], {relation})
        self.assertEqual(
            snapshot.native_function_reference_fields(vendor, root, functions[root]),
            {mask.name: ("function_reference", vendor.by_name[mask.name])},
        )
        self.assertEqual(
            snapshot.native_verified_references(vendor, functions, stored),
            {root: {relation}},
        )
        self.assertEqual(
            snapshot.native_function_targets(vendor, mask.name, 5),
            ("Anlage_Wf4", "Anlage_Wf9"),
        )
        for field, raw in (
            (setting.name, 0),
            ("Anlage_Wf9_Nr", 1),
        ):
            # Resolve the fixture index from the actual existing contract.
            index = setting.expected[field]
            current = replace(
                snapshot,
                selector_hints={
                    **hints,
                    field: parameters.ParameterObservation(index, raw, "read"),
                },
            )
            self.assertEqual(current.native_function_targets(vendor, mask.name, 5), ())
        cached = replace(snapshot, cached_selectors=frozenset({"Anlage_Wf9_Nr"}))
        self.assertEqual(cached.native_function_targets(vendor, mask.name, 5), ())

    def test_read_only_predicates_reuse_current_native_control_observations(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        option = config.Setting("Option", 100, "Option", "switch", True)
        preference = config.Setting(
            "Preference",
            101,
            "Preference",
            "switch",
            True,
            dependencies=(config.Dependency(option.name, option.index, (1,)),),
        )
        vendor = catalog.Catalog(
            source.digest,
            tuple(
                catalog.Definition(
                    setting.name,
                    setting.index,
                    "unspecified",
                    "Boolean",
                    {"type_chain": ["Boolean"], "rpt_storage": "preferences"},
                )
                for setting in (option, preference)
            ),
            source,
        )
        cap = config.ConfigurationCapability(
            option, controller, controller, 0x2734DABC, 1
        )
        now = datetime.now(UTC)
        snapshot = parameters.RelayDiscovery(
            parameters.PROFILES[0],
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            configuration={cap.unique_id: cap},
            observation_times={cap.unique_id: now},
        )
        definition = vendor.by_name[preference.name]
        self.assertEqual(
            snapshot.native_preference_applicability(vendor, definition, (preference,)),
            "applicable",
        )
        old = replace(
            snapshot,
            selector_hints={
                option.name: parameters.ParameterObservation(option.index, 0, "read")
            },
            selector_observation_times={option.name: now - timedelta(seconds=1)},
        )
        self.assertEqual(
            old.native_preference_applicability(vendor, definition, (preference,)),
            "applicable",
        )
        newer = replace(
            old, selector_observation_times={option.name: now + timedelta(seconds=1)}
        )
        self.assertEqual(
            newer.native_preference_applicability(vendor, definition, (preference,)),
            "inactive",
        )
        wrong_index = replace(
            newer,
            selector_hints={
                option.name: parameters.ParameterObservation(None, 1, "read")
            },
        )
        self.assertEqual(
            wrong_index.native_preference_applicability(
                vendor, definition, (preference,)
            ),
            "not_confirmed",
        )
        conflicting = replace(old, selector_observation_times={})
        self.assertEqual(
            conflicting.native_preference_applicability(
                vendor, definition, (preference,)
            ),
            "not_confirmed",
        )
        for unavailable in (
            replace(snapshot, unverified_bindings=frozenset({cap.unique_id})),
            replace(snapshot, property_reasons={option.name: "read_refused"}),
            replace(snapshot, controller=replace(controller, serial="different")),
        ):
            self.assertEqual(
                unavailable.native_preference_applicability(
                    vendor, definition, (preference,)
                ),
                "not_confirmed",
            )

    def test_native_condition_predicates_reuse_exact_observations(self):
        config = parameters_configuration
        dep = config.Dependency("A", 10, (1,), known_values=(0, 1))
        peer = config.PeerComparison("A", 10, "B", 20, "eq")
        alternate = config.Dependency("C", 30, (1,))
        owner = SimpleNamespace()
        catalogue = SimpleNamespace(by_name={})
        evaluate = parameters.RelayDiscovery.native_conditions_applicable
        for a in (None, 0, 1, 2):
            for b in (None, 0, 1, 2):
                for c in (None, 0, 1, 2):
                    with self.subTest(a=a, b=b, c=c):
                        source = {("A", 10): a, ("B", 20): b, ("C", 30): c}

                        def current(_catalogue, expected, source=source):
                            return {
                                name: source[name, index]
                                for name, index in expected.items()
                                if source[name, index] is not None
                            }

                        owner.native_condition_values = Mock(side_effect=current)
                        first = None if a not in (0, 1) else a == 1
                        second = None if a is None or b is None else a == b
                        third = None if c is None else c == 1
                        pair = (first, second)
                        left = (
                            False if False in pair else None if None in pair else True
                        )
                        expected = (
                            True
                            if True in (left, third)
                            else None
                            if None in (left, third)
                            else False
                        )
                        conditions = (
                            config.AnyDependencies(((dep, peer, dep), (alternate,))),
                        )
                        self.assertIs(evaluate(owner, catalogue, conditions), expected)
                        requests = [
                            (name, index)
                            for call in owner.native_condition_values.call_args_list
                            for name, index in call.args[1].items()
                        ]
                        self.assertEqual(len(requests), len(set(requests)))
        self.assertIs(evaluate(owner, catalogue, ()), True)
        self.assertIs(evaluate(owner, catalogue, None), None)
        self.assertIs(evaluate(owner, catalogue, (config.AnyDependencies(()),)), False)
        self.assertIs(
            evaluate(owner, catalogue, (config.AnyDependencies(((),)),)), True
        )

    def test_bound_native_predicates_share_only_exact_snapshot_evidence(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        profile = parameters.PROFILES[0]
        controller = config.DeviceIdentity(0, profile.address, "Controller", "gateway")
        name, index = "NativeOption", 41000
        definition = catalog.Definition(
            name,
            index,
            "persistent",
            "Boolean",
            {"type_chain": ["Boolean"], "rpt_storage": "persistent"},
        )
        vendor = catalog.Catalog(source.digest, (definition,), source)
        stamp = datetime.now(UTC)
        old = stamp - timedelta(seconds=1)
        plan = parameters.selector_read_plan((), vendor, {}, profile=profile)
        state = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            selector_hints={name: parameters.ParameterObservation(index, 1, "read")},
            selector_observation_times={name: stamp},
            selector_plan=plan,
        )
        expected = {name: index}
        self.assertEqual(state.native_condition_values(vendor, expected), {name: 1})
        self.assertEqual(
            state.native_condition_values(vendor, expected, after=old), {name: 1}
        )
        self.assertEqual(
            state.native_condition_values(vendor, expected, after=stamp), {}
        )
        self.assertEqual(state.native_condition_values(vendor, {name: index + 1}), {})
        yes = (config.Dependency(name, index, (1,)),)
        no = (config.Dependency(name, index, (0,)),)
        with patch.object(
            parameters.RelayDiscovery,
            "native_condition_values",
            wraps=state.native_condition_values,
        ) as observe:
            self.assertIs(state.native_conditions_applicable(vendor, yes), True)
            self.assertIs(state.native_conditions_applicable(vendor, no), False)
            self.assertIs(state.native_conditions_applicable(vendor, yes), True)
            observe.assert_called_once_with(vendor, expected)
        for changed, wanted in (
            (
                replace(
                    state,
                    selector_hints={
                        name: parameters.ParameterObservation(index, 0, "read")
                    },
                ),
                False,
            ),
            (replace(state, cached_selectors=frozenset({name})), None),
            (
                replace(
                    state,
                    selector_hints={
                        name: parameters.ParameterObservation(index, 9, "read")
                    },
                ),
                None,
            ),
        ):
            self.assertIs(changed.native_conditions_applicable(vendor, yes), wanted)
        # A conflicting same-time live typed control must not become a
        # positive scalar or predicate via the earlier snapshot's projection.
        setting = config.Setting(name, index, "Option", "switch", True)
        cap = config.ConfigurationCapability(
            setting, controller, controller, profile.configuration_changeset, 0
        )
        conflict = replace(
            state,
            configuration={cap.unique_id: cap},
            observation_times={cap.unique_id: stamp},
        )
        self.assertIsNone(conflict.native_conditions_applicable(vendor, yes))
        newer = replace(
            conflict, observation_times={cap.unique_id: stamp + timedelta(seconds=1)}
        )
        self.assertIs(newer.native_conditions_applicable(vendor, yes), False)
        other = replace(vendor, definitions=(replace(definition, index=index + 1),))
        self.assertEqual(state.native_condition_values(other, expected), {})

    def test_native_reference_quality_resolves_unique_exact_fields_together(self):
        snapshot = SimpleNamespace(
            selector_hints={},
            cached_selectors=frozenset(),
            profile=None,
            native_condition_values=Mock(return_value={"A": 0, "B": 0}),
        )
        catalogue = SimpleNamespace(
            by_name={
                "A": SimpleNamespace(index=10),
                "B": SimpleNamespace(index=20),
            }
        )
        observations = (
            ("weekly_reference", "A", 0),
            ("weekly_reference", "B", 0),
            ("weekly_reference", "A", 1),
            ("weekly_reference", "unknown", 0),
        )
        result = parameters.RelayDiscovery.native_reference_quality(
            snapshot, catalogue, iter(observations)
        )
        self.assertEqual(result, {"A": "read", "B": "read"})
        snapshot.native_condition_values.assert_called_once_with(
            catalogue, {"A": 10, "B": 20}
        )

    def test_native_output_reference_index_preserves_ambiguity(self):
        controller = parameters_configuration.DeviceIdentity(
            0, 0x7112, "Controller", "gateway"
        )
        registry = {
            "controller/R1": (
                "Relais_Regler_R1_AktorFunktion",
                1971,
                "controller",
                "output/R1",
            ),
        }
        profile = SimpleNamespace(
            native_sensor_sources=None,
            groups=(SimpleNamespace(key="controller", address=0x7112),),
            native_output_registry=lambda: registry,
        )
        snapshot = SimpleNamespace(
            controller=controller,
            profile=profile,
            changeset=1,
            input_catalog_status="not_confirmed",
            input_catalog_digest=None,
        )
        catalogue = SimpleNamespace(
            matches=lambda address, changeset: True, digest="exact"
        )
        reference = ("relay_assignment", "Actor", 1)
        source = ("controller", "switch.relay")
        identities = {f"{controller.native_key}/output/R1/actual_speed": {source}}

        def project():
            return parameters.native_reference_sources(
                (reference,), snapshot, catalogue, identities
            )

        self.assertEqual(
            project(),
            {
                reference: {
                    "source_slot": "controller/R1",
                    "source_port": "output/R1",
                    "source_object": source[0],
                    "source_entity": source[1],
                }
            },
        )
        registry["duplicate"] = registry["controller/R1"]
        self.assertEqual(project(), {})

    def test_preference_only_replan_keeps_structural_publication_context(self):
        plan = parameters.SelectorReadPlan(
            structural=(("role", 1),),
            selectors=(("role", 1), ("preference", 2)),
            references=(),
            inputs=(("role", 4), ("preference", 1)),
            catalog=object(),
            profile=object(),
            base=(("role", 1),),
            observed_settings=frozenset(),
            hardware_groups=None,
            include_preferences=True,
            structural_inputs=(("role", 4),),
        )
        old = SimpleNamespace(
            selector_hints={"role": 4, "preference": 1},
            cached_selectors=frozenset(),
            input_roles={},
            output_roles={},
        )
        new = SimpleNamespace(
            **{**vars(old), "selector_hints": {"role": 4, "preference": 2}}
        )
        next_plan = replace(plan, inputs=(("role", 4), ("preference", 2)))
        self.assertTrue(next_plan.same_inventory_structure(plan, new, old))
        for changed in (
            replace(next_plan, catalog=object()),
            replace(next_plan, profile=object()),
            replace(next_plan, structural=(("role", 3),)),
            replace(next_plan, structural_inputs=(("role", 5),)),
        ):
            self.assertFalse(changed.same_inventory_structure(plan, new, old))
        for changed in (
            {"selector_hints": {"role": 5, "preference": 2}},
            {"cached_selectors": frozenset({"role"})},
            {"input_roles": {"S1": 1}},
            {"output_roles": {"R1": 1}},
        ):
            candidate = SimpleNamespace(**{**vars(new), **changed})
            self.assertFalse(next_plan.same_inventory_structure(plan, candidate, old))

    def test_read_only_selector_plan_reuses_existing_scalar_owners(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        control = config.Dependency("NativeOption", 41000, (1,))
        setting = config.Setting(
            "NativeProperty",
            41001,
            "Property",
            "number",
            True,
            limits=("0", "10", "1", "1"),
            dependencies=(control,),
        )
        profile = replace(parameters.PROFILES[0], settings=(setting,), weekly_owners=())
        vendor = catalog.Catalog(
            source.digest,
            (
                catalog.Definition(
                    control.name,
                    control.index,
                    "persistent",
                    "Boolean",
                    {
                        "type_chain": ["Boolean"],
                        "rpt_storage": "persistent",
                        "menu_refs": [{"menu": "Grundeinstellungen"}],
                    },
                ),
                catalog.Definition(
                    setting.name,
                    setting.index,
                    "persistent",
                    "Number",
                    {
                        "type_chain": ["Number"],
                        "rpt_storage": "persistent",
                        "menu_refs": [{"menu": "Grundeinstellungen"}],
                    },
                ),
            ),
            source,
        )

        def plan(structural=(), observed=()):
            return dict(
                parameters.reference_selector_layout(
                    structural, vendor, {}, profile=profile, observed_settings=observed
                )
            )

        self.assertEqual(
            plan(), {control.name: control.index, setting.name: setting.index}
        )
        self.assertEqual(plan(observed={control.name}), {setting.name: setting.index})
        # Structural reads retain their own convergence contract.
        self.assertEqual(
            plan(((control.name, control.index),), {control.name}),
            {control.name: control.index, setting.name: setting.index},
        )

    def test_native_preference_owner_requires_exact_current_index(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        setting = config.Setting("NativeOption", 41000, "Option", "switch", True)
        definition = catalog.Definition(
            setting.name,
            setting.index,
            "persistent",
            "Boolean",
            {"type_chain": ["Boolean"], "rpt_storage": "persistent"},
        )
        vendor = catalog.Catalog(source.digest, (definition,), source)
        capability = config.ConfigurationCapability(
            setting, controller, controller, 0x2734DABC, 1
        )
        state = parameters.RelayDiscovery(
            parameters.PROFILES[0],
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            configuration={capability.unique_id: capability},
            selector_hints={
                setting.name: parameters.ParameterObservation(setting.index, 1, "read")
            },
        )

        def rows(snapshot):
            return snapshot.native_readable_preferences(
                vendor, {definition.name: definition}, {}
            )

        state = replace(
            state,
            selector_plan=parameters.selector_read_plan(
                (), vendor, state.selector_hints, profile=state.profile
            ),
        )
        names = state.native_observed_setting_names(vendor)
        self.assertEqual(names, {setting.name})
        names.clear()
        self.assertEqual(state.native_observed_setting_names(vendor), {setting.name})
        self.assertEqual(rows(state), {})
        wrong = replace(capability, setting=replace(setting, index=41001))
        for unresolved in (
            replace(state, configuration={wrong.unique_id: wrong}),
            replace(state, unverified_bindings=frozenset({capability.unique_id})),
            replace(state, property_reasons={setting.name: "layout_mismatch"}),
        ):
            self.assertEqual(unresolved.native_observed_setting_names(vendor), set())
            self.assertEqual(rows(unresolved)[setting.name]["value"], True)
            self.assertEqual(
                rows(unresolved)[setting.name]["write_access"], "not_confirmed"
            )

    def test_verified_compound_preference_has_one_native_property_owner(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        root = "Anlage_Wf6_Funktionsblock"
        name = root + "_dTEin"
        parent = catalog.Definition(
            name,
            7962,
            "abstract",
            "HysteresisProxy",
            {
                "type_chain": ["HysteresisProxy"],
                "rpt_storage": "abstract",
                "compound_parent_read_candidate": True,
                "selector_ref": "TemperatureHysteresisSelector",
                "struct_ref": root,
                "menu_refs": [{"menu": root}],
            },
            "abstract",
        )
        child = catalog.Definition(
            name + "_K",
            7963,
            "unspecified",
            "Number",
            {
                "type_chain": ["HysteresisKelvin", "Number"],
                "rpt_storage": "preferences",
                "compound_ref": name,
                "struct_ref": root,
            },
        )
        selector = catalog.Definition(
            "TemperatureHysteresisSelector",
            60,
            "persistent",
            "Selector",
            {
                "type_chain": ["VtTemperatureHysteresisSelector"],
                "value_text": [{"id": "C"}, {"id": "F"}],
            },
        )
        vendor = catalog.Catalog(source.digest, (parent, child, selector), source)
        setting = config.Setting(
            name,
            parent.index,
            "Differential",
            "number",
            True,
            compound_mirrors=((name, parent.index, child.name, child.index),),
            value_definition=child,
        )
        capability = config.ConfigurationCapability(
            setting, controller, controller, 0x2734DABC, 50
        )
        state = parameters.RelayDiscovery(
            parameters.PROFILES[0],
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            configuration={capability.unique_id: capability},
            selector_hints={
                selector.name: parameters.ParameterObservation(60, 0, "read"),
                child.name: parameters.ParameterObservation(7963, 50, "read"),
            },
        )
        self.assertNotIn(name, vendor.exact_index_names)
        self.assertEqual(vendor.preference_variant(parent, 0), (selector, child))
        self.assertEqual(state.native_observed_setting_names(vendor), {name})
        self.assertEqual(
            state.native_readable_preferences(vendor, {name: parent}, {}), {}
        )
        for unresolved in (
            replace(state, cached_selectors=frozenset({selector.name})),
            replace(state, unverified_bindings=frozenset({capability.unique_id})),
            replace(state, selector_hints={}),
        ):
            self.assertNotIn(name, unresolved.native_observed_setting_names(vendor))
            self.assertIn(
                name,
                unresolved.native_readable_preferences(vendor, {name: parent}, {}),
            )

    def test_native_protection_reads_follow_exact_installed_menu_and_options(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        profile = replace(parameters.PROFILES[0], settings=())
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "gateway")
        specs = []
        current = {"Solar_SystemId": 10201}
        cases = []

        def field(name, index, kind, owner, menu, raw=None):
            specs.append((name, index, kind, owner, menu))
            if raw is not None:
                current[name] = raw
            return name

        field("Solar_SystemId", 3416, "Number", "Solar", "Solar", 10201)
        for number in range(1, 4):
            root = f"Solar_Wf{number}_Frostschutz"
            name = field(
                root + "_Vorrang2", 4007 + 30 * (number - 1), "Number", root, root
            )
            cases.append((root, 5, name, "Solar_SystemId", 10101))
        for number in range(1, 17):
            root = f"Heizung_Wf{number}"
            menu = root + "_ThDesinfektion"
            off = 151 * (number - 1)
            flag = field(menu + "_OAbbruch", 11349 + off, "Boolean", root, menu, 1)
            name = field(menu + "_dtAbbruch", 11350 + off, "Number", root, menu)
            cases.append((root, 1, name, flag, 0))
            flag = field(menu + "_OUmwaelzung", 11353 + off, "Boolean", root, menu, 1)
            name = field(root + "_Relais2_Nr", 11329 + off, "AktorNr", root, menu)
            cases.append((root, 1, name, flag, 0))
            solar = f"Solar_Wf{number}"
            menu = solar + "_Druckueberwachung"
            off = 120 * (number - 1)
            low = field(
                menu + "_Minderdruck_Aktiviert", 4512 + off, "Boolean", solar, menu, 1
            )
            high = field(
                menu + "_Ueberdruck_Aktiviert", 4500 + off, "Boolean", solar, menu, 0
            )
            name = field(
                menu + "_Minderdruck_pEin",
                4513 + off,
                "Number",
                menu + "_Minderdruck",
                menu,
            )
            cases.append((solar, 14, name, low, 0))
            high_name = field(
                menu + "_Ueberdruck_pEin",
                4501 + off,
                "Number",
                menu + "_Ueberdruck",
                menu,
            )
            # Enable high independently for its positive scenario.
            current[high] = 1
            cases.append((solar, 14, high_name, high, 0))
        for number in range(1, 8):
            root = f"Heizung_Heizkreis{number}"
            off = 495 * (number - 1)
            field(root + "_System", 13697 + off, "Number", root, root, 2)
            field(root + "_OFrostschutz", 13722 + off, "Boolean", root, root, 1)
            selector = field(
                root + "_Frostschutz_Sensor", 13723 + off, "Number", root, root, 1
            )
            name = field(
                root + "_TFrostschutzAussen", 13753 + off, "Number", root, root
            )
            cases.append((root, 1, name, selector, 0))
            mode = field(
                root + "_Kuehlung_Taupunkt_Modus", 14101 + off, "Number", root, root, 2
            )
            flag = field(
                root + "_Kuehlung_Taupunkt_ONotAus",
                14127 + off,
                "Boolean",
                root,
                root,
                1,
            )
            name = field(
                root + "_Kuehlung_Taupunkt_NotAus_Relais1_Nr",
                14131 + off,
                "AktorNr",
                root,
                root,
            )
            cases.extend(((root, 1, name, mode, 1), (root, 1, name, flag, 0)))
            for room in range(1, 6):
                prefix = root + f"_Raumthermostat{room}"
                base = 13819 + off + 32 * (room - 1)
                menu = root + "_Raumthermostate"
                flag = field(prefix + "_Option", base, "Boolean", root, menu, 1)
                name = field(prefix + "_Relais1_Nr", base + 23, "AktorNr", root, menu)
                cases.append((root, 1, name, flag, 0))
        for number in (1, 2):
            root = f"Heizung_RelaisAnforderung{number}"
            off = 221 * (number - 1)
            field(root + "_ORelais1", 10734 + off, "Boolean", root, root, 1)
            low = field(
                root + "_OKesselschutzMin",
                10783 + off,
                "Boolean",
                root,
                root + "_Relais1",
                1,
            )
            field(
                root + "_OKesselschutzMax",
                10787 + off,
                "Boolean",
                root,
                root + "_Relais1",
                0,
            )
            name = field(
                root + "_Kesselschutz_Sensor1_Nr",
                10795 + off,
                "SensorNr",
                root,
                root + "_Relais1",
            )
            cases.append((root, 1, name, low, 0))
            field(root + "_OAusgang1", 10744 + off, "Boolean", root, root, 1)
            flag = field(
                root + "_Ausgang_ODauerSpannung",
                10762 + off,
                "Boolean",
                root,
                root + "_Ausgang1",
                1,
            )
            name = field(
                root + "_Ausgang_DauerSpannung",
                10763 + off,
                "Number",
                root,
                root + "_Ausgang1",
            )
            cases.append((root, 1, name, flag, 0))

        definitions = tuple(
            catalogue.Definition(
                name,
                index,
                "preferences",
                kind,
                {
                    "rpt_storage": "preferences",
                    "struct_ref": owner,
                    "type_chain": [kind],
                    "menu_refs": [{"menu": menu}],
                },
            )
            for name, index, kind, owner, menu in specs
        )
        vendor = catalogue.Catalog(source.digest, definitions, source)

        def status(root, kind, name, values, catalog=vendor):
            snapshot = parameters.RelayDiscovery(
                profile,
                {},
                {},
                controller=controller,
                changeset=profile.configuration_changeset,
                selector_hints={
                    field: parameters.ParameterObservation(
                        vendor.by_name[field].index, raw, "read"
                    )
                    for field, raw in values.items()
                },
            )
            return snapshot.native_sensor_role_applicability(
                catalog, root, {"status": "configured", "type_value": kind}, name
            )

        for root, kind, name, flag, inactive in cases:
            with self.subTest(name=name, flag=flag):
                self.assertIs(status(root, kind, name, current), True)
                self.assertIs(
                    status(root, kind, name, {**current, flag: inactive}), False
                )
                self.assertIsNone(
                    status(
                        root,
                        kind,
                        name,
                        {field: raw for field, raw in current.items() if field != flag},
                    )
                )
                for wrong in (
                    replace(vendor.by_name[name], index=65000),
                    replace(
                        vendor.by_name[name],
                        metadata={
                            **vendor.by_name[name].metadata,
                            "menu_refs": [{"menu": "foreign"}],
                        },
                    ),
                ):
                    wrong_catalog = catalogue.Catalog(
                        source.digest,
                        tuple(wrong if d.name == name else d for d in definitions),
                        source,
                    )
                    self.assertIsNone(status(root, kind, name, current, wrong_catalog))

    def test_native_solar_read_masks_do_not_require_any_writable_setting(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        profile = replace(parameters.PROFILES[0], settings=())
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "gateway")
        # All reviewed masks have a native read owner even without an editor.
        self.assertEqual(
            profile.native_read_selections,
            (
                *bx_plus.BX_PLUS_READ_SOLAR_SELECTIONS,
                (
                    "Heizung_Estrichtrocknung",
                    parameters_configuration.FunctionSelection(
                        "Heizung_Estrichtrocknung_HeizkreisMaske", 17216, heating=True
                    ),
                ),
            ),
        )
        for root, selection in profile.native_read_selections:
            self.assertEqual(
                profile.function_selection_contracts[selection.name],
                ((root, None, selection),),
            )

        root = "Solar_Wf1"
        frost = root + "_Frostschutz"
        mask = frost + "_KollektorMaske"
        overheat = root + "_Ueberwaerme_KollektorMaske"
        definitions = (
            catalogue.Definition(
                "Solar_SystemId",
                3416,
                "preferences",
                "Number",
                {"type_chain": ["Number"], "rpt_storage": "preferences"},
            ),
            catalogue.Definition(
                mask,
                4005,
                "preferences",
                "KollektorMaske",
                {
                    "type_chain": ["KollektorMaske", "InstanzMaske"],
                    "rpt_storage": "preferences",
                    "struct_ref": frost,
                    "menu_refs": [{"menu": frost}],
                },
            ),
            catalogue.Definition(
                overheat,
                4478,
                "preferences",
                "KollektorMaske",
                {
                    "type_chain": ["KollektorMaske", "InstanzMaske"],
                    "rpt_storage": "preferences",
                    "struct_ref": root,
                    "menu_refs": [{"menu": root + "_Ueberwaerme"}],
                },
            ),
        )
        vendor = catalogue.Catalog(source.digest, definitions, source)
        raw = {"Solar_SystemId": 20101, mask: 3, overheat: 3}
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            selector_hints={
                name: parameters.ParameterObservation(
                    vendor.by_name[name].index, value, "read"
                )
                for name, value in raw.items()
            },
        )
        collectors = {
            "Solar_Kol1": {"status": "configured"},
            "Solar_Kol2": {"status": "configured"},
        }
        for name, owner in (
            (
                mask,
                {
                    "status": "configured",
                    "type": "Frostschutz",
                    "type_value": 5,
                    "native_alias": frost,
                    "activity_mode": "disabled",
                },
            ),
            (
                overheat,
                {
                    "status": "configured",
                    "type": "Ueberwaerme",
                    "type_value": 12,
                    "activity_mode": "disabled",
                },
            ),
        ):
            with self.subTest(name=name):
                functions = {root: owner, **collectors}
                self.assertIn(
                    name, snapshot.native_function_reference_fields(vendor, root, owner)
                )
                self.assertEqual(
                    snapshot.native_function_targets(
                        vendor, name, 3, functions=functions
                    ),
                    ("Solar_Kol1", "Solar_Kol2"),
                )
                for wrong in (
                    {**functions, root: {**owner, "identity_conflict": True}},
                    {root: owner, "Solar_Kol1": collectors["Solar_Kol1"]},
                    {**functions, "Solar_Wf2": dict(owner)}
                    if name == mask
                    else {**functions, root: {**owner, "type_value": 11}},
                ):
                    self.assertEqual(
                        snapshot.native_function_targets(
                            vendor, name, 3, functions=wrong
                        ),
                        (),
                    )
                stale = replace(snapshot, cached_selectors=frozenset({name}))
                self.assertEqual(
                    stale.native_function_targets(vendor, name, 3, functions=functions),
                    (),
                )
                self.assertEqual(
                    snapshot.native_function_targets(
                        vendor, name, 7, functions=functions
                    ),
                    (),
                )

    def test_native_standby_drainback_and_interlock_read_ownership(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        profile = replace(parameters.PROFILES[0], settings=())
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "gateway")
        standby = "Solar_Wf1_Bereitschaft"
        drain = "Solar_Wf1_DrainBack"
        dhw = "Heizung_Wf16"
        circuit = "Heizung_Heizkreis7"
        twin = "Solar_Wf16"
        valve = "Heizung_RelaisVentil2"
        ho, co, so = 151 * 15, 495 * 6, 120 * 15
        specs = (
            ("Solar_SystemId", 3416, "Number", "Solar", "Solar"),
            (standby + "_Variante", 4363, "Number", standby, standby),
            (standby + "_OSpeicherkuehlung", 4364, "Boolean", standby, standby),
            (standby + "_TKolMax", 4370, "Number", standby, standby),
            (standby + "_dTEin", 4373, "Number", standby, standby),
            (standby + "_Vorrang2", 4366, "Number", standby, standby),
            (drain + "_Befuellzeit", 4389, "Number", drain, drain),
            (drain + "_OBooster", 4392, "Boolean", drain, drain),
            (drain + "_ODrainImpuls", 4393, "Boolean", drain, drain),
            (drain + "_DrainImpuls_Dauer", 4395, "Number", drain, drain),
            (drain + "_Relais1_Nr", 4397, "RelaisNr", drain, drain),
            (
                twin + "_Zwillingspumpe_Laufzeit",
                4465 + so,
                "Number",
                twin,
                twin + "_Zwillingspumpe",
            ),
            (
                dhw + "_OFeststoffkesselAus",
                11285 + ho,
                "Boolean",
                dhw,
                dhw + "_ThBwErwaermung",
            ),
            (
                dhw + "_FeststoffkesselMaske",
                11286 + ho,
                "Number",
                dhw,
                dhw + "_ThBwErwaermung",
            ),
            (circuit + "_System", 13697 + co, "Number", circuit, circuit),
            (circuit + "_ONachheizung", 13705 + co, "Boolean", circuit, circuit),
            (circuit + "_OBwVorrang", 13725 + co, "Boolean", circuit, circuit),
            (
                circuit + "_Nachheizung_OFeststoffkesselAus",
                14037 + co,
                "Boolean",
                circuit,
                circuit,
            ),
            (
                circuit + "_Nachheizung_FeststoffkesselMaske",
                14038 + co,
                "Number",
                circuit,
                circuit,
            ),
            (valve + "_Relais1_Nr", 11255, "RelaisNr", valve, valve),
        )
        definitions = tuple(
            catalogue.Definition(
                name,
                index,
                "preferences",
                kind,
                {
                    "rpt_storage": "preferences",
                    "struct_ref": root,
                    "type_chain": [kind],
                    "menu_refs": [{"menu": menu}],
                },
            )
            for name, index, kind, root, menu in specs
        )
        vendor = catalogue.Catalog(source.digest, definitions, source)
        raw = {
            "Solar_SystemId": 10201,
            standby + "_Variante": 2,
            standby + "_OSpeicherkuehlung": 1,
            drain + "_OBooster": 1,
            drain + "_ODrainImpuls": 1,
            dhw + "_OFeststoffkesselAus": 1,
            circuit + "_System": 2,
            circuit + "_ONachheizung": 1,
            circuit + "_Nachheizung_OFeststoffkesselAus": 1,
        }

        def status(root, kind, name, values=raw, catalog=vendor):
            snapshot = parameters.RelayDiscovery(
                profile,
                {},
                {},
                controller=controller,
                changeset=profile.configuration_changeset,
                selector_hints={
                    field: parameters.ParameterObservation(
                        vendor.by_name[field].index, value, "read"
                    )
                    for field, value in values.items()
                },
            )
            return snapshot.native_sensor_role_applicability(
                catalog, root, {"status": "configured", "type_value": kind}, name
            )

        cases = (
            (standby, 8, standby + "_TKolMax", standby + "_Variante", 0),
            (standby, 8, standby + "_dTEin", standby + "_OSpeicherkuehlung", 0),
            (standby, 8, standby + "_Vorrang2", "Solar_SystemId", 10101),
            (drain, 10, drain + "_Befuellzeit", "Solar_SystemId", 1),
            (drain, 10, drain + "_DrainImpuls_Dauer", drain + "_ODrainImpuls", 0),
            (drain, 10, drain + "_Relais1_Nr", drain + "_OBooster", 0),
            (dhw, 2, dhw + "_FeststoffkesselMaske", dhw + "_OFeststoffkesselAus", 0),
            (circuit, 1, circuit + "_OBwVorrang", circuit + "_System", 1),
            (
                circuit,
                1,
                circuit + "_Nachheizung_FeststoffkesselMaske",
                circuit + "_ONachheizung",
                0,
            ),
        )
        for root, kind, name, selector, inactive in cases:
            with self.subTest(name=name):
                self.assertIs(status(root, kind, name), True)
                self.assertIs(
                    status(root, kind, name, {**raw, selector: inactive}), False
                )
                self.assertIsNone(
                    status(
                        root,
                        kind,
                        name,
                        {
                            field: value
                            for field, value in raw.items()
                            if field != selector
                        },
                    )
                )
                wrong = replace(vendor.by_name[name], index=40000)
                wrong_catalog = catalogue.Catalog(
                    source.digest,
                    tuple(wrong if d.name == name else d for d in definitions),
                    source,
                )
                self.assertIsNone(status(root, kind, name, catalog=wrong_catalog))
        self.assertIs(status(twin, 11, twin + "_Zwillingspumpe_Laufzeit"), True)
        self.assertIsNone(status(twin, 7, twin + "_Zwillingspumpe_Laufzeit"))
        self.assertIs(status(valve, 3, valve + "_Relais1_Nr"), True)
        self.assertIsNone(status(valve, 2, valve + "_Relais1_Nr"))

    def test_native_heating_properties_and_timer_roles_follow_selected_options(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = parameters_configuration.DeviceIdentity(
            0, 0x7112, "Controller", "gateway"
        )
        root = "Heizung_Wf16"
        off = 151 * 15
        circuit = "Heizung_Heizkreis7"
        co = 495 * 6
        room = circuit + "_Raumthermostat5"
        rb = 13819 + co + 32 * 4
        specs = (
            (
                root + "_ThBwErwaermung_OLadepumpe",
                11375 + off,
                "Boolean",
                root,
                root + "_ThBwErwaermung",
            ),
            (
                root + "_ThBwErwaermung_ONachlaufzeit",
                11376 + off,
                "Boolean",
                root,
                root + "_ThBwErwaermung",
            ),
            (
                root + "_ThBwErwaermung_Nachlaufzeit",
                11377 + off,
                "Number",
                root,
                root + "_ThBwErwaermung",
            ),
            (
                root + "_Zirkulation_Variante",
                11405 + off,
                "Number",
                root,
                root + "_Zirkulation",
            ),
            (
                root + "_Zirkulation_dtLaufzeit",
                11406 + off,
                "Number",
                root,
                root + "_Zirkulation",
            ),
            (
                root + "_SchaltuhrNr",
                11346 + off,
                "WochenschaltuhrNr",
                root,
                root + "_Zirkulation",
            ),
            (circuit + "_System", 13697 + co, "Number", circuit, circuit),
            (circuit + "_Kuehlung_Modus", 14066 + co, "Number", circuit, circuit),
            (
                circuit + "_Kuehlung_Aussen_TAussen",
                14072 + co,
                "Number",
                circuit,
                circuit,
            ),
            (room + "_Option", rb, "Boolean", circuit, room),
            (room + "_Aktiviert", rb + 1, "Number", circuit, room),
            (room + "_OSchaltuhr", rb + 2, "Boolean", circuit, room),
            (room + "_Typ", rb + 4, "Number", circuit, room),
            (room + "_TRaum", rb + 5, "Number", circuit, room),
            (room + "_Sensor1_Nr", rb + 15, "SensorNr", circuit, room),
            (room + "_SchaltuhrNr", rb + 30, "WochenschaltuhrNr", circuit, room),
            (circuit + "_Kopplung", 14039 + co, "Boolean", circuit, circuit),
            (
                circuit + "_Betriebsart",
                14014 + co,
                "Number",
                circuit,
                "Status_" + circuit,
            ),
        )
        vendor = catalog.Catalog(
            source.digest,
            tuple(
                catalog.Definition(
                    name,
                    index,
                    "preferences",
                    kind,
                    {
                        "type_chain": [kind],
                        "rpt_storage": "preferences",
                        "struct_ref": owner,
                        "menu_refs": [{"menu": menu}],
                    },
                )
                for name, index, kind, owner, menu in specs
            ),
            source,
        )
        profile = replace(parameters.PROFILES[0], settings=())
        current = {
            root + "_ThBwErwaermung_OLadepumpe": 1,
            root + "_ThBwErwaermung_ONachlaufzeit": 1,
            root + "_Zirkulation_Variante": 4,
            circuit + "_System": 2,
            circuit + "_Kuehlung_Modus": 2,
            room + "_Option": 1,
            room + "_Aktiviert": 0,
            room + "_OSchaltuhr": 1,
            room + "_Typ": 0,
            circuit + "_Kopplung": 0,
        }

        def status(slot, kind, name, values=current):
            snapshot = parameters.RelayDiscovery(
                profile,
                {},
                {},
                controller=controller,
                changeset=0x2734DABC,
                selector_hints={
                    field: parameters.ParameterObservation(
                        vendor.by_name[field].index, raw, "read"
                    )
                    for field, raw in values.items()
                },
            )
            return snapshot.native_sensor_role_applicability(
                vendor, slot, {"status": "configured", "type_value": kind}, name
            )

        cases = (
            (
                root,
                2,
                root + "_ThBwErwaermung_Nachlaufzeit",
                root + "_ThBwErwaermung_OLadepumpe",
                0,
            ),
            (
                root,
                4,
                root + "_Zirkulation_dtLaufzeit",
                root + "_Zirkulation_Variante",
                0,
            ),
            (root, 4, root + "_SchaltuhrNr", root + "_Zirkulation_Variante", 3),
            (circuit, 1, circuit + "_Kuehlung_Aussen_TAussen", circuit + "_System", 0),
            (circuit, 1, room + "_TRaum", room + "_Typ", 1),
            (circuit, 1, room + "_Sensor1_Nr", room + "_Option", 0),
            (circuit, 1, room + "_SchaltuhrNr", room + "_OSchaltuhr", 0),
            (circuit, 1, circuit + "_Betriebsart", circuit + "_Kopplung", 1),
        )
        for slot, kind, name, condition, inactive in cases:
            with self.subTest(name=name):
                self.assertIs(status(slot, kind, name), True)
                self.assertIs(
                    status(slot, kind, name, {**current, condition: inactive}), False
                )
                self.assertIsNone(
                    status(
                        slot,
                        kind,
                        name,
                        {
                            field: value
                            for field, value in current.items()
                            if field != condition
                        },
                    )
                )
        self.assertIsNone(status(root, 3, root + "_ThBwErwaermung_Nachlaufzeit"))
        self.assertIsNone(
            status(
                root,
                4,
                root + "_Zirkulation_dtLaufzeit",
                {
                    **current,
                    root + "_Zirkulation_Variante": 99,
                },
            )
        )
        wrong = replace(vendor.by_name[room + "_Sensor1_Nr"], index=40000)
        wrong_catalog = catalog.Catalog(
            source.digest,
            tuple(
                wrong if item.name == wrong.name else item
                for item in vendor.definitions
            ),
            source,
        )
        self.assertIsNone(
            bx_plus.bx_plus_reference_conditions(
                circuit, 1, wrong.name, catalog=wrong_catalog
            )
        )

    def test_solar_logical_selection_retains_writer_assignment_guards(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        root = "Heizung_Wf1"
        mask = root + "_SolarAus_SpeicherMaske"
        option = root + "_OSolarAus"
        selection = config.SolarSelection(mask, 11283, stores=True)
        layout = {"Solar_SystemId": 3416, mask: 11283}
        self.assertEqual(selection.selection_layout(require_assignments=False), layout)
        values = {"Solar_SystemId": 10201, mask: 3}
        self.assertEqual(selection.selected_slots(values), ())
        self.assertEqual(
            selection.selected_slots(values, require_assignments=False),
            ("Solar_Sp1", "Solar_Sp2"),
        )
        for invalid in (0, 4, 7, -1):
            self.assertEqual(
                selection.selected_slots(
                    {**values, mask: invalid}, require_assignments=False
                ),
                (),
            )
        specs = (
            ("Solar_SystemId", 3416, "Number", "Solar"),
            (mask, 11283, "SpeicherMaske", root),
            (option, 11282, "Boolean", root),
        )
        vendor = catalog.Catalog(
            source.digest,
            tuple(
                catalog.Definition(
                    name,
                    index,
                    "preferences",
                    kind,
                    {
                        "type_chain": [kind],
                        "rpt_storage": "preferences",
                        "struct_ref": owner,
                        "menu_refs": [{"menu": root + "_ThBwErwaermung"}]
                        if owner == root
                        else [],
                    },
                )
                for name, index, kind, owner in specs
            ),
            source,
        )
        setting = config.Setting(
            option,
            11282,
            "Solar off",
            "switch",
            True,
            installed_by=config.Dependency(root + "_Type", 11266, (2,)),
            dependencies=(selection,),
        )
        profile = replace(parameters.PROFILES[0], settings=(setting,))
        functions = {
            root: {
                "status": "configured",
                "type_value": 2,
                "activity_mode": "disabled",
            },
            "Solar_Sp1": {"status": "configured", "activity_mode": "disabled"},
            "Solar_Sp2": {"status": "configured", "activity_mode": "disabled"},
        }
        indices = {name: index for name, index, _, _ in specs}

        def snapshot(raw):
            return parameters.RelayDiscovery(
                profile,
                {},
                {},
                controller=controller,
                changeset=0x2734DABC,
                selector_hints={
                    name: parameters.ParameterObservation(indices[name], value, "read")
                    for name, value in raw.items()
                },
            )

        current = snapshot({**values, option: 1})
        self.assertIn(
            mask,
            current.native_function_reference_fields(
                vendor, root, {**functions[root], "type": "ThBwErwaermung"}
            ),
        )
        self.assertNotIn(
            mask,
            current.native_function_reference_fields(
                vendor,
                root,
                {
                    **functions[root],
                    "type": "BwVorerwaermung",
                    "type_value": 3,
                },
            ),
        )
        self.assertEqual(
            current.native_function_targets(vendor, mask, 3, functions=functions),
            ("Solar_Sp1", "Solar_Sp2"),
        )
        for wrong in (
            snapshot({**values, option: 0}),
            snapshot(values),
            snapshot({**values, option: 1, "Solar_SystemId": 10101}),
            replace(current, cached_selectors=frozenset({mask})),
            replace(current, cached_selectors=frozenset({option})),
            replace(
                current,
                selector_hints={
                    **current.selector_hints,
                    mask: parameters.ParameterObservation(999, 3, "read"),
                },
            ),
        ):
            self.assertEqual(
                wrong.native_function_targets(vendor, mask, 3, functions=functions), ()
            )
        for incomplete in (
            {**functions, root: {"status": "configured", "type_value": 3}},
            {
                **functions,
                root: {
                    "status": "configured",
                    "type_value": 2,
                    "identity_conflict": True,
                },
            },
            {k: v for k, v in functions.items() if k != "Solar_Sp2"},
        ):
            self.assertEqual(
                current.native_function_targets(vendor, mask, 3, functions=incomplete),
                (),
            )

    def test_all_heating_solar_interlocks_require_supported_topology(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        profile = replace(parameters.PROFILES[0], settings=())
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "gateway")
        for family, count, stride, kind, menu_suffix, prefix, base in (
            ("Heizung_Wf", 16, 151, 2, "_ThBwErwaermung", "", 11282),
            ("Heizung_Heizkreis", 7, 495, 1, "_Nachheizung", "Nachheizung_", 14141),
        ):
            for number in range(1, count + 1):
                root = family + str(number)
                offset = stride * (number - 1)
                option = root + "_" + prefix + "OSolarAus"
                mask = root + "_" + prefix + "SolarAus_SpeicherMaske"
                target = root + "_" + prefix + "SolarAus_OTSoll"
                system = root + "_System"
                heating = root + "_ONachheizung"
                specs = [
                    ("Solar_SystemId", 3416, "Number", "Solar", None),
                    (option, base + offset, "Boolean", root, root + menu_suffix),
                    (
                        mask,
                        base + offset + 1,
                        "SpeicherMaske",
                        root,
                        root + menu_suffix,
                    ),
                    (target, base + offset + 2, "Boolean", root, root + menu_suffix),
                ]
                if kind == 1:
                    specs.extend(
                        [
                            (system, 13697 + offset, "Number", root, None),
                            (heating, 13705 + offset, "Boolean", root, None),
                        ]
                    )
                vendor = catalogue.Catalog(
                    source.digest,
                    tuple(
                        catalogue.Definition(
                            name,
                            index,
                            "preferences",
                            native_type,
                            {
                                "type_chain": [native_type],
                                "rpt_storage": "preferences",
                                "struct_ref": owner,
                                "menu_refs": [{"menu": menu}] if menu else [],
                            },
                        )
                        for name, index, native_type, owner, menu in specs
                    ),
                    source,
                )
                current = {"Solar_SystemId": 10201, option: 1}
                if kind == 1:
                    current.update({system: 2, heating: 1})

                def status(name, raw, vendor=vendor, root=root, kind=kind):
                    state = parameters.RelayDiscovery(
                        profile,
                        {},
                        {},
                        controller=controller,
                        changeset=profile.configuration_changeset,
                        selector_hints={
                            field: parameters.ParameterObservation(
                                vendor.by_name[field].index, value, "read"
                            )
                            for field, value in raw.items()
                        },
                    )
                    return state.native_sensor_role_applicability(
                        vendor, root, {"status": "configured", "type_value": kind}, name
                    )

                for name in (option, mask, target):
                    with self.subTest(root=root, name=name):
                        self.assertIs(status(name, current), True)
                        self.assertIs(
                            status(name, {**current, "Solar_SystemId": 0}), False
                        )
                        self.assertIs(
                            status(name, {**current, "Solar_SystemId": 1}), False
                        )
                        self.assertIsNone(
                            status(name, {**current, "Solar_SystemId": 99999})
                        )
                        self.assertIsNone(
                            status(
                                name,
                                {
                                    field: value
                                    for field, value in current.items()
                                    if field != "Solar_SystemId"
                                },
                            )
                        )
                        self.assertIs(
                            status(name, {**current, option: 0}), name == option
                        )
                        if kind == 1:
                            self.assertIs(status(name, {**current, system: 1}), False)
                            self.assertIs(status(name, {**current, heating: 0}), False)

    def test_solar_native_menu_properties_ignore_active_hydraulic_assignments(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = parameters_configuration.DeviceIdentity(
            0, 0x7112, "Controller", "gateway"
        )
        specs = (
            ("Solar_SystemId", 3416, "Number", "Solar"),
            ("Solar_Sp2_Tmax", 3627, "Number", "Solar_Sp2"),
            ("Solar_Sp2_Vorrang", 3636, "Number", "Solar_Sp2"),
            ("Solar_Kol1_Omin", 3533, "Boolean", "Solar_Kol1"),
            ("Solar_Kol1_Tmin", 3539, "Number", "Solar_Kol1"),
            *(
                (
                    f"Solar_Wf{slot}_ExtWT_{field}",
                    index + 49 * (slot - 1),
                    kind,
                    f"Solar_Wf{slot}_ExtWT",
                )
                for slot in range(1, 6)
                for field, index, kind in (
                    ("OZieltemperatur", 4091, "Boolean"),
                    ("ZieltemperaturSekundaer", 4109, "Number"),
                    ("dTAnstieg", 4121, "Number"),
                )
            ),
        )
        definitions = tuple(
            catalog.Definition(
                name,
                index,
                "preferences",
                kind,
                {
                    "type_chain": [kind],
                    "rpt_storage": "preferences",
                    "struct_ref": root,
                    "menu_refs": [
                        {
                            "menu": (
                                "Solar_Grundeinstellungen_Kol1"
                                if root == "Solar_Kol1"
                                else root
                            )
                        }
                    ],
                },
            )
            for name, index, kind, root in specs
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        profile = replace(parameters.PROFILES[0], settings=())
        current = {
            "Solar_SystemId": 10201,
            "Solar_Kol1_Omin": 1,
            "Solar_Wf1_ExtWT_OZieltemperatur": 1,
        }

        def status(root, name, values=current):
            snapshot = parameters.RelayDiscovery(
                profile,
                {},
                {},
                controller=controller,
                changeset=0x2734DABC,
                selector_hints={
                    field: parameters.ParameterObservation(
                        vendor.by_name[field].index, raw, "read"
                    )
                    for field, raw in values.items()
                },
            )
            return snapshot.native_sensor_role_applicability(
                vendor, root, {"status": "configured"}, name
            )

        self.assertIs(status("Solar_Sp2", "Solar_Sp2_Tmax"), True)
        self.assertIs(status("Solar_Sp2", "Solar_Sp2_Vorrang"), True)
        self.assertIs(
            status("Solar_Sp2", "Solar_Sp2_Tmax", {**current, "Solar_SystemId": 10101}),
            False,
        )
        self.assertIsNone(
            status("Solar_Sp2", "Solar_Sp2_Tmax", {**current, "Solar_SystemId": 99999})
        )
        self.assertIs(status("Solar_Kol1", "Solar_Kol1_Tmin"), True)
        self.assertIs(
            status("Solar_Kol1", "Solar_Kol1_Tmin", {**current, "Solar_Kol1_Omin": 0}),
            False,
        )
        for slot in range(1, 6):
            root = f"Solar_Wf{slot}_ExtWT"
            flag = root + "_OZieltemperatur"
            target = root + "_ZieltemperaturSekundaer"
            rise = root + "_dTAnstieg"
            for raw, expected in ((0, False), (1, True), (9, None), (None, None)):
                with self.subTest(slot=slot, raw=raw):
                    values = {} if raw is None else {flag: raw}
                    self.assertIs(status(root, target, values), expected)
                    self.assertIs(status(root, rise, values), True)

    def test_all_native_collector_protection_preferences_use_exact_menu(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalog.source_for(0x7112, 0x2734DABC)
        profile = replace(parameters.PROFILES[0], settings=())
        controller = parameters_configuration.DeviceIdentity(
            0, 0x7112, "Controller", "gateway"
        )
        definitions = [
            catalog.Definition(
                "Solar_SystemId",
                3416,
                "preferences",
                "Number",
                {
                    "type_chain": ["Number"],
                    "rpt_storage": "preferences",
                },
            )
        ]
        for number in range(1, 4):
            root = f"Solar_Kol{number}"
            for suffix, index, kind in (
                ("Omin", 3533, "Boolean"),
                ("Onot", 3534, "Boolean"),
                ("Tmin", 3539, "Number"),
                ("Tnot", 3542, "Number"),
            ):
                definitions.append(
                    catalog.Definition(
                        root + "_" + suffix,
                        index + 14 * (number - 1),
                        "preferences",
                        kind,
                        {
                            "type_chain": [kind],
                            "rpt_storage": "preferences",
                            "struct_ref": root,
                            "menu_refs": [
                                {"menu": f"Solar_Grundeinstellungen_Kol{number}"}
                            ],
                        },
                    )
                )
        vendor = catalog.Catalog(source.digest, tuple(definitions), source)
        for number in range(1, 4):
            root = f"Solar_Kol{number}"
            for flag, threshold in (("Omin", "Tmin"), ("Onot", "Tnot")):
                flag, threshold = root + "_" + flag, root + "_" + threshold
                for topology in parameters_configuration.BX_PLUS_SOLAR_SYSTEMS:
                    installed = topology // 10000 >= number
                    for enabled in (0, 1, 9, None):
                        values = {"Solar_SystemId": topology, flag: enabled}
                        snapshot = parameters.RelayDiscovery(
                            profile,
                            {},
                            {},
                            controller=controller,
                            changeset=0x2734DABC,
                            selector_hints={
                                name: parameters.ParameterObservation(
                                    vendor.by_name[name].index, raw, "read"
                                )
                                for name, raw in values.items()
                                if raw is not None
                            },
                        )

                        def applicable(name, snapshot=snapshot, root=root):
                            return snapshot.native_sensor_role_applicability(
                                vendor, root, {"status": "configured"}, name
                            )

                        self.assertIs(applicable(flag), installed)
                        # A known absent collector is inactive independently
                        # of its enable word; unknown options cannot prove
                        # applicable protection settings.
                        expected = (
                            False
                            if not installed or enabled == 0
                            else True
                            if enabled == 1
                            else None
                        )
                        self.assertIs(applicable(threshold), expected)
                wrong = replace(
                    vendor.by_name[threshold],
                    metadata={
                        **vendor.by_name[threshold].metadata,
                        "menu_refs": [{"menu": "wrong"}],
                    },
                )
                altered = catalog.Catalog(
                    source.digest,
                    tuple(
                        wrong if row.name == threshold else row for row in definitions
                    ),
                    source,
                )
                self.assertIsNone(
                    profile.native_reference_conditions(
                        root, 1, threshold, catalog=altered
                    )
                )

    def test_native_controller_solar_relationships_use_exact_current_evidence(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        profile = replace(parameters.PROFILES[0], settings=())
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "gateway")
        holiday = "Solar_Urlaubsfunktion"
        diagnostic = "Solar_Funktionskontrolle"
        flow = "Solar_VorlaufSensor_Nr"
        returned = "Solar_RuecklaufSensor_Nr"
        actor = holiday + "_Ueberwaermeabfuhr_Relais1_Nr"
        sensor = holiday + "_Ueberwaermeabfuhr_Sensor1_Nr"
        mask = diagnostic + "_SpeicherMaximal_SpeicherMaske"
        excess = holiday + "_Ueberwaermeabfuhr_Aktiviert"
        maximum = diagnostic + "_SpeicherMaximal_Basis_Aktiviert"
        specs = (
            (flow, 3430, "SensorNr", flow.removesuffix("_Nr"), "Solar_Experte", 1),
            (
                returned,
                3435,
                "SensorNr",
                returned.removesuffix("_Nr"),
                "Solar_Experte",
                2,
            ),
            (actor, 6362, "AktorNr", actor.removesuffix("_Nr"), holiday, 1),
            (sensor, 6370, "SensorNr", sensor.removesuffix("_Nr"), holiday, 3),
            (
                mask,
                6471,
                "SpeicherMaske",
                mask.removesuffix("_SpeicherMaske"),
                diagnostic,
                3,
            ),
            ("Solar_SystemId", 3416, "Number", "Solar", None, 10201),
            ("Solar_OVorlaufSensor", 3428, "Boolean", "Solar", "Solar_Experte", 1),
            ("Solar_ORuecklaufSensor", 3433, "Boolean", "Solar", "Solar_Experte", 1),
            (excess, 6360, "Boolean", holiday, holiday, 1),
            (
                maximum,
                6465,
                "Boolean",
                maximum.removesuffix("_Aktiviert"),
                diagnostic,
                1,
            ),
            ("Solar_Sp1_Sensor1_Nr", 3576, "SensorNr", "Solar_Sp1_Sensor1", None, 4),
            ("Solar_Sp2_Sensor1_Nr", 3612, "SensorNr", "Solar_Sp2_Sensor1", None, 5),
            (actor.removesuffix("_Nr") + "_Funktion", 6363, "Number", None, None, 2),
            ("Aktor1_Funktion", 2660, "Number", None, None, 2),
            ("Aktor1_RelaisNr", 2661, "Number", None, None, 1),
            ("Aktor1_AusgangNr", 2662, "Number", None, None, 0),
        )
        definitions = tuple(
            catalogue.Definition(
                name,
                index,
                "preferences",
                kind,
                {
                    "type_chain": [kind],
                    "rpt_storage": "preferences",
                    "struct_ref": root,
                    "menu_refs": [{"menu": menu}] if menu else [],
                },
            )
            for name, index, kind, root, menu, _ in specs
        )
        vendor = catalogue.Catalog(source.digest, definitions, source)
        hints = {
            name: parameters.ParameterObservation(index, raw, "read")
            for name, index, _, _, _, raw in specs
        }
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            selector_hints=hints,
            output_roles={
                "controller/R1": (
                    parameters.ParameterObservation(1971, 2, "read"),
                    None,
                )
            },
        )
        fields = {flow, returned, actor, sensor, mask}
        self.assertEqual(
            {
                name
                for rows in vendor.controller_reference_fields.values()
                for name in rows
            },
            fields,
        )
        self.assertFalse(fields & vendor.controller_preference_fields.keys())
        contracts = parameters.controller_reference_contracts(profile, vendor)
        self.assertEqual({name for rows in contracts.values() for name in rows}, fields)
        with patch.object(
            parameters.ControllerProfile,
            "_controller_reference_contracts",
            side_effect=AssertionError("Already bound controller references"),
        ):
            self.assertIs(
                parameters.controller_reference_contracts(profile, vendor), contracts
            )
        replacement = catalogue.Catalog(source.digest, definitions, source)
        self.assertIsNot(
            parameters.controller_reference_contracts(profile, replacement), contracts
        )
        self.assertIsNot(
            parameters.controller_reference_contracts(replace(profile), vendor),
            contracts,
        )
        with self.assertRaises(TypeError):
            contracts[actor.removesuffix("_Nr")][actor] = None
        admitted, stored = snapshot.native_controller_relationships(vendor)
        self.assertEqual({name for _, name, _ in stored}, fields)
        self.assertEqual(
            admitted,
            {
                ("sensor_reference", flow, 1),
                ("sensor_reference", returned, 2),
                ("sensor_reference", sensor, 3),
                ("relay_assignment", actor, 1),
                ("function_reference", mask, 3),
            },
        )
        self.assertEqual(
            snapshot.native_function_targets(vendor, mask, 3),
            ("Solar_Sp1", "Solar_Sp2"),
        )
        functions = snapshot.native_functions(vendor)
        with patch.object(
            parameters.RelayDiscovery,
            "native_functions",
            side_effect=AssertionError("Already resolved native function inventory"),
        ):
            self.assertEqual(
                snapshot.native_controller_relationships(vendor, functions=functions),
                (admitted, stored),
            )
            report = snapshot.native_controller_relationship_report(
                vendor, functions=functions
            )
            self.assertEqual({row["parameter"] for row in report}, fields)
            sources = parameters.native_reference_sources(
                admitted | stored, snapshot, vendor, {}, functions=functions
            )
            self.assertEqual(
                sources[("function_reference", mask, 3)]["source_slots"],
                ["Solar_Sp1", "Solar_Sp2"],
            )
        planned = dict(
            parameters.reference_selector_layout(
                [], vendor, hints, profile=profile, include_preferences=False
            )
        )
        self.assertTrue(fields <= planned.keys())
        role = actor.removesuffix("_Nr") + "_Funktion"
        self.assertEqual(planned[role], 6363)
        self.assertTrue({"Aktor1_Funktion", maximum, excess} <= planned.keys())
        # A newly read actor number must not borrow a previously read local
        # role or either actor's historical assignment. Renew through the
        # existing rotation, including when the controller owns the reference.
        old_actor = parameters_configuration.ActorReferences.actor_layout(1)
        new_actor = parameters_configuration.ActorReferences.actor_layout(2)
        previous = {
            **hints,
            **{
                name: parameters.ParameterObservation(index, raw, "read")
                for (name, index), raw in zip(new_actor.items(), (2, 1, 0), strict=True)
            },
        }
        fresh = {actor: parameters.ParameterObservation(6362, 2, "read")}
        cached = parameters.invalidate_native_function_context(
            vendor, previous, fresh, frozenset(), profile=profile
        )
        self.assertEqual(cached, {role, *old_actor, *new_actor})
        changed = replace(
            snapshot,
            selector_hints={**previous, **fresh},
            cached_selectors=cached,
        )
        self.assertNotIn(
            ("relay_assignment", actor, 1),
            changed.native_controller_relationships(vendor)[0],
        )
        reread = {role: previous[role], **{name: previous[name] for name in new_actor}}
        recovered = parameters.invalidate_native_function_context(
            vendor, changed.selector_hints, reread, cached, profile=profile
        )
        self.assertEqual(recovered, set(old_actor))
        unchanged = {name: changed.selector_hints[name] for name in reread}
        # Renew unchanged live words without rewalking the native graph.
        unchanged_profile = replace(
            profile,
            additional_function_inventory=Mock(
                side_effect=AssertionError("Unchanged selector graph")
            ),
        )
        self.assertEqual(
            parameters.invalidate_native_function_context(
                vendor,
                changed.selector_hints,
                unchanged,
                cached,
                profile=unchanged_profile,
            ),
            set(old_actor),
        )
        unchanged_profile.additional_function_inventory.assert_not_called()
        self.assertFalse(
            fields
            & dict(
                parameters.reference_selector_layout(
                    [], vendor, {}, profile=profile, include_preferences=False
                )
            ).keys()
        )
        for option, name in (
            ("Solar_OVorlaufSensor", flow),
            ("Solar_ORuecklaufSensor", returned),
            (excess, actor),
            (excess, sensor),
            (maximum, mask),
        ):
            for mode in ("inactive", "missing", "cached", "wrong_index"):
                with self.subTest(option=option, name=name, mode=mode):
                    observed = dict(hints)
                    cached = frozenset()
                    if mode == "inactive":
                        observed[option] = replace(observed[option], value=0)
                    elif mode == "missing":
                        observed.pop(option)
                    elif mode == "cached":
                        cached = frozenset({option})
                    else:
                        observed[option] = replace(observed[option], index=999)
                    current = replace(
                        snapshot, selector_hints=observed, cached_selectors=cached
                    )
                    current_admitted, current_stored = (
                        current.native_controller_relationships(vendor)
                    )
                    self.assertNotIn(name, {field for _, field, _ in current_admitted})
                    self.assertIn(name, {field for _, field, _ in current_stored})
        unavailable = replace(
            snapshot, cached_hardware=frozenset({("output", "controller/R1")})
        )
        self.assertNotIn(
            ("relay_assignment", actor, 1),
            unavailable.native_controller_relationships(vendor)[0],
        )
        self.assertEqual(snapshot.native_function_targets(vendor, mask, 7), ())
        wrong = replace(snapshot, controller=replace(controller, address=0x7132))
        self.assertEqual(wrong.native_controller_relationships(vendor), (set(), set()))

    def test_specialized_controller_menu_reads_and_native_drying_selection(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        profile = replace(parameters.PROFILES[0], settings=())
        controller = parameters.DeviceIdentity(0, profile.address, "BX Plus", "gateway")
        drying = "Heizung_Estrichtrocknung"
        pump = "Anlage_WTUmwaelzpumpe"
        mask = drying + "_HeizkreisMaske"
        actor = pump + "_Relais_Nr"
        specs = [
            (mask, 17216, "HeizkreisEstrichtrocknungMaske", drying, drying, 1),
            (drying + "_dtAnstiegszeit", 17217, "Number", drying, drying, 24),
            (drying + "_dtHaltezeit", 17218, "Number", drying, drying, 5),
            (actor, 10614, "AktorNr", pump + "_Relais", pump, 1),
            (pump + "_ONachlauf", 10647, "Boolean", pump, pump, 0),
            (pump + "_Nachlaufzeit", 10648, "Number", pump, pump, 20),
            ("SDKarte_Logging_Intervall", 18234, "Time", None, "SDKarte", 60),
            ("SDKarte_Status_KarteVorhanden", 18227, "Boolean", None, None, 1),
            ("SDKarte_Status_KarteVoll", 18231, "Boolean", None, None, 0),
        ]
        for number in range(1, 8):
            root = f"Heizung_Heizkreis{number}"
            base = 13684 + 495 * (number - 1)
            specs.extend(
                (
                    (
                        root + "_Type",
                        base,
                        "Heizung_HeizkreisX_Type",
                        root,
                        None,
                        int(number == 1),
                    ),
                    (root + "_Nr", base + 1, "Number", root, None, number),
                    (root + "_System", base + 13, "Number", root, None, 0),
                )
            )
        definitions = tuple(
            catalogue.Definition(
                name,
                index,
                "preferences",
                kind,
                {
                    "type_chain": [kind],
                    "rpt_storage": "preferences",
                    "struct_ref": root,
                    "menu_refs": [{"menu": menu}] if menu else [],
                    **(
                        {"value_text": [{"id": "Frei"}, {"id": "Intern"}]}
                        if kind == "Heizung_HeizkreisX_Type"
                        else {}
                    ),
                },
            )
            for name, index, kind, root, menu, _ in specs
        )
        vendor = catalogue.Catalog(source.digest, definitions, source)
        hints = {
            name: parameters.ParameterObservation(index, raw, "read")
            for name, index, _, _, _, raw in specs
        }
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=profile.configuration_changeset,
            selector_hints=hints,
        )
        self.assertEqual(
            {
                name
                for fields in vendor.controller_reference_fields.values()
                for name in fields
            },
            {mask, actor},
        )
        self.assertTrue(
            {mask, actor}
            <= dict(
                parameters.reference_selector_layout(
                    (), vendor, hints, profile=profile, include_preferences=False
                )
            ).keys()
        )
        self.assertEqual(
            snapshot.native_function_targets(vendor, mask, 1),
            ("Heizung_Heizkreis1",),
        )
        for field, raw in (
            ("Heizung_Heizkreis1_System", 1),
            ("Heizung_Heizkreis1_Nr", 2),
            ("Heizung_Heizkreis1_Type", 0),
        ):
            changed = replace(
                snapshot,
                selector_hints={
                    **hints,
                    field: replace(hints[field], value=raw),
                },
            )
            self.assertEqual(changed.native_function_targets(vendor, mask, 1), ())
        self.assertEqual(
            replace(
                snapshot, cached_selectors=frozenset({mask})
            ).native_function_targets(vendor, mask, 1),
            (),
        )
        rows = snapshot.native_readable_controller_settings(vendor)
        self.assertEqual(
            rows[drying + "_dtAnstiegszeit"]["applicability"], "applicable"
        )
        self.assertEqual(rows[pump + "_Nachlaufzeit"]["applicability"], "inactive")
        self.assertEqual(
            rows["SDKarte_Logging_Intervall"]["applicability"], "applicable"
        )
        self.assertFalse({actor, mask} & rows.keys())
        for field, raw in (
            ("SDKarte_Status_KarteVorhanden", 0),
            ("SDKarte_Status_KarteVoll", 1),
        ):
            changed = replace(
                snapshot,
                selector_hints={
                    **hints,
                    field: replace(hints[field], value=raw),
                },
            )
            self.assertEqual(
                changed.native_readable_controller_settings(vendor)[
                    "SDKarte_Logging_Intervall"
                ]["applicability"],
                "inactive",
            )

    def test_preference_only_rotation_reuses_structural_split(self):
        profile = parameters.PROFILES[0]
        structural = [("structure", 1)]
        preferences = [(f"preference{n}", n + 100) for n in range(20)]
        hints = {"structure": parameters.ParameterObservation(1, 1, "read")}
        hints.update(
            {
                name: parameters.ParameterObservation(index, 1, "read")
                for name, index in preferences[:4]
            }
        )
        cached = frozenset(name for name, _ in preferences[:4])
        with patch.object(
            parameters,
            "pending_selector_batch",
            wraps=parameters.pending_selector_batch,
        ) as pending:
            batch, cursor = parameters.selector_read_turn(
                structural,
                [*structural, *preferences],
                None,
                hints,
                cached,
                {},
                profile,
                0,
            )
        self.assertEqual(pending.call_count, 1)
        self.assertEqual(list(batch.items()), [*structural, *preferences[4:19]])
        self.assertEqual(cursor, 0)
        # An unfinished structural word has priority, but does not waste the
        # remaining capacity on already admitted pending preferences.
        first, cursor = parameters.selector_read_turn(
            structural,
            [*structural, *preferences],
            None,
            {name: row for name, row in hints.items() if name != "structure"},
            cached,
            {},
            profile,
            0,
        )
        self.assertEqual(list(first.items()), [*structural, *preferences[4:19]])
        self.assertEqual(cursor, 0)
        # A full structural cohort cannot be displaced by preferences.
        full = [(f"structural{n}", n + 1) for n in range(20)]
        first, cursor = parameters.selector_read_turn(
            full, [*full, *preferences], None, {}, frozenset(), {}, profile, 0
        )
        self.assertEqual(list(first.items()), full[:16])
        self.assertEqual(cursor, 0)

    def test_native_global_solar_preferences_independent_of_active_equipment(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        loading = "Solar_Grundeinstellungen_Ladelogik"
        holiday = "Solar_Urlaubsfunktion"
        expert = "Solar_Experte"
        diagnostic = "Solar_Funktionskontrolle"
        specs = (
            ("Solar_SystemId", 3416, "Number", None),
            ("Solar_Beladungstyp", 3417, "Number", loading),
            ("Solar_Pendelpause", 3418, "Number", loading),
            ("Solar_OPausendrehzahl", 3420, "Boolean", loading),
            ("Solar_Pausendrehzahl", 3421, "Number", loading),
            ("Solar_OPumpenverzoegerung", 3422, "Boolean", loading),
            ("Solar_Pumpenverzoegerung", 3423, "Number", loading),
            ("Solar_OSpreizladung", 3424, "Boolean", loading),
            ("Solar_Spreizladung_dTDifferenz", 3425, "Number", loading),
            ("Solar_ParallelbeladungMoeglich", 3439, "Boolean", None),
            ("Solar_OVorlaufSensor", 3428, "Boolean", expert),
            ("Solar_ORuecklaufSensor", 3433, "Boolean", expert),
            ("Solar_Losreissimpuls", 3438, "Boolean", expert),
            (diagnostic + "_dTZuHoch_Basis_Aktiviert", 6405, "Boolean", diagnostic),
            (diagnostic + "_Echtzeituhr_Basis_Aktiviert", 6491, "Boolean", diagnostic),
            (holiday + "_Kuehlung", 6329, "Number", holiday),
            (holiday + "_Kollektorkuehlung_TKolMax", 6330, "Number", holiday),
            (holiday + "_Vorrang2", 6334, "Number", holiday),
            (holiday + "_Speicherkuehlung_Aktiviert", 6338, "Boolean", holiday),
            (holiday + "_Speicherkuehlung_dTEin", 6339, "Number", holiday),
            *(
                (holiday + f"_TSp{slot}Max", 6345 + 3 * (slot - 1), "Number", holiday)
                for slot in range(1, 5)
            ),
            (holiday + "_Ueberwaermeabfuhr_Aktiviert", 6360, "Boolean", holiday),
            (holiday + "_Ueberwaermeabfuhr_TEin", 6373, "Number", holiday),
            (holiday + "_Ueberwaermeabfuhr_TAus", 6376, "Number", holiday),
        )
        definitions = tuple(
            catalog.Definition(
                name,
                index,
                "preferences",
                kind,
                {
                    "type_chain": [kind],
                    "rpt_storage": "preferences",
                    "struct_ref": (
                        name.removesuffix("_Aktiviert")
                        if menu == diagnostic
                        else holiday
                        if menu == holiday
                        else "Solar"
                    ),
                    "menu_refs": [{"menu": menu}] if menu else [],
                },
            )
            for name, index, kind, menu in specs
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        indices = {name: index for name, index, _, _ in specs}
        profile = replace(parameters.PROFILES[0], settings=())
        current = {
            "Solar_SystemId": 10201,
            "Solar_Beladungstyp": 0,
            "Solar_OPausendrehzahl": 1,
            "Solar_OPumpenverzoegerung": 1,
            "Solar_OSpreizladung": 1,
            "Solar_ParallelbeladungMoeglich": 1,
            holiday + "_Kuehlung": 2,
            holiday + "_Speicherkuehlung_Aktiviert": 1,
            holiday + "_Ueberwaermeabfuhr_Aktiviert": 1,
        }

        def snapshot(values):
            return parameters.RelayDiscovery(
                profile,
                {},
                {},
                controller=controller,
                changeset=0x2734DABC,
                selector_hints={
                    name: parameters.ParameterObservation(indices[name], value, "read")
                    for name, value in values.items()
                },
            )

        def applicability(state, name):
            return state.native_preference_applicability(
                vendor, vendor.by_name[name], ()
            )

        state = snapshot(current)
        planned = replace(
            state,
            selector_plan=parameters.selector_read_plan(
                (), vendor, state.selector_hints, profile=profile
            ),
        )
        with patch.object(
            parameters.RelayDiscovery,
            "native_readable_preferences",
            wraps=planned.native_readable_preferences,
        ) as project:
            first = planned.native_readable_controller_settings(vendor)
            self.assertTrue(first)
            expected = planned.native_readable_controller_settings(vendor)
            self.assertEqual(first, expected)
            first.clear()
            self.assertEqual(
                planned.native_readable_controller_settings(vendor), expected
            )
            project.assert_called_once()
        changed = replace(
            planned,
            selector_hints={
                **planned.selector_hints,
                "Solar_OPausendrehzahl": parameters.ParameterObservation(
                    indices["Solar_OPausendrehzahl"], 0, "read"
                ),
            },
        )
        self.assertEqual(
            changed.native_readable_controller_settings(vendor)["Solar_Pausendrehzahl"][
                "applicability"
            ],
            "inactive",
        )
        reviewed = [
            name
            for name, _, _, menu in specs
            if menu and name not in (holiday + "_TSp3Max", holiday + "_TSp4Max")
        ]
        for name in reviewed:
            with self.subTest(name=name):
                self.assertEqual(applicability(state, name), "applicable")
        for selector, value, target in (
            ("Solar_Beladungstyp", 1, "Solar_Pendelpause"),
            ("Solar_OPausendrehzahl", 0, "Solar_Pausendrehzahl"),
            ("Solar_OPumpenverzoegerung", 0, "Solar_Pumpenverzoegerung"),
            ("Solar_ParallelbeladungMoeglich", 0, "Solar_OSpreizladung"),
            ("Solar_OSpreizladung", 0, "Solar_Spreizladung_dTDifferenz"),
            (holiday + "_Kuehlung", 1, holiday + "_Kollektorkuehlung_TKolMax"),
            (
                holiday + "_Speicherkuehlung_Aktiviert",
                0,
                holiday + "_Speicherkuehlung_dTEin",
            ),
            (
                holiday + "_Ueberwaermeabfuhr_Aktiviert",
                0,
                holiday + "_Ueberwaermeabfuhr_TEin",
            ),
            (
                holiday + "_Ueberwaermeabfuhr_Aktiviert",
                0,
                holiday + "_Ueberwaermeabfuhr_TAus",
            ),
            ("Solar_SystemId", 1, "Solar_Losreissimpuls"),
            ("Solar_SystemId", 10101, holiday + "_Vorrang2"),
            ("Solar_SystemId", 10101, holiday + "_TSp2Max"),
        ):
            with self.subTest(selector=selector, target=target):
                self.assertEqual(
                    applicability(snapshot({**current, selector: value}), target),
                    "inactive",
                )
                self.assertEqual(
                    applicability(
                        snapshot({k: v for k, v in current.items() if k != selector}),
                        target,
                    ),
                    "not_confirmed",
                )
        for slot in range(1, 5):
            target = holiday + f"_TSp{slot}Max"
            flag = holiday + "_Speicherkuehlung_Aktiviert"
            for system in (10101, 10201, 10301, 10401):
                for raw in (0, 1, 9, None):
                    values = {**current, "Solar_SystemId": system}
                    if raw is None:
                        values.pop(flag)
                    else:
                        values[flag] = raw
                    expected = (
                        "inactive"
                        if slot > (system // 100) % 100 or raw == 0
                        else "applicable"
                        if raw == 1
                        else "not_confirmed"
                    )
                    with self.subTest(slot=slot, system=system, raw=raw):
                        self.assertEqual(
                            applicability(snapshot(values), target), expected
                        )
        for selector, invalid, target in (
            ("Solar_SystemId", 99999, "Solar_Pendelpause"),
            ("Solar_Beladungstyp", 9, "Solar_Pendelpause"),
            ("Solar_OPausendrehzahl", 9, "Solar_Pausendrehzahl"),
        ):
            self.assertEqual(
                applicability(snapshot({**current, selector: invalid}), target),
                "not_confirmed",
            )
        cached = replace(state, cached_selectors=frozenset({"Solar_OPausendrehzahl"}))
        self.assertEqual(applicability(cached, "Solar_Pausendrehzahl"), "not_confirmed")
        wrong = replace(
            state,
            selector_hints={
                **state.selector_hints,
                "Solar_OPausendrehzahl": parameters.ParameterObservation(
                    999, 1, "read"
                ),
            },
        )
        self.assertEqual(applicability(wrong, "Solar_Pausendrehzahl"), "not_confirmed")
        self.assertEqual(
            applicability(
                snapshot({**current, "Solar_SystemId": 1}),
                diagnostic + "_Echtzeituhr_Basis_Aktiviert",
            ),
            "applicable",
        )
        self.assertNotIn("Solar_Kol1_Sensor1_Nr", state.selector_hints)
        self.assertNotIn("Solar_Relais1_Nr", state.selector_hints)

    def test_direct_output_preferences_without_actor_proxy_menu(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalog.source_for(0x7112, 0x2734DABC)
        profile = parameters.PROFILES[0]
        definitions = []
        expected = {}
        for role, index, group, port in profile.native_output_registry().values():
            if group is None or port is None or not role.endswith("_AktorFunktion"):
                continue
            root = role.removesuffix("_AktorFunktion")
            kind = root.split("_", 1)[0]
            analog = kind == "Ausgang"
            offsets = (
                {
                    "Signal": 2,
                    "Profil": 3,
                    "ODrehzahl": 4,
                    "MinDrehzahl": 5,
                    "MaxDrehzahl": 6,
                    "OAdapter": 8,
                    "OInvertiert": 9,
                    "OBlockierschutz": 11,
                }
                if analog
                else {
                    "ODrehzahl": 2,
                    "MinDrehzahl": 3,
                    "MaxDrehzahl": 4,
                    "OAdapter": 8,
                    "OInvertiert": 9,
                    "OBlockierschutz": 10,
                }
            )
            for suffix, offset in {"AktorFunktion": 0, **offsets}.items():
                name = root + "_" + suffix
                storage = "volatile" if offset == 0 else "preferences"
                definition = catalog.Definition(
                    name,
                    index + offset,
                    storage,
                    "Vt" + name,
                    {
                        "struct_ref": root,
                        "rpt_storage": storage,
                        "force_use": "true",
                        "type_chain": [f"{kind}_Vt{{0}}_{suffix}"],
                    },
                )
                definitions.append(definition)
                if offset and (analog or suffix != "ODrehzahl"):
                    expected.setdefault(group, {})[name] = (definition, port, False)
        vendor = catalog.Catalog(source.digest, tuple(definitions), source)
        self.assertEqual(len(expected), 3)
        self.assertEqual(sum(map(len, expected.values())), 91)
        self.assertEqual(
            parameters.native_hardware_preference_layout(profile, vendor), expected
        )
        self.assertEqual(
            parameters.native_hardware_preference_layout(
                profile, vendor, {"controller"}
            ),
            {"controller": expected["controller"]},
        )
        self.assertFalse(vendor.menu_preference_fields)
        for group in expected.values():
            for name, (definition, _, _) in group.items():
                predicate = profile.native_installation_preference_conditions(
                    vendor, definition
                )
                self.assertIsNotNone(predicate, name)
                if name.endswith(("_MinDrehzahl", "_MaxDrehzahl", "_OAdapter")):
                    self.assertEqual(
                        predicate[0].name, name.rsplit("_", 1)[0] + "_ODrehzahl"
                    )
                else:
                    self.assertEqual(predicate, ())
        target = vendor.by_name["Relais_Regler_R1_MinDrehzahl"]
        for invalid in (
            replace(target, index=65000),
            replace(target, metadata={**target.metadata, "force_use": "false"}),
            replace(target, metadata={**target.metadata, "type_chain": ["Boolean"]}),
        ):
            altered = catalog.Catalog(
                source.digest,
                tuple(
                    invalid if row.name == target.name else row for row in definitions
                ),
                source,
            )
            self.assertNotIn(
                target.name,
                parameters.native_hardware_preference_layout(profile, altered)[
                    "controller"
                ],
            )

    def test_native_input_preferences_use_current_hardware_type_owner(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        field = "Sensor_Regler_S1_Type"
        inverted = "SensorSchalter_Regler_S1_Invertiert"
        menu = "EingaengeAusgaenge_Eingaenge_Regler_S1"
        defs = (
            catalog.Definition(
                field,
                227,
                "preferences",
                "SensorType",
                {
                    "type_chain": ["Sensor_Vt{0}_Type"],
                    "rpt_storage": "preferences",
                    "struct_ref": "Sensor_Regler_S1",
                    "menu_refs": [{"menu": menu}],
                    "value_text": [
                        {"id": label, "value": None}
                        for label in (
                            "kein",
                            "KTY",
                            "Pt500",
                            "Pt1000",
                            "BAS",
                            "RTA",
                            "Schalter",
                            "Impuls",
                            "FW7",
                        )
                    ],
                },
            ),
            catalog.Definition(
                inverted,
                763,
                "preferences",
                "Boolean",
                {
                    "type_chain": ["Boolean"],
                    "rpt_storage": "preferences",
                    "menu_refs": [{"menu": menu}],
                    "struct_ref": "SensorSchalter_Regler_S1",
                },
            ),
        )
        vendor = catalog.Catalog(source.digest, defs, source)
        layout = {
            field: ("controller/S1", 227, ("controller", "input/S1"), "SensorType", {})
        }
        profile = replace(
            parameters.PROFILES[0],
            settings=(),
            native_input_registry=lambda _: layout,
        )
        state = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            input_catalog_status="catalog_verified",
            input_catalog_digest=vendor.digest,
            input_layout=layout,
            input_roles={
                field: (parameters.ParameterObservation(227, 6, "read"), None)
            },
            selector_hints={inverted: parameters.ParameterObservation(763, 1, "read")},
        )

        def row(snapshot):
            return snapshot.native_readable_preferences(
                vendor, {inverted: defs[1]}, {}
            )[inverted]

        self.assertEqual(row(state)["applicability"], "applicable")
        self.assertEqual(row(state)["value"], True)
        self.assertEqual(row(state)["write_access"], "not_confirmed")
        for raw, expected in ((3, "inactive"), (7, "inactive"), (99, "not_confirmed")):
            snapshot = replace(
                state,
                input_roles={
                    field: (parameters.ParameterObservation(227, raw, "read"), None),
                },
            )
            self.assertEqual(row(snapshot)["applicability"], expected)
        for snapshot in (
            replace(state, cached_hardware=frozenset({("input", field)})),
            replace(state, input_catalog_digest="foreign"),
            replace(state, input_roles={}),
        ):
            self.assertEqual(row(snapshot)["applicability"], "not_confirmed")
        plan = dict(
            parameters.reference_selector_layout(
                (), vendor, {}, profile=profile, hardware_groups={"controller"}
            )
        )
        self.assertIn(inverted, plan)
        self.assertNotIn(field, plan)

    def test_native_hardware_predicate_uses_verified_registry_without_second_read(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        name, index = "Sensor_Regler_S1_Type", 41000
        definition = catalog.Definition(
            name,
            index,
            "persistent",
            "Number",
            {"type_chain": ["Number"], "rpt_storage": "persistent"},
        )
        vendor = catalog.Catalog(source.digest, (definition,), source)
        stamp = datetime.now(UTC)
        snapshot = parameters.RelayDiscovery(
            parameters.PROFILES[0],
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            input_catalog_status="catalog_verified",
            input_catalog_digest=vendor.digest,
            input_layout={
                name: ("controller/S1", index, ("controller", "input/S1"), "Number", {})
            },
            input_roles={
                name: (parameters.ParameterObservation(index, 1, "read"), stamp)
            },
        )
        expected = {name: index}
        self.assertEqual(snapshot.native_condition_values(vendor, expected), {name: 1})
        self.assertEqual(
            snapshot.native_condition_values(vendor, expected, after=stamp),
            {},
        )
        self.assertEqual(
            snapshot.native_condition_values(
                vendor, expected, after=stamp - timedelta(seconds=1)
            ),
            {name: 1},
        )
        for unavailable in (
            replace(snapshot, cached_hardware=frozenset({("input", name)})),
            replace(snapshot, input_catalog_digest="different"),
            replace(snapshot, input_catalog_status="unknown"),
            replace(
                snapshot,
                input_roles={
                    name: (parameters.ParameterObservation(index + 1, 1, "read"), stamp)
                },
            ),
        ):
            self.assertEqual(unavailable.native_condition_values(vendor, expected), {})
        conflict = replace(
            snapshot,
            selector_hints={name: parameters.ParameterObservation(index, 0, "read")},
            selector_observation_times={name: stamp},
        )
        self.assertEqual(conflict.native_condition_values(vendor, expected), {})
        newer = replace(
            conflict, selector_observation_times={name: stamp + timedelta(seconds=1)}
        )
        self.assertEqual(newer.native_condition_values(vendor, expected), {name: 0})

    def test_native_switch_reference_maps_verified_terminal_without_inventing_state(
        self,
    ):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        profile = parameters.PROFILES[0]
        module = next(group for group in profile.groups if group.key == "M1")
        field = "Sensor_Modul1_S3_Type"
        definition = catalog.Definition(
            field,
            956,
            "unspecified",
            "SensorType",
            {
                "type_chain": ["Sensor_Vt{0}_Type"],
                "rpt_storage": "preferences",
                "value_text": [
                    {"value": None, "id": label}
                    for label in (
                        "kein",
                        "KTY",
                        "Pt500",
                        "Pt1000",
                        "BAS",
                        "RTA",
                        "Schalter",
                        "Impuls",
                        "FW7",
                    )
                ],
            },
        )
        vendor = catalog.Catalog(source.digest, (definition,), source)
        switch = ("sensor_reference", "Anlage_Wf1_Aktiviert_SensorSchalter_Nr", 24)
        temp_name = "Anlage_Wf1_Sensor1_Nr"
        temp_definition = catalog.Definition(
            temp_name,
            41001,
            "unspecified",
            "SensorNr",
            {"type_chain": ["SensorNr"], "rpt_storage": "preferences"},
        )
        vendor = replace(vendor, definitions=(definition, temp_definition))
        temperature = ("sensor_reference", temp_name, 24)
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            input_catalog_status="catalog_verified",
            input_catalog_digest=vendor.digest,
            input_layout={
                field: (
                    "M1/S3",
                    956,
                    ("M1", "input/S3"),
                    "SensorType",
                    {6: "Schalter"},
                ),
                "Sensor_Modul1_S3_Wert_C": (
                    "M1/S3",
                    954,
                    ("M1", "input/S3"),
                    "TemperatureCelsiusSensor",
                    None,
                ),
            },
            input_roles={
                field: (
                    parameters.ParameterObservation(956, 6, "read"),
                    datetime.now(UTC),
                )
            },
        )
        key = controller.key_for_address(module.address)
        entities = {
            f"{key}/input/S3/temperature": {("module", "sensor.unrelated_temperature")},
            f"{key}/input/S3/resistance": {("module", "sensor.raw_resistance")},
        }

        def mapped(current):
            return parameters.native_reference_sources(
                (switch, temperature), current, vendor, entities
            )

        self.assertEqual(
            mapped(snapshot)[switch],
            {"source_slot": "M1/S3", "source_port": "input/S3"},
        )
        self.assertEqual(mapped(snapshot)[temperature], {"source_slot": "M1/S3"})
        # A profile without the exact BX Plus source contract retains native
        # reference identity but must not inherit physical switch/temperature rules.
        no_source_contract = replace(profile, native_sensor_sources=None)
        self.assertEqual(
            mapped(replace(snapshot, profile=no_source_contract)),
            {
                switch: {"source_slot": "M1/S3"},
                temperature: {"source_slot": "M1/S3"},
            },
        )
        for uncertain in (
            replace(snapshot, cached_hardware=frozenset({("input", field)})),
            replace(snapshot, input_catalog_digest=None),
            replace(snapshot, input_roles={}),
        ):
            self.assertEqual(mapped(uncertain)[switch], {"source_slot": "M1/S3"})
        for foreign in (
            replace(snapshot, input_catalog_digest=None),
            replace(snapshot, input_catalog_digest="foreign"),
        ):
            self.assertEqual(
                mapped(foreign),
                {
                    switch: {"source_slot": "M1/S3"},
                    temperature: {"source_slot": "M1/S3"},
                },
            )

    def test_typed_native_input_terminal_references_do_not_invent_measurements(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        profile = parameters.PROFILES[0]
        field = "Sensor_Regler_S13_Type"
        ref_specs = (
            ("Wmz1_Impulszaehler_Sensor1_Nr", 17379, "SensorVolumenstromImpulsNr", 7),
            (
                "Heizung_Heizkreis1_Fernzugriff_SensorBAS_Nr",
                14047,
                "SensorBetriebsartenschalterNr",
                4,
            ),
            (
                "Heizung_Heizkreis1_Fernzugriff_SensorFV_Nr",
                14051,
                "SensorFernverstellerNr",
                5,
            ),
            ("Anlage_Wf1_Aktiviert_SensorSchalter_Nr", 6568, "SensorSchalterNr", 6),
        )
        labels = (
            "kein",
            "KTY",
            "Pt500",
            "Pt1000",
            "BAS",
            "RTA",
            "Schalter",
            "Impuls",
            "FW7",
        )
        definition = catalog.Definition(
            field,
            431,
            "preferences",
            "SensorType",
            {
                "type_chain": ["Sensor_Vt{0}_Type"],
                "rpt_storage": "preferences",
                "value_text": [{"value": None, "id": label} for label in labels],
            },
        )
        definitions = (
            definition,
            *(
                catalog.Definition(
                    name,
                    index,
                    "preferences",
                    kind,
                    {
                        "type_chain": [kind],
                        "rpt_storage": "preferences",
                    },
                )
                for name, index, kind, _ in ref_specs
            ),
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        stamp = datetime.now(UTC)
        current = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            input_catalog_status="catalog_verified",
            input_catalog_digest=vendor.digest,
            input_layout={
                field: (
                    "controller/S13",
                    431,
                    ("controller", "input/S9"),
                    "SensorType",
                    dict(enumerate(labels)),
                ),
                "Sensor_Regler_S13_Wert_C": (
                    "controller/S13",
                    429,
                    ("controller", "input/S9"),
                    "TemperatureCelsiusSensor",
                    None,
                ),
                "SensorVolumenstrom_Regler_S13_Wert_LpH": (
                    "controller/S13",
                    582,
                    ("controller", "input/S9"),
                    "FlowSensorLiterPerHour",
                    None,
                ),
            },
        )
        references = tuple(
            ("sensor_reference", name, 13) for name, _, _, _ in ref_specs
        )
        key = controller.key_for_address(controller.address)
        entities = {
            f"{key}/input/S9/{measurement}": {
                ("controller", f"sensor.native_{measurement}")
            }
            for measurement in ("temperature", "flow", "resistance", "switch_state")
        }

        def mapped(snapshot):
            return parameters.native_reference_sources(
                references,
                snapshot,
                vendor,
                entities,
            )

        for raw in (*range(9), 99, None):
            state = replace(
                current,
                input_roles={
                    field: (parameters.ParameterObservation(431, raw, "read"), stamp)
                }
                if raw is not None
                else {},
            )
            for reference, (_, _, _, mode) in zip(references, ref_specs):
                expected = {"source_slot": "controller/S13"}
                if raw == mode:
                    expected["source_port"] = "input/S9"
                    if mode == 6:
                        expected.update(
                            {
                                "source_object": "controller",
                                "source_entity": "sensor.native_switch_state",
                            }
                        )
                self.assertEqual(mapped(state)[reference], expected)
        pulse = replace(
            current,
            input_roles={
                field: (parameters.ParameterObservation(431, 7, "read"), stamp)
            },
        )
        for uncertain in (
            replace(pulse, cached_hardware=frozenset({("input", field)})),
            replace(pulse, input_catalog_digest="foreign"),
            replace(
                pulse,
                input_roles={
                    field: (parameters.ParameterObservation(432, 7, "read"), stamp),
                },
            ),
        ):
            self.assertEqual(
                mapped(uncertain)[references[0]], {"source_slot": "controller/S13"}
            )
        # The common mode enum cannot create a pulse-capable terminal on S1.
        unsupported_field = "Sensor_Regler_S1_Type"
        unsupported = replace(definition, name=unsupported_field, index=227)
        unsupported_catalog = replace(
            vendor, definitions=(unsupported, *definitions[1:])
        )
        self.assertEqual(
            profile.native_sensor_sources(
                ((references[0][1], 1),),
                unsupported_catalog,
                {
                    unsupported_field: (
                        "controller/S1",
                        227,
                        ("controller", "input/S1"),
                        "SensorType",
                        dict(enumerate(labels)),
                    )
                },
                lambda expected: {unsupported_field: 7},
            )[(references[0][1], 1)],
            ("controller/S1", None, None),
        )

    def test_read_only_pressure_proxy_uses_selected_stored_child_not_parent(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        root = "Solar_Wf1"
        name = root + "_Druckueberwachung_Ueberdruck_pEin"
        parent = catalog.Definition(
            name,
            4501,
            "abstract",
            "PressureProxy",
            {
                "type_chain": ["PressureProxy"],
                "rpt_storage": "abstract",
                "menu_refs": [{"menu": root + "_Druckueberwachung"}],
                "selector_ref": "PressureSelector",
                "compound_child_read_candidate": True,
                "struct_ref": root + "_Druckueberwachung_Ueberdruck",
            },
            "non_value_definition",
        )
        unit = catalog.Definition(
            "PressureSelector",
            62,
            "unspecified",
            "VtPressureSelector",
            {
                "type_chain": ["VtPressureSelector"],
                "rpt_storage": "preferences",
                "value_text": [
                    {"value": None, "label": "bar"},
                    {"value": None, "label": "psi"},
                ],
            },
        )

        def child(suffix, index, factor, display):
            return catalog.Definition(
                name + "_" + suffix,
                index,
                "unspecified",
                "Number",
                {
                    "type_chain": ["Pressure" + suffix, "Number"],
                    "rpt_storage": "preferences",
                    "compound_ref": name,
                    "struct_ref": parent.metadata["struct_ref"],
                    "storeFactor": factor,
                    "displayFactor": display,
                    "unit": suffix.lower(),
                },
            )

        bar = child("Bar", 4502, "0.01", "0.1")
        psi = child("Psi", 4503, "0.1", "1")
        vendor = catalog.Catalog(source.digest, (parent, unit, bar, psi), source)
        profile = replace(
            parameters.PROFILES[0],
            additional_function_inventory=lambda catalog, observed: {
                root: {"status": "configured", "family": "solar_optional"}
            },
        )
        hints = {
            name: parameters.ParameterObservation(4501, 999, "read"),
            unit.name: parameters.ParameterObservation(62, 0, "read"),
            bar.name: parameters.ParameterObservation(4502, 123, "read"),
            psi.name: parameters.ParameterObservation(4503, 234, "read"),
        }
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            selector_hints=hints,
        )
        plan = dict(
            parameters.reference_selector_layout((), vendor, hints, profile=profile)
        )
        self.assertEqual(plan[unit.name], 62)
        self.assertEqual(plan[bar.name], 4502)
        self.assertNotIn(psi.name, plan)
        self.assertNotIn(name, plan)
        fields = {name: parent}
        row = snapshot.native_readable_preferences(vendor, fields, {})[name]
        self.assertEqual(row["value"], 1.23)
        self.assertEqual(row["source_parameter"], bar.name)
        self.assertEqual(row["write_access"], "not_confirmed")
        changed = {unit.name: parameters.ParameterObservation(62, 1, "read")}
        cached = parameters.invalidate_native_function_context(
            vendor, hints, changed, frozenset(), profile=profile
        )
        self.assertTrue({bar.name, psi.name} <= cached)
        switched = replace(
            snapshot, selector_hints={**hints, **changed}, cached_selectors=cached
        )
        self.assertEqual(
            switched.native_readable_preferences(vendor, fields, {})[name]["quality"],
            "cached",
        )
        renewed = replace(switched, cached_selectors=frozenset())
        self.assertEqual(
            renewed.native_readable_preferences(vendor, fields, {})[name]["value"],
            23.4,
        )
        unknown = replace(snapshot, selector_hints={name: hints[name]})
        row = unknown.native_readable_preferences(vendor, fields, {})[name]
        self.assertIsNone(row["value"])
        self.assertIsNone(row["raw"])
        self.assertIsNone(row["unit"])
        refused = replace(
            snapshot,
            selector_hints={
                **hints,
                bar.name: parameters.ParameterObservation(4502, None, "read_refused"),
            },
        )
        self.assertEqual(
            refused.native_readable_preferences(vendor, fields, {})[name]["quality"],
            "read_refused",
        )

    def test_unbound_read_predicate_is_independent_of_editor_codec(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        option = config.Dependency("NativeOption", 41000, (1,))
        setting = config.Setting(
            "NativeProperty",
            41001,
            "Property",
            "number",
            True,
            limits=("0", "10", "1", "1"),
            dependencies=(option,),
        )
        profile = replace(parameters.PROFILES[0], settings=(setting,), weekly_owners=())
        definition = catalog.Definition(
            setting.name,
            setting.index,
            "persistent",
            "UnsupportedEditor",
            {
                "type_chain": ["UnsupportedEditor", "Number"],
                "rpt_storage": "persistent",
                "menu_refs": [{"menu": "Grundeinstellungen"}],
            },
        )
        condition = catalog.Definition(
            option.name,
            option.index,
            "persistent",
            "Boolean",
            {"type_chain": ["Boolean"], "rpt_storage": "persistent"},
        )
        vendor = catalog.Catalog(source.digest, (definition, condition), source)
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            selector_hints={
                option.name: parameters.ParameterObservation(option.index, 1, "read"),
                setting.name: parameters.ParameterObservation(setting.index, 4, "read"),
            },
        )
        # Deliberately omit the editor binding; the reviewed static predicate
        # still has positive exact-index native evidence.
        rows = snapshot.native_readable_preferences(
            vendor, {definition.name: definition}, {}
        )
        self.assertEqual(rows[definition.name]["applicability"], "applicable")
        self.assertEqual(rows[definition.name]["value"], 4)
        self.assertEqual(rows[definition.name]["write_access"], "not_confirmed")
        inactive = replace(
            snapshot,
            selector_hints={
                **snapshot.selector_hints,
                option.name: parameters.ParameterObservation(option.index, 0, "read"),
            },
        )
        self.assertEqual(
            inactive.native_preference_applicability(vendor, definition, ()),
            "inactive",
        )
        self.assertEqual(
            replace(
                snapshot, cached_selectors=frozenset({option.name})
            ).native_preference_applicability(vendor, definition, ()),
            "not_confirmed",
        )

    def test_read_only_function_selection_does_not_require_editor_mirrors(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        root = "Heizung_Wf1"
        selection = config.FunctionSelection(root + "_FeststoffkesselMaske", 11286)
        setting = config.Setting(
            root + "_Test",
            41000,
            "Test",
            "switch",
            True,
            installed_by=config.Dependency(root + "_Type", 11266, (2,)),
            dependencies=(
                config.Dependency(root + "_OFeststoffkesselAus", 11285, (1,)),
                selection,
            ),
            compound_mirrors=(("Mirror", 41001, "Mirror_C", 41002),),
        )
        profile = replace(parameters.PROFILES[0], settings=(setting,), weekly_owners=())
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        values = dict.fromkeys(setting.expected, 0)
        values.update(
            {
                root + "_Type": 2,
                root + "_OFeststoffkesselAus": 1,
                selection.name: 1,
                "Anlage_Wf4_Type": 6,
                "Anlage_Wf4_Nr": 1,
            }
        )
        vendor = catalog.Catalog(
            source.digest,
            tuple(
                catalog.Definition(
                    name,
                    index,
                    "unspecified",
                    "Number",
                    {
                        "type_chain": ["Number"],
                        "rpt_storage": "preferences",
                        **(
                            {
                                "type_chain": ["Heizung_WfX_Type"],
                                "value_text": [
                                    {"id": "Frei"},
                                    {"id": "ThDesinfektion"},
                                    {"id": "ThBwErwaermung"},
                                ],
                            }
                            if name == root + "_Type"
                            else {}
                        ),
                    },
                )
                for name, index in setting.expected.items()
            ),
            source,
        )
        hints = {
            name: parameters.ParameterObservation(index, values[name], "read")
            for name, index in setting.expected.items()
            if name not in ("Mirror", "Mirror_C", setting.name)
        }
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            selector_hints=hints,
        )
        self.assertFalse(setting.accepts(values | {"Mirror_C": 1}))
        self.assertEqual(
            snapshot.native_function_targets(vendor, selection.name, 1),
            ("Anlage_Wf4",),
        )
        for flag in (0, None):
            with self.subTest(suppression=flag):
                changed = replace(
                    snapshot,
                    selector_hints={
                        **hints,
                        root + "_OFeststoffkesselAus": parameters.ParameterObservation(
                            11285, flag, "read" if flag is not None else "read_refused"
                        ),
                    },
                )
                self.assertEqual(
                    changed.native_function_targets(vendor, selection.name, 1), ()
                )
        planned = dict(
            parameters.reference_selector_layout(
                (), vendor, hints, profile=profile, include_preferences=False
            )
        )
        self.assertIn("Anlage_Wf4_Nr", planned)
        self.assertNotIn("Mirror", planned)
        self.assertNotIn("Mirror_C", planned)
        self.assertEqual(
            replace(
                snapshot, cached_selectors=frozenset({"Anlage_Wf4_Nr"})
            ).native_function_targets(vendor, selection.name, 1),
            (),
        )

    def test_reference_relay_is_independent_of_editable_setting(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        root = "Anlage_Wf1"
        name = root + "_Bezugsrelais1_Nr"
        words = {
            root + "_Relais1_Nr": (6592, 2),
            root + "_Relais1_Funktion": (6593, 275),
            "Aktor2_Funktion": (2665, 275),
            "Aktor2_RelaisNr": (2666, 2),
            "Aktor2_AusgangNr": (2667, 0),
            name: (6616, 257),
        }
        definitions = tuple(
            catalog.Definition(
                field,
                index,
                "unspecified",
                "Number",
                {"type_chain": ["Number"], "rpt_storage": "preferences"},
            )
            for field, (index, _) in words.items()
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        hints = {
            field: parameters.ParameterObservation(index, raw, "read")
            for field, (index, raw) in words.items()
        }
        snapshot = parameters.RelayDiscovery(
            parameters.PROFILES[0],
            {},
            {},
            controller=config.DeviceIdentity(0, 0x7112, "Controller", "gateway"),
            changeset=0x2734DABC,
            selector_hints=hints,
            output_roles={
                "controller/R1": (
                    parameters.ParameterObservation(1971, 2, "read"),
                    None,
                ),
                "controller/R2": (
                    parameters.ParameterObservation(1985, 275, "read"),
                    None,
                ),
            },
        )
        functions = {root: {"status": "configured", "type_value": 1}}
        relation = ("output_reference", name, 257)
        stored = {root: {relation}}
        self.assertEqual(snapshot.configuration, {})
        self.assertEqual(
            snapshot.native_verified_references(vendor, functions, stored),
            {root: {relation}},
        )
        for invalid in (
            replace(snapshot, cached_selectors=frozenset({name})),
            replace(snapshot, cached_selectors=frozenset({"Aktor2_Funktion"})),
            replace(snapshot, cached_hardware=frozenset({("output", "controller/R1")})),
            replace(
                snapshot,
                output_roles={
                    **snapshot.output_roles,
                    "controller/R1": (
                        parameters.ParameterObservation(1971, 0, "read"),
                        None,
                    ),
                },
            ),
            replace(
                snapshot,
                selector_hints={
                    **hints,
                    name: parameters.ParameterObservation(6616, 258, "read"),
                },
            ),
        ):
            self.assertEqual(
                invalid.native_verified_references(vendor, functions, stored), {}
            )
        self.assertEqual(
            snapshot.native_verified_references(
                vendor, {root: {"status": "configured", "type_value": 6}}, stored
            ),
            {},
        )

    def test_reference_relay_sibling_does_not_hide_verified_target(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        root = "Anlage_Wf1"
        prefix = root + "_Funktionsblock_"
        first, second = (prefix + f"Bezugsrelais{n}_Nr" for n in (1, 2))
        words = {
            root + "_Relais1_Nr": (6592, 2),
            root + "_Relais1_Funktion": (6593, 275),
            "Aktor2_Funktion": (2665, 275),
            "Aktor2_RelaisNr": (2666, 2),
            "Aktor2_AusgangNr": (2667, 0),
            prefix + "OBezugsrelais": (6735, 1),
            first: (6737, 257),
            second: (6738, 271),
            **{prefix + f"Bezugsrelais{n}_Nr": (6736 + n, 0) for n in range(3, 6)},
        }
        vendor = catalog.Catalog(
            source.digest,
            tuple(
                catalog.Definition(
                    name,
                    index,
                    "unspecified",
                    "Number",
                    {"type_chain": ["Number"], "rpt_storage": "preferences"},
                )
                for name, (index, _) in words.items()
            ),
            source,
        )

        def observation(index, value):
            return parameters.ParameterObservation(index, value, "read")

        hints = {
            name: observation(index, value) for name, (index, value) in words.items()
        }
        snapshot = parameters.RelayDiscovery(
            parameters.PROFILES[0],
            {},
            {},
            controller=config.DeviceIdentity(0, 0x7112, "Controller", "gateway"),
            changeset=0x2734DABC,
            selector_hints=hints,
            output_roles={
                "controller/R1": (observation(1971, 2), None),
                "controller/R2": (observation(1985, 275), None),
            },
        )
        functions = {root: {"status": "configured", "type_value": 9}}
        local = ("output_reference", first, 257)
        remote = ("output_reference", second, 271)
        stored = {root: {local, remote}}
        self.assertEqual(
            snapshot.native_verified_references(vendor, functions, stored),
            {root: {local}},
        )
        # Independent controls retain the original all-target actor check.
        references = tuple(
            (prefix + f"Bezugsrelais{n}_Nr", 6736 + n) for n in range(1, 6)
        )
        self.assertEqual(
            snapshot.native_actor_outputs(
                vendor, root + "_Relais1_Nr", 2, references=references
            ),
            (),
        )
        supported = replace(
            snapshot,
            output_roles={
                **snapshot.output_roles,
                "M1/R1": (observation(2167, 2), None),
            },
            module_flags={
                "M1": {
                    "Modul1_Aktiviert": observation(191, 1),
                    "Modul1_Vorhanden": observation(193, 1),
                }
            },
        )
        self.assertEqual(
            supported.native_verified_references(vendor, functions, stored),
            stored,
        )
        for invalid in (
            replace(snapshot, cached_selectors=frozenset({second})),
            replace(
                snapshot,
                selector_hints={**hints, second: observation(6738, 1)},
            ),
            replace(
                snapshot,
                selector_hints={**hints, second: observation(6738, 258)},
            ),
            replace(
                snapshot,
                selector_hints={**hints, second: observation(6738, 768)},
            ),
        ):
            self.assertEqual(
                invalid.native_verified_references(vendor, functions, stored), {}
            )

    def test_reviewed_arrangement_output_roles_follow_exact_option(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        controller = parameters_configuration.DeviceIdentity(
            0, 0x7112, "Controller", "gateway"
        )
        profile = parameters.PROFILES[0]
        for slot in (1, 16):
            root = f"Anlage_Wf{slot}"
            offset = 251 * (slot - 1)
            flag = root + "_Feststoffkessel_OMischer"
            for kind, relay in (
                (1, 1),
                (2, 1),
                (2, 2),
                (3, 1),
                (5, 1),
                (6, 1),
                (6, 2),
                (6, 3),
                (8, 1),
                (9, 1),
                (11, 1),
                (11, 2),
            ):
                with self.subTest(slot=slot, kind=kind, relay=relay):
                    name = root + f"_Relais{relay}_Nr"
                    index = 6592 + offset + 8 * (relay - 1)
                    words = {
                        name: (index, 1),
                        name.removesuffix("_Nr") + "_Funktion": (index + 1, 2),
                        "Aktor1_Funktion": (2660, 2),
                        "Aktor1_RelaisNr": (2661, 1),
                        "Aktor1_AusgangNr": (2662, 0),
                        flag: (6685 + offset, 1),
                    }
                    vendor = catalogue.Catalog(
                        source.digest,
                        tuple(
                            catalogue.Definition(
                                field,
                                position,
                                "unspecified",
                                "Number",
                                {
                                    "type_chain": ["Number"],
                                    "rpt_storage": "preferences",
                                },
                            )
                            for field, (position, _) in words.items()
                        ),
                        source,
                    )
                    hints = {
                        field: parameters.ParameterObservation(position, value, "read")
                        for field, (position, value) in words.items()
                    }
                    snapshot = parameters.RelayDiscovery(
                        profile,
                        {},
                        {},
                        controller=controller,
                        changeset=0x2734DABC,
                        selector_hints=hints,
                        output_roles={
                            "controller/R1": (
                                parameters.ParameterObservation(1971, 2, "read"),
                                None,
                            )
                        },
                    )
                    fn = {root: {"status": "configured", "type_value": kind}}
                    stored = {root: {("actor_reference", name, 1)}}
                    self.assertIs(
                        snapshot.native_sensor_role_applicability(
                            vendor, root, fn[root], name
                        ),
                        True,
                    )
                    self.assertEqual(
                        snapshot.native_verified_references(vendor, fn, stored),
                        {root: {("relay_assignment", name, 1)}},
                    )
                    if kind == 6 and relay > 1:
                        for disabled in (
                            replace(snapshot, cached_selectors=frozenset({flag})),
                            replace(
                                snapshot,
                                selector_hints={
                                    **hints,
                                    flag: parameters.ParameterObservation(
                                        6685 + offset, 0, "read"
                                    ),
                                },
                            ),
                        ):
                            self.assertEqual(
                                disabled.native_verified_references(vendor, fn, stored),
                                {},
                            )

    def test_native_shared_demand_actor_requires_matching_physical_ordinal(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        root = "Heizung_RelaisAnforderung1"
        name = root + "_ARelais1_Nr"
        physical = root + "_Relais1_Nr"
        words = {
            name: (10737, 1),
            root + "_ARelais1_Funktion": (10738, 2),
            physical: (10735, 1),
            root + "_ORelais1": (10734, 1),
            "Aktor1_Funktion": (2660, 2),
            "Aktor1_RelaisNr": (2661, 1),
            "Aktor1_AusgangNr": (2662, 0),
        }
        vendor = catalogue.Catalog(
            source.digest,
            tuple(
                catalogue.Definition(
                    field,
                    index,
                    "unspecified",
                    "Number",
                    {"type_chain": ["Number"], "rpt_storage": "preferences"},
                )
                for field, (index, _) in words.items()
            ),
            source,
        )
        hints = {
            field: parameters.ParameterObservation(index, raw, "read")
            for field, (index, raw) in words.items()
        }
        snapshot = parameters.RelayDiscovery(
            parameters.PROFILES[0],
            {},
            {},
            controller=parameters_configuration.DeviceIdentity(
                0, 0x7112, "Controller", "gateway"
            ),
            changeset=0x2734DABC,
            selector_hints=hints,
            output_roles={
                "controller/R1": (
                    parameters.ParameterObservation(1971, 2, "read"),
                    None,
                )
            },
        )
        functions = {root: {"status": "configured", "type_value": 1}}
        stored = {root: {("actor_reference", name, 1)}}
        self.assertEqual(
            snapshot.native_verified_references(vendor, functions, stored),
            {root: {("relay_assignment", name, 1)}},
        )
        for invalid in (
            replace(snapshot, cached_selectors=frozenset({physical})),
            replace(
                snapshot,
                selector_hints={
                    **hints,
                    physical: parameters.ParameterObservation(10735, 2, "read"),
                },
            ),
            replace(
                snapshot,
                selector_hints={
                    key: row for key, row in hints.items() if key != physical
                },
            ),
        ):
            self.assertEqual(
                invalid.native_verified_references(vendor, functions, stored), {}
            )

    def test_heating_mixer_roles_require_current_distinct_actor_pair(self):
        catalogue = importlib.import_module(f"{PACKAGE}.catalog")
        source = catalogue.source_for(0x7112, 0x2734DABC)
        root = "Heizung_Heizkreis1"
        words = {
            root + "_System": (13697, 0),
            root + "_Relais1_Nr": (13764, 1),
            root + "_Relais2_Nr": (13772, 2),
            root + "_Relais3_Nr": (13780, 3),
        }
        vendor = catalogue.Catalog(
            source.digest,
            tuple(
                catalogue.Definition(
                    field,
                    index,
                    "unspecified",
                    "Number",
                    {"type_chain": ["Number"], "rpt_storage": "preferences"},
                )
                for field, (index, _) in words.items()
            ),
            source,
        )
        hints = {
            field: parameters.ParameterObservation(index, raw, "read")
            for field, (index, raw) in words.items()
        }
        snapshot = parameters.RelayDiscovery(
            parameters.PROFILES[0],
            {},
            {},
            controller=parameters_configuration.DeviceIdentity(
                0, 0x7112, "Controller", "gateway"
            ),
            changeset=0x2734DABC,
            selector_hints=hints,
        )
        function = {"status": "configured", "type_value": 1}
        for field, index in (
            (root + "_Relais2_Nr", 13772),
            (root + "_Relais3_Nr", 13780),
        ):
            self.assertIs(
                snapshot.native_sensor_role_applicability(
                    vendor, root, function, field
                ),
                True,
            )
            for changed in (0, 1):
                invalid = replace(
                    snapshot,
                    selector_hints={
                        **hints,
                        field: parameters.ParameterObservation(index, changed, "read"),
                    },
                )
                self.assertIs(
                    invalid.native_sensor_role_applicability(
                        vendor, root, function, field
                    ),
                    False,
                )
            cached = replace(snapshot, cached_selectors=frozenset({field}))
            self.assertIsNone(
                cached.native_sensor_role_applicability(vendor, root, function, field)
            )

    def test_optional_heating_actor_requires_current_enable_flag(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        root = "Heizung_Wf1"
        name = root + "_Relais2_Nr"
        for kind, suffix, index in (
            (2, "ThBwErwaermung_OLadepumpe", 11375),
            (3, "BwVorerwaermung_OVentil", 11388),
        ):
            with self.subTest(kind=kind):
                flag = root + "_" + suffix
                values = {
                    name: (11329, 1),
                    root + "_Relais2_Funktion": (11330, 2),
                    "Aktor1_Funktion": (2660, 2),
                    "Aktor1_RelaisNr": (2661, 1),
                    "Aktor1_AusgangNr": (2662, 0),
                    flag: (index, 1),
                }
                definitions = tuple(
                    catalog.Definition(
                        key,
                        position,
                        "unspecified",
                        "Number",
                        {"type_chain": ["Number"], "rpt_storage": "preferences"},
                    )
                    for key, (position, _) in values.items()
                )
                vendor = catalog.Catalog(source.digest, definitions, source)
                hints = {
                    key: parameters.ParameterObservation(position, raw, "read")
                    for key, (position, raw) in values.items()
                }
                snapshot = parameters.RelayDiscovery(
                    parameters.PROFILES[0],
                    {},
                    {},
                    controller=config.DeviceIdentity(
                        0, 0x7112, "Controller", "gateway"
                    ),
                    changeset=0x2734DABC,
                    selector_hints=hints,
                    output_roles={
                        "controller/R1": (
                            parameters.ParameterObservation(1971, 2, "read"),
                            None,
                        )
                    },
                )
                functions = {root: {"status": "configured", "type_value": kind}}
                stored = {root: {("actor_reference", name, 1)}}
                self.assertEqual(
                    snapshot.native_verified_references(vendor, functions, stored),
                    {root: {("relay_assignment", name, 1)}},
                )
                for inactive in (
                    replace(snapshot, cached_selectors=frozenset({flag})),
                    replace(
                        snapshot,
                        selector_hints={
                            **hints,
                            flag: parameters.ParameterObservation(index, 0, "read"),
                        },
                    ),
                ):
                    self.assertEqual(
                        inactive.native_verified_references(vendor, functions, stored),
                        {},
                    )
                    # A valid actor ID and output role alone cannot establish
                    # the applicability of the optional function relationship.
                    self.assertEqual(
                        inactive.native_actor_outputs(vendor, name, 1), (("relay", 1),)
                    )

    def test_newer_weekly_owner_evidence_withdraws_stale_relationship(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        profile = parameters.PROFILES[0]
        root = "Heizung_Wf1"
        name = root + "_SchaltuhrNr"
        owner = next(row for row in profile.weekly_owners if row.name == name)
        timer = config.WeeklyProgram(name, owner.index)
        setting = config.Setting(
            root + "_Test",
            11377,
            "Test",
            "switch",
            True,
            installed_by=config.Dependency(root + "_Type", 11266, (2, 4)),
            dependencies=(timer,),
        )
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        cap = config.ConfigurationCapability(
            setting, controller, controller, 0x2734DABC, 1, program_reference=3
        )
        allocation, _ = timer.layout(3)
        expected = {**owner.expected, **allocation}
        vendor = catalog.Catalog(
            source.digest,
            tuple(
                catalog.Definition(
                    field,
                    index,
                    "unspecified",
                    "Number",
                    {"type_chain": ["Number"], "rpt_storage": "preferences"},
                )
                for field, index in expected.items()
            ),
            source,
        )
        stamp = datetime(2026, 12, 10, tzinfo=UTC)
        newer = stamp + timedelta(seconds=1)
        functions = {
            root: {
                "status": "configured",
                "type": "ThBwErwaermung",
                "type_value": 2,
                "type_index": 11266,
            }
        }
        relation = {root: {("weekly_reference", name, 3)}}
        snapshot = parameters.RelayDiscovery(
            profile,
            {},
            {},
            controller=controller,
            changeset=cap.changeset,
            configuration={cap.unique_id: cap},
            observation_times={cap.unique_id: stamp},
        )

        def observe(values):
            return replace(
                snapshot,
                selector_hints={
                    field: parameters.ParameterObservation(expected[field], raw, "read")
                    for field, raw in values.items()
                },
                selector_observation_times=dict.fromkeys(values, newer),
            )

        self.assertEqual(
            snapshot.native_function_relationships(vendor, functions)[0], relation
        )
        for values in (
            {name: 4},
            {name: 0},
            {root + "_Type": 2, root + "_OSchaltuhr": 0},
            {root + "_Aktiviert_Modus": 0},
            {root + "_Type": 4, root + "_Zirkulation_Variante": 3},
            *({field: 0} for field in allocation),
        ):
            changed = observe(values)
            self.assertEqual(
                changed.native_function_relationships(vendor, functions)[0], {}
            )
            self.assertEqual(
                changed.capability_relationships(cap, vendor),
                (set(), relation[root]),
            )
            for historical in (
                replace(changed, cached_selectors=frozenset(values)),
                replace(
                    changed, selector_observation_times=dict.fromkeys(values, stamp)
                ),
            ):
                self.assertEqual(
                    historical.native_function_relationships(vendor, functions)[0],
                    relation,
                )
        # The alternate circulation timer remains applicable when the
        # ordinary timer flag is disabled; neither path alone disproves it.
        for values in (
            {root + "_OSchaltuhr": 0},
            {
                root + "_Type": 4,
                root + "_OSchaltuhr": 0,
                root + "_Zirkulation_Variante": 4,
            },
        ):
            self.assertEqual(
                observe(values).native_function_relationships(vendor, functions)[0],
                relation,
            )

    def test_newer_actor_registry_evidence_withdraws_only_affected_assignments(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        root = "Anlage_Wf1"
        name = root + "_Relais1_Nr"
        reference = root + "_Bezugsrelais1_Nr"
        ref = config.ActorReferences(name, 6592, ((reference, 6616),))
        setting = config.Setting(
            root + "_Test",
            6608,
            "Test",
            "switch",
            True,
            installed_by=config.Dependency(root + "_Type", 6559, (9,)),
            dependencies=(ref,),
        )
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        assignment = ("relay_assignment", name, 1)
        linked = ("output_reference", reference, 258)
        sensor = ("sensor_reference", root + "_Sensor1_Nr", 2)
        values = {
            name: (6592, 1),
            "Aktor1_RelaisNr": (2661, 1),
            "Aktor1_AusgangNr": (2662, 0),
            reference: (6616, 258),
            "Relais_Regler_R1_AktorFunktion": (1971, 2),
        }
        vendor = catalog.Catalog(
            source.digest,
            tuple(
                catalog.Definition(
                    field,
                    index,
                    "unspecified",
                    "Number",
                    {"type_chain": ["Number"], "rpt_storage": "preferences"},
                )
                for field, (index, _) in values.items()
            ),
            source,
        )
        cap = config.ConfigurationCapability(
            setting,
            controller,
            controller,
            0x2734DABC,
            1,
            reference_context=tuple((key, raw) for key, (_, raw) in values.items()),
            assignment_observations=(assignment, linked, sensor),
        )
        stamp = datetime(2026, 12, 10, tzinfo=UTC)
        snapshot = parameters.RelayDiscovery(
            parameters.PROFILES[0],
            {},
            {},
            controller=controller,
            changeset=cap.changeset,
            configuration={cap.unique_id: cap},
            observation_times={cap.unique_id: stamp},
            selector_hints={
                "Aktor1_RelaisNr": parameters.ParameterObservation(2661, 2, "read")
            },
            selector_observation_times={
                "Aktor1_RelaisNr": stamp + timedelta(seconds=1)
            },
        )
        self.assertEqual(
            snapshot.assignment_evidence(cap, vendor), ({sensor}, {assignment, linked})
        )
        newer = stamp + timedelta(seconds=1)
        changed_reference = replace(
            snapshot,
            selector_hints={
                reference: parameters.ParameterObservation(6616, 259, "read")
            },
            selector_observation_times={reference: newer},
        )
        changed_output = replace(
            snapshot,
            selector_hints={},
            output_roles={
                "controller/R1": (
                    parameters.ParameterObservation(1971, 3, "read"),
                    newer,
                )
            },
        )
        for changed in (changed_reference, changed_output):
            self.assertEqual(
                changed.assignment_evidence(cap, vendor),
                ({sensor}, {assignment, linked}),
            )
        for non_current in (
            replace(
                changed_output,
                cached_hardware=frozenset({("output", "controller/R1")}),
            ),
            replace(
                changed_output,
                output_roles={
                    "controller/R1": (
                        parameters.ParameterObservation(1971, 3, "read"),
                        stamp,
                    )
                },
            ),
            replace(snapshot, cached_selectors=frozenset({"Aktor1_RelaisNr"})),
            replace(snapshot, selector_observation_times={"Aktor1_RelaisNr": stamp}),
            replace(
                snapshot,
                selector_hints={
                    "Aktor1_RelaisNr": parameters.ParameterObservation(2662, 2, "read")
                },
            ),
            replace(
                snapshot,
                selector_hints={
                    "Aktor1_RelaisNr": parameters.ParameterObservation(
                        2661, None, "read_refused"
                    )
                },
            ),
        ):
            self.assertEqual(
                non_current.assignment_evidence(cap, vendor),
                ({assignment, linked, sensor}, set()),
            )

    def test_newer_module_registration_withdraws_affected_actor_relationship(self):
        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        root = "Anlage_Wf1"
        name = root + "_Relais1_Nr"
        ref = config.ActorReferences(name, 6592, ())
        setting = config.Setting(
            root + "_Test",
            6608,
            "Test",
            "switch",
            True,
            installed_by=config.Dependency(root + "_Type", 6559, (9,)),
            dependencies=(ref,),
        )
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        assignment = ("relay_assignment", name, 15)
        sensor = ("sensor_reference", root + "_Sensor1_Nr", 2)
        activation = "Modul1_Aktiviert"
        presence = "Modul1_Vorhanden"
        values = {
            name: (6592, 1),
            "Aktor1_RelaisNr": (2661, 15),
            "Aktor1_AusgangNr": (2662, 0),
            "Relais_Modul1_R1_AktorFunktion": (2167, 2),
            activation: (191, 1),
            presence: (193, 1),
        }
        vendor = catalog.Catalog(
            source.digest,
            tuple(
                catalog.Definition(
                    field,
                    index,
                    "unspecified",
                    "Number",
                    {"type_chain": ["Number"], "rpt_storage": "preferences"},
                )
                for field, (index, _) in values.items()
            ),
            source,
        )
        stamp = datetime(2026, 12, 10, tzinfo=UTC)
        newer = stamp + timedelta(seconds=1)
        for field in (activation, presence):
            context = {key: raw for key, (_, raw) in values.items()}
            if field == presence:
                # The exact native physical-presence exception was verified
                # independently in the original in-grant actor context.
                context.pop(presence)
                context[presence + "#verified"] = 1
            cap = config.ConfigurationCapability(
                setting,
                controller,
                controller,
                0x2734DABC,
                1,
                reference_context=tuple(context.items()),
                assignment_observations=(assignment, sensor),
            )
            index = values[field][0]
            rows = {field: parameters.ParameterObservation(index, 0, "read")}
            snapshot = parameters.RelayDiscovery(
                parameters.PROFILES[0],
                {},
                {},
                controller=controller,
                changeset=cap.changeset,
                configuration={cap.unique_id: cap},
                observation_times={cap.unique_id: stamp},
                module_flags={"M1": rows},
                module_flag_times={"M1": newer},
            )
            self.assertEqual(
                snapshot.assignment_evidence(cap, vendor), ({sensor}, {assignment})
            )
            for non_current in (
                replace(snapshot, module_flag_times={"M1": stamp}),
                replace(
                    snapshot,
                    module_flags={},
                    module_flag_times={},
                    retained_module_flags={"M1": (rows, newer)},
                ),
                replace(
                    snapshot,
                    module_flags={
                        "M1": {
                            field: parameters.ParameterObservation(index + 1, 0, "read")
                        }
                    },
                ),
                replace(
                    snapshot,
                    module_flags={
                        "M1": {
                            field: parameters.ParameterObservation(
                                index, None, "read_refused"
                            )
                        }
                    },
                ),
                replace(
                    snapshot,
                    module_flags={
                        "M1": {field: parameters.ParameterObservation(index, 1, "read")}
                    },
                ),
            ):
                self.assertEqual(
                    non_current.assignment_evidence(cap, vendor),
                    ({assignment, sensor}, set()),
                )

    def test_actor_registry_resolution_requires_exact_current_role(self):
        from dataclasses import replace

        catalog = importlib.import_module(f"{PACKAGE}.catalog")
        config = parameters_configuration
        source = catalog.source_for(0x7112, 0x2734DABC)
        name = "Anlage_Wf1_Aktor1_Nr"
        values = {
            name: (100, 1),
            name.removesuffix("_Nr") + "_Funktion": (101, 2),
            "Aktor1_Funktion": (2660, 2),
            "Aktor1_RelaisNr": (2661, 1),
            "Aktor1_AusgangNr": (2662, 0),
        }
        definitions = tuple(
            catalog.Definition(
                key,
                index,
                "unspecified",
                "Number",
                {"type_chain": ["Number"], "rpt_storage": "preferences"},
            )
            for key, (index, _) in values.items()
        )
        vendor = catalog.Catalog(source.digest, definitions, source)
        controller = config.DeviceIdentity(0, 0x7112, "Controller", "gateway")
        hints = {
            key: parameters.ParameterObservation(index, raw, "read")
            for key, (index, raw) in values.items()
        }
        evidence = parameters.ParameterObservation(1971, 2, "read")
        snapshot = parameters.RelayDiscovery(
            parameters.PROFILES[0],
            {},
            {},
            controller=controller,
            changeset=0x2734DABC,
            selector_hints=hints,
            output_roles={"controller/R1": (evidence, None)},
        )
        self.assertEqual(
            snapshot.native_actor_outputs(vendor, name, 1), (("relay", 1),)
        )
        self.assertEqual(
            replace(
                snapshot, cached_hardware=frozenset({("output", "controller/R1")})
            ).native_actor_outputs(vendor, name, 1),
            (),
        )
        self.assertEqual(snapshot.native_actor_outputs(vendor, name, 0), ())
        self.assertEqual(snapshot.native_actor_outputs(vendor, name, 2), ())
        functions = {
            "Anlage_Wf1": {
                "status": "configured",
                "type": "Funktionsblock",
            }
        }
        stored = {"Anlage_Wf1": {("actor_reference", name, 1)}}
        self.assertEqual(
            snapshot.native_verified_references(vendor, functions, stored),
            {"Anlage_Wf1": {("relay_assignment", name, 1)}},
        )
        self.assertEqual(
            replace(
                snapshot, cached_selectors=frozenset({"Aktor1_Funktion"})
            ).native_actor_outputs(vendor, name, 1),
            (),
        )
        for wrong in (
            parameters.ParameterObservation(1972, 2, "read"),
            parameters.ParameterObservation(1971, 3, "read"),
            parameters.ParameterObservation(1971, None, "read_refused"),
        ):
            self.assertEqual(
                replace(
                    snapshot, output_roles={"controller/R1": (wrong, None)}
                ).native_actor_outputs(vendor, name, 1),
                (),
            )

        # The same actor can point to an analogue output as well as a
        # physical or virtual relay. Preserve both namespaces independently.
        def observation(index, value):
            return parameters.ParameterObservation(index, value, "read")

        dual = replace(
            snapshot,
            selector_hints={
                **hints,
                "Aktor1_RelaisNr": observation(2661, 40),
                "Aktor1_AusgangNr": observation(2662, 1),
            },
            output_roles={
                "virtual/R1": (observation(2517, 2), None),
                "analog/A1": (observation(2602, 2), None),
            },
        )
        self.assertEqual(
            dual.native_verified_references(vendor, functions, stored),
            {
                "Anlage_Wf1": {
                    ("relay_assignment", name, 40),
                    ("analog_assignment", name, 1),
                }
            },
        )
        module = replace(
            snapshot,
            selector_hints={**hints, "Aktor1_RelaisNr": observation(2661, 15)},
            output_roles={"M1/R1": (observation(2167, 2), None)},
        )
        self.assertEqual(module.native_actor_outputs(vendor, name, 1), ())
        module = replace(
            module,
            module_flags={
                "M1": {
                    "Modul1_Aktiviert": observation(191, 1),
                    "Modul1_Vorhanden": observation(193, 1),
                }
            },
        )
        self.assertEqual(module.native_actor_outputs(vendor, name, 1), (("relay", 15),))
        inactive = replace(
            module,
            module_flags={
                "M1": {
                    **module.module_flags["M1"],
                    "Modul1_Vorhanden": observation(193, 0),
                }
            },
        )
        self.assertEqual(inactive.native_actor_outputs(vendor, name, 1), ())

        # BX Plus cannot resolve the volatile presence lookup on this
        # changeset. Use the same exact current registration evidence as
        # relay discovery, not a fictional positive presence observation.
        group = next(group for group in module.profile.groups if group.key == "M1")
        device = config.DeviceIdentity(0, group.address, "EM1", "gateway")
        cap = parameters.RelayCapability(
            group,
            1,
            group.indices[0],
            0x2734DABC,
            controller,
            device,
            False,
            2,
            "activation_and_observed_module",
        )
        supported = replace(
            module,
            capabilities={cap.unique_id: cap},
            group_status={"M1": "supported"},
            module_flags={
                "M1": {
                    "Modul1_Aktiviert": observation(191, 1),
                    "Modul1_Vorhanden": parameters.ParameterObservation(
                        None, None, "not_resolved"
                    ),
                }
            },
        )
        self.assertEqual(
            supported.native_actor_outputs(vendor, name, 1), (("relay", 15),)
        )
        for invalid in (
            replace(supported, capabilities={}),
            replace(supported, group_status={"M1": "registration_unknown"}),
            replace(supported, unverified_bindings=frozenset({cap.unique_id})),
            replace(supported, capabilities={cap.unique_id: replace(cap, number=2)}),
            replace(
                supported,
                capabilities={
                    cap.unique_id: replace(
                        cap, device=replace(device, serial="foreign")
                    )
                },
            ),
            *(
                replace(
                    supported,
                    module_flags={
                        "M1": {
                            **supported.module_flags["M1"],
                            "Modul1_Vorhanden": presence,
                        }
                    },
                )
                for presence in (
                    observation(193, 0),
                    parameters.ParameterObservation(193, None, "read_refused"),
                    parameters.ParameterObservation(194, None, "not_resolved"),
                )
            ),
        ):
            self.assertEqual(invalid.native_actor_outputs(vendor, name, 1), ())


class AssignmentProjectionTests(unittest.TestCase):
    def test_setting_and_discovery_share_encoded_output_reference(self):
        config = parameters_configuration
        root = "Anlage_Wf1"
        name = root + "_Bezugsrelais1_Nr"
        reference = config.ActorReferences(root + "_Relais1_Nr", 6592, ((name, 6616),))
        setting = config.Setting(
            root + "_Test",
            6621,
            "Test",
            "switch",
            True,
            installed_by=config.Dependency(root + "_Type", 6559, (1,)),
            dependencies=(reference,),
        )
        values = {
            root + "_Type": 1,
            reference.name: 2,
            root + "_Relais1_Funktion": 275,
            "Aktor2_Funktion": 275,
            "Aktor2_RelaisNr": 2,
            "Aktor2_AusgangNr": 0,
            "Relais_Regler_R2_AktorFunktion": 275,
            "Relais_Regler_R1_AktorFunktion": 2,
            "Ausgang_Regler_A2_AktorFunktion": 2,
        }
        owner = ("relay_assignment", reference.name, 2)
        for raw in (1, 257, 514):
            with self.subTest(raw=raw):
                expected = ("output_reference", name, raw)
                admitted = config.observed_function_assignments(
                    setting, {**values, name: raw}
                )
                self.assertEqual(set(admitted), {owner, expected})
        for raw in (0, None, 768):
            self.assertEqual(
                config.observed_function_assignments(setting, {**values, name: raw}),
                (),
            )

    def test_native_sensor_reference_does_not_become_a_telemetry_mapping(self):
        config = parameters_configuration
        setting = config.Setting(
            "Anlage_Wf1_Test",
            4,
            "Test",
            "switch",
            True,
            installed_by=config.Dependency("Anlage_Wf1_Type", 5, (1,)),
            dependencies=(
                config.RangeDependency("Anlage_Wf1_Sensor1_Nr", 1, 1, 65),
                config.RangeDependency("Anlage_Wf2_Sensor1_Nr", 2, 1, 65),
                config.RangeDependency("Anlage_Wf1_Sensor2_Nr", 3, 0, 65),
            ),
        )
        self.assertEqual(
            config.observed_function_assignments(
                setting,
                {
                    "Anlage_Wf1_Sensor1_Nr": 3,
                    "Anlage_Wf2_Sensor1_Nr": 4,
                    "Anlage_Wf1_Sensor2_Nr": 0,
                },
            ),
            (("sensor_reference", "Anlage_Wf1_Sensor1_Nr", 3),),
        )

    def test_specialized_native_sensor_roles_reuse_admitted_reference_values(self):
        config = parameters_configuration
        cases = (
            ("Anlage_Wf1", "Anlage_Wf", "SensorSchalter1_Nr", 6800),
            ("Anlage_Wf1", "Anlage_Wf", "SensorVolumenstrom1_Nr", 6804),
            (
                "Heizung_Wf1",
                "Heizung_Wf",
                "SensorBetriebsartenschalter1_Nr",
                11307,
            ),
            ("Heizung_Wf1", "Heizung_Wf", "SensorDurchfluss1_Nr", 11315),
            (
                "Heizung_Heizkreis1",
                "Heizung_Heizkreis",
                "Fernzugriff_SensorBAS_Nr",
                14047,
            ),
            (
                "Heizung_Heizkreis1",
                "Heizung_Heizkreis",
                "Fernzugriff_SensorFV_Nr",
                14051,
            ),
            (
                "Heizung_Heizkreis1",
                "Heizung_Heizkreis",
                "Kuehlung_Taupunkt_SensorLuftfeuchtigkeit1_Nr",
                14110,
            ),
        )
        for root, family, suffix, index in cases:
            with self.subTest(reference=suffix):
                name = f"{root}_{suffix}"
                other = f"{root}_UnreviewedSensor_Nr"
                setting = config.Setting(
                    root + "_Test",
                    index + 2,
                    "Test",
                    "switch",
                    True,
                    installed_by=config.Dependency(root + "_Type", index + 3, (1,)),
                    dependencies=(
                        config.RangeDependency(name, index, 1, 65),
                        config.RangeDependency(other, index + 1, 1, 65),
                    ),
                )
                self.assertEqual(setting.native_slot[1], family)
                for value in (1, 65):
                    self.assertEqual(
                        config.observed_function_assignments(
                            setting, {name: value, other: 2}
                        ),
                        (("sensor_reference", name, value),),
                    )
                for value in (None, 0, 66, True, "1"):
                    self.assertEqual(
                        config.observed_function_assignments(setting, {name: value}),
                        (),
                    )

    def test_actor_relation_requires_positive_native_role_match(self):
        config = parameters_configuration
        ref = config.ActorReferences("Anlage_Wf1_Aktor1_Nr", 100, ())
        setting = config.Setting(
            "Anlage_Wf1_Test",
            99,
            "Test",
            "switch",
            True,
            installed_by=config.Dependency("Anlage_Wf1_Type", 98, (1,)),
            dependencies=(ref,),
        )
        values = {
            "Anlage_Wf1_Aktor1_Nr": 1,
            "Anlage_Wf1_Aktor1_Funktion": 2,
            "Aktor1_Funktion": 2,
            "Aktor1_RelaisNr": 15,
            "Aktor1_AusgangNr": 0,
            "Relais_Modul1_R1_AktorFunktion": 2,
            "Modul1_Aktiviert": 1,
            "Modul1_Vorhanden": 1,
        }
        self.assertEqual(
            config.observed_function_assignments(setting, values),
            (("relay_assignment", ref.name, 15),),
        )
        values["Relais_Modul1_R1_AktorFunktion"] = 3
        self.assertEqual(config.observed_function_assignments(setting, values), ())

    def test_inactive_alternative_and_requested_reference_are_not_admitted(self):
        config = parameters_configuration
        first = "Anlage_Wf1_Sensor1_Nr"
        second = "Anlage_Wf1_Sensor2_Nr"
        third = "Anlage_Wf1_Sensor3_Nr"
        setting = config.Setting(
            "Anlage_Wf1_Test",
            10,
            "Test",
            "switch",
            True,
            installed_by=config.Dependency("Anlage_Wf1_Type", 11, (1,)),
            dependencies=(
                config.AnyDependencies(
                    (
                        (
                            config.Dependency("Mode", 12, (1,)),
                            config.RangeDependency(first, 1, 1, 65),
                        ),
                        (
                            config.Dependency("Mode", 12, (2,)),
                            config.RangeDependency(second, 2, 1, 65),
                        ),
                    )
                ),
            ),
            requested_conditions=(
                config.RequestedCondition(
                    1, (config.RangeDependency(third, 3, 1, 65),)
                ),
            ),
        )
        values = {setting.name: 0, "Mode": 1, first: 3, second: 4, third: 5}
        self.assertEqual(
            config.observed_function_assignments(setting, values),
            (("sensor_reference", first, 3),),
        )
        values[setting.name] = 1
        self.assertEqual(
            set(config.observed_function_assignments(setting, values)),
            {("sensor_reference", first, 3), ("sensor_reference", third, 5)},
        )
        values["Mode"] = 2
        self.assertEqual(
            set(config.observed_function_assignments(setting, values)),
            {("sensor_reference", second, 4), ("sensor_reference", third, 5)},
        )

    def test_solar_selection_uses_exact_topology_and_selected_assignments(self):
        config = parameters_configuration
        collectors = config.SolarSelection("CollectorMask", 10)
        values = {
            "Solar_SystemId": 20101,
            "CollectorMask": 3,
            "Solar_Kol1_Sensor1_Nr": 1,
            "Solar_Kol2_Sensor1_Nr": 2,
        }
        self.assertEqual(
            collectors.selected_slots(values), ("Solar_Kol1", "Solar_Kol2")
        )
        self.assertTrue(collectors.matches(values))
        values["Solar_Kol2_Sensor1_Nr"] = 0
        self.assertEqual(collectors.selected_slots(values), ())
        values["CollectorMask"] = 4
        self.assertEqual(collectors.selected_slots(values), ())
        stores = config.SolarSelection("StoreMask", 11, stores=True)
        values.update(
            {
                "Solar_SystemId": 10201,
                "StoreMask": 2,
                "Solar_Sp2_Sensor1_Nr": 3,
                "Solar_Sp2_Aktiviert_Modus": 1,
            }
        )
        self.assertEqual(stores.selected_slots(values), ("Solar_Sp2",))
        values["Solar_Sp2_Aktiviert_Modus"] = 0
        self.assertEqual(stores.selected_slots(values), ())
