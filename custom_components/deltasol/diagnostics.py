"""Native Home Assistant diagnostics; export cached state without I/O."""

import re
from collections import Counter
from copy import copy
from datetime import UTC, datetime
from hashlib import sha256
from math import isfinite
from statistics import median
from types import SimpleNamespace

from .bx_plus import BX_PLUS_ZERO_HASH_SELECTOR_INDICES
from .catalog import BX_PLUS_CHANGESET, bx_plus_other_hardware_menu
from .configuration import (
    ActorReferences,
    capability_device_key,
    is_operating_control,
)
from .const import CONF_VBUS_PASSWORD, DOMAIN
from .discovery import (
    BATCH_SIZE,
    PERFORMANCE_PERIOD,
    compare_captures,
    verified_performance_sample,
)
from .parameters import (
    OBSERVED_MODES,
    RelayDiscovery,
    device_inventory,
    find_profile,
    http_field_identity,
    module_source_status,
    profile_group_for_device,
    telemetry_parameter_candidates,
    temperature_binding,
    temperature_proxy_codec_proven,
)
from .vbus import ERROR_CODES


def safe_version(value):
    """Restrict gateway metadata to numeric firmware versions."""
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,5}){0,4}", value):
        return value
    return None


def module_presence(current, historical):
    """Distinguish reported sources from command targets and retained evidence."""
    inventory = device_inventory(current)
    previous = device_inventory(historical)
    profile, controller = find_profile(inventory)
    if controller is None:
        profile, controller = find_profile(previous)
    if not profile or not profile.telemetry_binding:
        return {}

    addresses = {group.address for group in profile.groups}
    addresses.discard(controller.address)
    for key, endpoint in {**historical, **current}.items():
        binding = profile.telemetry_binding(key, endpoint, controller)
        if binding and binding[1].startswith("command/"):
            addresses.add(binding[0])
    return {
        f"0x{address:04X}": module_source_status(
            inventory, previous, controller, address
        )
        for address in sorted(addresses)
    }


def native_source_inventory(telemetry):
    """Reconcile exact HTTP and wire routes; never promote wire sample authority."""
    serial = (telemetry.api.product_details or {}).get("serial")
    if not serial:
        return []
    current = telemetry.observed_inventory if telemetry.last_update_success else {}
    historical = device_inventory(telemetry.historical_data)
    groups = {}
    for inventory, live in ((historical, False), (current, True)):
        for device, keys in inventory.items():
            if device.serial != serial:
                continue
            row = groups.setdefault(
                (device.channel, device.address),
                {"live": {}, "historical": {}, "wire": {}},
            )
            row["live" if live else "historical"][device] = set(keys)

    def add_wire(channel, route, evidence):
        if type(channel) is not int or not 0 <= channel <= 255:
            return
        try:
            address, destination, protocol, command = (
                int(route[field], 16)
                for field in (
                    "source_address",
                    "destination_address",
                    "protocol",
                    "command",
                )
            )
        except (KeyError, TypeError, ValueError):
            return
        if protocol not in (0x10, 0x20, 0x30, 0x31) or not all(
            0 <= value <= 0xFFFF for value in (address, destination, command)
        ):
            return
        row = groups.setdefault(
            (channel, address), {"live": {}, "historical": {}, "wire": {}}
        )
        row["wire"][(destination, protocol, command)] = evidence

    if telemetry.last_update_success:
        gateway = getattr(telemetry.api, "gateway_discovery", {}) or {}
        if gateway.get("product") == "dl3" and gateway.get("status") == "observed":
            samples = gateway.get("channel_observations", {})
            for channel in gateway.get("channels") or ():
                sample = samples.get(str(channel), {})
                if sample.get("status") != "traffic_observed":
                    continue
                for route in sample.get("routes", ()):
                    add_wire(
                        channel,
                        route,
                        {
                            "source": "selected_dl3_channel",
                            "observed_at": sample.get("observed_at"),
                        },
                    )
        else:
            passive = getattr(telemetry, "passive_observation", {})
            if passive.get("channel_evidence") == "default_data_mode":
                for route in passive.get("topology", ()):
                    if route.get("channel") != passive.get("channel"):
                        continue
                    add_wire(
                        route["channel"],
                        route,
                        {
                            "source": passive.get("source"),
                            "evidence": route.get("evidence"),
                            "receipt_age_at_comparison_seconds": route.get(
                                "receipt_age_seconds"
                            ),
                        },
                    )
    result = []
    for (channel, address), group in sorted(groups.items()):
        live = group["live"]
        keys = set().union(*live.values()) if live else set()
        available = keys - telemetry.unobserved_module_keys
        http_current = available - telemetry.stale_http_keys
        passive_current = available.intersection(getattr(telemetry, "passive_keys", ()))
        parameter_current = available.intersection(
            getattr(telemetry, "fallback_keys", ())
        )
        eligible = http_current | passive_current | parameter_current
        routes = {}
        for role, sources in (("historical", group["historical"]), ("live", live)):
            for device, source_keys in sources.items():
                for key in source_keys:
                    endpoint = (
                        (telemetry.data or {}).get(key)
                        if role == "live"
                        else (telemetry.historical_data or {}).get(key)
                    )
                    identity = http_field_identity(key, endpoint) if endpoint else None
                    if identity is None or identity[0] != device:
                        continue
                    destination, protocol, command, _field = identity[1]
                    route = routes.setdefault(
                        (destination, protocol, command),
                        {"historical": set(), "live": set()},
                    )
                    route[role].add(key)
        for route_key in group["wire"]:
            routes.setdefault(route_key, {"historical": set(), "live": set()})
        result.append(
            {
                "channel": f"0x{channel:02X}",
                "address": f"0x{address:04X}",
                "status": (
                    "ambiguous"
                    if len(live) > 1
                    else "source_observed"
                    if eligible
                    else "reported_not_fresh"
                    if live
                    else "previously_observed_unavailable"
                    if group["historical"]
                    else "wire_only"
                ),
                "reported_fields": len(keys),
                "wire_route_count": len(group["wire"]),
                "eligible_current_fields": len(eligible) if len(live) == 1 else 0,
                "nonstale_http_fields": len(http_current) if len(live) == 1 else 0,
                "selected_passive_fields": (
                    len(passive_current) if len(live) == 1 else 0
                ),
                "selected_parameter_fields": (
                    len(parameter_current) if len(live) == 1 else 0
                ),
                "routes": [
                    {
                        "destination_address": f"0x{destination:04X}",
                        "protocol": f"0x{protocol:02X}",
                        "command": f"0x{command:04X}",
                        "status": (
                            "ambiguous"
                            if len(live) > 1 and route["live"]
                            else "source_observed"
                            if route["live"] & eligible
                            else "reported_not_fresh"
                            if route["live"]
                            else "previously_observed_unavailable"
                            if route["historical"]
                            else "wire_only"
                        ),
                        "wire_evidence": group["wire"].get(
                            (destination, protocol, command)
                        ),
                        "reported_fields": len(route["live"]),
                        "eligible_current_fields": (
                            len(route["live"] & eligible) if len(live) == 1 else 0
                        ),
                    }
                    for (destination, protocol, command), route in sorted(
                        routes.items()
                    )
                ],
            }
        )
    return result


