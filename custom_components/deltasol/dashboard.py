"""Optional single RESOL dashboard; native entities remain the command owner.

Panel lifecycle follows the MIT Audi Connect vehicle dashboard pattern
(copyright 2019 Arjen van Rhijn), adapted for one RESOL application.
See DASHBOARD-LICENSE.txt.
"""

from __future__ import annotations

import asyncio
import base64
import gzip
import json
import re
from hashlib import sha256
from math import isclose, isfinite
from pathlib import Path

import voluptuous as vol
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.components import (
    automation,
    frontend,
    group,
    panel_custom,
    script,
    websocket_api,
)
from homeassistant.components.homeassistant import scene
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntryState
from homeassistant.const import (
    CONF_API_KEY,
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
)
from homeassistant.core import Context, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from . import measurement_value, physical_identifier, reserved_temperature
from .backup import MAX_SET_SIZE, backup_report
from .catalog import CatalogError, configuration_evidence, is_sensitive
from .configuration import (
    ActorReferences,
    WeeklyReview,
    capability_device_key,
    configuration_change_view,
    configured_activity,
    format_weekly_day,
    is_operating_control,
    parse_weekly_day,
    physical_registry_identifiers,
    project_assignments,
)
from .configuration_entity import (
    configuration_name,
    exclusive_entry_devices,
    native_function_device_plan,
    native_switch_registration_plan,
)
from .const import (
    CONF_DASHBOARD,
    CONF_ENGINEERING,
    CONF_HTTP_PACKET_FRESHNESS,
    CONF_KEEP_CONNECTED,
    CONF_PERFORMANCE_DAYS,
    CONF_STATIC_REFRESH,
    CONF_STRUCTURAL_REFRESH,
    CONF_VBUS_COMMAND_ONLY,
    CONF_VBUS_MAX_LOAD,
    CONF_VBUS_OPERATIONAL_MINIMUM,
    CONF_VBUS_PASSWORD,
    CONF_VBUS_PERFORMANCE,
    DEFAULT_HTTP_MINIMUM_INTERVAL,
    DOMAIN,
    communication_options,
    timing_option,
)
from .diagnostics import (
    async_get_config_entry_diagnostics,
    capture_identity_current,
    checkpoint_attention,
    menu_parameter_reason,
    selector_wait_reason,
    snapshot_capture,
)
from .parameters import (
    OBSERVED_MODES,
    device_inventory,
    find_profile,
    http_field_identity,
    native_reference_sources,
)
from .sensor import (
    apply_command_registry_cleanup,
    async_reset_registry,
    canonical_sensor_display_name,
    canonical_sensor_groups,
    canonical_sensor_primary,
    command_registry_candidates,
    current_registry_reset_readback,
    native_registry_reset_plan,
    registered_sensor_ids,
)
from .vbus import ERROR_CODES, VBusError

_PANEL = "resol"
_READY = "deltasol_dashboard_registered"
_RESOURCES = "deltasol_dashboard_resources"
_LOCK = "deltasol_dashboard_lock"
_ACTIVE = "deltasol_dashboard_entries"


def enabled(entry):
    return bool(
        entry
        and entry.domain == DOMAIN
        and entry.state is ConfigEntryState.LOADED
        and entry.options.get(CONF_DASHBOARD, False)
        and getattr(entry, "runtime_data", None)
        and not entry.runtime_data.closing
    )


def engineering_enabled(entry, user):
    return bool(
        enabled(entry) and user.is_admin and entry.options.get(CONF_ENGINEERING)
    )


def capability_section(setting, state, *, confirmed=False):
    """Classify verified native contracts, not inferred hydraulic relationships."""
    if setting:
        name = setting.name
        if setting.weekly_slot is not None:
            return "schedule"
        if name.startswith("Heizung_") and any(
            part in name
            for part in ("_ThBwErwaermung", "_BwVorerwaermung", "_Zirkulation")
        ):
            return "hot_water"
        if name.startswith("Solar_"):
            return "solar"
        if name.startswith("Anlage_") and "_Feststoffkessel_" in name:
            return "heating"
        # Shared slot parameters (activity, timers) have no DHW-specific
        # suffix. Use the verified installed contract, never a stale fallback.
        if confirmed and setting.native_slot and setting.native_slot[1] == "Heizung_Wf":
            installed = setting.installed_by
            if (
                installed
                and installed.name == setting.native_slot[0] + "_Type"
                and getattr(installed, "allowed", ())
                and set(installed.allowed) <= {2, 3, 4}
            ):
                return "hot_water"
        if name.startswith("Heizung_"):
            return "heating"
        if setting.native_slot and setting.native_slot[1] == "Wmz":
            return "energy"
    if state and state.attributes.get("device_class") in ("energy", "power"):
        return "energy"
    return "overview"


def object_kind(setting):
    """Presentation type of the existing device, not a new object identity."""
    if setting is None:
        return None
    if setting.weekly_slot is not None:
        return "weekly_program", setting.weekly_slot
    if setting.native_slot is None:
        return None
    _, family, number = setting.native_slot
    if family.startswith("Heizung_Relais"):
        # Keep the existing physical controller's identity and native controls.
        # The independent shared function inventory owns its read-only view.
        return None
    return {
        "Anlage_Wf": "solid_fuel"
        if "_Feststoffkessel_" in setting.name
        else "function",
        "Solar_Sp": "store",
        "Solar_Kol": "collector",
        "Heizung_Heizkreis": "circuit",
        "Heizung_Wf": "heating_function",
        "Wmz": "meter",
    }.get(family, "solar_function"), number


def network_object_status(asset, telemetry_current, parameter_current):
    """Distinguish confirmed configuration from actual operation and loss."""
    if asset["category"] == "gateway":
        return "active" if telemetry_current else "unavailable"
    rows = [row for row in asset["capabilities"] if row["depth"] != "diagnostics"]
    activity = asset.pop("_activity", set())
    if asset["category"] == "logical":
        native = asset.get("native_function") or {}
        if parameter_current:
            if native.get("status") == "unused":
                return "inactive"
            if native.get("status") == "configured":
                mode = native.get("activity_mode")
                if mode == "disabled":
                    return "inactive"
                if mode in ("enabled", "switch_controlled"):
                    return "configured"
        if parameter_current and len(activity) == 1:
            # These are observed activation preferences, not operation.
            return "configured" if "active" in activity else next(iter(activity))
        if activity:
            return "unresolved" if parameter_current else "unavailable"
        if not parameter_current and any(row["last_observed_at"] for row in rows):
            return "unavailable"
        if any(
            row["availability"]
            in (
                "parameter_unavailable",
                "telemetry_unavailable",
                "unavailable",
                "previously_observed_unavailable",
            )
            for row in rows
        ):
            return "unavailable"
        return "unresolved"
    if telemetry_current and (
        asset.get("native_present")
        or any(
            row["availability"] == "available"
            and not row.get("transport_only")
            and row.get("role") != "module_command"
            for row in rows
        )
    ):
        return "active"
    if not telemetry_current or any(row["last_observed_at"] for row in rows):
        return "unavailable"
    return "unresolved"


def capability_role(setting, state, depth):
    """Presentation only; derive roles from contracts and HA device classes."""
    if setting:
        if setting.weekly_slot is not None:
            return "schedule", 50
        if setting.name.endswith("_Betriebsart"):
            return "mode", 100
        if depth == "controls":
            return "target", 90
        if setting.name.endswith("_Aktiviert_Modus"):
            return "configured_activity", 80
        return "preference", 10
    if state:
        kind = state.attributes.get("device_class")
        if kind in ("problem", "safety"):
            return "attention", 120
        if kind == "temperature":
            return "temperature", 95
        if kind == "power":
            return "power", 90
        if kind == "energy":
            return "energy", 85
        if kind == "volume_flow_rate":
            return "flow", 75
    return "measurement" if depth == "status" else "technical", 20


def capability_availability(
    state,
    setting,
    cap,
    telemetry_current,
    parameter_current,
    *,
    historical_command=False,
):
    """Project native state without granting live authority to retained history."""
    if state is None:
        return "unknown"
    attributes = getattr(state, "attributes", {})
    measurement = attributes.get("Measurement status")
    if state.state == "unknown":
        return measurement or "unknown"
    if state.state != "unavailable":
        # A registered transport-only command observation is readable history,
        # not a physical measurement. Its native source reason remains intact.
        if (
            historical_command
            and measurement
            in ("module_not_observed", "previously_observed_unavailable")
            and attributes.get("freshness") == "stale_last_known"
            and attributes.get("observed_at")
        ):
            return "available"
        # Native sensors deliberately retain last-known HA state. Explicit
        # lost/faulted source evidence must not become a current measurement
        # just because the state still has a numeric value. A normal renewal
        # gap (packet_stale) retains the existing usable observation.
        if measurement in (
            "sensor_fault",
            "telemetry_unavailable",
            "previously_observed_unavailable",
            "module_not_observed",
            "unit_mismatch",
            "field_missing",
            "equivalent_source_unavailable",
            "input_unconfirmed",
        ):
            return measurement
        return "available"
    reason = measurement or attributes.get("observation_quality")
    if reason and reason not in ("available", "unknown"):
        return reason
    # HA can omit extra attributes on unavailable states. These fallbacks
    # explain an existing native outage; they never change a usable state.
    if not telemetry_current:
        return "telemetry_unavailable"
    if setting and not parameter_current:
        return "parameter_unavailable"
    if setting and cap is None:
        return "requirements_not_confirmed"
    return "unavailable"


def pending_control_verification(snapshot, uid, setting):
    """Explain only a retained, still unattempted binding, never a failed read."""
    if (
        snapshot is None
        or setting is None
        or uid not in snapshot.unverified_bindings
        or uid in snapshot.configuration
        or setting.name in snapshot.property_reasons
        or snapshot.controller is None
        or setting.object_key(snapshot.controller.address) in snapshot.failed_objects
    ):
        return False
    return uid in snapshot.retained_settings


def inherit_object_section(asset):
    """Only inherit a section within the same positively classified function.

    Do not move a controller-wide temperature into a hydraulic function
    based on its label or its physical controller's parentage.
    """
    if not asset["object_confirmed"]:
        return
    groups = {
        row["section"]
        for row in asset["capabilities"]
        if row["section"] not in ("overview", "schedule")
    }
    if len(groups) != 1:
        return
    section = next(iter(groups))
    for row in asset["capabilities"]:
        if row["section"] == "overview":
            row["section"] = section


def relationship_target_index(objects):
    """Index the same visible controller-local function and program owners once."""
    weekly, functions = {}, {}

    def ready(program):
        native = program.get("native_function") or {}
        if native.get("status") == "unused" or native.get("initialized") is False:
            return False
        return (
            native.get("family") == "weekly"
            and native.get("status") == "configured"
            and native.get("initialized") is True
            and native.get("number") == program["object_number"]
        ) or any(
            row["schedule"] and row["availability"] == "available"
            for row in program["capabilities"]
        )

    for asset in objects:
        owner = asset.get("physical_owner")
        if owner is None:
            continue
        if asset.get("object_kind") == "weekly_program" and ready(asset):
            weekly.setdefault((owner, asset["object_number"]), []).append(asset["id"])
        native = asset.get("native_function") or {}
        slot = asset.get("native_slot")
        if (
            slot is not None
            and native.get("status") == "configured"
            and not native.get("identity_conflict")
        ):
            functions.setdefault((owner, slot), []).append(asset["id"])
    return weekly, functions


def weekly_reference_sources(asset, objects, observations, *, targets=None):
    """Reuse the exact controller-local initialized program or readable days."""
    owner = asset.get("physical_owner")
    if owner is None:
        return {}
    weekly, _ = targets if targets is not None else relationship_target_index(objects)
    result = {}
    for kind, name, number in observations:
        if kind != "weekly_reference":
            continue
        matches = weekly.get((owner, number), ())
        if len(matches) == 1:
            result[(kind, name, number)] = {"source_object": matches[0]}
    return result


def controller_reference_owner_readable(
    hass, registry, entry_id, controller, device_id, user
):
    """Require the actual same-entry native controller relationship entity."""
    if not user.is_admin:
        return False
    uid = (
        f"{controller.serial}_{controller.channel:02X}_"
        f"{controller.address:04X}_rpt_settings"
    )
    entity_id = registry.async_get_entity_id("sensor", DOMAIN, uid)
    row = registry.async_get(entity_id) if entity_id else None
    state = hass.states.get(entity_id) if entity_id else None
    return bool(
        row is not None
        and row.platform == DOMAIN
        and row.config_entry_id == entry_id
        and row.unique_id == uid
        and row.device_id == device_id
        and row.disabled_by is None
        and row.hidden_by is None
        and user.permissions.check_entity(entity_id, POLICY_READ)
        and state is not None
        and state.state not in ("unknown", "unavailable")
        and state.attributes.get("native_relationships")
    )