def function_evidence_summary(snapshot, catalog, functions, relationships, readable):
    """Count exact configured-function evidence, not physical operation."""
    if not functions:
        return {
            "configured_slots": None,
            "activity_confirmed": None,
            "fully_understood": None,
        }
    slots = Counter()
    references = Counter()
    mappings = Counter()
    preferences = Counter()
    preference_quality = Counter()
    control_contracts = Counter()
    control_reasons = Counter()
    by_slot = {}
    # Reuse the read projection's exact current control identity. A retained,
    # undecodable or undated binding must not disappear from the audit merely
    # because the duplicate read-only row is suppressed.
    writable = snapshot.native_observed_setting_names(catalog)
    dated_functions = snapshot.native_functions(catalog, require_dated=True)
    live_controls = Counter(
        (cap.setting.name, cap.setting.index)
        for uid, cap in snapshot.configuration.items()
        if cap.setting.name in writable
        and snapshot.current_read_binding(uid, cap)
        and snapshot.observation_times.get(uid) is not None
        and cap.value is not None
    )
    for slot, function in functions.items():
        status = function["status"]
        if function.get("identity_conflict"):
            status = "identity_conflict"
        if function["family"] == "weekly":
            continue
        slots[status] += 1
        if status != "configured":
            continue
        io = Counter()
        mapping = Counter()
        for relation in relationships.get(slot, ()):
            if relation.get("function_applicable") is False:
                outcome = "inapplicable"
            elif relation.get("function_technical_only"):
                outcome = "technical"
            elif (
                "function_applicable" in relation
                and relation["function_applicable"] is None
            ):
                outcome = "unresolved"
            elif relation["resolution"] in ("linked", "native_reference_only"):
                # A projected source is not proof of a current dated read.
                outcome = (
                    "admitted_reference"
                    if relation.get("reference_quality") == "read"
                    else "unresolved"
                )
            elif relation["resolution"] == "unassigned":
                outcome = "unassigned"
            else:
                outcome = "unresolved"
            io[outcome] += 1
            if outcome == "admitted_reference":
                mapping[relation["resolution"]] += 1
        settings = Counter(
            "technical"
            if row.get("technical_only")
            else row.get("applicability", "not_confirmed")
            for row in readable.get(slot, {}).values()
            if row.get("label") not in ("runtime_status", "runtime_reason")
        )
        quality = Counter(
            row.get("quality", "not_confirmed")
            for row in readable.get(slot, {}).values()
            if not row.get("technical_only")
            and row.get("applicability") == "applicable"
            and row.get("label") not in ("runtime_status", "runtime_reason")
        )
        review = [
            row["control_review"]
            for row in readable.get(slot, {}).values()
            if not row.get("technical_only")
            and row.get("applicability") == "applicable"
            and row.get("control_review")
        ]
        contracts = Counter(row["contract"] for row in review)
        reasons = Counter(row["reason"] for row in review)
        references.update(io)
        mappings.update(mapping)
        preferences.update(settings)
        preference_quality.update(quality)
        control_contracts.update(contracts)
        control_reasons.update(reasons)
        fields = snapshot.native_function_preference_fields(catalog, slot, function)
        unresolved_properties = {}
        verified_controls = []
        verified_read_only = []
        for name, definition in fields.items():
            if live_controls[(name, definition.index)] == 1:
                verified_controls.append(name)
                continue
            row = readable.get(slot, {}).get(name)
            if row is None:
                unresolved_properties[name] = (
                    "unverified_control" if name in writable else "missing_evidence"
                )
            elif row.get("technical_only") or row.get("applicability") == "inactive":
                continue
            elif row.get("applicability") != "applicable":
                unresolved_properties[name] = "applicability_not_confirmed"
            elif (
                row.get("quality") != "read"
                or row.get("value") is None
                or not row.get("observed_at")
            ):
                unresolved_properties[name] = (
                    row.get("quality", "not_confirmed")
                    if row.get("quality") != "read"
                    else "undated_or_undecoded"
                )
            elif row.get("control_review"):
                unresolved_properties[name] = row["control_review"]["reason"]
            else:
                verified_read_only.append(name)
        expected_references = set(
            snapshot.native_function_reference_fields(catalog, slot, function)
        )
        if "primary_reference" in function:
            expected_references.add(slot + "_Sensor1_Nr")
        reference_rows = {}
        for relation in relationships.get(slot, ()):
            if name := relation.get("parameter"):
                reference_rows.setdefault(name, []).append(relation)
        unresolved_references = {}
        for name in sorted(expected_references | reference_rows.keys()):
            rows = reference_rows.get(name, ())
            if not rows:
                unresolved_references[name] = "missing_evidence"
                continue
            for row in rows:
                if row.get("function_applicable") is False or row.get(
                    "function_technical_only"
                ):
                    continue
                if "function_applicable" in row and row["function_applicable"] is None:
                    unresolved_references[name] = "applicability_not_confirmed"
                    break
                if row.get("reference_quality") != "read":
                    unresolved_references[name] = row.get(
                        "reference_quality", "not_confirmed"
                    )
                    break
                if row["resolution"] not in ("linked", "native_reference_only"):
                    unresolved_references[name] = row["resolution"]
                    break
        dated = dated_functions.get(slot, {})
        identity_confirmed = (
            bool(function.get("type"))
            and type(function.get("number")) is int
            and function["number"] > 0
            and not function.get("ownership_unconfirmed")
            and dated.get("status") == "configured"
            and not dated.get("identity_conflict")
            and not dated.get("ownership_unconfirmed")
            and all(
                dated.get(field) == function.get(field)
                for field in ("type", "type_value", "number", "native_alias")
            )
        )
        activity_confirmed = (
            function.get("activity_mode")
            in ("enabled", "disabled", "switch_controlled")
            and dated.get("activity_mode") == function["activity_mode"]
        )
        activity_evidence = (
            "confirmed"
            if activity_confirmed
            else "inapplicable"
            if function.get("activity_applicable") is False
            else "not_confirmed"
        )
        scope_confirmed = bool(fields or expected_references)
        fully_understood = (
            identity_confirmed
            and activity_evidence != "not_confirmed"
            and scope_confirmed
            and not unresolved_properties
            and not unresolved_references
        )
        by_slot[slot] = {
            "activity_confirmed": activity_confirmed,
            "fully_understood": fully_understood,
            "completion_evidence": {
                "identity_confirmed": identity_confirmed,
                "activity": activity_evidence,
                "scope_confirmed": scope_confirmed,
                "expected_property_count": len(fields),
                "expected_reference_count": len(expected_references),
                "verified_controls": sorted(verified_controls),
                "verified_read_only": sorted(verified_read_only),
                "unresolved_properties": unresolved_properties,
                "unresolved_references": unresolved_references,
            },
            "references": dict(io),
            "mapping_evidence": dict(mapping),
            "read_only_applicability": dict(settings),
            "applicable_read_only_quality": dict(quality),
            "applicable_control_contracts": dict(contracts),
            "applicable_control_reasons": dict(reasons),
        }
    return {
        "slot_status": dict(slots),
        "configured_slots": slots["configured"],
        "activity_confirmed": sum(
            row["activity_confirmed"] for row in by_slot.values()
        ),
        "reference_evidence": dict(references),
        "mapping_evidence": dict(mappings),
        "read_only_applicability": dict(preferences),
        "applicable_read_only_quality": dict(preference_quality),
        "applicable_control_contracts": dict(control_contracts),
        "applicable_control_reasons": dict(control_reasons),
        "by_slot": by_slot,
        "fully_understood": sum(row["fully_understood"] for row in by_slot.values()),
        "completion_semantics": "verified_configuration_and_mapping",
    }