def function_reference_sources(asset, objects, observations, sources, *, targets=None):
    """Navigate only to unique visible targets of an exact controller-local mask."""
    owner = asset.get("physical_owner")
    if owner is None and asset.get("category") == "physical":
        owner = asset["id"]
    if owner is None:
        return {}
    _, functions = (
        targets if targets is not None else relationship_target_index(objects)
    )
    result = {}
    for relation in observations:
        if relation[0] != "function_reference":
            continue
        evidence = sources.get(relation, {})
        slots = evidence.get("source_slots", ())
        if not slots:
            continue
        linked = []
        for slot in slots:
            matches = [
                candidate
                for candidate in functions.get((owner, slot), ())
                if candidate != asset["id"]
            ]
            if len(matches) != 1:
                break
            linked.append(matches[0])
        else:
            result[relation] = {**evidence, "source_objects": linked}
    return result


def relay_output_sources(relays, inventory, visible_devices):
    """Map exact native relay layouts to readable, currently observed devices."""
    role_numbers = {
        next(iter(ActorReferences.output_layout(("relay", number)))): number
        for number in range(1, 46)
    }
    by_number = {}
    for cap in relays.values():
        role = cap.group.parameter(cap.number, "AktorFunktion")
        if role in role_numbers and cap.matches(inventory):
            by_number.setdefault(role_numbers[role], []).append(cap)
    result = {}
    for number, matches in by_number.items():
        if len(matches) != 1:
            continue
        device = matches[0].device
        native, legacy = physical_registry_identifiers(device, DOMAIN)
        ids = visible_devices.get(native[1], set()) | visible_devices.get(
            legacy[1], set()
        )
        if len(ids) == 1:
            result[number] = (next(iter(ids)), matches[0].number)
    return result


def weekly_owner_label(name):
    """Human-readable label for a positively observed native schedule reference."""
    match = re.fullmatch(
        r"(Anlage_Wf|Heizung_Wf|Heizung_Heizkreis)([0-9]+)"
        r"(?:_Raumthermostat([0-9]+))?_SchaltuhrNr",
        name,
    )
    if not match:
        return "RESOL program reference"
    family, number, room = match.groups()
    label = {
        "Anlage_Wf": "Arrangement function",
        "Heizung_Wf": "Heating function",
        "Heizung_Heizkreis": "Heating circuit",
    }[family]
    return f"{label} {number}" + (f" / Room thermostat {room}" if room else "")


def capability_access(
    registered,
    setting,
    state,
    user,
    engineering,
    *,
    relay=False,
    relay_recovery=False,
    command=False,
    technical=False,
    diagnostic=False,
):
    """UI eligibility is additional to, never a substitute for, HA permissions."""
    domain = registered.entity_id.split(".", 1)[0]
    if diagnostic:
        if not user.is_admin:
            return None
        depth = "diagnostics"
    elif relay:
        depth = "outputs"
    elif (
        domain == "button"
        or command
        or technical
        or registered.entity_category == "diagnostic"
        or (setting and not setting.save)
    ):
        depth = "engineering"
    elif domain in ("select", "number", "switch", "text"):
        depth = "settings"
        if is_operating_control(setting):
            depth = "controls"
    else:
        depth = "status"
    if depth == "engineering" and not engineering:
        return None
    if depth == "settings" and not user.is_admin:
        # Readable preferences are still visible to permitted residents.
        return depth, False
    control = bool(
        domain in ("select", "number", "switch", "text", "button")
        and state
        and state.state != "unavailable"
        and (
            domain == "button"
            or state.state != "unknown"
            or (relay and relay_recovery)
            or (
                (relay or setting is not None)
                and state.attributes.get("command_identity_current") is True
                and not (setting and setting.weekly_slot is not None)
            )
        )
        and (not relay or engineering)
        and user.permissions.check_entity(registered.entity_id, POLICY_CONTROL)
    )
    return depth, control


def relay_auto_recovery(state, capability):
    """Present only Auto for an observed mode outside the native options."""
    return bool(
        capability is not None
        and capability.current_option is None
        and OBSERVED_MODES.get(capability.value) not in (None, "Auto")
        and "Auto" in capability.options
        and state is not None
        and state.state == "unknown"
        and state.attributes.get("observed_mode_value") == capability.value
        and state.attributes.get("command_identity_current") is True
    )


def telemetry_evidence(state):
    """Use the permitted native sensor's selected source, not a second lookup."""
    if (
        state is None
        or not state.entity_id.startswith("sensor.")
        or state.state in ("unknown", "unavailable")
    ):
        return {}
    attrs = state.attributes
    mapping = attrs.get("source_mapping")
    if not isinstance(mapping, str):
        return {}
    if attrs.get("source") == "vbus" and re.fullmatch(
        r"[0-9A-Fa-f]{4}/[0-9A-Fa-f]{8}/[A-Za-z0-9_]+/[0-9]+", mapping
    ):
        return {"telemetry_source": "vbus", "telemetry_parameter_mapping": mapping}
    if attrs.get("source") == "vbus_passive":
        if not mapping.startswith("broadcast/"):
            return {}
        mapping = mapping.removeprefix("broadcast/")
    elif attrs.get("source") != "http":
        return {}
    packet, separator, field = mapping.partition("__")
    if not separator or not re.fullmatch(r"[0-9A-Fa-f_]+", packet + field):
        return {}
    evidence = {"telemetry_packet": packet, "telemetry_field": field}
    if attrs.get("source") == "vbus_passive":
        evidence["telemetry_source"] = "vbus_passive"
    return evidence


def device_belongs_to_entry(device, entry_id):
    """Support the current single-entry registry and the declared older HA floor."""
    if hasattr(device, "config_entry_id"):
        return device.config_entry_id == entry_id
    return entry_id in device.config_entries


def visible_native_device(native, visible_targets):
    """Find one already readable registry device by exact native/legacy identity."""
    targets = {}
    for identifier in physical_registry_identifiers(native, DOMAIN):
        targets.update(visible_targets.get(identifier, {}))
    return next(iter(targets.values())) if len(targets) == 1 else None


def physical_input_port(identity):
    """Extract a physical terminal only from an exact semantic identity."""
    parts = identity.split("/")
    if len(parts) != 6 or parts[3] != "input":
        return None
    if not re.fullmatch(r"S[1-9][0-9]*", parts[4]) or not parts[5]:
        return None
    return "/".join(parts[3:5])


def dashboard_device_matches(device, native):
    """Match existing registry identifiers, never a user/display name."""
    return native is not None and any(
        identifier in device.identifiers
        for identifier in physical_registry_identifiers(native, DOMAIN)
    )


def dashboard_route_category(device, routes, profile, controller, inventory):
    """Known source-only routes and logical meters are not physical hardware."""
    if not routes or controller is None or profile is None:
        return None
    if not profile.telemetry_binding or not profile.telemetry_route_role:
        return None
    physical_addresses = {group.address for group in profile.groups}
    if any(
        native.address in physical_addresses
        and native.serial == controller.serial
        and native.channel == controller.channel
        and dashboard_device_matches(device, native)
        for native in inventory
    ):
        return None
    categories = set()
    for key, endpoint, _ in routes:
        route = http_field_identity(key, endpoint)
        binding = profile.telemetry_binding(key, endpoint, controller)
        if (
            route is None
            or binding is None
            or not dashboard_device_matches(device, route[0])
            or route[0].serial != controller.serial
            or route[0].channel != controller.channel
        ):
            return None
        address = route[0].address
        role = profile.telemetry_route_role(binding, address)
        if binding[0] == address and role == "heat_meter":
            categories.add("logical")
        elif binding[0] != address and address not in physical_addresses:
            categories.add("source")
        else:
            return None
    return next(iter(categories)) if len(categories) == 1 else None


def project_native_inventory(
    objects, functions, controller, visible_targets, native_owners
):
    """Present admitted native owners, never select one from the visible subset."""
    if not functions or controller is None:
        return
    physical = visible_native_device(controller, visible_targets)
    if physical is None or objects.get(physical.id, {}).get("category") != "physical":
        return
    prefix = f"{controller.serial}_{controller.channel:02X}_{controller.address:04X}"
    # Visible historical identities are not independent ownership evidence.
    claims = {}
    matches = {}
    conflicts = set()
    rejected = set()
    for slot, function in functions.items():
        native_slots = {slot}
        if function.get("native_alias"):
            native_slots.add(function["native_alias"])
        candidates = {
            asset["id"]
            for asset in objects.values()
            if asset.get("category") == "logical"
            and asset.get("native_slot") in native_slots
            and asset.get("physical_owner") == physical.id
        }
        identifier = (
            f"{prefix}_weekly_{function['slot']}"
            if function["family"] == "weekly"
            else f"{prefix}_function_{slot}"
        )
        candidates.update(
            key
            for key in visible_targets.get((DOMAIN, identifier), {})
            if key in objects and objects[key]["category"] == "logical"
        )
        if function.get("native_alias"):
            candidates.update(
                key
                for key in visible_targets.get(
                    (DOMAIN, f"{prefix}_function_{function['native_alias']}"), {}
                )
                if key in objects and objects[key]["category"] == "logical"
            )
        candidates = {
            key
            for key in candidates
            if objects[key].get("physical_owner") in (None, physical.id)
        }
        if function["status"] == "configured":
            owner = native_owners.get(slot)
            if owner is None or function.get("identity_conflict"):
                conflicts.update(native_slots)
                rejected.update(candidates)
                continue
            # The full native registry was checked before applying ACL.
            # A hidden owner cannot make a readable legacy alias authoritative.
            rejected.update(candidates - {owner})
            candidates = (
                {owner}
                if owner in objects
                and objects[owner]["category"] == "logical"
                and objects[owner].get("physical_owner") in (None, physical.id)
                else set()
            )
        for key in candidates:
            claims.setdefault(key, set()).add(slot)
        if len(candidates) == 1 and not function.get("identity_conflict"):
            matches[slot] = next(iter(candidates))

    # A current admitted owner takes precedence over a historical/free slot.
    # Multiple current owners for one device must never be projected.
    for key, slots in claims.items():
        current = {slot for slot in slots if functions[slot]["status"] == "configured"}
        selected = current or slots
        if len(selected) != 1:
            conflicts.update(selected)
            rejected.add(key)
        for slot in slots - selected:
            matches.pop(slot, None)
    for key in rejected:
        asset = objects[key]
        asset["network_status"] = "unresolved"
        asset["_native_owner_conflict"] = True
        asset.pop("native_function", None)
        asset.pop("object_number", None)
    for slot, key in matches.items():
        if slot in conflicts:
            continue
        function = functions[slot]
        asset = objects[key]
        if key in rejected and function["status"] != "configured":
            continue
        asset.pop("_native_owner_conflict", None)
        asset["category"] = "logical"
        asset["physical_owner"] = physical.id
        asset["native_serial"] = None
        asset["native_slot"] = slot
        asset["native_function"] = function
        if function["type"] == "Feststoffkessel":
            asset["object_kind"] = "solid_fuel"
        elif function["status"] == "configured" or not asset.get("object_kind"):
            asset["object_kind"] = {
                "arrangement": "function",
                "heating_optional": "heating_function",
                "heating_circuit": "circuit",
                "heating_shared": "heating_function",
                "heat_meter": "meter",
                "solar_collector": "collector",
                "solar_store": "store",
                "weekly": "weekly_program",
            }.get(function["family"], "solar_function")
        # Allocation slot and per-type instance number are different identities.
        asset["object_number"] = function["number"]
        if function["status"] == "unused":
            asset["network_status"] = "inactive"
        elif asset.get("network_status") != "unavailable":
            if function["activity_mode"] == "disabled":
                asset["network_status"] = "inactive"
            elif function["activity_mode"] in ("enabled", "switch_controlled"):
                asset["network_status"] = "configured"
        # Configuration evidence and unavailable native observations can
        # coexist. Never turn an unavailable function green from its mode.
    # The caller withdraws relationship navigation for all competing slots.
    return conflicts


def conflicting_function_slots(functions, profile):
    """Conflicting dedicated identities cannot admit either projection."""
    conflicts = set()
    for slot, function in functions.items():
        if not function.get("identity_conflict"):
            continue
        conflicts.add(slot)
        if profile and profile.native_function_alias:
            alias = profile.native_function_alias(
                function["family"], function["type"], function["number"]
            )
            if alias is not None:
                conflicts.add(alias)
    return conflicts