def controller_discovery_summary(runtime, target):
    """Project hardware evidence; the native status sensor owns report reuse."""
    telemetry = runtime.coordinator
    inventory = telemetry.observed_inventory if telemetry.last_update_success else {}
    profile, controller = find_profile(inventory)
    relay = runtime.vbus_coordinator
    snapshot = relay.data if relay else None
    if controller != target or controller is None or profile is None:
        return {"status": "controller_unavailable"}
    current = bool(
        snapshot
        and relay.last_update_success
        and snapshot.controller == controller
        and snapshot.profile == profile
    )
    protocol_capability = (
        snapshot.protocol_capability
        if current and snapshot.changeset == profile.configuration_changeset
        else None
    )
    flags, stamp = protocol_capability or (None, None)
    # Only the existing writer's 0x08 BVT flag has a verified meaning here.
    # Raw remaining bits are evidence, not inferred capability names.
    valid_flags = type(flags) is int and -(2**31) <= flags < 2**31
    protocol = {
        "parameter_protocol": "0x20" if current else None,
        "status": (
            "observed"
            if valid_flags
            else "no_response"
            if protocol_capability is not None and flags is None
            else "invalid_response"
            if protocol_capability is not None
            else "not_confirmed"
        ),
        "flags": f"0x{flags & 0xFFFFFFFF:08X}" if valid_flags else None,
        "bulk_transactions_advertised": bool(flags & 0x08) if valid_flags else None,
        "observed_at": stamp.isoformat() if stamp is not None else None,
    }
    previous = device_inventory(telemetry.historical_data)
    groups_by_key = {group.key: group for group in profile.groups}
    source_status = {
        group.key: module_source_status(inventory, previous, controller, group.address)
        for group in profile.groups
    }
    # Existing semantic identity map is the sole meaning of a reported I/O.
    # A missing property is unconfirmed, not necessarily physically absent.
    observed_io = {group.address: {} for group in profile.groups}
    owner_prefixes = {
        controller.key_for_address(address) + "/": properties
        for address, properties in observed_io.items()
    }
    current_data = telemetry.data or {}
    alternative = set(getattr(telemetry, "passive_keys", ())) | set(
        getattr(telemetry, "fallback_keys", ())
    )
    for key, identity in telemetry.capability_identities.items():
        if key not in current_data or key in telemetry.unobserved_module_keys:
            continue
        for prefix, properties in owner_prefixes.items():
            if not identity.startswith(prefix):
                continue
            name = identity.removeprefix(prefix)
            if name.startswith(("input/", "output/")):
                quality = (
                    "reported_cached"
                    if key in telemetry.stale_http_keys and key not in alternative
                    else "reported_current"
                )
                if properties.get(name) != "reported_current":
                    properties[name] = quality
            break

    catalog = relay._configuration_catalog() if current else None

    def read_evidence(row, index, lower, upper):
        if row is None:
            return "not_confirmed", None
        if row.index is not None and row.index != index:
            return "layout_mismatch", None
        if row.status != "read":
            return row.status, None
        if row.index != index:
            return "layout_mismatch", None
        if type(row.value) is not int or not lower <= row.value <= upper:
            return "invalid_value", None
        return "read", row.value

    output_registry = {}
    exact_layout = current and snapshot.changeset == profile.configuration_changeset
    if profile.native_output_registry:
        for slot, (
            name,
            index,
            group_key,
            port,
        ) in profile.native_output_registry().items():
            evidence = snapshot.output_roles.get(slot) if exact_layout else None
            row, stamp = evidence or (None, None)
            status, raw = read_evidence(row, index, 0, 0xFFFF)
            valid = raw is not None
            historical = exact_layout and ("output", slot) in snapshot.cached_hardware
            if historical:
                status = "historical"
            elif status == "read" and stamp is None:
                status = "timestamp_unconfirmed"
            assigned = (
                not historical
                and stamp is not None
                and ActorReferences.assigned_role(raw)
            )
            group = groups_by_key.get(group_key)
            output_registry[slot] = {
                "parameter": name,
                "index": index,
                "status": status,
                "raw_role": raw,
                "assignment_status": (
                    "assigned_role"
                    if assigned
                    else "role_unclassified"
                    if valid and not historical and stamp is not None
                    else "not_confirmed"
                ),
                "role": raw & 0xFF if assigned else None,
                "instance": raw >> 8 if assigned else None,
                "observed_at": stamp.isoformat() if stamp else None,
                "physical_group": group_key,
                "physical_port": port,
                "physical_address": f"0x{group.address:04X}" if group else None,
                "source_status": (
                    source_status[group_key]
                    if group
                    else "virtual_slot"
                    if slot.startswith("virtual/")
                    else "mapping_unconfirmed"
                ),
            }

    input_registry = {}
    switch_observations = (
        snapshot.native_switch_observations(catalog, inventory) if exact_layout else {}
    )
    input_catalog_status = (
        snapshot.input_catalog_status if exact_layout else "not_confirmed"
    )
    if exact_layout:
        for name, (
            slot,
            index,
            physical,
            kind,
            options,
        ) in snapshot.input_layout.items():
            entry = input_registry.setdefault(
                slot,
                {
                    "source_status": (
                        "virtual_slot"
                        if slot.startswith("virtual/")
                        else "mapping_unconfirmed"
                    ),
                    "physical_group": None,
                    "physical_port": None,
                    "definitions": {},
                },
            )
            if physical is not None:
                group, port = physical
                entry["physical_group"] = group
                entry["physical_port"] = port
                entry["source_status"] = source_status[group]
            evidence = snapshot.input_roles.get(name)
            row, stamp = evidence or (None, None)
            lower, upper = (
                (0, 1) if name.endswith("_Moeglich") else (-(2**31), 2**31 - 1)
            )
            status, raw = read_evidence(row, index, lower, upper)
            historical = ("input", name) in snapshot.cached_hardware
            if historical:
                status = "historical"
            elif status == "read" and stamp is None:
                status = "timestamp_unconfirmed"
            state_word = name.startswith("SensorSchalter_") and name.endswith("_Wert")
            if input_catalog_status != "catalog_verified":
                historical = historical or evidence is not None
                if historical:
                    status = "historical"
            # Acquisition quality and configured applicability are separate:
            # a successful read of an inactive switch is still a completed
            # registry attempt and must not keep discovery pending.
            switch = switch_observations.get(name, {})
            switch_status = (
                switch.get("status", "historical" if historical else "not_confirmed")
                if state_word
                else status
            )
            decoded = (
                options.get(raw)
                if options is not None
                and not historical
                and stamp is not None
                and (switch_status if state_word else status) == "read"
                else None
            )
            entry["definitions"][name] = {
                "index": index,
                "type": kind,
                "status": (
                    "catalog_declared" if options is None and row is None else status
                ),
                "raw_value": raw,
                "decoded_value": decoded,
                "configured_type": decoded if name.endswith("_Type") else None,
                "type_status": (
                    "configured_type_observed"
                    if name.endswith("_Type") and decoded is not None
                    else "type_unclassified"
                    if name.endswith("_Type")
                    and raw is not None
                    and not historical
                    and stamp is not None
                    else "not_confirmed"
                ),
                "availability_status": (
                    decoded if name.endswith("_Moeglich") else None
                ),
                **(
                    {
                        "switch_state_status": switch_status,
                        "switch_state": decoded
                        if switch.get("enum_verified")
                        else None,
                        "switch_state_value": switch.get("value"),
                        "switch_state_raw": switch.get("raw"),
                    }
                    if state_word
                    else {}
                ),
                "observed_at": stamp.isoformat() if stamp else None,
                "evidence": (
                    "historical"
                    if historical
                    or (input_catalog_status != "catalog_verified" and evidence)
                    else "catalog_verified"
                    if input_catalog_status == "catalog_verified"
                    else "catalog_unavailable"
                ),
            }

    # Each exact registry row already carries its physical group. Index
    # these presentation rows once instead of rescanning every virtual and
    # physical slot for every group. Keep the original row objects and order.
    grouped_outputs = {}
    grouped_inputs = {}
    grouped_relays = {}
    for slot, record in output_registry.items():
        grouped_outputs.setdefault(record["physical_group"], []).append((slot, record))
    for slot, record in input_registry.items():
        grouped_inputs.setdefault(record["physical_group"], []).append((slot, record))
    if current:
        for uid, cap in snapshot.capabilities.items():
            grouped_relays.setdefault(cap.group.key, []).append((uid, cap))

    def group_details(group):
        source = source_status[group.key]
        limits, declared = (
            profile.hardware_layout(group.address, len(group.indices))
            if profile.hardware_layout
            else ({}, {})
        )
        properties = observed_io[group.address] if source == "source_observed" else {}
        ports = {
            name: {"declared_kind": kind, "properties": {}}
            for name, kind in declared.items()
        }
        for name, quality in properties.items():
            port, _, field = name.rpartition("/")
            ports.setdefault(port, {"declared_kind": None, "properties": {}})[
                "properties"
            ][field] = quality
        if current and source == "source_observed":
            for uid, cap in grouped_relays.get(group.key, ()):
                if (
                    cap.group != group
                    or cap.controller != controller
                    or cap.changeset != snapshot.changeset
                    or not cap.matches(inventory)
                ):
                    continue
                port = f"output/R{cap.number}"
                if port not in ports:
                    continue
                observed_at = snapshot.observation_times.get(uid)
                ports[port]["relay_configuration"] = {
                    "status": "observed" if observed_at else "timestamp_unconfirmed",
                    "observed_at": observed_at.isoformat() if observed_at else None,
                    "speed_control": cap.speed_control,
                    "registration_source": cap.registration_source,
                }
        for slot, record in grouped_outputs.get(group.key, ()):
            port = ports.get(record["physical_port"])
            if port is not None:
                port["native_output_slot"] = slot
        for slot, record in grouped_inputs.get(group.key, ()):
            port = ports.get(record["physical_port"])
            if port is not None:
                port.setdefault("native_input_slots", []).append(slot)
        for port in ports.values():
            slots = port.get("native_input_slots", [])
            if len(slots) == 1:
                port["native_input_slot"] = slots[0]
            elif slots:
                # A specialized and ordinary native namespace may share a
                # terminal. Do not silently choose the last one iterated.
                port["native_input_slots"] = sorted(slots)
            port["observation_status"] = (
                "not_observed"
                if source == "not_observed"
                else "source_unavailable"
                if source != "source_observed"
                else "reported_current"
                if "reported_current" in port["properties"].values()
                else "reported_cached"
                if port["properties"]
                else "configuration_observed"
                if port.get("relay_configuration", {}).get("status") == "observed"
                else "configuration_timestamp_unconfirmed"
                if "relay_configuration" in port
                else "not_confirmed"
            )
        port_status = Counter(port["observation_status"] for port in ports.values())
        registry_coverage = scope_coverage(
            (module_registry[group.key],) if group.key in module_registry else (),
            grouped_outputs.get(group.key, ()),
            grouped_inputs.get(group.key, ()),
        )
        return {
            "address": f"0x{group.address:04X}",
            "source_status": source,
            "registration_status": (
                snapshot.group_status.get(group.key, "not_confirmed")
                if current and source == "source_observed"
                else "not_confirmed"
            ),
            "relay_slots": len(group.indices),
            "profile_port_limits": limits,
            "registry_coverage": registry_coverage,
            "port_evidence": {
                "profile_declared": len(declared),
                "reported_outside_profile": len(ports.keys() - declared.keys()),
                "observation_status": dict(port_status),
                "current_io_properties": sum(
                    quality == "reported_current" for quality in properties.values()
                ),
                "cached_io_properties": sum(
                    quality == "reported_cached" for quality in properties.values()
                ),
            },
            "reported_io_properties": properties,
            "ports": ports,
            "virtual_port_inventory": (
                virtual_status if group.address == profile.address else None
            ),
            "registration_evidence": {
                name: {
                    "status": observation.status,
                    "index": observation.index,
                    "value": observation.value,
                }
                for name, observation in (
                    snapshot.module_flags.get(group.key, {}).items()
                    if current and source == "source_observed"
                    else ()
                )
            },
        }

    # Registry slots do not imply physical addresses or supported control groups.
    module_registry = {}
    for slot, expected_flags in profile.module_registry.items():
        group = groups_by_key.get(slot)
        observed = snapshot.module_flags.get(slot, {}) if exact_layout else {}
        stamp = snapshot.module_flag_times.get(slot) if exact_layout else None
        historical = (
            exact_layout
            and slot not in snapshot.module_flags
            and slot in snapshot.retained_module_flags
        )
        if historical:
            observed, stamp = snapshot.retained_module_flags[slot]
        flags = {}
        for name, index in expected_flags:
            status, value = read_evidence(observed.get(name), index, 0, 1)
            if historical and status == "read":
                status = "historical"
            elif status == "read" and stamp is None:
                status = "timestamp_unconfirmed"
            flags[name] = {"index": index, "status": status, "value": value}
        module_registry[slot] = {
            "physical_address": f"0x{group.address:04X}" if group else None,
            "source_status": source_status[group.key]
            if group
            else "mapping_unconfirmed",
            "observed_at": stamp.isoformat() if stamp else None,
            "flags": flags,
        }

    def coverage(expected, records):
        """Count actual dated attempts, never declarations or retained authority."""
        attempted = [
            status
            for status, stamp in records
            if stamp is not None
            and status not in ("not_confirmed", "catalog_declared", "historical")
        ]
        read = attempted.count("read")
        return {
            "expected": expected,
            "attempted": len(attempted),
            "read": read,
            "unresolved": len(attempted) - read,
            "pending": (
                max(0, expected - len(attempted)) if expected is not None else None
            ),
        }

    def scope_coverage(modules, outputs, input_entries):
        """Reconcile registry observations independently of physical presence."""
        flags = [
            (flag["status"], module["observed_at"])
            for module in modules
            for flag in module["flags"].values()
        ]
        definitions = {
            name: definition
            for _, entry in input_entries
            for name, definition in entry["definitions"].items()
            if name in input_layout
        }
        inputs = [
            definition
            for name, definition in definitions.items()
            if input_layout[name][4] is not None
        ]
        # Incomplete input catalogues cannot establish per-scope totals.
        result = {
            "modules": coverage(len(flags), flags),
            "outputs": coverage(
                len(outputs),
                ((record["status"], record["observed_at"]) for _, record in outputs),
            ),
            "inputs": coverage(
                len(inputs) if complete_input_layout else None,
                ((record["status"], record["observed_at"]) for record in inputs),
            ),
        }
        result["inputs"].update(
            definitions_expected=len(definitions) if complete_input_layout else None,
            definitions_verified=len(definitions),
            read_candidates_verified=len(inputs),
        )
        return result

    module_coverage = coverage(
        sum(len(flags) for flags in profile.module_registry.values()),
        (
            (flag["status"], record["observed_at"])
            for record in module_registry.values()
            for flag in record["flags"].values()
        ),
    )
    output_coverage = coverage(
        len(output_registry),
        (
            (record["status"], record["observed_at"])
            for record in output_registry.values()
        ),
    )
    verified_input = exact_layout and input_catalog_status == "catalog_verified"
    input_layout = snapshot.input_layout if verified_input else {}
    extra_names = {
        name
        for name in input_layout
        if (
            name.startswith("SensorSchalter_")
            and name.endswith("_Wert")
            or name.startswith(
                (
                    "SensorVolumenstrom_",
                    "SensorDruck_",
                    "SensorEinstrahlung_",
                    "SensorGrundfosDigital_",
                )
            )
            and name.endswith("_Moeglich")
        )
    }
    extra_reads = sum(input_layout[name][4] is not None for name in extra_names)
    expected_reads = (
        profile.native_input_read_count + extra_reads
        if profile.native_input_read_count is not None
        else None
    )
    expected_definitions = (
        profile.native_input_definition_count + len(extra_names)
        if profile.native_input_definition_count is not None
        else None
    )
    input_coverage = coverage(
        expected_reads,
        (
            (definition["status"], definition["observed_at"])
            for entry in input_registry.values()
            for name, definition in entry["definitions"].items()
            if name in input_layout and input_layout[name][4] is not None
        ),
    )
    input_coverage.update(
        definitions_expected=expected_definitions,
        definitions_verified=len(input_layout),
        additional_state_availability_candidates=len(extra_names),
        read_candidates_verified=sum(
            row[4] is not None for row in input_layout.values()
        ),
    )
    complete_input_layout = (
        verified_input
        and input_coverage["definitions_expected"]
        == input_coverage["definitions_verified"]
        and input_coverage["expected"] == input_coverage["read_candidates_verified"]
    )
    registries = (module_coverage, output_coverage, input_coverage)
    registry_status = (
        "not_confirmed"
        if not exact_layout or input_coverage["expected"] is None
        else "partial"
        if (
            not complete_input_layout
            or any(row["expected"] != row["attempted"] for row in registries)
        )
        else "unresolved"
        if any(row["unresolved"] for row in registries)
        else "observed"
    )

    # Virtual ports are controller-owned native slots, not physical devices.
    # Derive their status from the same registry observations and catalogue
    # coverage; an incomplete catalogue cannot establish complete inventory.
    virtual_records = [
        record
        for slot, record in output_registry.items()
        if slot.startswith("virtual/")
    ]
    virtual_records.extend(
        input_registry[row[0]]["definitions"][name]
        for name, row in input_layout.items()
        if row[0].startswith("virtual/") and row[4] is not None
    )
    virtual = coverage(
        len(virtual_records),
        ((record["status"], record["observed_at"]) for record in virtual_records),
    )
    virtual_status = (
        "not_confirmed"
        if not exact_layout or not virtual["attempted"]
        else "partial"
        if not complete_input_layout or virtual["pending"]
        else "unresolved"
        if virtual["unresolved"]
        else "observed"
    )

    functions = snapshot.native_functions(catalog) if current else {}
    relationships = (
        snapshot.native_function_relationship_report(catalog, functions)
        if functions
        else {}
    )
    readable = (
        snapshot.native_readable_function_settings(catalog, functions)
        if functions
        else {}
    )
    controller_settings = (
        snapshot.native_readable_controller_settings(catalog) if current else {}
    )
    selector_coverage = snapshot.selector_coverage if current else {}

    result = {
        "status": (
            "snapshot_observed"
            if current and not snapshot.incomplete
            else "partial"
            if current
            else "registration_unconfirmed"
        ),
        "profile": profile.name,
        "profile_status": (
            "verified_layout"
            if current and snapshot.changeset == profile.configuration_changeset
            else "not_confirmed"
        ),
        "channel": f"0x{controller.channel:02X}",
        "address": f"0x{controller.address:04X}",
        "changeset": (
            f"{snapshot.changeset & 0xFFFFFFFF:08X}"
            if current and snapshot.changeset is not None
            else None
        ),
        "observed_at": (
            snapshot.observed_at.isoformat()
            if current and snapshot.observed_at is not None
            else None
        ),
        "selector_coverage": selector_coverage,
        "structural_reconciliation": {
            "last_reconciled_at": (
                stamp.isoformat()
                if current and (stamp := getattr(relay, "_last_reconciled_at", None))
                else None
            ),
            "historical_roles": (
                len(snapshot.cached_hardware)
                + sum(
                    len(rows)
                    for slot, (rows, _) in snapshot.retained_module_flags.items()
                    if slot not in snapshot.module_flags
                )
                if current
                else None
            ),
            "pending_rotation": (
                bool(
                    snapshot.hardware_pending
                    or snapshot.inventory_rotation_pending(
                        getattr(relay, "_hardware_refresh_after", None)
                    )
                )
                if current
                else None
            ),
        },
        "read_only_controller_settings": controller_settings,
        "read_only_hardware_settings": (
            snapshot.native_readable_hardware_settings(
                catalog, inventory, controller_settings=controller_settings
            )
            if current
            else {}
        ),
        "native_function_inventory": {
            "value_semantics": "latest_live_selector_observations",
            "functions": functions,
            "relationships": relationships,
            "read_only_settings": readable,
            "evidence_summary": function_evidence_summary(
                snapshot, catalog, functions, relationships, readable
            ),
        },
        "hardware_coverage": {
            "status": registry_status,
            "modules": module_coverage,
            "outputs": output_coverage,
            "inputs": input_coverage,
            "without_physical_mapping": scope_coverage(
                tuple(
                    record
                    for slot, record in module_registry.items()
                    if slot not in groups_by_key
                ),
                [
                    pair
                    for group, records in grouped_outputs.items()
                    if group not in groups_by_key
                    for pair in records
                ],
                [
                    pair
                    for group, records in grouped_inputs.items()
                    if group not in groups_by_key
                    for pair in records
                ],
            ),
        },
        "protocol_capability": protocol,
        "module_registry": module_registry,
        "output_registry": output_registry,
        "input_catalog_status": input_catalog_status,
        "input_registry": input_registry,
        "groups": {group.key: group_details(group) for group in profile.groups},
    }
    return result


def communication_error_rates(successful, failed, recent):
    """Report completed attempts only, with an explicit bounded sample window."""
    total = successful + failed
    recent_failed = sum(failed for _, failed in recent)
    return {
        "error_rate_percent": round(100 * failed / total, 2) if total else None,
        "error_rate_attempts": total,
        "recent_error_rate_percent": (
            round(100 * recent_failed / len(recent), 2) if recent else None
        ),
        "recent_error_rate_attempts": len(recent),
        "recent_error_rate_failures": recent_failed,
        "recent_error_rate_from": recent[0][0] if recent else None,
        "recent_error_rate_to": recent[-1][0] if recent else None,
    }


def http_communication_summary(telemetry):
    """Compact evidence from normal HTTP polls, never a new network probe."""
    stats = telemetry.http_statistics
    completed = stats["successful_polls"] + stats["failed_polls"]
    relevant = (telemetry.data or {}).keys() - telemetry.unobserved_module_keys
    ages = [
        (snapshot - packet).total_seconds()
        for key in relevant
        if (pair := telemetry.http_packet_times.get(key))
        and (packet := pair[0]) is not None
        and (snapshot := pair[1]) is not None
        and snapshot >= packet
    ]
    minimum = telemetry.http_timing.minimum_interval
    normal = (
        telemetry._normal_http_interval or telemetry.update_interval
    ).total_seconds()
    freshness = getattr(telemetry, "http_freshness_limits", None)
    measurement_limit, action_limit = (
        freshness(telemetry.data or {}) if freshness else (None, None)
    )
    # Do not infer the physical packet period from sampled timestamp advances.
    # The independent commissioning policy requires repeated real windows;
    # normal diagnostics only corroborate the currently effective cadence.
    supported = bool(
        telemetry.last_update_success
        and not telemetry.http_recovery_reason
        and stats["comparable_poll_windows"] >= 3
        and ages
        and max(ages) <= normal
        and stats["last_duration_seconds"] is not None
        and stats["last_duration_seconds"] < normal
    )
    return {
        "status": (
            "connection_error"
            if not telemetry.last_update_success
            else "empty_snapshot"
            if not telemetry.data
            else "connected"
        ),
        "desired_poll_interval_seconds": minimum,
        "effective_poll_interval_seconds": telemetry.update_interval.total_seconds(),
        "recovery_reason": telemetry.http_recovery_reason,
        **{
            key: value
            for key, value in stats.items()
            if key not in ("total_duration_seconds", "recent_outcomes")
        },
        **communication_error_rates(
            stats["successful_polls"],
            stats["failed_polls"],
            stats.get("recent_outcomes", ()),
        ),
        "average_duration_seconds": (
            round(stats["total_duration_seconds"] / completed, 3) if completed else None
        ),
        "gateway_discovery": telemetry.api.gateway_discovery,
        "native_source_inventory": native_source_inventory(telemetry),
        "reported_field_count": len(telemetry.data or {}),
        "unobserved_module_field_count": len(telemetry.unobserved_module_keys),
        "module_presence": module_presence(
            telemetry.data or {} if telemetry.last_update_success else {},
            telemetry.historical_data,
        ),
        "relevant_field_count": len(relevant) if telemetry.last_update_success else 0,
        "cached_relevant_field_count": len(relevant & telemetry.stale_http_keys),
        "maximum_reported_packet_age_seconds": max(ages, default=None),
        "configured_packet_age_seconds": getattr(
            telemetry, "http_packet_freshness_seconds", 0
        ),
        "effective_packet_age_seconds": measurement_limit,
        "action_packet_age_seconds": (
            min(measurement_limit, action_limit) if action_limit is not None else None
        ),
        "recommended_poll_interval_seconds": normal if supported else None,
        "timing_status": telemetry.http_timing.status,
        "last_recalibration_at": (
            telemetry.http_timing.last_result["finished_at"]
            if telemetry.http_timing.last_result
            else None
        ),
        "last_recalibration_result": (
            telemetry.http_timing.last_result["status"]
            if telemetry.http_timing.last_result
            else None
        ),
        "last_verified_at": (
            telemetry.http_timing.latest["finished_at"]
            if telemetry.http_timing.latest
            else None
        ),
        "next_recalibration_at": (
            due.isoformat() if (due := telemetry.http_timing.next_due()) else None
        ),
        "previous_verified_interval_seconds": (
            telemetry.http_timing.previous["interval_seconds"]
            if telemetry.http_timing.previous
            else None
        ),
        "timing_samples": (
            list(telemetry.http_timing.samples)
            if telemetry.http_timing.active
            else (telemetry.http_timing.last_result or {}).get("samples", [])
        ),
        "recommendation_status": (
            "current_interval_supported"
            if supported
            else "insufficient_comparable_renewal_evidence"
        ),
    }


def checkpoint_attention(runtime):
    """Distinguish a normal reconciliation request from a broken checkpoint."""
    error = runtime.checkpoint_error
    if not error or error in (
        "checkpoint_waiting_for_controller",
        "checkpoint_catalogue_missing",
    ):
        return False
    return not (
        error == "checkpoint_incompatible"
        and runtime.checkpoint_rejection_reason
        in ("changeset", "catalogue_digest", "controller_identity")
    )


def historical_selector_cohort(snapshot, *, current, now):
    """Explain the original BX Plus unresolved cohort from its existing owners."""
    profile = snapshot.profile
    if (
        profile is None
        or profile.address != 0x7112
        or not profile.native_output_registry
    ):
        return {}
    analog = {
        name: (index, slot)
        for slot, (name, index, _, _) in profile.native_output_registry().items()
        if slot.startswith("analog/")
    }
    expected = BX_PLUS_ZERO_HASH_SELECTOR_INDICES | {
        name: index for name, (index, _) in analog.items()
    }
    plan = snapshot.selector_plan
    catalog = plan.catalog if plan is not None else None
    verified = catalog is not None and catalog.matches(
        profile.address, snapshot.changeset
    )
    planned = dict(plan.selectors) if plan is not None else {}
    values = (
        snapshot.native_condition_values(catalog, expected)
        if current and verified
        else {}
    )
    result = {}
    for name, index in expected.items():
        if name in analog:
            slot = analog[name][1]
            row, stamp = snapshot.output_roles.get(slot, (None, None))
            cached = ("output", slot) in snapshot.cached_hardware
            owner = "output_registry"
        else:
            row = snapshot.selector_hints.get(name)
            stamp = snapshot.selector_observation_times.get(name)
            cached = name in snapshot.cached_selectors
            owner = "selector"
        dated = stamp is not None and stamp.tzinfo is not None and stamp <= now
        if not verified:
            status = "catalogue_unverified"
        elif (
            name not in catalog.zero_hash_names
            or name not in catalog.exact_index_names
            or catalog.by_name[name].index != index
            or index in catalog.sensitive_indices
        ):
            status = "layout_mismatch"
        elif owner == "selector" and planned.get(name) != index:
            status = "not_in_current_read_plan"
        elif row is None:
            status = "pending"
        elif cached or not current:
            status = "historical"
        elif row.index is not None and row.index != index:
            status = "layout_mismatch"
        elif row.status != "read":
            status = row.status
        elif row.index != index:
            status = "layout_mismatch"
        elif not dated or type(row.value) is not int:
            status = "undated_or_invalid"
        elif values.get(name) != row.value:
            status = "conflicting_observations"
        else:
            status = "read"
        result[name] = {
            "owner": owner,
            "status": status,
            "expected_index": index,
            "resolved_index": row.index if row is not None else None,
            "last_attempted_at": stamp.isoformat() if dated else None,
            "observed_value": row.value if status == "read" else None,
        }
    return result