def reconcile_native_relationships(asset, assignments, retained, admitted, admin):
    """Use canonical role admission without widening native row permissions."""
    key = asset["id"]
    permitted = assignments.get(key, set())
    current = set(admitted) if admin else permitted.intersection(admitted)
    withdrawn = permitted - current
    if withdrawn:
        retained.setdefault(key, set()).update(withdrawn)
    assignments[key] = current
    # The schedule editor must follow the same accepted native relationship,
    # not an independently retained per-property program reference.
    programs = {number for kind, _, number in current if kind == "weekly_reference"}
    for row in asset["capabilities"]:
        if row.get("linked_program") not in programs:
            row["linked_program"] = None


def scoped_native_reference_evidence(
    evidence, names, engineering, admin, snapshot, catalog, slot, function
):
    """Keep applicable independent roles visible without extending resident ACL."""
    if engineering:
        return evidence
    return {
        row
        for row in evidence
        if row[1] in names
        or (
            admin
            and (
                row[0] in ("sensor_reference", "output_reference")
                or (
                    row[0] == "actor_reference"
                    and snapshot.profile
                    and snapshot.profile.native_function_presentation
                    and snapshot.profile.native_function_presentation(
                        slot, function, row[1]
                    ).get("function_role")
                    in ("function_assigned_output", "function_pump")
                )
            )
            and snapshot.native_sensor_role_applicability(
                catalog, slot, function, row[1]
            )
            is True
        )
    }


def installation_configuration(entry):
    """Read the same non-secret preferences as the native HA options flow."""
    options = communication_options(entry.options)
    api = entry.runtime_data.coordinator.api
    result = {
        "gateway_type": (api.product_details or {}).get("name"),
        "gateway_host": entry.data.get(CONF_HOST),
        "gateway_port": entry.data.get(CONF_PORT),
        "http_credentials": bool(
            entry.data.get(CONF_PASSWORD) or entry.data.get(CONF_API_KEY)
        ),
        "vbus_credentials": bool(options.get(CONF_VBUS_PASSWORD)),
        "dashboard_option": options.get(CONF_DASHBOARD, False),
        "engineering_option": options.get(CONF_ENGINEERING, False),
        "http_minimum": options.get(
            CONF_SCAN_INTERVAL,
            entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_HTTP_MINIMUM_INTERVAL),
        ),
        "http_packet_freshness": timing_option(options, CONF_HTTP_PACKET_FRESHNESS),
        "vbus_operational_minimum": timing_option(
            options, CONF_VBUS_OPERATIONAL_MINIMUM
        ),
        "static_refresh": timing_option(options, CONF_STATIC_REFRESH),
        "structural_refresh": timing_option(options, CONF_STRUCTURAL_REFRESH),
        "performance_recalibration_days": timing_option(options, CONF_PERFORMANCE_DAYS),
        "vbus_maximum": options.get(CONF_VBUS_MAX_LOAD, 0),
        "performance_option": options.get(CONF_VBUS_PERFORMANCE, True),
    }
    if not api.dedicated_passive_stream:
        result["keep_connected_option"] = options.get(CONF_KEEP_CONNECTED, True)
    command_only = options.get(CONF_VBUS_COMMAND_ONLY, False)
    if result["engineering_option"] or command_only:
        result["command_only_option"] = command_only
    return result


def dashboard_entry_context(entry):
    """The same native installation admission for full and observation updates."""
    relay = entry.runtime_data.vbus_coordinator
    snapshot = relay.data if relay else None
    telemetry = entry.runtime_data.coordinator
    telemetry_current = telemetry.last_update_success
    inventory = telemetry.observed_inventory
    profile, controller = find_profile(inventory)
    # Previously supported controls still need outage reporting. An
    # installation with no verified profile has no parameter fault.
    parameter_access = bool(relay and (profile or snapshot and snapshot.controller))
    parameter_current = bool(
        parameter_access
        and relay.last_update_success
        and snapshot
        and snapshot.controller == controller
    )
    parameter_starting = bool(
        parameter_access
        and relay.initial_refresh
        and getattr(relay, "last_exception", None) is None
        and not (telemetry.api.parameter_transport_health() or {}).get(
            "consecutive_transport_failures", 0
        )
    )
    catalog = relay._configuration_catalog() if relay else None
    return (
        relay,
        snapshot,
        telemetry,
        telemetry_current,
        inventory,
        profile,
        controller,
        parameter_access,
        parameter_current,
        parameter_starting,
        catalog,
    )


def dashboard_entry_health(entry, engineering, context):
    (
        _,
        snapshot,
        _,
        telemetry_current,
        _,
        profile,
        _,
        parameter_access,
        parameter_current,
        parameter_starting,
        catalog,
    ) = context
    capture = entry.runtime_data.capture if engineering else None
    return {
        "telemetry": bool(entry.runtime_data.coordinator.last_update_success),
        "parameter_access": parameter_access,
        "parameter_current": parameter_current,
        "parameter_starting": parameter_starting,
        "generic_controller": (
            telemetry_current
            and profile is None
            and not (snapshot and snapshot.controller)
        ),
        "parameter_observed_at": (
            snapshot.observed_at.isoformat()
            if snapshot and snapshot.observed_at
            else None
        ),
        "catalogue": catalog is not None,
        "selector_coverage": (snapshot.selector_coverage if snapshot else {}),
        "selector_wait_reason": (
            selector_wait_reason(entry.runtime_data) if engineering else None
        ),
        "refresh_incomplete": bool(snapshot and snapshot.incomplete),
        "refresh_failed": bool(snapshot and snapshot.failed_objects),
        "checkpoint": entry.runtime_data.checkpoint_error,
        "checkpoint_attention": checkpoint_attention(entry.runtime_data),
        **(
            {
                "capture": {
                    "status": capture.status,
                    "scanned": capture.offset,
                    "total": len(capture.candidates),
                    "error": ERROR_CODES.get(capture.error, "parameter_error")
                    if capture.error
                    else None,
                    "retry_count": capture.retry_count,
                    "retry_in_seconds": capture.retry_in_seconds,
                    "pause_requested": (
                        capture.status in ("running", "recovering")
                        and entry.runtime_data.stop_capture
                    ),
                }
            }
            if capture
            else {}
        ),
    }


def native_sensor_observation(state, value=None, stamp=None, unit=None):
    """Native HA measurement authority, with the established raw fallback."""
    attrs = getattr(state, "attributes", {})
    # Native state is the selected observation authority, including
    # equivalent HTTP routes and VBus fallback. Historical cache
    # remains a fallback when HA has not published attributes.
    if attrs.get("observed_at"):
        observed = attrs["observed_at"]
        if state.state not in ("unknown", "unavailable"):
            unit = attrs.get("unit_of_measurement")
            try:
                value = float(state.state) if unit else state.state
            except (TypeError, ValueError):
                value = state.state
        elif "last_observed_value" in attrs:
            value = attrs["last_observed_value"]
            unit = attrs.get("unit_of_measurement", unit)
        else:
            observed = None
    else:
        observed = None
    if "observed_at" in attrs and observed is None:
        # Explicit native absence must not resurrect a raw
        # historical packet value as a valid observation.
        value = stamp = None
    return value, stamp, unit, observed


def dashboard_registry_scope(registered, devices, entry_id, user):
    """The same registry owner and READ permission for full and native updates."""
    for row in registered:
        if (
            row is None
            or row.platform != DOMAIN
            or row.config_entry_id != entry_id
            or row.disabled_by is not None
            or row.hidden_by is not None
            or not row.device_id
        ):
            continue
        device = devices.async_get(row.device_id)
        if (
            not device
            or not device_belongs_to_entry(device, entry_id)
            or not any(domain == DOMAIN for domain, _ in device.identifiers)
        ):
            continue
        yield row, device, user.permissions.check_entity(row.entity_id, POLICY_READ)