def discovery_refresh_evidence(snapshot, *, current, now):
    """Explain refresh progress and actual observation ages without new reads."""
    if snapshot is None or snapshot.controller is None:
        return None

    def ages(names, stamps):
        observed = sorted(
            (now - stamp).total_seconds()
            for name in names
            if (stamp := stamps.get(name)) is not None
            and stamp.tzinfo is not None
            and stamp <= now
        )
        return {
            "count": len(names),
            "dated": len(observed),
            "undated_or_invalid": len(names) - len(observed),
            "newest_seconds": observed[0] if observed else None,
            "median_seconds": median(observed) if observed else None,
            "oldest_seconds": observed[-1] if observed else None,
        }

    coverage = snapshot.selector_coverage
    pending_names = (
        sorted(snapshot.inventory_pending[0]) if snapshot.inventory_pending else []
    )
    recovery_names = sorted(snapshot.restoration_read_names())
    recovery_relays = snapshot.known_relays.keys() - snapshot.capabilities.keys()
    live_selectors = {
        name
        for name, row in snapshot.selector_hints.items()
        if name not in snapshot.cached_selectors and row.status == "read"
    }
    plan = snapshot.selector_plan
    expected_indices = dict(plan.selectors) if plan is not None else {}
    nonpositive = {}
    for name, row in sorted(snapshot.selector_hints.items()):
        if name in snapshot.cached_selectors or row.status == "read":
            continue
        stamp = snapshot.selector_observation_times.get(name)
        nonpositive[name] = {
            "status": row.status,
            "expected_index": expected_indices.get(name),
            "resolved_index": row.index,
            "last_attempted_at": stamp.isoformat() if stamp is not None else None,
        }
    dependencies = {}
    for name, row in sorted(snapshot.dependency_observations.items()):
        stamp = snapshot.dependency_observation_times.get(name)
        dependencies[name] = {
            "status": row.status if current else "historical",
            "resolved_index": row.index,
            "last_attempted_at": stamp.isoformat() if stamp is not None else None,
            "observed_value": row.value if current and row.status == "read" else None,
        }
    if not current:
        refresh_state = "not_current"
    elif snapshot.failed_objects or recovery_names or recovery_relays:
        refresh_state = "recovery_pending"
    elif (
        pending_names
        or snapshot.inventory_cursor is not None
        or snapshot.hardware_pending
        or coverage["pending"]
        or coverage["cached"]
    ):
        refresh_state = "rotation_pending"
    elif snapshot.incomplete:
        refresh_state = "incomplete_without_identified_work"
    elif nonpositive:
        refresh_state = "attempted_with_nonpositive"
    else:
        refresh_state = "attempted"

    operating = {
        uid
        for uid, cap in snapshot.configuration.items()
        if is_operating_control(cap.setting)
    }
    retained_settings = {
        uid: stamp
        for uid, (_, stamp) in snapshot.retained_settings.items()
        if uid not in snapshot.configuration
    }
    retained_relays = {
        uid: stamp
        for uid, (_, stamp) in snapshot.retained_relays.items()
        if uid not in snapshot.capabilities
    }
    return {
        "snapshot_current": current,
        "refresh_state": refresh_state,
        "as_of": now.isoformat(),
        "incomplete_flag": snapshot.incomplete,
        "failed_object_count": len(snapshot.failed_objects),
        "recovery_setting_names": recovery_names,
        "missing_known_relay_count": len(recovery_relays),
        "pending_rotation_setting_names": pending_names,
        "inventory_cursor_pending": snapshot.inventory_cursor is not None,
        "hardware_pending": snapshot.hardware_pending,
        "selector_pending": coverage["pending"],
        "selector_cached": coverage["cached"],
        "nonpositive_selectors": nonpositive,
        "dependency_observations": dependencies,
        "historical_selector_cohort": historical_selector_cohort(
            snapshot, current=current, now=now
        ),
        # Only exact per-property stamps, not a global scan timestamp.
        # Cohort ages describe provenance, not a freshness or authority SLA.
        "observation_age": {
            "live_positive_selectors": ages(
                live_selectors, snapshot.selector_observation_times
            ),
            "live_settings": ages(snapshot.configuration, snapshot.observation_times),
            "live_relays": ages(snapshot.capabilities, snapshot.observation_times),
            "live_operating_settings": ages(operating, snapshot.observation_times),
            "live_static_settings": ages(
                snapshot.configuration.keys() - operating, snapshot.observation_times
            ),
            "retained_settings": ages(retained_settings, retained_settings),
            "retained_relays": ages(retained_relays, retained_relays),
        },
    }


def selector_wait_reason(runtime):
    """Explain current pending live Discovery using existing admission evidence."""
    relay = runtime.vbus_coordinator
    if not relay or not relay.data:
        return None
    coverage = relay.data.selector_coverage
    if not (coverage["pending"] or coverage.get("cached", 0)):
        return None
    if not runtime.coordinator.last_update_success:
        return "telemetry_unavailable"
    api = runtime.coordinator.api
    if not relay.last_update_success or (api.parameter_transport_health() or {}).get(
        "consecutive_transport_failures", 0
    ):
        return "parameter_unavailable"
    if getattr(runtime, "command_only", False) and getattr(
        relay, "_command_only_bootstrapped", False
    ):
        return "monitoring_disabled"
    if relay.has_priority_control_work():
        return "selectors_wait_controls"
    if relay._capture_waiting:
        return "selectors_wait_capture"
    if api.parameter_load_wait() > 0:
        return "selectors_wait_budget"
    return None


def vbus_communication_summary(runtime):
    """Read the existing immutable transport snapshot; do not open a grant."""
    health = runtime.coordinator.api.parameter_transport_health() or {}
    relay = runtime.vbus_coordinator
    sessions = health.get("recent_sessions", ())
    outcome = None
    if sessions and sessions[-1].get("deferred"):
        outcome = "deferred"
    elif health.get("recent_outcomes"):
        outcome = "failed" if health["recent_outcomes"][-1][1] else "successful"
    total = health.get("sessions", 0)
    timings = {
        phase: {
            "average_seconds": round(row["total_seconds"] / row["count"], 3),
            "maximum_seconds": row["max_seconds"],
            "last_seconds": row["last_seconds"],
        }
        for phase, row in health.get("phase_timings", {}).items()
        if row.get("count")
    }
    status = (
        "not_configured"
        if relay is None
        else "connection_error"
        if health.get("consecutive_transport_failures")
        else "connected"
        if relay.last_update_success and health.get("successful_sessions")
        else "waiting"
    )
    return {
        "status": status,
        "command_only_test": getattr(runtime, "command_only", False),
        "command_only_bootstrapped": getattr(
            relay, "_command_only_bootstrapped", False
        ),
        "deferred_read_demand": {
            "properties": len(getattr(relay, "_pending_names", ())),
            "weekly_owners": len(getattr(relay, "_pending_weekly_owners", ())),
            "relays": len(getattr(relay, "_pending_relay_recovery", ())),
        },
        "post_write_recovery": getattr(relay, "post_write_status", None),
        "operating_projection": getattr(relay, "_next_operating_projection", None),
        "passive_observation": dict(
            getattr(runtime.coordinator, "passive_observation", {})
        ),
        **{
            name: health.get(name, 0)
            for name in (
                "sessions",
                "successful_sessions",
                "failed_sessions",
                "tcp_connections",
                "reused_connections",
                "read_requests",
                "lookup_requests",
                "lookup_cache_hits",
                "release_attempts",
                "release_failures",
                "read_resync_attempts",
                "consecutive_transport_failures",
            )
        },
        **communication_error_rates(
            health.get("successful_sessions", 0),
            health.get("failed_sessions", 0),
            health.get("recent_outcomes", ()),
        ),
        "connection_reuse_percent": (
            round(100 * health.get("reused_connections", 0) / total, 1)
            if total
            else None
        ),
        "release_deadline_misses": health.get("release_deadline_misses"),
        "release_unconfirmed_sessions": health.get("release_unconfirmed_sessions"),
        "release_recoveries": health.get("release_recoveries"),
        "last_failure": health.get("last_failure"),
        "last_session_outcome": outcome,
        "last_session_finished_at": health.get("last_session_finished_at"),
        "capture_batch_limit": (
            BATCH_SIZE if relay and relay.data and relay.data.controller else None
        ),
        "capture_batch_source": "fixed_archive_bound",
        "measured_scalar_batch": (
            runtime.performance_test.measured_capture_batch(
                relay.data.controller, relay.data.changeset
            )
            if relay and relay.data and relay.data.controller
            else None
        ),
        "effective_timing": {
            **runtime.coordinator.api.parameter_timing(),
            **(
                {
                    "effective_background_gap_seconds": relay._background_read_gap(),
                    "operational_minimum_seconds": getattr(
                        relay, "operational_minimum_seconds", 0
                    ),
                    "static_refresh_seconds": (
                        relay.static_refresh_interval.total_seconds()
                        if getattr(relay, "static_refresh_interval", None) is not None
                        else None
                    ),
                    "structural_refresh_seconds": (
                        relay.structural_refresh_interval.total_seconds()
                        if getattr(relay, "structural_refresh_interval", None)
                        is not None
                        else None
                    ),
                    "performance_recalibration_days": getattr(
                        runtime.performance_test, "recurrence", PERFORMANCE_PERIOD
                    ).days,
                    "operational_target_seconds": (
                        relay._operational_refresh_interval().total_seconds()
                    ),
                    "coordinator_refresh_seconds": relay.update_interval.total_seconds(),
                    "operating_cycle": operating_cycle_evidence(relay),
                }
                if relay
                else {}
            ),
        },
        "phase_timings": timings,
    }


def operating_cycle_evidence(relay):
    """Report only the measured owner's completed and pending routine cohorts."""
    snapshot = relay.data
    timing = relay.api.parameter_timing()
    context = relay._operating_timing_key(snapshot, timing)
    if context is None or not context[-1] or context != relay._operating_timing_context:
        return {
            "status": "not_measured",
            "expected_properties": len(relay._operating_ids(snapshot))
            if snapshot
            else 0,
            "completed_samples": [],
        }
    _, _, _, _, _, ids = context
    pending = relay._operating_timing_pending & ids
    samples = relay._operating_timing_cycles
    current = (
        relay.last_update_success
        and relay.telemetry.last_update_success
        and find_profile(relay.telemetry.observed_inventory)[1] == snapshot.controller
    )
    return {
        "status": (
            "historical"
            if not current
            else "measured"
            if len(samples) == 2
            else "provisional"
        ),
        "expected_properties": len(ids),
        "pending_properties": len(pending),
        "renewed_properties": len(ids - pending),
        "partial_service_seconds": round(relay._operating_timing_elapsed, 3),
        "partial_occupied_seconds": round(relay._operating_timing_occupied, 3),
        "completed_samples": [
            {"target_seconds": target, "service_seconds": service}
            for target, service in samples
        ],
    }


def performance_summary(test, timing=None):
    """Project bounded completed stages and the actually applied timing profile."""
    report = test.report()
    timing = timing or {}
    applied = timing.get("report")

    def compact(row):
        if row is None:
            return None
        samples = row["samples"]
        stages = {}
        for size in sorted({sample["requested"] for sample in samples}):
            group = [sample for sample in samples if sample["requested"] == size]
            stages[str(size)] = {
                "samples": len(group),
                "passed": sum(verified_performance_sample(sample) for sample in group),
                "max_http_stale_before": max(s["http_stale_before"] for s in group),
                "max_http_stale_after": max(s["http_stale_after"] for s in group),
                "mean_seconds": round(
                    sum(sample["elapsed_seconds"] for sample in group) / len(group), 3
                ),
                "failed_sessions": sum(sample["failed_sessions"] for sample in group),
                "release_failures": sum(sample["release_failures"] for sample in group),
            }
        return {
            "release_version": row.get("release_version"),
            "finished_at": row["finished_at"],
            "status": row["status"],
            "reason": row["reason"],
            "maximum_verified_batch": row["maximum_verified_batch"],
            "stages": stages,
        }

    return {
        "status": report["status"],
        "commissioning_status": report["commissioning_status"],
        "periodic": report["periodic"],
        "wait_reason": report["wait_reason"],
        "next_due": report["next_due"],
        "last_recalibration_at": (
            report["latest"]["finished_at"] if report["latest"] else None
        ),
        "last_recalibration_result": (
            report["latest"]["status"] if report["latest"] else None
        ),
        "last_verified_at": applied,
        "last_recalibration_applied": (
            applied == report["latest"]["finished_at"] if report["latest"] else None
        ),
        "rejected_timing_at": timing.get("rejected_report"),
        "retained_verified_timing": report["retained_verified_timing"],
        "active_sample_count": len(report["active_samples"]),
        "latest": compact(report["latest"]),
        "previous": compact(report["previous"]),
        "comparable": report["comparable"],
        "comparison_status": report["comparison_status"],
    }


def menu_parameter_reason(profile, definition):
    """Use the existing native menu review, not an inferred write flag."""
    if (
        definition
        and profile.address == 0x7112
        and profile.configuration_changeset == BX_PLUS_CHANGESET
        and bx_plus_other_hardware_menu(definition)
    ):
        return "native_other_hardware_menu"
    if (
        profile.menu_review is not None
        and definition
        and definition.metadata.get("menu_refs")
        and not definition.metadata.get("compound_ref")
        and (
            definition.metadata.get("rpt_storage") in ("preferences", "persistent")
            or definition.metadata.get("compound_parent_read_candidate")
        )
    ):
        return profile.menu_review(definition.name)
    return None


def candidate_read_evidence(candidates, capture):
    """Classify exact cached component evidence without inventing a live value."""
    result = []
    for kind, components in candidates:
        rows = []
        for name, index in components:
            observed = capture.results.get(name) if capture else None
            status = observed.status if observed else "not_attempted"
            if (
                observed
                and status == "read"
                and (observed.index != index or type(observed.value) is not int)
            ):
                status = "layout_mismatch"
            row = {"name": name, "index": index, "capture_status": status}
            if status == "read":
                row["raw_value"] = observed.value
            rows.append(row)
        statuses = {row["capture_status"] for row in rows}
        if statuses == {"read"}:
            status = "capture_readable"
        elif "layout_mismatch" in statuses:
            status = "layout_mismatch"
        elif statuses == {"not_attempted"}:
            status = "not_attempted"
        elif statuses & {"not_resolved", "read_refused"}:
            status = "capture_unresolved"
        else:
            status = "capture_incomplete"
        result.append(
            {
                "kind": kind,
                "components": rows,
                "status": status,
                "value_semantics": "capture_only_not_live",
                "equivalence": "live_verification_required",
                "runtime_eligible": kind != "review_only",
            }
        )
    return result


def snapshot_telemetry(telemetry):
    """Copy cached field evidence on HA's thread; never pass the owner to a worker."""
    return SimpleNamespace(
        data=dict(telemetry.data or {}),
        last_update_success=telemetry.last_update_success,
        telemetry_observations=dict(telemetry.telemetry_observations),
        fallback_keys=frozenset(telemetry.fallback_keys),
        passive_keys=frozenset(getattr(telemetry, "passive_keys", ())),
        stale_http_keys=frozenset(telemetry.stale_http_keys),
        http_packet_times=dict(telemetry.http_packet_times),
        equivalent_sensor_routes=dict(telemetry.equivalent_sensor_routes),
        source_routes=dict(getattr(telemetry, "source_routes", {})),
        module_route_presence=dict(getattr(telemetry, "module_route_presence", {})),
        unobserved_module_keys=frozenset(
            getattr(telemetry, "unobserved_module_keys", ())
        ),
    )


def telemetry_field_inventory(telemetry, discovery, capture, catalogue_identity):
    """Export cached native field evidence, not gateway IDs or raw payloads."""
    live = telemetry.data or {} if telemetry.last_update_success else {}
    known = telemetry.telemetry_observations
    fields = []
    inventory = device_inventory(live)
    fresh_inventory = device_inventory(
        {
            key: endpoint
            for key, endpoint in live.items()
            if key not in telemetry.stale_http_keys
        }
    )
    profile, observed_controller = find_profile(inventory)
    controller = discovery.controller if discovery else observed_controller
    if discovery and observed_controller != controller:
        profile = discovery.profile
    # Retained packet identities and the exact catalogue can explain a
    # historical mapping; they must never qualify a live fallback or write.
    historical_inventory = device_inventory(
        {key: endpoint for key, (endpoint, _) in known.items()}
    )
    if find_profile(historical_inventory)[1] != controller:
        historical_inventory = {}
    if find_profile(fresh_inventory)[1] != controller:
        fresh_inventory = {}
    changeset = discovery.changeset if discovery else None
    owner, layout, catalog = catalogue_identity or (None, None, None)
    if owner != controller or layout != changeset:
        catalog = None
    matching_capture = (
        capture and capture.controller == controller and capture.changeset == changeset
    )
    if catalog is None and matching_capture:
        catalog = capture.catalog
    selected_routes = telemetry.equivalent_sensor_routes
    module_route_presence = getattr(telemetry, "module_route_presence", {})
    for key in sorted(known.keys() | live.keys()):
        previous, stamp = known.get(key, (None, None))
        endpoint = live.get(key, previous)
        if endpoint is None:
            continue
        route = http_field_identity(key, endpoint)
        if route is None:
            fields.append(
                {
                    "mapping_status": "unrecognized_packet",
                    "reconciliation_status": "unmapped",
                }
            )
            continue
        device, (destination, protocol, command, field_id) = route
        if not re.fullmatch(r"[0-9A-Fa-f_]+", field_id):
            fields.append(
                {
                    "mapping_status": "unrecognized_field",
                    "reconciliation_status": "unmapped",
                }
            )
            continue
        fallback = key in telemetry.fallback_keys and previous is not None
        passive = key in getattr(telemetry, "passive_keys", ()) and previous is not None
        stale = key in telemetry.stale_http_keys
        observed = previous if fallback or passive else endpoint
        value = observed.value
        unit = observed.unit
        if isinstance(unit, str) and unit.casefold() in ("ω", "ohm", "ohms"):
            unit = "Ω"
        # The gateway may contain arbitrary text. Export only native
        # numerical evidence and a bounded set of measurement units.
        if unit not in (
            "°C",
            "°F",
            "%",
            "Wh",
            "kWh",
            "MWh",
            "GWh",
            "W",
            "kW",
            "l",
            "L",
            "l/h",
            "L/h",
            "l/min",
            "L/min",
            "m³",
            "m³/h",
            "bar",
            "Pa",
            "kPa",
            "psi",
            "Ω",
            "Ohm",
            "s",
            "h",
            "W/m²",
            "W/qm",
            "V",
            "mV",
            "A",
            "mA",
            "Hz",
            "%RH",
        ):
            unit = None
        numeric = type(value) is int or (type(value) is float and isfinite(value))
        packet_at, snapshot_at = telemetry.http_packet_times.get(key, (None, None))
        presence = module_route_presence.get(key)
        row = {
            "channel": f"{device.channel:02X}",
            "source_address": f"{device.address:04X}",
            "destination": f"{destination:04X}",
            "protocol": f"{protocol:02X}",
            "command": f"{command:04X}",
            "field": field_id,
            "unit": unit,
            "value": value if unit and numeric else None,
            "quality": (
                "previously_observed_unavailable"
                if presence == "previously_observed_unavailable"
                else "module_not_observed"
                if presence == "not_observed"
                or key in getattr(telemetry, "unobserved_module_keys", ())
                else "vbus_passive"
                if passive
                else "vbus_fallback"
                if fallback
                else "http_stale"
                if stale
                else "http_present"
                if key in live
                else "historical"
            ),
            "last_observed_at": stamp.isoformat() if stamp else None,
            "http_packet_at": packet_at.isoformat() if packet_at else None,
            "http_snapshot_at": snapshot_at.isoformat() if snapshot_at else None,
            "http_packet_age_seconds": (
                (snapshot_at - packet_at).total_seconds()
                if snapshot_at is not None and packet_at is not None
                else None
            ),
            "mapping_status": "unmapped",
        }
        if key in selected_routes:
            selected = selected_routes[key]
            if selected:
                selected = telemetry.source_routes.get(selected, selected)
            row["equivalent_source_selected"] = (
                selected
                if selected and re.fullmatch(r"[0-9A-Fa-f_]+", selected)
                else None
            )
        logical = (
            profile.telemetry_binding(key, endpoint, controller)
            if profile and profile.telemetry_binding
            else None
        )
        if logical:
            address, capability = logical
            row["logical_device_address"] = f"{address:04X}"
            row["capability"] = capability
            row["mapping_status"] = "packet_semantics_verified"
        live_candidates = telemetry_parameter_candidates(
            key, endpoint, controller, changeset, catalog, fresh_inventory
        )
        # Historical inventory is diagnostic-only. Reuse the same mapping
        # rather than maintaining a second catalogue or duplicating live work.
        candidates = live_candidates or telemetry_parameter_candidates(
            key, endpoint, controller, changeset, catalog, historical_inventory
        )
        row["vbus_candidates"] = candidate_read_evidence(
            candidates, capture if matching_capture else None
        )
        for (kind, components), candidate in zip(
            candidates, row["vbus_candidates"], strict=True
        ):
            current_context = (kind, components) in live_candidates
            candidate["identity_context"] = "fresh" if current_context else "historical"
            candidate["runtime_eligible"] &= current_context
            if kind == "temperature_proxy":
                candidate["encoding_evidence"] = (
                    "same_input_typed_proxy_corroborated"
                    if matching_capture
                    and temperature_proxy_codec_proven(
                        catalog, capture.results, components
                    )
                    else "not_verified"
                )
            name, index = components[-1]
            if (
                fallback
                and getattr(observed, "parameter_mapping", None)
                == f"{controller.address:04X}/{changeset & 0xFFFFFFFF:08X}/{name}/{index}"
            ):
                candidate["live_read"] = True
        row["reconciliation_status"] = (
            "candidate_readable"
            if any(
                candidate["status"] == "capture_readable"
                for candidate in row["vbus_candidates"]
            )
            else "candidate_unresolved"
            if any(
                candidate["status"] in ("capture_unresolved", "layout_mismatch")
                for candidate in row["vbus_candidates"]
            )
            else "candidate_incomplete"
            if candidates
            else "no_verified_parameter_candidate"
            if logical
            else "unmapped"
        )
        binding = temperature_binding(
            key, endpoint, controller, changeset, catalog, fresh_inventory
        )
        if binding and (controller in fresh_inventory or fallback):
            name, index = binding
            result = capture.results.get(name) if matching_capture else None
            mapping = (
                f"{controller.address:04X}/{changeset & 0xFFFFFFFF:08X}/{name}/{index}"
            )
            read_status = (
                "live_read"
                if fallback and getattr(observed, "parameter_mapping", None) == mapping
                else result.status
                if result
                else "not_attempted"
            )
            row["parameter_binding"] = {
                "name": name,
                "index": index,
                "capture_status": result.status if result else "not_attempted",
                "read_status": read_status,
                "scale": "0.1",
            }
            row["mapping_status"] = "profile_bound"
            if read_status == "live_read":
                row["reconciliation_status"] = "verified_live_alternative"
        if any(candidate.get("live_read") for candidate in row["vbus_candidates"]):
            row["reconciliation_status"] = "verified_live_alternative"
        fields.append(row)
    return fields