def dashboard_objects(hass, user, target_entry=None, target_entity=None):
    """One scoped projection of existing device and entity registry objects."""
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    installations = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        if target_entry is not None and entry.entry_id != target_entry:
            continue
        if not enabled(entry):
            continue
        engineering = engineering_enabled(entry, user)
        context = dashboard_entry_context(entry)
        (
            _relay,
            snapshot,
            telemetry,
            telemetry_current,
            inventory,
            profile,
            controller,
            _parameter_access,
            parameter_current,
            parameter_starting,
            catalog,
        ) = context
        native_functions = (
            snapshot.native_functions(catalog)
            if parameter_current and target_entity is None
            else {}
        )
        native_switches = (
            native_switch_registration_plan(
                hass,
                entry.entry_id,
                controller,
                inventory,
                snapshot,
                catalog,
            )[0]
            if parameter_current and target_entity is None and controller is not None
            else {}
        )
        conflicting_slots = conflicting_function_slots(native_functions, profile)
        controls = snapshot.configuration if snapshot else {}
        relays = snapshot.capabilities if snapshot else {}
        static_settings = (
            {setting.name: setting for setting in snapshot.profile.settings}
            if snapshot and snapshot.profile
            else {}
        )
        objects = {}
        object_owners = {}
        gateway_serial = (telemetry.api.product_details or {}).get("serial")
        observed_by_key = {}
        for native in inventory:
            observed_by_key.setdefault(native.native_key, []).append(native)
        observed_keys = {f"vbus:{key}" for key in observed_by_key}
        group_addresses = (
            {group.address for group in profile.groups} if profile else set()
        )
        controller_devices = tuple(
            native
            for native in inventory
            if controller is not None
            and native.serial == controller.serial
            and native.channel == controller.channel
            and native.address in group_addresses
        )
        assignments = {}
        retained_assignments = {}
        semantic_sources = {}
        visible_devices = {}
        observations = {}
        capability_identities = {}
        module_route_presence = {}
        equivalent_identity_groups = {}
        registered = (
            er.async_entries_for_config_entry(registry, entry.entry_id)
            if target_entity is None
            else (registry.async_get(target_entity),)
        )
        # Single-control authorization needs no sensor routing or alias scan.
        # Non-sensor controls use the exact same row/access logic below.
        if target_entity is None:
            registered_uids = {
                row.unique_id
                for row in registered
                if row.config_entry_id == entry.entry_id
                and row.platform == DOMAIN
                and row.entity_id.startswith("sensor.")
            }
            # One synchronous projection uses a single set of native source
            # maps. Do not revalidate the cached snapshot for each sensor row.
            capability_identities = telemetry.capability_identities
            module_route_presence = telemetry.module_route_presence
            equivalent_identity_groups = telemetry.equivalent_sensor_identity_groups
            for key, (endpoint, timestamp) in telemetry.telemetry_observations.items():
                serial = endpoint.product_details["serial"]
                for uid in registered_sensor_ids(
                    registry,
                    entry.entry_id,
                    serial,
                    key,
                    registered_uids=registered_uids,
                ):
                    observations.setdefault(uid, []).append((key, endpoint, timestamp))
            # A newly reported fault may have no valid historical observation.
            # Retain exact source metadata for classification, not a value or stamp.
            for key, endpoint in (telemetry.data or {}).items():
                if key in telemetry.telemetry_observations or not (
                    reserved_temperature(endpoint)
                    or key in telemetry.unobserved_module_keys
                ):
                    continue
                serial = endpoint.product_details["serial"]
                for uid in registered_sensor_ids(
                    registry,
                    entry.entry_id,
                    serial,
                    key,
                    registered_uids=registered_uids,
                ):
                    observations.setdefault(uid, []).append((key, endpoint, None))
        visible_rows = []
        for row, device, readable in dashboard_registry_scope(
            registered, devices, entry.entry_id, user
        ):
            if not readable:
                continue
            state = hass.states.get(row.entity_id)
            known, stamp = (
                snapshot.last_observation(row.unique_id) if snapshot else (None, None)
            )
            setting = getattr(known, "setting", None)
            if not setting and state:
                setting = static_settings.get(state.attributes.get("parameter"))
            relay_control = row.unique_id in relays or (
                row.entity_id.startswith("select.")
                and row.unique_id.endswith("_mode")
                and setting is None
            )
            routes = observations.get(row.unique_id, ())
            identities = [capability_identities.get(key, "") for key, _, _ in routes]
            command = (
                row.entity_id.startswith("sensor.")
                and bool(identities)
                and all("/command/" in identity for identity in identities)
            )
            resistance = (
                row.entity_id.startswith("sensor.")
                and not row.name
                and bool(identities)
                and all(identity.endswith("/resistance") for identity in identities)
            )
            diagnostic = next(
                (
                    kind
                    for kind in (
                        "http_communication",
                        "vbus_communication",
                        "vbus_performance",
                        "vbus_performance_test",
                    )
                    if row.unique_id == f"{entry.entry_id}_{kind}"
                ),
                None,
            )
            recovery = relay_control and relay_auto_recovery(
                state, relays.get(row.unique_id)
            )
            access = capability_access(
                row,
                setting,
                state,
                user,
                engineering,
                relay=relay_control,
                relay_recovery=recovery,
                command=command,
                technical=resistance,
                diagnostic=diagnostic is not None,
            )
            if access is None:
                continue
            visible_rows.append(
                (
                    row,
                    device,
                    state,
                    known,
                    stamp,
                    setting,
                    relay_control,
                    recovery,
                    access,
                    command,
                )
            )
        # Apply the same native identity grouping only after permission and
        # visibility filtering. A denied primary cannot disclose its state.
        current = telemetry.data or {} if telemetry_current else {}
        duplicates = set()
        display_names = {}
        if target_entity is None:
            for group in canonical_sensor_groups(
                (row for row, *_ in visible_rows),
                entry.entry_id,
                {**telemetry.historical_data, **current},
                equivalent_identity_groups,
            ):
                primary = canonical_sensor_primary(group)
                # The cohort already passed ACL and visibility checks. A user
                # label on an equivalent alias is not a new identity or value.
                name = canonical_sensor_display_name(group, primary)
                if name:
                    display_names[primary.entity_id] = name
                duplicates.update(row.entity_id for row in group if row != primary)
        visible_targets = {}
        for row, device, *_ in visible_rows:
            if row.entity_id in duplicates:
                continue
            for identifier in device.identifiers:
                if identifier[0] == DOMAIN:
                    visible_targets.setdefault(identifier, {})[device.id] = device
        for (
            row,
            device,
            state,
            known,
            stamp,
            setting,
            relay_control,
            recovery,
            access,
            command,
        ) in visible_rows:
            if row.entity_id in duplicates:
                continue
            cap = controls.get(row.unique_id)
            value = getattr(known, "value", None)
            observed_setting = getattr(known, "setting", None)
            unit = observed_setting.unit if observed_setting else None
            if row.entity_id.startswith("sensor."):
                matches = [
                    (endpoint, timestamp)
                    for key, endpoint, timestamp in observations.get(row.unique_id, ())
                    if (
                        (
                            DOMAIN,
                            f"{endpoint.product_details['serial']}_{endpoint.bus_src}",
                        )
                        in device.identifiers
                        or (
                            (route := http_field_identity(key, endpoint)) is not None
                            and (DOMAIN, f"vbus:{route[0].native_key}")
                            in device.identifiers
                        )
                        or (
                            (logical := capability_identities.get(key))
                            and (DOMAIN, f"vbus:{capability_device_key(logical)}")
                            in device.identifiers
                        )
                    )
                ]
                if len(matches) == 1:
                    endpoint, stamp = matches[0]
                    unit = endpoint.unit
                    value = measurement_value(endpoint, unit)
                    if value is None:
                        stamp = None
                value, stamp, unit, observed = native_sensor_observation(
                    state, value, stamp, unit
                )
            else:
                observed = None
            depth, control = access
            routes = observations.get(row.unique_id, ())
            presence = {module_route_presence.get(key) for key, _, _ in routes}
            historical_command = (
                command
                and depth == "engineering"
                and not control
                and bool(presence)
                and presence <= {"not_observed", "previously_observed_unavailable"}
            )
            source_only = presence == {"not_observed"} or historical_command
            availability = capability_availability(
                state,
                setting,
                cap,
                telemetry_current or depth == "diagnostics",
                parameter_current,
                historical_command=historical_command,
            )
            native_reason = getattr(state, "attributes", {}).get("Measurement status")
            if availability != "available" and not native_reason:
                if telemetry_current and presence == {"not_observed"}:
                    availability = "module_not_observed"
                elif telemetry_current and presence == {
                    "previously_observed_unavailable"
                }:
                    availability = "previously_observed_unavailable"
            if (
                not native_reason
                and availability
                not in (
                    "available",
                    "module_not_observed",
                    "previously_observed_unavailable",
                )
                and row.entity_id.startswith("sensor.")
                and routes
                and all(endpoint.unit in ("°C", "°F") for _, endpoint, _ in routes)
                and not any(
                    measurement_value(history[0], history[0].unit) is not None
                    for key, _, _ in routes
                    for alias in equivalent_identity_groups.get(key, (key,))
                    if (history := telemetry.telemetry_observations.get(alias))
                )
            ):
                # HA may omit extra attributes on unavailable states. The
                # same exact native history still distinguishes never-measured
                # inputs from real measured sensors that subsequently failed.
                availability = "input_unconfirmed"
                value = stamp = observed = None
            if availability == "requirements_not_confirmed" and snapshot and known:
                reason = snapshot.property_quality(row.unique_id)
                if reason != "available":
                    availability = reason
            section = capability_section(
                setting, state, confirmed=bool(cap and availability == "available")
            )
            role, priority = capability_role(setting, state, depth)
            discovery_id = f"{entry.entry_id}_configuration_discovery"
            if row.unique_id == discovery_id:
                role = "configuration_discovery"
            elif row.unique_id == discovery_id + "_status":
                role = "configuration_discovery_status"
            elif row.unique_id == discovery_id + "_progress":
                role = "configuration_discovery_progress"
            if command:
                role = "module_command"
            if depth == "diagnostics":
                section = "diagnostics"
                role = row.unique_id.removeprefix(f"{entry.entry_id}_")
            if routes and all(
                capability_identities.get(key, "").endswith("/volume/total")
                for key, _, _ in routes
            ):
                section = "energy"
            output_number = None
            if relay_control and known is not None:
                section, role = "outputs", "relay_mode"
                output_number = known.number
            elif (
                row.entity_id.startswith("sensor.")
                and routes
                and all(
                    capability_identities.get(key, "").endswith("/actual_speed")
                    for key, _, _ in routes
                )
            ):
                numbers = {
                    capability_identities[key].split("/")[-2] for key, _, _ in routes
                }
                if len(numbers) == 1:
                    output_number = int(next(iter(numbers)).removeprefix("R"))
                    section, role = "outputs", "actual_speed"
            # The registry is the native owner, including a retained legacy
            # association that still needs a reviewed migration.
            binding = cap or known
            kind = object_kind(setting)
            # HQM properties retain their native registry owner. The HA
            # mapper, not the dashboard, reconciles the exact meter binding.
            on_controller = dashboard_device_matches(
                device, getattr(binding, "controller", None)
            )
            if on_controller or (kind and kind[0] == "meter" and binding is None):
                # A legacy registry association does not redefine hardware.
                # The native mapper, not the dashboard, corrects the owner.
                kind = None
            route_category = (
                dashboard_route_category(device, routes, profile, controller, inventory)
                if row.entity_id.startswith("sensor.")
                else None
            )
            asset = objects.setdefault(
                device.id,
                {
                    "id": device.id,
                    "name": device.name_by_user or device.name or "RESOL",
                    "renamed": bool(device.name_by_user),
                    "native_name": device.name or "RESOL",
                    "native_serial": (
                        device.serial_number
                        if device.serial_number
                        and (
                            any(
                                domain == DOMAIN and identifier.startswith("gateway:")
                                for domain, identifier in device.identifiers
                            )
                            or device.serial_number != gateway_serial
                        )
                        else None
                    ),
                    "category": (
                        "gateway"
                        if any(
                            domain == DOMAIN and identifier.startswith("gateway:")
                            for domain, identifier in device.identifiers
                        )
                        else "physical"
                    ),
                    "physical_owner": None,
                    "native_present": any(
                        domain == DOMAIN and identifier in observed_keys
                        for domain, identifier in device.identifiers
                    ),
                    "rename_allowed": bool(user.is_admin),
                    "capabilities": [],
                    "object_kind": None,
                    "object_number": None,
                    "object_confirmed": False,
                },
            )
            # The native read-only inventory entity establishes the slot
            # even when this function has no writable configuration entity.
            if controller is not None and state is not None:
                native_slot = state.attributes.get("native_function_slot")
                prefix = (
                    f"{controller.serial}_{controller.channel:02X}_"
                    f"{controller.address:04X}"
                )
                if (
                    native_slot in native_functions
                    and row.unique_id == f"{prefix}_function_{native_slot}_inventory"
                    and state.state not in ("unknown", "unavailable")
                ):
                    role = "function_inventory"
                    asset["category"] = "logical"
                    asset.setdefault("_native_slots", set()).add(native_slot)
                    object_owners.setdefault(device.id, set()).update(
                        (
                            f"vbus:{controller.native_key}",
                            physical_identifier(hass, controller)[1],
                        )
                    )
            for domain, identifier in device.identifiers:
                if domain == DOMAIN:
                    visible_devices.setdefault(identifier, set()).add(device.id)
            input_port = None
            if (
                not source_only
                and row.entity_id.startswith("sensor.")
                and route_category != "source"
                and routes
                and all(key in capability_identities for key, _, _ in routes)
            ):
                identities = {capability_identities[key] for key, _, _ in routes}
                if len(identities) == 1:
                    identity = next(iter(identities))
                    if any(
                        dashboard_device_matches(device, native)
                        for native in observed_by_key.get(
                            capability_device_key(identity), ()
                        )
                    ):
                        input_port = physical_input_port(identity)
                        if availability == "available":
                            semantic_sources.setdefault(identity, set()).add(
                                (device.id, row.entity_id)
                            )
            if (
                row.entity_id.startswith("binary_sensor.")
                and (native_switch := native_switches.get(row.unique_id)) is not None
                and native_switch[0].id == device.id
            ):
                evidence = native_switch[2]
                identity = (
                    f"{controller.key_for_address(evidence['address'])}/"
                    f"{evidence['port']}/switch_state"
                )
                input_port = physical_input_port(identity)
                if (
                    evidence["value"] is not None
                    and state is not None
                    and state.state == ("on" if evidence["value"] else "off")
                ):
                    semantic_sources.setdefault(identity, set()).add(
                        (device.id, row.entity_id)
                    )
                section, role = "inputs", "measurement"
            confirmed = bool(cap and availability == "available")
            if route_category and asset["category"] == "physical":
                asset["category"] = route_category
                if route_category == "logical":
                    object_owners.setdefault(device.id, set()).update(
                        (
                            f"vbus:{controller.native_key}",
                            physical_identifier(hass, controller)[1],
                        )
                    )
            program_reference = None
            if confirmed:
                relations = assignments.setdefault(device.id, set())
                active, withdrawn = snapshot.capability_relationships(cap, catalog)
                if setting.native_slot and setting.native_slot[0] in conflicting_slots:
                    withdrawn.update(active)
                    active.clear()
                relations.update(active)
                if withdrawn:
                    retained_assignments.setdefault(device.id, set()).update(withdrawn)
                if (
                    setting.timer_reference
                    and (
                        "weekly_reference",
                        setting.timer_reference.name,
                        cap.program_reference,
                    )
                    in active
                ):
                    program_reference = cap.program_reference
            elif setting and known:
                retained = retained_assignments.setdefault(device.id, set())
                retained.update(known.assignment_observations)
                if setting.timer_reference and known.program_reference:
                    retained.add(
                        (
                            "weekly_reference",
                            setting.timer_reference.name,
                            known.program_reference,
                        )
                    )
            if kind:
                asset["category"] = "logical"
                if setting.native_slot:
                    asset.setdefault("_native_slots", set()).add(setting.native_slot[0])
                binding = cap or known
                owner = getattr(binding, "controller", None)
                if owner is not None:
                    object_owners.setdefault(device.id, set()).update(
                        (
                            f"vbus:{owner.native_key}",
                            physical_identifier(hass, owner)[1],
                        )
                    )
                activity = configured_activity(
                    setting, cap, availability, parameter_current
                )
                if activity is not None:
                    asset.setdefault("_activity", set()).add(activity)
            if kind and (
                not asset["object_kind"]
                or (confirmed and not asset["object_confirmed"])
                or (confirmed == asset["object_confirmed"] and kind[0] == "solid_fuel")
            ):
                asset["object_kind"], asset["object_number"] = kind
                asset["object_confirmed"] = confirmed
            translation_key, placeholders = (
                configuration_name(setting) if setting else (None, {})
            )
            asset["capabilities"].append(
                {
                    "entity_id": row.entity_id,
                    "name": display_names.get(row.entity_id)
                    or row.name
                    or row.original_name
                    or "RESOL",
                    "renamed": bool(display_names.get(row.entity_id) or row.name),
                    "kind": row.entity_id.split(".", 1)[0],
                    "section": section,
                    "depth": depth,
                    "role": role,
                    "output_number": output_number,
                    **({"input_port": input_port} if input_port else {}),
                    "transport_only": source_only or route_category == "source",
                    "priority": priority,
                    "linked_program": program_reference,
                    "availability": availability,
                    "verification_pending": bool(
                        telemetry_current
                        and (parameter_current or parameter_starting)
                        and availability
                        in (
                            "unknown",
                            "unavailable",
                            "requirements_not_confirmed",
                            "parameter_unavailable",
                        )
                        and pending_control_verification(
                            snapshot, row.unique_id, setting
                        )
                    ),
                    "last_observed_value": (
                        OBSERVED_MODES.get(known.value)
                        if relay_control and known
                        else value
                    ),
                    "last_observed_at": observed
                    or (stamp.isoformat() if stamp else None),
                    "last_observed_unit": unit,
                    "native_label": setting.label if setting else None,
                    "translation_key": translation_key,
                    "translation_placeholders": placeholders,
                    **(
                        {
                            "parameter": setting.name,
                            "reference_index": setting.index,
                            "source_address": (
                                f"0x{cap.device.address:04X}" if cap else None
                            ),
                            "controller_address": (
                                f"0x{cap.controller.address:04X}" if cap else None
                            ),
                            "live_reference_context": (
                                dict(cap.reference_context)
                                if cap and availability == "available"
                                else {}
                            ),
                        }
                        if engineering and setting
                        else {
                            "parameter": relays[row.unique_id].name,
                            "reference_index": relays[row.unique_id].index,
                        }
                        if engineering and row.unique_id in relays
                        else {}
                    ),
                    **(telemetry_evidence(state) if engineering else {}),
                    "control": control,
                    "return_auto_only": bool(control and recovery),
                    **(
                        {"change": change}
                        if user.is_admin
                        and setting
                        and setting.save
                        and (
                            change := configuration_change_view(
                                entry.runtime_data.configuration_changes.get(
                                    row.unique_id
                                ),
                                cap if availability == "available" else None,
                            )
                        )
                        else {}
                    ),
                    "schedule": bool(setting and setting.weekly_slot is not None),
                    "program": setting.weekly_slot if setting else None,
                    "day": (
                        setting.name.rsplit("_Tag", 1)[-1].split("_", 1)[0]
                        if setting and setting.weekly_slot is not None
                        else None
                    ),
                    "shared_references": (
                        [weekly_owner_label(owner) for owner in cap.owners]
                        if cap and setting and setting.weekly_slot is not None
                        else []
                    ),
                    "reference_token": (
                        cap.weekly_review_token
                        if cap and setting and setting.weekly_slot is not None
                        else None
                    ),
                }
            )
        for asset in objects.values():
            device = devices.async_get(asset["id"])
            if (
                device
                and asset["category"] == "physical"
                and not any(
                    dashboard_device_matches(device, native)
                    for native in controller_devices
                )
            ):
                # Preserve native logical identity even while its settings
                # are unavailable. This is the existing registry identifier,
                # not a guessed device based on its display name.
                for domain, identifier in device.identifiers:
                    if domain != DOMAIN:
                        continue
                    match = re.fullmatch(
                        r"(.+)_([0-9A-F]{2})_([0-9A-F]{4})_(?:function|weekly)_.+",
                        identifier,
                    )
                    if match:
                        asset["category"] = "logical"
                        object_owners.setdefault(asset["id"], set()).add(
                            "vbus:" + "/".join(match.groups())
                        )
            if asset["category"] == "logical":
                owners = {
                    owner_id
                    for identifier in object_owners.get(asset["id"], ())
                    for owner_id in visible_devices.get(identifier, ())
                    if owner_id in objects
                    and objects[owner_id]["category"] == "physical"
                }
                # HQM and existing native physical children already carry
                # their positively established parent in the HA registry.
                if not owners and not object_owners.get(asset["id"]):
                    parent = objects.get(device.via_device_id) if device else None
                    if parent and parent["category"] == "physical":
                        owners.add(parent["id"])
                if len(owners) == 1:
                    asset["physical_owner"] = next(iter(owners))
                asset["native_serial"] = None
            slots = asset.pop("_native_slots", set())
            if len(slots) == 1 and asset["category"] == "logical":
                asset["native_slot"] = next(iter(slots))
                # The controller-scoped inventory projector alone attaches
                # current selector evidence to a unique native object.
            asset["network_status"] = network_object_status(
                asset, telemetry_current, parameter_current
            )
            asset.pop("native_present", None)
            inherit_object_section(asset)
        native_owners = {}
        if native_functions and profile is not None and controller is not None:
            plan = native_function_device_plan(
                devices,
                {
                    device.id
                    for device in exclusive_entry_devices(devices, entry.entry_id)
                },
                controller,
                profile,
                inventory,
                native_functions,
            )
            native_owners = {
                slot: target.id
                for slot, (_, target) in plan.items()
                if target is not None
            }
        conflicting_slots.update(
            project_native_inventory(
                objects, native_functions, controller, visible_targets, native_owners
            )
            or ()
        )
        stored_assignments = {}
        physical = (
            visible_native_device(controller, visible_targets) if controller else None
        )
        for asset in objects.values():
            if asset.pop("_native_owner_conflict", False) or (
                physical is not None
                and asset.get("physical_owner") == physical.id
                and asset.get("native_slot") in conflicting_slots
            ):
                asset["network_status"] = "unresolved"
                reconcile_native_relationships(
                    asset, assignments, retained_assignments, (), False
                )
        if native_functions and (user.is_admin or assignments) and physical is not None:
            assets_by_slot = {}
            for asset in objects.values():
                slot = asset.get("native_slot")
                if (
                    slot in native_functions
                    and asset.get("physical_owner") == physical.id
                    and asset.get("native_function") == native_functions[slot]
                ):
                    assets_by_slot.setdefault(slot, []).append(asset)
            admitted_by_slot, stored = snapshot.native_function_relationships(
                catalog, native_functions
            )
            for slot, function in native_functions.items():
                if function["status"] != "configured" or slot in conflicting_slots:
                    continue
                matches = assets_by_slot.get(slot, ())
                if len(matches) != 1:
                    continue
                asset_id = matches[0]["id"]
                # Native role admission is authoritative for both admin
                # and resident; only admins gain independent read-only roles.
                names = {name for _, name, _ in assignments.get(asset_id, ())}
                reconcile_native_relationships(
                    matches[0],
                    assignments,
                    retained_assignments,
                    admitted_by_slot.get(slot, ()),
                    user.is_admin,
                )
                names.update(name for _, name, _ in assignments.get(asset_id, ()))
                # Required independent roles stay visible as unresolved
                # in the administrator's ordinary function view.
                evidence = scoped_native_reference_evidence(
                    stored.get(slot, ()),
                    names,
                    engineering,
                    user.is_admin,
                    snapshot,
                    catalog,
                    slot,
                    function,
                )
                if evidence:
                    stored_assignments[asset_id] = evidence
        controller_reference_asset = None
        if (
            parameter_current
            and target_entity is None
            and user.is_admin
            and physical is not None
            and physical.id in objects
            and objects[physical.id]["category"] == "physical"
            and controller_reference_owner_readable(
                hass, registry, entry.entry_id, controller, physical.id, user
            )
        ):
            admitted, stored = snapshot.native_controller_relationships(
                catalog, functions=native_functions
            )
            if stored:
                controller_reference_asset = physical.id
                assignments.setdefault(physical.id, set()).update(admitted)
                stored_assignments.setdefault(physical.id, set()).update(stored)
        output_sources = (
            relay_output_sources(
                relays,
                entry.runtime_data.coordinator.observed_inventory,
                visible_devices,
            )
            if assignments
            else {}
        )
        reference_sources = (
            native_reference_sources(
                {
                    relation
                    for rows in (*assignments.values(), *stored_assignments.values())
                    for relation in rows
                },
                snapshot,
                catalog,
                semantic_sources,
                functions=native_functions if target_entity is None else None,
            )
            if parameter_current and (assignments or stored_assignments)
            else {}
        )
        parameter_names = {
            row.entity_id: setting.name
            for row, _, _, _, _, setting, *_ in visible_rows
            if setting
        }
        relationship_targets = relationship_target_index(objects.values())
        for asset in objects.values():
            function = asset.get("native_function")
            presentation = None
            if snapshot is not None and function:
                slot = asset.get("native_slot")

                def presentation(
                    name,
                    slot=slot,
                    function=function,
                    catalog=catalog if parameter_current else None,
                    snapshot=snapshot,
                ):
                    return snapshot.native_function_property_presentation(
                        catalog, slot, function, name
                    )

                for row in asset["capabilities"]:
                    row.update(presentation(parameter_names.get(row["entity_id"])))
            if asset["id"] == controller_reference_asset:

                def presentation(name, snapshot=snapshot, catalog=catalog):
                    return snapshot.native_controller_reference_presentation(
                        catalog, name
                    )

            current_assignments = assignments.get(asset["id"], ())
            current_stored = stored_assignments.get(asset["id"], ())
            asset["relations"] = project_assignments(
                current_assignments,
                output_sources,
                engineering,
                retained_assignments.get(asset["id"], ()),
                {
                    **{
                        relation: reference_sources[relation]
                        for relation in (*current_assignments, *current_stored)
                        if relation in reference_sources
                    },
                    **weekly_reference_sources(
                        asset,
                        objects.values(),
                        current_assignments,
                        targets=relationship_targets,
                    ),
                    **function_reference_sources(
                        asset,
                        objects.values(),
                        current_assignments,
                        reference_sources,
                        targets=relationship_targets,
                    ),
                },
                current_stored,
                (
                    snapshot.native_reference_quality(catalog, current_stored)
                    if parameter_current and catalog is not None
                    else {}
                ),
                presentation=presentation,
            )
        if objects:
            installations.append(
                {
                    "id": entry.entry_id,
                    "name": entry.title or "RESOL",
                    "settings": bool(user.is_admin),
                    **(
                        {
                            "installation_configuration": installation_configuration(
                                entry
                            )
                        }
                        if user.is_admin and target_entity is None
                        else {}
                    ),
                    "engineering": engineering,
                    "health": dashboard_entry_health(entry, engineering, context),
                    "objects": sorted(
                        objects.values(), key=lambda asset: asset["name"]
                    ),
                }
            )
    return installations