def native_state_status(state):
    """Classify actual HA state without exporting identifiers or state values."""
    if state is None:
        return "not_loaded"
    return state.state if state.state in ("unknown", "unavailable") else "value"


def telemetry_registry_inventory(telemetry, rows, devices, entry_id, state_lookup=None):
    """Describe existing packet entities without publishing private identifiers."""
    serial = (telemetry.api.product_details or {}).get("serial")
    if not serial:
        return []
    known = telemetry.historical_data
    live = telemetry.data or {} if telemetry.last_update_success else {}
    identities = telemetry.capability_identities

    def reference(kind, value):
        # Entry-scoped, stable pseudonyms permit duplicate/device comparison
        # without exposing custom names, unique IDs, serials or registry IDs.
        return sha256(f"{entry_id}/{kind}/{value}".encode()).hexdigest()[:16]

    rows = tuple(rows)
    by_uid = {
        row.unique_id: row
        for row in rows
        if row.config_entry_id == entry_id
        and row.platform == DOMAIN
        and row.entity_id.startswith("sensor.")
    }
    records = []
    for row in rows:
        if (
            row.config_entry_id != entry_id
            or row.platform != DOMAIN
            or not row.entity_id.startswith("sensor.")
        ):
            continue
        scoped = row.unique_id.startswith(f"{serial}_")
        key = row.unique_id.removeprefix(f"{serial}_") if scoped else row.unique_id
        if not re.fullmatch(
            r"[0-9A-Fa-f]{2}_[0-9A-Fa-f]{4}_[0-9A-Fa-f]{4}_"
            r"(?:[0-9A-Fa-f]{2}_)?[0-9A-Fa-f]{4}__[0-9A-Fa-f_]+",
            key,
        ):
            continue
        endpoint = live.get(key, known.get(key))
        route = http_field_identity(key, endpoint) if endpoint else None
        capability = identities.get(key)
        device = devices.async_get(row.device_id) if row.device_id else None
        binding = "unverified" if device else "no_device"
        if device and capability:
            logical_key = capability_device_key(capability)
            if (DOMAIN, f"vbus:{logical_key}") in device.identifiers:
                binding = "native_logical"
        if device and route and binding == "unverified":
            source = route[0]
            if (DOMAIN, f"vbus:{source.native_key}") in device.identifiers:
                binding = "native_source"
            elif (DOMAIN, f"{source.serial}_{source.source}") in device.identifiers:
                binding = "legacy_source"
        primary = by_uid.get(
            getattr(row, "options", {}).get(DOMAIN, {}).get("canonical_alias_of")
        )
        records.append(
            {
                "registered_route": key,
                "identity_form": "scoped" if scoped else "legacy",
                "entity_ref": reference("entity", row.entity_id),
                "device_ref": reference("device", row.device_id)
                if row.device_id
                else None,
                "device_binding": binding,
                "compatibility_primary_ref": (
                    reference("entity", primary.entity_id) if primary else None
                ),
                "capability": capability.removeprefix(f"{serial}/")
                if capability
                else None,
                "native_state": native_state_status(state_lookup(row.entity_id))
                if state_lookup is not None
                else "not_sampled",
                "raw_http_present": key in live,
                "retained_observation": key in known,
                "renamed": row.name is not None,
                "disabled": row.disabled_by is not None,
                "hidden": row.hidden_by is not None,
            }
        )
    return sorted(records, key=lambda row: (row["registered_route"], row["entity_ref"]))


def capture_identity_current(runtime, capture, controller, discovery):
    """Same identity boundary for diagnostics and explicit backup exports."""
    relay = runtime.vbus_coordinator
    return bool(
        runtime.coordinator.last_update_success
        and capture
        and not runtime.capture_needs_confirmation
        and capture.controller == controller
        and relay
        and relay.last_update_success
        and discovery
        and discovery.controller == controller
        and discovery.changeset == capture.changeset
    )


def snapshot_capture(capture):
    """Copy only mutable capture evidence, not the shared static catalogue."""
    if capture is None:
        return None
    snapshot = copy(capture)
    snapshot.results = dict(capture.results)
    snapshot.last_failure = copy(capture.last_failure)
    return snapshot


def configuration_report(
    capture,
    previous,
    capture_current,
    checkpoint_error,
    checkpoint_rejection_reason,
    profile,
    settings,
    relays,
):
    """Build the complete historical parameter projection without HA access."""
    configuration = (
        capture.export(capture_current) if capture else {"status": "not_started"}
    )
    configuration["checkpoint_error"] = checkpoint_error
    configuration["checkpoint_rejection_reason"] = checkpoint_rejection_reason
    if capture and configuration.get("error"):
        configuration["error"] = ERROR_CODES.get(
            configuration["error"], "parameter_error"
        )
    if capture and capture_current:
        configuration["comparison"] = compare_captures(previous, capture)
    # Do not present historical inventory values as live control readback.
    # The capture is a snapshot; the existing coordinator owns current controls.
    relay_contracts = {item["parameter"]: item for item in relays.values()}
    reference_contracts = {}
    if profile and capture and capture.changeset == profile.configuration_changeset:
        bound, rejected = profile.binding_review(capture.changeset, capture.catalog)
        bound_names = {setting.name for setting in bound}
        for setting in (*profile.settings_for(capture.changeset), *bound):
            row = reference_contracts.setdefault(
                setting.name,
                {
                    "kind": setting.kind,
                    "storage_action": "save" if setting.save else "volatile",
                    "catalogue_binding": "not_confirmed",
                },
            )
            if setting.name in bound_names:
                row["catalogue_binding"] = "verified"
            if setting.name in rejected:
                row["rejected_variant_reasons"] = list(rejected[setting.name])
    compatible_capture = (
        capture
        and profile
        and capture.changeset == profile.configuration_changeset
        and capture.catalog.matches(profile.address, capture.changeset)
    )
    coverage = Counter()
    contract_coverage = Counter()
    for name, item in configuration.get("parameters", {}).items():
        control = settings.get(name)
        relay_control = relay_contracts.get(name)
        if control and control["status"] == "supported":
            item["write_access"] = "profile_verified"
            item["applicability"] = "confirmed"
            item["configuration_device_address"] = control["device_address"]
            item["storage_action"] = control["storage_action"]
            item.pop("write_access_reason", None)
        elif relay_control and relay_control["status"] == "supported":
            item["write_access"] = "profile_verified"
            item["applicability"] = "confirmed"
            item["configuration_device_address"] = relay_control["device_address"]
            item["storage_action"] = "volatile"
            item.pop("write_access_reason", None)
        elif (
            name in reference_contracts
            and reference_contracts[name]["catalogue_binding"] != "verified"
        ):
            item["write_access_reason"] = "catalogue_contract_not_confirmed"
        elif control or relay_control or name in reference_contracts:
            item["write_access_reason"] = "live_capability_not_confirmed"
        elif (
            compatible_capture
            and profile.weekly_factory is not None
            and re.fullmatch(
                r"Wsu0_Schaltuhr_Woche_Tag(?:Mo|Di|Mi|Do|Fr|Sa|So)_Daten", name
            )
        ):
            item["write_access_reason"] = "reserved_native_weekly_slot"
        elif compatible_capture and profile.menu_review is not None:
            definition = capture.catalog.by_name.get(name)
            if reason := menu_parameter_reason(profile, definition):
                item["write_access_reason"] = reason
        if name in reference_contracts:
            item["reference_contract"] = reference_contracts[name]
            item["contract_status"] = (
                "live_verified"
                if item["write_access"] == "profile_verified"
                else "live_requirements_not_confirmed"
            )
            contract_coverage[item["contract_status"]] += 1
        coverage[item["write_access"]] += 1
    configuration["write_access_counts"] = dict(coverage)
    configuration["reference_contract_counts"] = dict(contract_coverage)
    return configuration