@websocket_api.websocket_command({vol.Required("type"): "deltasol/dashboard/list"})
@websocket_api.async_response
async def ws_dashboard_list(hass, connection, msg):
    connection.send_result(msg["id"], dashboard_objects(hass, connection.user))


def dashboard_observation_baseline(hass, user, entry, installation, prior=None):
    """Describe inputs of the existing subscription projection, not a new model.

    Recheck the complete native registry and ACL on every candidate renewal.
    Only the same source/layout, parameter snapshot, health and scope can
    reuse already sent relationships. A structural event skips this path.
    """
    if not enabled(entry) or not installation:
        return None
    context = dashboard_entry_context(entry)
    relay, snapshot, telemetry, current, inventory, _, _, _, _, _, catalog = context
    engineering = engineering_enabled(entry, user)
    health = dashboard_entry_health(entry, engineering, context)
    if (
        not current
        or engineering != installation["engineering"]
        or bool(user.is_admin) != installation["settings"]
        or (entry.title or "RESOL") != installation["name"]
        or health != installation["health"]
        or (
            user.is_admin
            and installation_configuration(entry)
            != installation.get("installation_configuration")
        )
    ):
        return None
    marker = (
        entry.runtime_data,
        relay,
        snapshot,
        catalog,
    )
    # Parameter snapshots are immutable. Native callbacks invalidating registry,
    # capture or configuration never enter the observation-only fast path.
    structure = (
        telemetry.structure_revision,
        tuple(inventory),
        frozenset(telemetry.unobserved_module_keys),
        (telemetry.api.product_details or {}).get("serial"),
        entry.runtime_data.configuration_changes.copy(),
    )
    if prior and (
        any(a is not b for a, b in zip(prior["marker"], marker, strict=True))
        or prior["structure"] != structure
    ):
        return None

    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    scope, states, sensor_uids = [], {}, {}
    for row, device, readable in dashboard_registry_scope(
        er.async_entries_for_config_entry(registry, entry.entry_id),
        devices,
        entry.entry_id,
        user,
    ):
        control = (
            readable
            and not row.entity_id.startswith(("sensor.", "binary_sensor."))
            and user.permissions.check_entity(row.entity_id, POLICY_CONTROL)
        )
        scope.append((row, device, readable, control))
        if readable:
            states[row.entity_id] = hass.states.get(row.entity_id)
            if row.entity_id.startswith("sensor."):
                sensor_uids[row.unique_id] = row.entity_id
    if prior and prior["scope"] != scope:
        return None

    if prior:
        raw_keys = prior["raw_keys"]
    else:
        uncertain = set()
        for asset in installation["objects"]:
            for row in asset["capabilities"]:
                state = states.get(row["entity_id"])
                # Only a usable, positively dated HA observation supersedes
                # every raw value and unit in the existing row projection.
                if row["kind"] == "sensor" and (
                    not state
                    or state.state in ("unknown", "unavailable")
                    or not state.attributes.get("observed_at")
                ):
                    uncertain.add(row["entity_id"])
        raw_keys = {
            key
            for key, endpoint in {
                **telemetry.historical_data,
                **(telemetry.data or {}),
            }.items()
            if any(
                sensor_uids.get(uid) in uncertain
                for uid in registered_sensor_ids(
                    registry,
                    entry.entry_id,
                    endpoint.product_details["serial"],
                    key,
                    registered_uids=sensor_uids,
                )
            )
        }
        # The canonical unavailable-temperature decision also consults
        # exact historical equivalents, including a non-displayed alias.
        equivalents = telemetry.equivalent_sensor_identity_groups
        raw_keys.update(
            alias for key in tuple(raw_keys) for alias in equivalents.get(key, ())
        )
    # For rows still depending on raw fallback, even a new timestamp or
    # unavailable/sentinel observation requires the canonical full projection.
    raw = {}
    for key in raw_keys:
        history = telemetry.telemetry_observations.get(key)
        endpoint = (telemetry.data or {}).get(key)
        raw[key] = (
            (history[0].value, history[0].unit, history[1]) if history else None,
            (endpoint.value, endpoint.unit) if endpoint else None,
        )
    if prior and prior["raw"] != raw:
        return None
    return {
        "marker": marker,
        "structure": structure,
        "scope": scope,
        "states": states,
        "raw_keys": raw_keys,
        "raw": raw,
    }