async def async_get_config_entry_diagnostics(hass, entry):
    """Return a privacy-safe native diagnostics download for this config entry."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    runtime = entry.runtime_data
    telemetry = runtime.coordinator
    relay = runtime.vbus_coordinator
    registry_rows = er.async_entries_for_config_entry(
        er.async_get(hass), entry.entry_id
    )
    registered_controls = {
        (row.entity_id.split(".", 1)[0], row.unique_id): row.entity_id
        for row in registry_rows
        if row.platform == DOMAIN
    }

    def control_state(kind, uid):
        entity_id = registered_controls.get((kind, uid))
        return (
            native_state_status(hass.states.get(entity_id))
            if entity_id is not None
            else "not_registered"
        )

    relay_actions = [
        {key: value for key, value in action.items() if key != "_target"}
        for action in getattr(relay, "recent_relay_actions", ())
    ]
    api = telemetry.api
    configured = bool(entry.options.get(CONF_VBUS_PASSWORD))
    inventory = device_inventory(telemetry.data)
    profile, controller = find_profile(inventory)
    discovery = relay.data if relay else None
    current = bool(
        relay
        and relay.last_update_success
        and telemetry.last_update_success
        and controller
        and discovery
        and discovery.controller == controller
    )
    if not configured:
        status = "not_configured"
    elif not api.supports_parameter_access:
        status = "unsupported_gateway"
    elif not telemetry.last_update_success:
        status = "telemetry_unavailable"
    elif not controller:
        status = "unsupported_or_ambiguous_controller"
    elif not current or discovery is None:
        status = "unavailable"
    elif not discovery.capabilities:
        status = "unavailable" if discovery.retained_relays else "no_supported_relays"
    else:
        status = "supported"

    devices = []
    for device, keys in sorted(
        inventory.items(), key=lambda item: (item[0].channel, item[0].address)
    ):
        group = profile_group_for_device(profile, controller, inventory, device)
        devices.append(
            {
                "channel": f"{device.channel:02X}",
                "source_address": f"0x{device.address:04X}",
                "telemetry_fields": len(keys),
                "profile_group": group.key if group else None,
                "status": (
                    discovery.group_status.get(group.key, "not_confirmed")
                    if current and discovery and group
                    else "observed_only"
                    if telemetry.last_update_success
                    else "stale"
                ),
            }
        )

    cached = {}
    if discovery:
        cached.update(
            (cap.key, (cap, stamp, False))
            for cap, stamp in discovery.retained_relays.values()
        )
        cached.update(
            (
                cap.key,
                (
                    cap,
                    discovery.observation_times.get(uid),
                    True,
                ),
            )
            for uid, cap in discovery.capabilities.items()
        )
    relays = {}
    # When telemetry loses the controller, keep the known relay inventory
    # visible as history; the live authorization gate remains closed.
    relay_profile = profile or (discovery.profile if discovery else None)
    if relay_profile:
        for group in relay_profile.groups:
            for number in range(1, len(group.indices) + 1):
                key = (
                    f"R{number}"
                    if group.key == "controller"
                    else f"{group.key}_R{number}"
                )
                cap, stamp, live = cached.get(key, (None, None, False))
                binding = (
                    relay.command_binding(cap.unique_id) if relay and cap else None
                )
                valid = bool(current and live and binding)
                relays[key] = {
                    "native_state": control_state("select", cap.unique_id)
                    if cap
                    else "not_discovered",
                    "parameter": group.parameter(number, "Handbetrieb"),
                    "device_address": f"0x{group.address:04X}",
                    "status": "supported"
                    if valid
                    else (
                        discovery.group_status.get(group.key, "not_discovered")
                        if current
                        and discovery
                        and discovery.group_status.get(group.key)
                        not in (None, "supported")
                        else "stale"
                        if cap and not valid
                        else "not_discovered"
                        if current
                        else "not_confirmed"
                    ),
                    "writable_options": list(binding.options) if binding else [],
                    "command_identity_current": binding is not None,
                    "mode": OBSERVED_MODES.get(cap.value) if valid else None,
                    "last_observed_mode": OBSERVED_MODES.get(cap.value)
                    if cap
                    else None,
                    "last_observed_at": stamp.isoformat() if stamp else None,
                    "mode_value": cap.value if valid else None,
                    "speed_control": cap.speed_control if valid else None,
                    "registration_source": cap.registration_source if valid else None,
                    "changeset": f"{cap.changeset & 0xFFFFFFFF:08X}" if valid else None,
                    "parameter_index": cap.index if valid else None,
                }

    module_flags = {}
    if discovery:
        flags_current = bool(current and discovery.controller == controller)
        for group, flags in discovery.module_flags.items():
            module_flags[group] = {
                name: {
                    "status": observation.status if flags_current else "stale",
                    "parameter_index": observation.index if flags_current else None,
                    "raw_value": observation.value if flags_current else None,
                }
                for name, observation in flags.items()
            }

    last_error = None
    if relay and not relay.last_update_success:
        last_error = ERROR_CODES.get(str(relay.last_exception), "parameter_error")
    capture = runtime.capture
    capture_current = capture_identity_current(runtime, capture, controller, discovery)
    # Snapshot mutable capture observations while on the HA thread. Catalogue
    # definitions and observation records are read-only; the worker owns its
    # result dictionary and cannot access HA registries or runtime state.
    capture_snapshot = snapshot_capture(capture)
    previous_snapshot = snapshot_capture(runtime.previous_capture)
    checkpoint_error = runtime.checkpoint_error
    checkpoint_rejection_reason = runtime.checkpoint_rejection_reason
    settings = {}
    if discovery:
        observations = {
            **{
                uid: (cap, stamp, False)
                for uid, (cap, stamp) in discovery.retained_settings.items()
            },
            **{
                uid: (
                    cap,
                    discovery.observation_times.get(uid),
                    True,
                )
                for uid, cap in discovery.configuration.items()
            },
        }
        for capability, stamp, live in observations.values():
            binding = relay.command_binding(capability.unique_id) if relay else None
            valid = bool(current and live and binding)
            settings[capability.setting.name] = {
                "status": "supported" if valid else "stale",
                "observation_quality": (
                    "available"
                    if valid
                    else "parameter_unavailable"
                    if not current
                    else "requirements_not_confirmed"
                    if live
                    else discovery.property_quality(capability.unique_id)
                ),
                "device_address": f"0x{capability.device.address:04X}",
                "kind": capability.setting.kind,
                "native_state": control_state(
                    capability.setting.kind, capability.unique_id
                ),
                "write_access": "profile_verified" if valid else "not_confirmed",
                "command_identity_current": binding is not None,
                "storage_action": "save" if capability.setting.save else "volatile",
                "value": capability.value if valid else None,
                "last_observed_value": capability.value,
                "last_observed_at": stamp.isoformat() if stamp else None,
            }
            if capability.setting.weekly_slot is not None:
                settings[capability.setting.name].update(
                    weekly_program=capability.setting.weekly_slot,
                    observed_references=list(capability.owners) if valid else [],
                    active_references=list(capability.active_owners) if valid else [],
                    reference_coverage="known_live_links_full_check_on_edit",
                )
    field_snapshot = snapshot_telemetry(telemetry)
    catalogue_identity = runtime.catalogue_identity
    report = {
        "configuration_controls": settings,
        "gateway": {
            "type": api.product
            if api.product in ("km2", "dl2plus", "dl2", "dl3")
            else None,
            "firmware": safe_version((api.product_details or {}).get("version")),
            "discovery": api.gateway_discovery,
        },
        "telemetry": {
            "available": telemetry.last_update_success,
            "poll_interval_seconds": telemetry.update_interval.total_seconds(),
            "communication": http_communication_summary(telemetry),
            "passive_observation": dict(getattr(telemetry, "passive_observation", {})),
            "last_http_poll": telemetry.http_poll_evidence,
            "cached_sensor_count": len(telemetry.data or {}),
            "known_sensor_count": len(telemetry.telemetry_observations),
            "current_sensor_count": len(telemetry.data or {})
            if telemetry.last_update_success
            else 0,
            "fresh_http_field_count": len(
                (telemetry.data or {}).keys() - telemetry.stale_http_keys
            )
            if telemetry.last_update_success
            else 0,
            "stale_http_field_count": len(telemetry.stale_http_keys)
            if telemetry.last_update_success
            else 0,
            "fallback_field_count": len(telemetry.fallback_keys),
            "passive_field_count": len(getattr(telemetry, "passive_keys", ())),
            "missing_sensor_count": len(
                telemetry.telemetry_observations.keys() - (telemetry.data or {}).keys()
            )
            if telemetry.last_update_success
            else len(telemetry.telemetry_observations),
            "last_error": None if telemetry.last_update_success else "telemetry_error",
            "registered_fields": telemetry_registry_inventory(
                telemetry,
                registry_rows,
                dr.async_get(hass),
                entry.entry_id,
                hass.states.get,
            ),
        },
        "parameter_access": {
            "configured": configured,
            "status": status,
            "observed_controller_address": f"0x{controller.address:04X}"
            if controller
            else None,
            "reference_profile": profile.name if profile else None,
            "devices": devices,
            "last_error": last_error,
            "last_relay_action": relay_actions[-1] if relay_actions else None,
            "recent_relay_actions": relay_actions,
            "operational_catalogue": (
                "verified"
                if relay and relay._configuration_catalog() is not None
                else "not_confirmed"
            ),
            "control_recovery": bool(relay and relay._control_recovery),
            "pending_relay_recovery_count": len(relay._pending_relay_recovery)
            if relay
            else 0,
            "refresh_incomplete": bool(discovery and discovery.incomplete),
            "refresh_evidence": discovery_refresh_evidence(
                discovery, current=bool(current), now=datetime.now(UTC)
            ),
            "failed_objects": [
                {"kind": kind, "native_id": native_id}
                for kind, native_id in sorted(
                    discovery.failed_objects if discovery else (),
                    key=lambda item: (item[0], str(item[1])),
                )
            ],
            "live_selector_coverage": (
                discovery or RelayDiscovery(None, {}, {})
            ).selector_coverage,
            "selector_observed_at": {
                name: stamp.isoformat()
                for name, stamp in (
                    discovery.selector_observation_times.items() if discovery else ()
                )
                if name in discovery.selector_hints
            },
            "live_selector_wait_reason": selector_wait_reason(runtime),
            "comparison_checkpoint_rejected": runtime.rejected_previous is not None,
            "transport": api.parameter_transport_health(),
            "communication": vbus_communication_summary(runtime),
            "performance_test": runtime.performance_test.report() if relay else None,
            "relays": relays,
            "module_flags": module_flags,
            "discovery_observed_at": discovery.observed_at.isoformat()
            if discovery and discovery.observed_at
            else None,
            "discovery_changeset": f"{discovery.changeset & 0xFFFFFFFF:08X}"
            if discovery and discovery.changeset is not None
            else None,
        },
    }

    def project_cached_evidence():
        fields = telemetry_field_inventory(
            field_snapshot, discovery, capture_snapshot, catalogue_identity
        )
        return fields, configuration_report(
            capture_snapshot,
            previous_snapshot,
            capture_current,
            checkpoint_error,
            checkpoint_rejection_reason,
            profile,
            settings,
            relays,
        )

    # Keep both catalogue-heavy projections off the event loop, including
    # when the parameter channel is recovering. No grant or HA access here.
    fields, configuration = await hass.async_add_executor_job(project_cached_evidence)
    report["telemetry"]["fields"] = fields
    report["telemetry"]["reconciliation_counts"] = dict(
        Counter(row["reconciliation_status"] for row in fields)
    )
    report["configuration_discovery"] = configuration
    return report