def dashboard_observation_update(installation, before, after):
    """Reuse the authorized previous projection for exact numeric-only changes."""
    projected = [
        row for asset in installation["objects"] for row in asset["capabilities"]
    ]
    rows = {row["entity_id"]: row for row in projected}
    if len(rows) != len(projected):
        return None
    replacements = {}
    if before["states"].keys() != after["states"].keys():
        return None
    for entity_id, state in after["states"].items():
        old = before["states"][entity_id]
        if state is old or (
            state is not None
            and old is not None
            and state.state == old.state
            and state.attributes == old.attributes
        ):
            continue
        row = rows.get(entity_id)
        if not row or state is None or old is None:
            return None
        if (
            row["depth"] == "diagnostics"
            and row["kind"] == "sensor"
            and not row["control"]
            and row["role"]
            in (
                "http_communication",
                "vbus_communication",
                "vbus_performance",
                "vbus_performance_test",
            )
            and state.state == old.state
            and all(
                state.attributes.get(key) == old.attributes.get(key)
                for key in ("parameter", "native_function_slot", "native_relationships")
            )
            and native_sensor_observation(state) == native_sensor_observation(old)
            and telemetry_evidence(state) == telemetry_evidence(old)
            and capability_availability(state, None, None, True, True)
            == capability_availability(old, None, None, True, True)
        ):
            # These native communication entities expose their changing
            # counters directly to HA; the authorized row contains no counter
            # copy. No structural input to the row has changed.
            continue
        if (
            row["kind"] != "sensor"
            or row["control"]
            or row["availability"] != "available"
            or row["role"] == "function_inventory"
            or state.attributes.get("native_function_slot")
            or not old.attributes.get("observed_at")
            or not state.attributes.get("observed_at")
            or state.state in ("unknown", "unavailable")
            or old.state in ("unknown", "unavailable")
        ):
            return None
        # These timestamps/age are observation metadata, not role, ACL,
        # availability, source, unit or applicability. HA still publishes all
        # original attributes directly. Everything else reconciles fully.
        volatile = {"observed_at", "packet_at", "Last Updated", "packet_age_seconds"}
        if {k: v for k, v in old.attributes.items() if k not in volatile} != {
            k: v for k, v in state.attributes.items() if k not in volatile
        }:
            return None
        value, _, unit, observed = native_sensor_observation(state)
        old_value, _, old_unit, old_observed = native_sensor_observation(old)
        if (
            not (
                (
                    type(value) in (int, float)
                    and type(old_value) in (int, float)
                    and isfinite(value)
                    and isfinite(old_value)
                )
                or (
                    type(value) is str
                    and value == old_value
                    and not unit
                    and not old_unit
                )
            )
            or row["last_observed_value"] != old_value
            or row["last_observed_at"] != old_observed
            or row["last_observed_unit"] != old_unit
            or unit != old_unit
            or capability_availability(state, None, None, True, True) != "available"
        ):
            return None
        replacements[entity_id] = {
            **row,
            "last_observed_value": value,
            "last_observed_at": observed,
        }
    if not replacements:
        return installation
    return {
        **installation,
        "objects": [
            {
                **asset,
                "capabilities": [
                    replacements.get(row["entity_id"], row)
                    for row in asset["capabilities"]
                ],
            }
            if any(row["entity_id"] in replacements for row in asset["capabilities"])
            else asset
            for asset in installation["objects"]
        ],
    }


def dashboard_projection_update(previous, current):
    """Reuse the previous sent projection; send replacements, not inferred values.

    A changed installation or device identity/order requires a complete snapshot.
    A changed capability list requires the complete owning object. Ordinary
    readings replace only their exact existing row. No additional cache or I/O.
    """
    if previous is None or [row["id"] for row in previous] != [
        row["id"] for row in current
    ]:
        return current
    patches = []
    for before, after in zip(previous, current, strict=True):
        if before == after:
            continue
        if before.keys() != after.keys():
            return current
        old_objects = before["objects"]
        new_objects = after["objects"]
        if [row["id"] for row in old_objects] != [row["id"] for row in new_objects]:
            return current
        fields = {
            key: value
            for key, value in after.items()
            if key != "objects" and value != before[key]
        }
        objects = []
        rows = []
        for old, new in zip(old_objects, new_objects, strict=True):
            if old == new:
                continue
            old_rows = old["capabilities"]
            new_rows = new["capabilities"]
            if (
                old.keys() != new.keys()
                or any(
                    value != old[key]
                    for key, value in new.items()
                    if key != "capabilities"
                )
                or [row["entity_id"] for row in old_rows]
                != [row["entity_id"] for row in new_rows]
            ):
                objects.append(new)
                continue
            # Duplicate entity identities cannot safely address a row patch.
            if len({row["entity_id"] for row in new_rows}) != len(new_rows):
                objects.append(new)
                continue
            changed = [
                row
                for prior, row in zip(old_rows, new_rows, strict=True)
                if prior != row
            ]
            if changed:
                rows.append({"id": new["id"], "capabilities": changed})
        patches.append(
            {"id": after["id"], "fields": fields, "objects": objects, "rows": rows}
        )
    return {"patch": patches}


@websocket_api.websocket_command(
    {
        vol.Required("type"): "deltasol/dashboard/subscribe",
        vol.Optional("delta", default=False): bool,
    }
)
@callback
def ws_dashboard_subscribe(hass, connection, msg):
    """Publish authorized native updates, without polling or parallel state."""
    watched = {}
    pending = None
    previous = None
    previous_admin = None
    baselines = {}
    dirty = None
    closed = False

    @callback
    def schedule(*_):
        nonlocal dirty
        # Registry, configuration and lifecycle events invalidate the complete
        # authorized projection, including previously invisible entries.
        dirty = None
        queue()

    @callback
    def queue():
        nonlocal pending
        if not closed and pending is None:
            pending = hass.loop.call_later(0.1, publish)

    def entry_listener(entry_id):
        @callback
        def changed(*_):
            if dirty is not None:
                dirty.add(entry_id)
            queue()

        return changed

    @callback
    def publish():
        nonlocal pending, previous, previous_admin, dirty, baselines
        pending = None
        if closed:
            return
        entries = {
            entry.entry_id: entry for entry in hass.config_entries.async_entries(DOMAIN)
        }
        admin = getattr(connection.user, "is_admin", False)
        # Reuse only the existing subscription's authorized projection.
        # All entries recheck ACL, including residents and unchanged siblings.
        # Registry/lifecycle events and any uncertain native input take the
        # canonical full projection path, not an inferred partial structure.
        next_baselines = {}
        if (
            previous_admin == admin
            and previous
            and dirty
            and [item["id"] for item in previous]
            == [key for key, entry in entries.items() if enabled(entry)]
        ):
            projection = []
            for item in previous:
                key = item["id"]
                entry = entries[key]
                prior = baselines.get(key)
                current = (
                    dashboard_observation_baseline(
                        hass, connection.user, entry, item, prior
                    )
                    if prior is not None
                    else None
                )
                updated = (
                    dashboard_observation_update(item, prior, current)
                    if current is not None
                    else None
                )
                if updated is not None:
                    projection.append(updated)
                    next_baselines[key] = current
                else:
                    scoped = dashboard_objects(hass, connection.user, key)
                    projection.extend(scoped)
                    if scoped:
                        next_baselines[key] = dashboard_observation_baseline(
                            hass, connection.user, entry, scoped[0]
                        )
        else:
            projection = dashboard_objects(hass, connection.user)
            for item in projection:
                key = item["id"]
                next_baselines[key] = dashboard_observation_baseline(
                    hass, connection.user, entries[key], item
                )
        baselines = next_baselines
        dirty = set()
        previous_admin = admin
        visible = {item["id"] for item in projection}
        # Rebind when the native entry is loaded, removed, or reloaded.
        for entry_id, (entry, runtime, removers) in list(watched.items()):
            current = entries.get(entry_id)
            target = current.runtime_data if current and entry_id in visible else None
            if current is not entry or target is not runtime:
                for remove in removers:
                    remove()
                del watched[entry_id]
        for entry_id, entry in entries.items():
            if entry_id in watched:
                continue
            runtime = entry.runtime_data if entry_id in visible else None
            removers = [entry.async_on_state_change(schedule)]
            if runtime:
                # Visible native entities already own the coordinator cadence.
                changed = entry_listener(entry_id)
                removers.append(runtime.coordinator.async_add_listener(changed))
                if runtime.vbus_coordinator:
                    removers.append(
                        runtime.vbus_coordinator.async_add_listener(changed)
                    )
                runtime.capture_listeners.add(changed)
                removers.append(
                    lambda runtime=runtime, changed=changed: (
                        runtime.capture_listeners.discard(changed)
                    )
                )
            watched[entry_id] = (entry, runtime, removers)
        if projection != previous:
            update = (
                dashboard_projection_update(previous, projection)
                if msg.get("delta")
                else projection
            )
            previous = projection
            connection.send_event(msg["id"], update)

    subscriptions = [
        async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, schedule),
        hass.bus.async_listen("entity_registry_updated", schedule),
        hass.bus.async_listen("device_registry_updated", schedule),
    ]

    @callback
    def unsubscribe():
        nonlocal closed
        closed = True
        if pending:
            pending.cancel()
        for remove in subscriptions:
            remove()
        for _, _, removers in watched.values():
            for remove in removers:
                remove()
        watched.clear()
        baselines.clear()

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    publish()


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "deltasol/dashboard/engineering",
        vol.Required("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_engineering(hass, connection, msg):
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if not engineering_enabled(entry, connection.user):
        connection.send_error(msg["id"], "not_allowed", "Engineering is not enabled")
        return
    runtime = entry.runtime_data
    relay = runtime.vbus_coordinator
    discovery = relay.data if relay else None
    catalog = relay._configuration_catalog() if relay else None
    report = await async_get_config_entry_diagnostics(hass, entry)
    # The static projection and packing are CPU work. Pass only the captured
    # catalogue/snapshot and the private report, never HA registry access.
    payload = await hass.async_add_executor_job(
        pack_engineering_report, report, catalog, discovery
    )
    # Recheck permission and lifecycle after the asynchronous work.
    if (
        not engineering_enabled(entry, connection.user)
        or entry.runtime_data is not runtime
    ):
        connection.send_error(msg["id"], "not_allowed", "Engineering is not enabled")
        return
    connection.send_result(msg["id"], payload)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "deltasol/dashboard/registry_cleanup",
        vol.Required("entry_id"): str,
        vol.Required("action"): vol.In(
            (
                "preview",
                "hide",
                "restore",
                "disable",
                "enable",
                "reset_preview",
                "reset",
                "reset_status",
            )
        ),
        vol.Optional("selection", default={}): {str: str},
        vol.Optional("review", default=""): str,
        vol.Optional("confirmed", default=False): bool,
    }
)
@websocket_api.async_response
async def ws_registry_cleanup(hass, connection, msg):
    """Review current scoped packet evidence before native registry visibility edits."""
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if not engineering_enabled(entry, connection.user):
        connection.send_error(msg["id"], "not_allowed", "Engineering is not enabled")
        return
    telemetry = entry.runtime_data.coordinator
    current = telemetry.data or {} if telemetry.last_update_success else {}
    profile, controller = find_profile(telemetry.observed_inventory if current else {})
    if not current or profile is None or controller is None:
        connection.send_error(
            msg["id"], "not_available", "Current controller unverified"
        )
        return
    registry = er.async_get(hass)

    def references(entity_id):
        consumers = []
        for component, module, method in (
            ("automation", automation, "automations_with_entity"),
            ("script", script, "scripts_with_entity"),
            ("scene", scene, "scenes_with_entity"),
            ("group", group, "groups_with_entity"),
        ):
            if component not in hass.config.components:
                continue
            finder = getattr(module, method, None)
            if finder is None:
                return None
            observed = finder(hass, entity_id)
            if observed is None:
                return None
            consumers.extend(observed)
        return consumers

    def candidates():
        return command_registry_candidates(
            er.async_entries_for_config_entry(registry, entry.entry_id),
            entry.entry_id,
            current,
            profile,
            controller,
            references=references,
        )

    if entry.runtime_data.registry_reset_in_progress:
        connection.send_error(msg["id"], "busy", "Registry reset in progress")
        return
    if msg["action"] in ("reset_preview", "reset", "reset_status"):

        def device_references(device_id):
            consumers = []
            for component, module, method in (
                ("automation", automation, "automations_with_device"),
                ("script", script, "scripts_with_device"),
            ):
                if component not in hass.config.components:
                    continue
                finder = getattr(module, method, None)
                if finder is None:
                    return None
                observed = finder(hass, device_id)
                if observed is None:
                    return None
                consumers.extend(observed)
            return consumers

        if msg["action"] == "reset_status":
            previous = entry.runtime_data.registry_reset_result
            if previous is None:
                connection.send_result(msg["id"], {"result": None})
                return
            if (
                previous[0]["entry_id"] != entry.entry_id
                or previous[0]["controller"] != controller.native_key
            ):
                connection.send_error(
                    msg["id"], "not_available", "No current registry reset result"
                )
                return
            reviewed, result = previous
            result = {
                **result,
                "registry_readback": current_registry_reset_readback(
                    hass,
                    entry,
                    reviewed,
                    result,
                    references=references,
                    device_references=device_references,
                ),
            }
            entry.runtime_data.registry_reset_result = (reviewed, result)
            connection.send_result(msg["id"], {"result": result})
            return

        plan = native_registry_reset_plan(
            hass, entry, current, profile, controller, references, device_references
        )
        if msg["action"] == "reset_preview":
            connection.send_result(msg["id"], {"reset": plan})
            return
        if not msg.get("confirmed") or msg.get("selection"):
            connection.send_error(
                msg["id"], "review_required", "Confirm the reset review"
            )
            return
        try:
            result = await async_reset_registry(
                hass,
                entry,
                plan,
                msg.get("review"),
                references=references,
                device_references=device_references,
            )
        except ValueError as error:
            connection.send_error(msg["id"], "review_required", str(error))
            return
        connection.send_result(msg["id"], {"result": result})
        return
    if msg["action"] != "preview":
        try:
            apply_command_registry_cleanup(
                registry, candidates(), msg["selection"], msg["action"]
            )
        except ValueError as error:
            connection.send_error(msg["id"], "review_required", str(error))
            return
    connection.send_result(msg["id"], {"candidates": candidates()})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "deltasol/dashboard/backup",
        vol.Required("entry_id"): str,
        vol.Optional("native_set"): vol.All(str, vol.Length(max=MAX_SET_SIZE)),
    }
)
@websocket_api.async_response
async def ws_backup(hass, connection, msg):
    """Export observed configuration or compare an uploaded native SET read-only."""
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if not engineering_enabled(entry, connection.user):
        connection.send_error(msg["id"], "not_allowed", "Engineering is not enabled")
        return
    runtime = entry.runtime_data
    capture = snapshot_capture(runtime.capture)
    relay = runtime.vbus_coordinator
    telemetry = runtime.coordinator
    discovery = relay.data if relay else None
    controller = find_profile(device_inventory(telemetry.data))[1]
    current = capture_identity_current(runtime, capture, controller, discovery)
    try:
        # Capture the immutable observations before leaving the HA thread.
        def build():
            native = (
                base64.b64decode(msg["native_set"], validate=True)
                if "native_set" in msg
                else None
            )
            return pack_engineering_report(backup_report(capture, current, native))

        payload = await hass.async_add_executor_job(build)
    except (ValueError, HomeAssistantError):
        connection.send_error(
            msg["id"], "backup_unavailable", "Invalid SET or unavailable capture"
        )
        return
    if (
        not engineering_enabled(entry, connection.user)
        or entry.runtime_data is not runtime
    ):
        connection.send_error(msg["id"], "not_allowed", "Engineering is not enabled")
        return
    connection.send_result(msg["id"], payload)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "deltasol/dashboard/protocol_test",
        vol.Required("entry_id"): str,
        vol.Required("operation"): vol.In(("run", "stop", "status", "evidence")),
        vol.Optional("run_id"): str,
        vol.Optional("step", default=-1): vol.All(int, vol.Range(min=-1, max=119)),
        vol.Optional("entity_id"): str,
        vol.Optional("raw", default=False): bool,
        vol.Optional("address", default="0x7112"): str,
        vol.Optional("timeout", default=1.5): vol.All(
            vol.Coerce(float), vol.Range(min=0.1, max=5)
        ),
        vol.Optional("script"): vol.All(str, vol.Length(max=4096)),
        vol.Optional("repeats", default=1): vol.All(int, vol.Range(min=1, max=10)),
        vol.Optional("reuse", default=True): bool,
        vol.Optional("isolate_http", default=False): bool,
        vol.Optional("passive", default=False): bool,
        vol.Optional("confirmed", default=False): bool,
    }
)
@websocket_api.async_response
async def ws_protocol_test(hass, connection, msg):
    """Actual diagnostic experiments; native permissions still apply."""
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if not engineering_enabled(entry, connection.user):
        connection.send_error(msg["id"], "not_allowed", "Engineering is not enabled")
        return
    runtime = entry.runtime_data
    relay = runtime.vbus_coordinator
    if relay is None:
        connection.send_error(msg["id"], "not_available", "VBus is unavailable")
        return
    if msg["operation"] == "stop":
        connection.send_result(msg["id"], {"stopping": relay.stop_protocol_test()})
        return
    # Retain the user/entry guard, not a disconnected WebSocket connection.
    user = connection.user
    if msg["operation"] in ("status", "evidence"):
        try:
            result = (
                relay.protocol_test_status(user.id)
                if msg["operation"] == "status"
                else relay.protocol_test_evidence(
                    user.id, msg.get("run_id"), msg["step"]
                )
            )
        except HomeAssistantError as error:
            connection.send_error(msg["id"], "protocol_test_rejected", str(error))
            return
        connection.send_result(msg["id"], result)
        return
    if msg["raw"]:

        def raw_guard():
            if (
                not engineering_enabled(entry, user)
                or entry.runtime_data is not runtime
            ):
                raise HomeAssistantError("Engineering is not enabled")

        try:
            raw_guard()
            address = int(msg["address"], 0)
            result = relay.start_protocol_test(
                user.id,
                raw_guard,
                relay.async_raw_protocol_test,
                address,
                msg.get("script", ""),
                msg["repeats"],
                msg["reuse"],
                msg["isolate_http"],
                msg["passive"],
                msg["confirmed"],
                msg["timeout"],
            )
        except (ValueError, VBusError, HomeAssistantError) as error:
            connection.send_error(msg["id"], "protocol_test_rejected", str(error))
            return
        connection.send_result(msg["id"], result)
        return
    registered = er.async_get(hass).async_get(msg.get("entity_id", ""))

    def guard():
        if (
            not engineering_enabled(entry, user)
            or entry.runtime_data is not runtime
            or registered is None
            or registered.config_entry_id != entry.entry_id
            or not user.permissions.check_entity(registered.entity_id, POLICY_CONTROL)
            or not user.permissions.check_entity(registered.entity_id, POLICY_READ)
            or (current := er.async_get(hass).async_get(registered.entity_id)) is None
            or current.unique_id != registered.unique_id
            or current.config_entry_id != entry.entry_id
            or current.disabled_by is not None
            or current.hidden_by is not None
            or current.platform != DOMAIN
        ):
            raise HomeAssistantError("Control is unavailable or not permitted")

    try:
        guard()
        row = scoped_control(hass, user, entry.entry_id, registered.entity_id)
        if row.get("role") != "relay_mode" or not msg.get("confirmed"):
            raise HomeAssistantError("Select and confirm a safe native relay")
        result = relay.start_protocol_test(
            user.id,
            guard,
            relay.async_protocol_test,
            registered.unique_id,
            msg.get("script", ""),
            msg["repeats"],
            msg["reuse"],
            msg["isolate_http"],
            msg["passive"],
        )
    except (ValueError, VBusError, HomeAssistantError) as error:
        connection.send_error(msg["id"], "protocol_test_rejected", str(error))
        return
    connection.send_result(msg["id"], result)


def pack_engineering_report(report, catalog=None, discovery=None):
    """Project static metadata, intern and compress the read-only report."""
    if catalog and discovery and discovery.profile:
        contracts, inventory = engineering_catalogue(
            discovery.profile, catalog, discovery
        )
        report["operational_contracts"] = contracts
        report["reference_inventory"] = inventory
        report["operational_contracts_source"] = {
            "changeset": f"{discovery.changeset:08X}",
            "digest": catalog.digest,
        }
    metadata_pool = []
    value_pool = []
    metadata_ids = {}
    value_ids = {}
    # Capture and reference rows can share the exact same static metadata.
    # Retain the object only during this pack; never cache live reports.
    metadata_objects = {}

    def intern(value, ids, pool):
        key = json.dumps(value, sort_keys=True, separators=(",", ":"))
        if key not in ids:
            ids[key] = len(pool)
            pool.append(value)
        return ids[key]

    for rows in (
        report.get("reference_inventory", {}),
        report.get("configuration_discovery", {}).get("parameters", {}),
    ):
        for name, row in rows.items():
            if "metadata" not in row:
                continue
            metadata = row["metadata"]
            identity = id(metadata)
            if identity in metadata_objects:
                ident = metadata_objects[identity][1]
            else:
                scalar = {}
                references = {}
                for key, value in metadata.items():
                    if isinstance(value, (dict, list, tuple)):
                        references[key] = intern(value, value_ids, value_pool)
                    else:
                        scalar[key] = value
                ident = intern([scalar, references], metadata_ids, metadata_pool)
                metadata_objects[identity] = (metadata, ident)
            rows[name] = {key: value for key, value in row.items() if key != "metadata"}
            rows[name]["metadata_ref"] = ident
    if metadata_pool:
        report["metadata_pool"] = metadata_pool
        report["metadata_values"] = value_pool
    raw = json.dumps(report, ensure_ascii=False, separators=(",", ":")).encode()
    if len(raw) <= 128 * 1024:
        return report
    data = base64.b64encode(gzip.compress(raw, compresslevel=3, mtime=0)).decode()
    # Leave space for the native WebSocket response envelope. Never truncate.
    if len(data) > 4 * 1024 * 1024 - 1024:
        raise HomeAssistantError("Engineering report exceeds supported transport size")
    return {"encoding": "gzip+base64", "data": data}


def engineering_catalogue(profile, catalog, discovery):
    """Project native contracts and reference evidence, without a capture or I/O.

    Static variants describe possible prerequisites. Only native discovery and
    the typed writer determine live applicability and permission to act.
    """
    sensitive_indices = set()
    definitions = {}
    for item in catalog.definitions:
        if is_sensitive(item):
            if item.index is not None:
                sensitive_indices.add(item.index)
        else:
            definitions[item.name] = item
    # Redact public aliases of sensitive indices, regardless of catalogue order.
    definitions = {
        name: item
        for name, item in definitions.items()
        if item.index not in sensitive_indices
    }
    bound, rejected = profile.binding_review(discovery.changeset, catalog)
    contracts = {}
    for setting in (*bound, *profile.settings):
        if setting.name not in definitions:
            continue
        contracts.setdefault(
            setting.name,
            {
                "label": setting.label,
                "catalogue_binding": "not_confirmed",
                "reasons": list(rejected.get(setting.name, ())),
                "variants": [],
            },
        )
    for setting in bound:
        if setting.name not in contracts:
            continue
        row = contracts[setting.name]
        row["catalogue_binding"] = "verified"
        variant = {
            "kind": setting.kind,
            "unit": setting.unit,
            "storage_action": "save" if setting.save else "volatile",
            "limits": list(setting.limits[:3]) if setting.limits else None,
            "options": [label for label, _ in setting.options],
            "native_slot": setting.native_slot,
            "prerequisites": [
                {"parameter": name, "reference_index": index}
                for name, index in sorted(setting.expected.items())
                if name != setting.name
                and name in definitions
                and index not in sensitive_indices
            ],
            "relative_constraints": [
                {"parameter": rule.name, "operation": rule.operation}
                for rule in setting.relative_constraints
                if rule.name in definitions
            ],
            "requires_live_validation": True,
        }
        if variant not in row["variants"]:
            row["variants"].append(variant)

    inventory = {}
    for name, definition in definitions.items():
        evidence = configuration_evidence(definition, definitions)
        if name in contracts:
            evidence["write_access_reason"] = (
                "live_capability_not_confirmed"
                if contracts[name]["catalogue_binding"] == "verified"
                else "catalogue_contract_not_confirmed"
            )
        elif reason := menu_parameter_reason(profile, definition):
            evidence["write_access_reason"] = reason
        inventory[name] = {
            **evidence,
            "reference_index": definition.index,
            "type_id": definition.type_id,
            "storage": definition.storage,
            "metadata": definition.metadata,
            "status": "reference_only",
            "write_access": "not_confirmed",
        }
    return contracts, inventory


def scoped_control(hass, user, entry_id, entity_id):
    if entity_id.partition(".")[0] not in (
        "select",
        "number",
        "switch",
        "text",
        "button",
    ):
        raise HomeAssistantError("Control is unavailable or not permitted")
    for installation in dashboard_objects(hass, user, entry_id, entity_id):
        if installation["id"] != entry_id:
            continue
        for asset in installation["objects"]:
            for row in asset["capabilities"]:
                if row["entity_id"] == entity_id and row["control"]:
                    return row
    raise HomeAssistantError("Control is unavailable or not permitted")


def service_request(row, value):
    kind = row["kind"]
    if row.get("return_auto_only") and (kind != "select" or value != "Auto"):
        raise HomeAssistantError("Only return to Auto is permitted")
    if kind == "switch" and type(value) is bool:
        return kind, "turn_on" if value else "turn_off", {}
    if kind == "select" and isinstance(value, str):
        return kind, "select_option", {"option": value}
    if kind == "number" and type(value) in (float, int):
        return kind, "set_value", {"value": value}
    if kind == "text" and isinstance(value, str):
        if row["schedule"]:
            value = format_weekly_day(parse_weekly_day(value))
        return kind, "set_value", {"value": value}
    if kind == "button" and value is None:
        return kind, "press", {}
    raise HomeAssistantError("Unsupported control value")


def observed_result(kind, state, value):
    if state is None or state.state == "unavailable":
        return "unavailable"
    if kind == "button":
        return "submitted"
    if state.state == "unknown":
        return "unavailable"
    if kind == "number":
        try:
            return (
                "observed"
                if isclose(float(state.state), value, abs_tol=1e-9)
                else "not_confirmed"
            )
        except (TypeError, ValueError):
            return "not_confirmed"
    if kind == "switch":
        value = "on" if value else "off"
    return "observed" if state.state == value else "not_confirmed"


def action_error_code(error, dispatched):
    """Distinguish rejected, uncertain and confirmed-but-incomplete actions."""
    message = str(error)
    if not dispatched or message in (
        "Configuration capability is unavailable",
        "Relay capability is unavailable",
        "Controller telemetry is unavailable",
        "Control is unavailable or not permitted",
        "Weekly program changed; review again",
        "Weekly program configuration is not permitted",
        "Weekly program is no longer available",
        "Configuration conditional constraint rejected",
        "Configuration changed; review again",
        "Configuration change baseline could not be saved",
        "Configuration parameter is no longer supported",
        "Invalid configuration value",
        "Unsupported relay mode",
        "Relay parameter is no longer supported",
        "Relay options changed; rediscover first",
        "Request rejected; dependent reconciliation incomplete",
        "Request rejected; dependent native entities not ready",
        "Previous mutation HTTP renewal pending; request not dispatched",
    ):
        return "action_rejected"
    if message in (
        "Mutation verified; dependent reconciliation incomplete",
        "Mutation verified; dependent native entities not ready",
        "Mutation verified; HTTP renewal pending",
        "Mutation verified; target telemetry unavailable",
        "Readback confirmed; live identity no longer current",
        "Configuration readback confirmed; change record pending",
    ):
        return "action_confirmed_incomplete"
    return "action_uncertain"


@websocket_api.websocket_command(
    {
        vol.Required("type"): "deltasol/dashboard/action",
        vol.Required("entry_id"): str,
        vol.Required("entity_id"): str,
        vol.Required("value"): vol.Any(None, bool, int, float, str),
        vol.Optional("preview", default=False): bool,
        vol.Optional("expected"): str,
        vol.Optional("references"): [str],
        vol.Optional("reference_token"): str,
        vol.Optional("change_action"): vol.In(("undo", "restore", "accept")),
        vol.Optional("change_token"): str,
    }
)
@websocket_api.async_response
async def ws_action(hass, connection, msg):
    """Use native HA services with caller identity; never write the bus here."""
    dispatched = False
    try:
        row = scoped_control(hass, connection.user, msg["entry_id"], msg["entity_id"])
        if change_action := msg.get("change_action"):
            if not connection.user.is_admin or not row.get("change"):
                raise HomeAssistantError("Control is unavailable or not permitted")
            entry = hass.config_entries.async_get_entry(msg["entry_id"])
            registered = er.async_get(hass).async_get(row["entity_id"])
            if (
                not enabled(entry)
                or registered is None
                or registered.config_entry_id != entry.entry_id
                or not entry.runtime_data.vbus_coordinator
            ):
                raise HomeAssistantError("Configuration capability is unavailable")
            dispatched = True
            await entry.runtime_data.vbus_coordinator.async_set_configuration(
                registered.unique_id,
                None,
                change_action=change_action,
                change_token=msg.get("change_token"),
            )
            state = hass.states.get(row["entity_id"])
            connection.send_result(
                msg["id"],
                {"outcome": "observed", "value": state.state if state else None},
            )
            return
        kind, service, data = service_request(row, msg["value"])
        if msg["preview"]:
            if not row["schedule"]:
                raise HomeAssistantError("Preview is only for weekly schedules")
            connection.send_result(
                msg["id"],
                {
                    "value": data["value"],
                    "references": row["shared_references"],
                    "reference_token": row["reference_token"],
                    "expected": hass.states.get(row["entity_id"]).state,
                },
            )
            return
        if row["schedule"] and (
            msg.get("expected") != hass.states.get(row["entity_id"]).state
            or msg.get("references") != row["shared_references"]
            or msg.get("reference_token") != row["reference_token"]
        ):
            raise HomeAssistantError("Weekly program changed; review again")
        if row["schedule"]:
            # Preserve the explicit precondition across HA service dispatch.
            # Ordinary native text.set_value remains available unchanged.
            kind, service = DOMAIN, "save_reviewed_weekly_program"
            data.update(
                entry_id=msg["entry_id"],
                expected=msg["expected"],
                reference_token=msg["reference_token"],
            )
        dispatched = True
        await hass.services.async_call(
            kind,
            service,
            {"entity_id": row["entity_id"], **data},
            blocking=True,
            context=Context(user_id=connection.user.id),
        )
        if row["schedule"]:
            kind = "text"
        state = hass.states.get(row["entity_id"])
        result = observed_result(kind, state, data.get("value", msg["value"]))
        connection.send_result(
            msg["id"], {"outcome": result, "value": state.state if state else None}
        )
    except (HomeAssistantError, CatalogError, ValueError, TypeError) as error:
        code = action_error_code(error, dispatched)
        connection.send_error(
            msg["id"],
            code,
            {
                "action_rejected": "Action rejected",
                "action_confirmed_incomplete": (
                    "Readback confirmed; reconciliation incomplete"
                ),
                "action_uncertain": "Action outcome uncertain; check live state",
            }[code],
        )


async def save_reviewed_weekly_program(hass, call):
    """HA action adapter: scoped admin, explicit review, existing native owner."""
    user = (
        await hass.auth.async_get_user(call.context.user_id)
        if call.context.user_id
        else None
    )
    if not user or not user.is_admin:
        raise HomeAssistantError("Weekly program configuration is not permitted")
    data = call.data
    row = scoped_control(hass, user, data["entry_id"], data["entity_id"])
    if not row["schedule"]:
        raise HomeAssistantError("Not a weekly program")
    entry = hass.config_entries.async_get_entry(data["entry_id"])
    registered = er.async_get(hass).async_get(row["entity_id"])
    if (
        not enabled(entry)
        or registered is None
        or registered.config_entry_id != entry.entry_id
        or not entry.runtime_data.vbus_coordinator
    ):
        raise HomeAssistantError("Weekly program is no longer available")
    await entry.runtime_data.vbus_coordinator.async_set_configuration(
        registered.unique_id,
        data["value"],
        review=WeeklyReview(
            registered.unique_id, data["expected"], data["reference_token"]
        ),
    )


def module_url(directory):
    digest = sha256((directory / "dashboard.js").read_bytes()).hexdigest()[:16]
    return f"/deltasol_dashboard/dashboard.js?v={digest}"


async def async_setup_dashboard(hass, entry_id):
    """Register one panel; resources are process-scoped as in native HA."""
    async with hass.data.setdefault(_LOCK, asyncio.Lock()):
        active = hass.data.setdefault(_ACTIVE, set())
        if hass.data.get(_READY):
            active.add(entry_id)
            return
        directory = Path(__file__).parent / "frontend"
        if not hass.data.get(_RESOURCES):
            await hass.http.async_register_static_paths(
                [StaticPathConfig("/deltasol_dashboard", str(directory), False)]
            )
            websocket_api.async_register_command(hass, ws_dashboard_list)
            websocket_api.async_register_command(hass, ws_dashboard_subscribe)
            websocket_api.async_register_command(hass, ws_engineering)
            websocket_api.async_register_command(hass, ws_registry_cleanup)
            websocket_api.async_register_command(hass, ws_backup)
            websocket_api.async_register_command(hass, ws_protocol_test)
            websocket_api.async_register_command(hass, ws_action)

            async def reviewed_weekly_action(call):
                await save_reviewed_weekly_program(hass, call)

            hass.services.async_register(
                DOMAIN,
                "save_reviewed_weekly_program",
                reviewed_weekly_action,
                schema=vol.Schema(
                    {
                        vol.Required("entry_id"): str,
                        vol.Required("entity_id"): str,
                        vol.Required("value"): str,
                        vol.Required("expected"): str,
                        vol.Required("reference_token"): str,
                    }
                ),
            )
            hass.data[_RESOURCES] = True
        url = await hass.async_add_executor_job(module_url, directory)
        await panel_custom.async_register_panel(
            hass,
            config={},
            webcomponent_name="deltasol-dashboard",
            frontend_url_path=_PANEL,
            module_url=url,
            sidebar_title="RESOL",
            sidebar_icon="mdi:solar-power",
            require_admin=False,
            embed_iframe=False,
        )
        hass.data[_READY] = True
        active.add(entry_id)


async def async_remove_dashboard(hass, entry_id):
    async with hass.data.setdefault(_LOCK, asyncio.Lock()):
        active = hass.data.setdefault(_ACTIVE, set())
        active.discard(entry_id)
        if active:
            return
        if hass.data.pop(_READY, False):
            frontend.async_remove_panel(hass, _PANEL, warn_if_unknown=False)
