"""Sensor entities."""

import json
import logging
import re
from collections import defaultdict
from collections.abc import Mapping
from datetime import date
from hashlib import sha256
from typing import Any, ClassVar

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import SOURCE_IMPORT
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util.unit_conversion import (
    EnergyConverter,
    PowerConverter,
    VolumeFlowRateConverter,
)

from . import (
    DeltasolConfigEntry,
    DeltasolTelemetryCoordinator,
    measurement_value,
    normalized_unit,
    physical_identifier,
    reserved_temperature,
)
from .configuration import physical_registry_identifiers
from .configuration_entity import (
    exclusive_entry_devices,
    native_function_device_plan,
    native_function_devices,
    native_function_publishable,
    native_read_only_owner,
    native_switch_registration_plan,
    obsolete_native_registrations,
    semantic_publication_projection,
)
from .const import DOMAIN
from .deltasolapi import DeltasolEndpoint
from .diagnostics import (
    ERROR_CODES,
    controller_discovery_summary,
    http_communication_summary,
    performance_summary,
    vbus_communication_summary,
)
from .parameters import (
    device_inventory,
    find_device,
    find_profile,
    http_field_identity,
    http_property_identity,
    telemetry_device_owner,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_platform(
    hass: HomeAssistant,
    config: DeltasolConfigEntry,
    async_add_entities: AddEntitiesCallback,
    discovery_info=None,
):
    """Platform setup for Resol KM1/KM2, DL2/DL2Plus/DL3, VBus/LAN, VBus/USB sensors."""
    # This function can be removed in a future version when migration to config flow completed.
    if (
        not hass.config_entries.async_entries(DOMAIN)
        and config.get("platform") == DOMAIN
    ):
        # No config entry exists and configuration.yaml config exists, trigger the import flow.
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": SOURCE_IMPORT},
                data=config,
            )
        )

    if config.get("platform") == DOMAIN:
        _LOGGER.error(
            "The %s integration has been migrated to use a config flow setup.  Please delete the entry in configuration.yaml",
            DOMAIN,
        )

    return True


def registered_sensor_ids(registry, entry_id, serial, field, *, registered_uids=None):
    """Restore all existing same-entry identities of this exact packet field."""
    if registered_uids is not None:
        # The caller already enumerated native sensor rows for this entry.
        return tuple(
            uid for uid in (f"{serial}_{field}", field) if uid in registered_uids
        )
    return tuple(
        uid
        for uid in (f"{serial}_{field}", field)
        if (entity_id := registry.async_get_entity_id("sensor", DOMAIN, uid))
        and (row := registry.async_get(entity_id))
        and row.config_entry_id == entry_id
    )


def sensor_identity(registry, entry_id, serial, field):
    """Keep legacy registry identities; namespace newly discovered fields."""
    existing = registered_sensor_ids(registry, entry_id, serial, field)
    if existing:
        return existing[0]
    scoped = f"{serial}_{field}"
    return None if registry.async_get_entity_id("sensor", DOMAIN, scoped) else scoped


def sensor_registration_plan(
    registry,
    entry_id,
    known,
    current,
    groups,
    unobserved,
    profile,
    controller,
    *,
    registered=None,
    owned_ids=None,
):
    """Use one registration decision for native setup and reset expectations."""
    registered = registered or {}
    if owned_ids is None:
        owned_ids = {
            key: registered_sensor_ids(
                registry, entry_id, endpoint.product_details["serial"], key
            )
            for key, endpoint in known.items()
        }
    existing_keys = set(registered.values()) | {
        key for key, ids in owned_ids.items() if ids
    }
    planned = {}
    blocked = set()
    for key, endpoint in known.items():
        ids = owned_ids[key]
        if not ids:
            # Historical or transport-only evidence cannot create a new entity.
            if (
                module_command_field(profile, controller, key, endpoint)
                or key not in current
                or key in existing_keys
                or key in unobserved
            ):
                continue
            if (group := groups.get(key)) and (
                existing_keys.intersection(group)
                or key != next((route for route in group if route in current), None)
            ):
                continue
            serial = endpoint.product_details["serial"]
            uid = sensor_identity(registry, entry_id, serial, key)
            if uid is None:
                blocked.add(f"{serial}_{key}")
                continue
            ids = (uid,)
        for uid in ids:
            if uid in registered or uid in planned:
                continue
            planned[uid] = key
            existing_keys.add(key)
    return planned, blocked


def communication_diagnostic_kinds(runtime):
    """The existing entry diagnostic cohort, shared with rebuild readback."""
    return (
        ("http_communication", "vbus_communication", "vbus_performance")
        if runtime.vbus_coordinator
        else ("http_communication",)
    )


def module_command_field(profile, controller, key, endpoint):
    """Return the exact semantic command identity, not a sensor label."""
    if profile is None or controller is None or not profile.telemetry_binding:
        return None
    binding = profile.telemetry_binding(key, endpoint, controller)
    return binding if binding and binding[1].startswith("command/") else None


def command_registry_candidates(
    rows, entry_id, current, profile, controller, references=None
):
    """Preview exact transport-only sensors; preserve ambiguous and user choices."""
    routes = {}
    for key, endpoint in current.items():
        serial = endpoint.product_details["serial"]
        binding = module_command_field(profile, controller, key, endpoint)
        for uid in (f"{serial}_{key}", key):
            routes.setdefault(uid, set()).add(binding)
    candidates = []
    for row in rows:
        if (
            row.config_entry_id != entry_id
            or row.platform != DOMAIN
            or not row.entity_id.startswith("sensor.")
        ):
            continue
        evidence = routes.get(row.unique_id, ())
        if not any(evidence):
            continue
        options = row.options.get(DOMAIN, {})
        observed_consumers = references(row.entity_id) if references else None
        consumers = sorted(set(observed_consumers or ()))
        if None in evidence or len(evidence) != 1:
            action, reason = None, "ambiguous"
        elif row.name is not None or options.get("canonical_alias_of"):
            action, reason = None, "protected"
        elif (
            options.get("command_cleanup_disabled")
            and row.disabled_by == er.RegistryEntryDisabler.INTEGRATION
        ):
            action, reason = "enable", "cleanup_disabled"
        elif row.disabled_by is not None:
            action, reason = None, "existing_choice"
        elif row.hidden_by == er.RegistryEntryHider.INTEGRATION and options.get(
            "command_cleanup_hidden"
        ):
            action, reason = "restore", "cleanup_hidden"
        elif row.hidden_by is not None:
            action, reason = None, "existing_choice"
        else:
            action, reason = "hide", "transport_only"
        can_disable = (
            observed_consumers is not None
            and not consumers
            and action in ("hide", "restore")
        )
        candidates.append(
            {
                "entity_id": row.entity_id,
                "unique_id": row.unique_id,
                "name": row.name or row.original_name or row.entity_id,
                "action": action,
                "reason": reason,
                "references": consumers,
                "can_disable": can_disable,
            }
        )
    return sorted(candidates, key=lambda row: row["entity_id"])


def apply_command_registry_cleanup(registry, candidates, selection, action):
    """Apply reviewed native registry state; never delete or actuate."""
    eligible = {
        row["entity_id"]: row["unique_id"]
        for row in candidates
        if row["action"] == action or (action == "disable" and row["can_disable"])
    }
    if (
        action not in ("hide", "restore", "disable", "enable")
        or not selection
        or any(eligible.get(entity_id) != uid for entity_id, uid in selection.items())
    ):
        raise ValueError("Registry cleanup selection changed; preview again")
    rows = [registry.async_get(entity_id) for entity_id in selection]
    if any(row is None or row.unique_id != selection[row.entity_id] for row in rows):
        raise ValueError("Registry identity changed; preview again")
    for row in rows:
        options = dict(row.options.get(DOMAIN, {}))
        if action == "hide":
            options["command_cleanup_hidden"] = True
            registry.async_update_entity(
                row.entity_id, hidden_by=er.RegistryEntryHider.INTEGRATION
            )
        elif action == "restore":
            options.pop("command_cleanup_hidden", None)
            registry.async_update_entity(row.entity_id, hidden_by=None)
        elif action == "disable":
            options["command_cleanup_disabled"] = True
            registry.async_update_entity(
                row.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION
            )
        else:
            options.pop("command_cleanup_disabled", None)
            registry.async_update_entity(row.entity_id, disabled_by=None)
        registry.async_update_entity_options(row.entity_id, DOMAIN, options or None)


def registry_reset_metadata(row):
    """Reviewable native registry metadata; no controller data or credentials."""
    user_options = dict(row.options)
    native_options = dict(user_options.pop(DOMAIN, {}))
    for name in (
        "canonical_alias_of",
        "canonical_hidden",
        "command_cleanup_hidden",
        "command_cleanup_disabled",
    ):
        native_options.pop(name, None)
    if native_options:
        user_options[DOMAIN] = native_options
    computed_name = getattr(er, "COMPUTED_NAME", None)
    aliases = getattr(row, "aliases", ()) or ()
    # HA 2026.12 stores the automatic name as a non-string alias sentinel.
    # Preserve user aliases and their order; older HA uses ordinary strings.
    aliases = (
        [None if alias is computed_name else alias for alias in aliases]
        if computed_name is not None
        else sorted(aliases)
    )
    return {
        "entity_id": row.entity_id,
        "unique_id": row.unique_id,
        "device_id": row.device_id,
        "name": row.name,
        "original_name": row.original_name,
        "icon": getattr(row, "icon", None),
        "area_id": getattr(row, "area_id", None),
        "labels": sorted(getattr(row, "labels", ()) or ()),
        "disabled_by": str(row.disabled_by) if row.disabled_by is not None else None,
        "hidden_by": str(row.hidden_by) if row.hidden_by is not None else None,
        "options": dict(row.options.get(DOMAIN, {})),
        "device_class": getattr(row, "device_class", None),
        "aliases": aliases,
        # HA persists the default non-exposure to Assist as an entity option.
        # It is safe to remove a proven obsolete, non-exposed identity; HA
        # retains the option in its deleted registry entry. All other options
        # still protect removal, and the complete digest guards the review.
        "has_protected_options": bool(
            user_options and user_options != {"conversation": {"should_expose": False}}
        ),
        # Fingerprint user options instead of exporting other integrations'
        # private option values. Canonical alias/cleanup flags may change.
        "user_options_digest": sha256(
            json.dumps(user_options, sort_keys=True, default=str).encode()
        ).hexdigest(),
    }


def registry_reset_plan(
    rows,
    entry_id,
    current,
    profile,
    controller,
    groups,
    references,
    *,
    obsolete=(),
    devices=(),
    obsolete_identifiers=(),
    device_rows=None,
    device_references=None,
    child_owners=(),
    expected_native=(),
):
    """Remove only proven redundant registrations; keep all uncertain identities."""
    rows = tuple(
        row
        for row in rows
        if row.config_entry_id == entry_id and row.platform == DOMAIN
    )
    devices = tuple(devices)
    by_id = {row.entity_id: row for row in rows}
    entity_consumers = {}
    for row in rows:
        observed = references(row.entity_id)
        entity_consumers[row.entity_id] = (
            sorted(set(observed)) if observed is not None else None
        )
    device_consumers = {
        device.id: device_references(device.id) if device_references else None
        for device in devices
    }
    command = command_registry_candidates(
        rows, entry_id, current, profile, controller, entity_consumers.__getitem__
    )
    candidates = {}
    for item in command:
        candidates[item["entity_id"]] = (
            item["reason"],
            (
                item["action"] is not None
                or item["reason"] == "existing_choice"
                and by_id[item["entity_id"]].disabled_by
                == er.RegistryEntryDisabler.INTEGRATION
            )
            and not item["references"],
            item["references"],
        )
    for members in canonical_sensor_groups(rows, entry_id, current, groups):
        if len(members) < 2:
            continue
        primary = canonical_sensor_primary(members)
        if primary.disabled_by is not None or primary.hidden_by is not None:
            continue
        for row in members:
            if row.unique_id == primary.unique_id or row.entity_id in candidates:
                continue
            options = row.options.get(DOMAIN, {})
            if options.get("canonical_alias_of") != primary.unique_id:
                continue
            consumers = entity_consumers[row.entity_id]
            # A user can explicitly unhide an automatically hidden alias.
            # Preserve that choice even though the migration marker is ours.
            explicitly_unhidden = (
                options.get("canonical_hidden") is True and row.hidden_by is None
            )
            candidates[row.entity_id] = (
                "canonical_alias",
                not consumers and not explicitly_unhidden,
                consumers,
            )
    for row in rows:
        kind = row.entity_id.partition(".")[0]
        if (kind, row.unique_id) in obsolete and row.entity_id not in candidates:
            consumers = entity_consumers[row.entity_id]
            candidates[row.entity_id] = (
                "unused_native_function",
                not consumers,
                consumers,
            )
    remove, protected = [], []
    for entity_id, (reason, eligible, consumers) in sorted(candidates.items()):
        row = by_id[entity_id]
        metadata = registry_reset_metadata(row)
        # A user's explicit choices and unrelated integration options survive.
        eligible = (
            eligible
            and entity_consumers[entity_id] is not None
            and not metadata["name"]
            and not metadata["icon"]
            and not metadata["area_id"]
            and not metadata["labels"]
            and not metadata["has_protected_options"]
            and metadata["device_class"] is None
            and metadata["aliases"]
            == ([None] if getattr(er, "COMPUTED_NAME", None) is not None else [])
            and row.disabled_by in (None, er.RegistryEntryDisabler.INTEGRATION)
            and row.hidden_by in (None, er.RegistryEntryHider.INTEGRATION)
        )
        target = remove if eligible else protected
        target.append(
            {
                **metadata,
                "reason": reason,
                "references": entity_consumers[entity_id],
            }
        )
    remove_devices, protected_devices = [], []
    removing = {item["entity_id"] for item in remove}
    if device_rows is not None:
        for device in sorted(devices, key=lambda item: item.id):
            if not device.identifiers or not device.identifiers <= set(
                obsolete_identifiers
            ):
                continue
            metadata = registry_reset_device_metadata(device)
            consumers = device_consumers[device.id]
            eligible = (
                consumers is not None
                and not consumers
                and not metadata["name_by_user"]
                and not metadata["area_id"]
                and not metadata["labels"]
                and not metadata["connections"]
                and metadata["disabled_by"] is None
                and device.id not in child_owners
                and all(row.entity_id in removing for row in device_rows(device.id))
            )
            target = remove_devices if eligible else protected_devices
            target.append(
                {
                    **metadata,
                    "references": sorted(set(consumers or ())),
                    "reference_check_complete": consumers is not None,
                }
            )
    removed_device_ids = {item["device_id"] for item in remove_devices}
    plan = {
        "entry_id": entry_id,
        "controller": controller.native_key,
        "remove": remove,
        "protected": protected,
        "remove_devices": remove_devices,
        "protected_devices": protected_devices,
        "retained_count": len(rows) - len(remove),
        # Rebuild missing current native configuration identities through the
        # normal platform lifecycle. Never turn a historical hint into a target.
        "expected_native": [
            {"kind": kind, "unique_id": uid}
            for kind, uid in sorted(set(expected_native))
            if not any(
                row.entity_id.partition(".")[0] == kind and row.unique_id == uid
                for row in rows
            )
        ],
        # Include the exact retained identities in the reviewed plan. Native
        # owner reconciliation may move entities, but must not replace IDs.
        "retained_entities": [
            {
                **{
                    key: value
                    for key, value in registry_reset_metadata(row).items()
                    if key
                    in (
                        "entity_id",
                        "unique_id",
                        "name",
                        "icon",
                        "area_id",
                        "labels",
                        "device_class",
                        "aliases",
                        "user_options_digest",
                    )
                    or (
                        key in ("disabled_by", "hidden_by")
                        and value not in (None, "integration")
                    )
                },
                "references": entity_consumers[row.entity_id],
            }
            for row in sorted(rows, key=lambda row: row.entity_id)
            if row.entity_id not in removing
        ],
        "retained_devices": [
            {
                **{
                    key: value
                    for key, value in registry_reset_device_metadata(device).items()
                    if key
                    in (
                        "device_id",
                        "identifiers",
                        "name_by_user",
                        "area_id",
                        "labels",
                        "disabled_by",
                        "connections",
                    )
                },
                "references": (
                    sorted(set(device_consumers[device.id]))
                    if device_consumers[device.id] is not None
                    else None
                ),
            }
            for device in sorted(devices, key=lambda device: device.id)
            if device.id not in removed_device_ids
        ],
    }
    plan["review"] = sha256(
        json.dumps(plan, sort_keys=True, default=str).encode()
    ).hexdigest()
    return plan


def registry_reset_device_metadata(device):
    """Keep enough native identity and user metadata for a reviewed recovery."""
    return {
        "device_id": device.id,
        "identifiers": [list(item) for item in sorted(device.identifiers)],
        "connections": [
            list(item) for item in sorted(getattr(device, "connections", ()))
        ],
        "name": device.name,
        "name_by_user": getattr(device, "name_by_user", None),
        "area_id": getattr(device, "area_id", None),
        "labels": sorted(getattr(device, "labels", ()) or ()),
        "via_device_id": device.via_device_id,
        "disabled_by": (
            str(device.disabled_by) if getattr(device, "disabled_by", None) else None
        ),
    }


def source_only_device(device, inventory, owners):
    """An observed packet route whose fields all have another proven owner."""
    keys = inventory.get(device, ())
    return bool(keys) and all(
        owners.get(key) is not None and owners[key] != device for key in keys
    )


def expected_native_registrations(
    hass, entry, profile, controller, inventory, *, unresolved=None
):
    """Current native configuration cohort; no new read or registration owner."""
    relay = entry.runtime_data.vbus_coordinator
    snapshot = relay.data if relay else None
    if (
        snapshot is None
        or not relay.last_update_success
        or not relay.telemetry.last_update_success
        or snapshot.controller != controller
        or snapshot.profile != profile
    ):
        return set()
    catalog = relay._configuration_catalog()
    expected = {
        (cap.setting.kind, uid)
        for uid, cap in snapshot.configuration.items()
        if uid not in snapshot.unverified_bindings
        and snapshot.command_binding(uid) == cap
    } | {
        ("select", uid)
        for uid, cap in snapshot.capabilities.items()
        if uid not in snapshot.unverified_bindings
        and snapshot.command_binding(uid) == cap
    }
    # The existing native planner owns admission, even for an as-yet
    # unregistered function device. Do not infer identity from the menu.
    registry = dr.async_get(hass)
    local = {device.id for device in exclusive_entry_devices(registry, entry.entry_id)}
    functions = snapshot.native_functions(catalog)
    plan = native_function_device_plan(
        registry, local, controller, profile, inventory, functions
    )
    prefix = f"{controller.serial}_{controller.channel:02X}_{controller.address:04X}"
    expected.update(("sensor", f"{prefix}_function_{slot}_inventory") for slot in plan)
    if unresolved is not None:
        unresolved.update(
            ("sensor", f"{prefix}_function_{slot}_inventory")
            for slot, function in functions.items()
            if function.get("status") == "configured" and slot not in plan
        )
    readable = snapshot.native_readable_hardware_groups(catalog, inventory)
    for group in profile.groups:
        if group.key not in readable and not (
            group.key == "controller"
            and snapshot.native_controller_relationship_report(
                catalog, functions=functions
            )
        ):
            continue
        physical = find_device(inventory, group.address)
        if (
            physical is not None
            and physical.serial == controller.serial
            and physical.channel == controller.channel
            and native_read_only_owner(registry, local, physical) is not None
        ):
            expected.add(
                (
                    "sensor",
                    f"{physical.serial}_{physical.channel:02X}_{physical.address:04X}_rpt_settings",
                )
            )
        elif unresolved is not None:
            unresolved.add(
                (
                    "sensor",
                    f"{controller.serial}_{controller.channel:02X}_{group.address:04X}_rpt_settings",
                )
            )
    switches, blocked = native_switch_registration_plan(
        hass, entry.entry_id, controller, inventory, snapshot, catalog
    )
    expected.update(("binary_sensor", uid) for uid in switches)
    if unresolved is not None:
        unresolved.update(("binary_sensor", uid) for uid in blocked)
    return expected


def unresolved_native_sensor_owners(
    hass, entry_id, current, inventory, profile, controller, planned
):
    """Read back current physical owner links using the existing discovery evidence."""
    owned_ids = {key: set() for key in current}
    for uid, key in planned.items():
        if key in current and not module_command_field(
            profile, controller, key, current[key]
        ):
            owned_ids[key].add(uid)
    owners = {
        key: telemetry_device_owner(key, endpoint, inventory, profile, controller)
        for key, endpoint in current.items()
    }
    bindings = physical_registry_bindings(
        entry_id, current, owners, owned_ids, inventory, profile, controller
    )
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    local = {device.id for device in exclusive_entry_devices(devices, entry_id)}
    unresolved = set()
    for (kind, uid), candidates in bindings.items():
        if kind != "sensor" or uid not in planned:
            continue
        entity_id = registry.async_get_entity_id(kind, DOMAIN, uid)
        row = registry.async_get(entity_id) if entity_id else None
        if row is None:
            continue  # Missing entities are already part of pending rebuild.
        target = (
            devices.async_get_device(
                identifiers={(DOMAIN, f"vbus:{next(iter(candidates)).native_key}")}
            )
            if len(candidates) == 1
            else None
        )
        if (
            target is None
            or target.id not in local
            or row.config_entry_id != entry_id
            or row.platform != DOMAIN
            or row.unique_id != uid
            or row.device_id != target.id
        ):
            unresolved.add((kind, uid))
    return unresolved


def native_registry_rebuild_cohort(hass, entry, controller_key):
    """Reuse the current registration cohort and coordinator convergence evidence."""
    runtime = getattr(entry, "runtime_data", None)
    if runtime is None or runtime.closing:
        return set(), "controller_unverified", set()
    telemetry = runtime.coordinator
    current = (telemetry.data or {}) if telemetry.last_update_success else {}
    inventory = telemetry.observed_inventory
    profile, controller = find_profile(inventory if current else {})
    if profile is None or controller is None or controller.native_key != controller_key:
        return set(), "controller_unverified", set()
    registry = er.async_get(hass)
    known = {**telemetry.historical_data, **current}
    planned, blocked = sensor_registration_plan(
        registry,
        entry.entry_id,
        known,
        current,
        telemetry.equivalent_sensor_identity_groups,
        telemetry.unobserved_module_keys,
        profile,
        controller,
    )
    unresolved = unresolved_native_sensor_owners(
        hass, entry.entry_id, current, inventory, profile, controller, planned
    )
    expected = expected_native_registrations(
        hass, entry, profile, controller, inventory, unresolved=unresolved
    )
    expected.update(("sensor", uid) for uid in planned.keys() | blocked)
    expected.update(
        ("sensor", f"{entry.entry_id}_{kind}")
        for kind in communication_diagnostic_kinds(runtime)
    )
    expected.add(("button", f"{entry.entry_id}_vbus_performance_test"))
    if telemetry.api.supports_parameter_access:
        expected.add(("button", f"{entry.entry_id}_configuration_discovery"))
        expected.update(
            ("sensor", f"{entry.entry_id}_configuration_discovery_{suffix}")
            for suffix in ("status", "progress")
        )
    relay = runtime.vbus_coordinator
    snapshot = relay.data if relay is not None else None
    if (
        snapshot is None
        or not relay.last_update_success
        or snapshot.controller != controller
        or snapshot.profile != profile
    ):
        return expected, "discovery_pending", unresolved
    catalog = relay._configuration_catalog()
    if (
        catalog is None
        or snapshot.changeset != profile.configuration_changeset
        or not catalog.matches(controller.address, snapshot.changeset)
    ):
        return expected, "catalogue_unverified", unresolved
    if profile.native_input_registry is not None and (
        snapshot.input_catalog_status != "catalog_verified"
        or snapshot.input_catalog_digest != catalog.digest
    ):
        return expected, "discovery_pending", unresolved
    if (
        getattr(relay, "_last_reconciled_at", None) is None
        or snapshot.inventory_cursor is not None
        or snapshot.inventory_pending is not None
        or snapshot.selector_coverage["pending"] != 0
        or snapshot.cached_selectors
        or snapshot.hardware_pending
        or snapshot.cached_hardware
        or snapshot.failed_objects
    ):
        return expected, "discovery_pending", unresolved
    if unresolved:
        return expected, "ownership_pending", unresolved
    return expected, "current", unresolved


def native_registry_reset_plan(
    hass, entry, current, profile, controller, references, device_references
):
    """Use one current native inventory for registry cleanup and rebuild."""
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    runtime = entry.runtime_data
    obsolete, identifiers = obsolete_native_registrations(runtime.vbus_coordinator)
    inventory = runtime.coordinator.observed_inventory
    owners = {
        key: telemetry_device_owner(key, endpoint, inventory, profile, controller)
        for key, endpoint in current.items()
    }
    for native in inventory:
        if not source_only_device(native, inventory, owners):
            continue
        identifiers.add((DOMAIN, f"vbus:{native.native_key}"))
        if (
            sum(
                other.serial == native.serial and other.source == native.source
                for other in inventory
            )
            == 1
        ):
            identifiers.add((DOMAIN, f"{native.serial}_{native.source}"))
    expected, _, _ = native_registry_rebuild_cohort(hass, entry, controller.native_key)
    return registry_reset_plan(
        er.async_entries_for_config_entry(registry, entry.entry_id),
        entry.entry_id,
        current,
        profile,
        controller,
        runtime.coordinator.equivalent_sensor_identity_groups,
        references,
        obsolete=obsolete,
        devices=exclusive_entry_devices(devices, entry.entry_id),
        obsolete_identifiers=identifiers,
        device_rows=lambda device_id: er.async_entries_for_device(
            registry, device_id, include_disabled_entities=True
        ),
        device_references=device_references,
        expected_native=expected,
        child_owners={
            device.via_device_id
            for device in devices.devices.values()
            if device.via_device_id
        },
    )


def apply_registry_reset(
    registry,
    plan,
    entry_id,
    review,
    *,
    device_registry=None,
    device_rows=None,
    references=None,
    device_references=None,
):
    """Recheck the complete reviewed set before any destructive registry edit."""
    if not review or plan["review"] != review or plan["entry_id"] != entry_id:
        raise ValueError("Registry reset review changed; preview again")
    for item in plan["remove"]:
        row = registry.async_get(item["entity_id"])
        observed = (
            references(item["entity_id"])
            if references is not None
            else item["references"]
        )
        if (
            observed is None
            or bool(observed)
            or row is None
            or row.config_entry_id != entry_id
            or row.platform != DOMAIN
            or any(
                item[key] != value
                for key, value in registry_reset_metadata(row).items()
            )
        ):
            raise ValueError("Registry identity changed; preview again")
    removing_devices = plan.get("remove_devices", ())
    if removing_devices:
        if device_registry is None or device_rows is None:
            raise ValueError("Device registry reset unavailable")
        local = {
            device.id: device
            for device in exclusive_entry_devices(device_registry, entry_id)
        }
        removing = {item["entity_id"] for item in plan["remove"]}
        for item in removing_devices:
            device = local.get(item["device_id"])
            observed = (
                device_references(item["device_id"])
                if device_references is not None
                else item["references"]
            )
            if (
                observed is None
                or bool(observed)
                or device is None
                or any(
                    item[key] != value
                    for key, value in registry_reset_device_metadata(device).items()
                )
                or any(row.entity_id not in removing for row in device_rows(device.id))
                or any(
                    child.via_device_id == device.id
                    for child in device_registry.devices.values()
                )
            ):
                raise ValueError("Device registry identity changed; preview again")
    removed = []
    removed_devices = []
    failed = None
    for item in plan["remove"]:
        try:
            registry.async_remove(item["entity_id"])
        except (ValueError, KeyError) as error:
            failed = str(error)
            break
        removed.append(item["entity_id"])
    if failed is None:
        for item in removing_devices:
            device_id = item["device_id"]
            if device_registry.async_get(device_id) is not None:
                if device_rows(device_id) or any(
                    child.via_device_id == device_id
                    for child in device_registry.devices.values()
                ):
                    failed = "Device has remaining native registrations"
                    break
                try:
                    device_registry.async_remove_device(device_id)
                except (ValueError, KeyError) as error:
                    failed = str(error)
                    break
            removed_devices.append(device_id)
    return {
        "removed": removed,
        "removed_devices": removed_devices,
        "failure": failed,
    }


def registry_reset_readback(
    registry,
    device_registry,
    plan,
    result,
    *,
    references=None,
    device_references=None,
    current_expected=(),
    inventory_status="current",
    unresolved_owners=(),
):
    """Observe retained identities, user choices and known direct references.

    Immediate readback is not proof of future discovery convergence,
    Recorder history, dynamic/external references or physical acceptance.
    """
    entry_id = plan["entry_id"]
    missing_entities = []
    reappeared_entities = []
    changed_references = []
    unverified_references = []

    def check_references(identity, expected, finder):
        observed = finder(identity) if finder is not None else None
        if expected is None or observed is None:
            unverified_references.append(identity)
        elif sorted(set(observed)) != expected:
            changed_references.append(identity)

    for item in plan["retained_entities"]:
        row = registry.async_get(item["entity_id"])
        actual = registry_reset_metadata(row) if row is not None else {}
        if (
            row is None
            or row.config_entry_id != entry_id
            or row.platform != DOMAIN
            or any(
                actual.get(key) != value
                for key, value in item.items()
                if key != "references"
            )
        ):
            missing_entities.append(item["entity_id"])
        check_references(item["entity_id"], item["references"], references)
    rebuilt = []
    pending_rebuild = []
    retained = {
        (item["entity_id"].partition(".")[0], item["unique_id"])
        for item in plan["retained_entities"]
    }
    expected = {
        (item["kind"], item["unique_id"]) for item in plan.get("expected_native", ())
    } | (set(current_expected) - retained)
    for kind, uid in sorted(expected):
        item = {"kind": kind, "unique_id": uid}
        entity_id = registry.async_get_entity_id(item["kind"], DOMAIN, uid)
        row = registry.async_get(entity_id) if entity_id else None
        if (
            row is None
            or row.config_entry_id != entry_id
            or row.platform != DOMAIN
            or row.unique_id != uid
        ):
            pending_rebuild.append(item)
        else:
            rebuilt.append({**item, "entity_id": entity_id})
    removed = set(result["removed"])
    for item in plan["remove"]:
        if item["entity_id"] not in removed:
            continue
        kind = item["entity_id"].partition(".")[0]
        if (
            registry.async_get(item["entity_id"]) is not None
            or registry.async_get_entity_id(kind, DOMAIN, item["unique_id"]) is not None
        ):
            reappeared_entities.append(item["entity_id"])

    missing_devices = []
    reappeared_devices = []
    local_devices = (
        {device.id for device in exclusive_entry_devices(device_registry, entry_id)}
        if plan["retained_devices"]
        else set()
    )
    for item in plan["retained_devices"]:
        device = device_registry.async_get(item["device_id"])
        if device is None:
            missing_devices.append(item["device_id"])
            continue
        actual = registry_reset_device_metadata(device)
        if (
            not {tuple(value) for value in item["identifiers"]} <= device.identifiers
            or any(
                actual.get(key) != value
                for key, value in item.items()
                if key not in ("device_id", "identifiers", "references")
            )
            or device.id not in local_devices
        ):
            missing_devices.append(item["device_id"])
        check_references(item["device_id"], item["references"], device_references)
    removed_devices = set(result["removed_devices"])
    for item in plan["remove_devices"]:
        if item["device_id"] not in removed_devices:
            continue
        if device_registry.async_get(item["device_id"]) is not None or any(
            device_registry.async_get_device(identifiers={tuple(identifier)})
            is not None
            for identifier in item["identifiers"]
        ):
            reappeared_devices.append(item["device_id"])
    return {
        "status": (
            "incomplete"
            if (
                not result.get("reload_succeeded")
                or inventory_status != "current"
                or unresolved_owners
                or result.get("failure")
                or missing_entities
                or reappeared_entities
                or missing_devices
                or reappeared_devices
                or changed_references
                or unverified_references
                or pending_rebuild
            )
            else "observed"
        ),
        "inventory_status": inventory_status,
        "unresolved_native_owners": [
            {"kind": kind, "unique_id": uid}
            for kind, uid in sorted(set(unresolved_owners))
        ],
        "retained_entities_changed": missing_entities,
        "removed_entities_reappeared": reappeared_entities,
        "retained_devices_changed": missing_devices,
        "removed_devices_reappeared": reappeared_devices,
        "retained_references_changed": changed_references,
        "retained_references_unverified": unverified_references,
        "rebuilt_native": rebuilt,
        "pending_native_rebuild": pending_rebuild,
    }


def current_registry_reset_readback(
    hass, entry, plan, result, *, references, device_references
):
    """Observe the reviewed result plus newly admitted native identities."""
    expected, status, unresolved = native_registry_rebuild_cohort(
        hass, entry, plan["controller"]
    )
    return registry_reset_readback(
        er.async_get(hass),
        dr.async_get(hass),
        plan,
        result,
        references=references,
        device_references=device_references,
        current_expected=expected,
        inventory_status=status,
        unresolved_owners=unresolved,
    )


async def async_reset_registry(
    hass, entry, plan, review, *, references, device_references
):
    """Rebuild through the existing native entry lifecycle, never a controller reset."""
    runtime = entry.runtime_data
    if runtime.registry_reset_in_progress or runtime.closing:
        raise ValueError("Registry reset already in progress")
    runtime.registry_reset_in_progress = True
    try:
        registry = er.async_get(hass)
        result = apply_registry_reset(
            registry,
            plan,
            entry.entry_id,
            review,
            device_registry=dr.async_get(hass),
            device_rows=lambda device_id: er.async_entries_for_device(
                registry, device_id, include_disabled_entities=True
            ),
            references=references,
            device_references=device_references,
        )
        # Re-register missing supported native entities and reconcile retained
        # devices via the normal platform setup. No factory reset or SET/SAVE.
        try:
            result["reload_succeeded"] = bool(
                await hass.config_entries.async_reload(entry.entry_id)
            )
        except (HomeAssistantError, ValueError) as error:
            result["reload_succeeded"] = False
            result["failure"] = str(error)
        result["registry_readback"] = current_registry_reset_readback(
            hass,
            entry,
            plan,
            result,
            references=references,
            device_references=device_references,
        )
        # Reload may replace RuntimeData. Keep the reviewed operation only
        # on the currently loaded entry, not a second registry or disk store.
        loaded = getattr(entry, "runtime_data", None)
        if loaded is not None and not loaded.closing:
            loaded.registry_reset_result = (plan, result)
        return result
    finally:
        runtime.registry_reset_in_progress = False


def canonical_sensor_groups(rows, entry_id, known, equivalent_groups):
    """Group registered sensors only through existing proven route bindings."""
    by_uid = {
        row.unique_id: row
        for row in rows
        if row.config_entry_id == entry_id
        and row.platform == DOMAIN
        and row.entity_id.startswith("sensor.")
    }
    groups = {}
    for key, endpoint in known.items():
        serial = endpoint.product_details["serial"]
        group = equivalent_groups.get(key, (key,))
        for uid in (f"{serial}_{key}", key):
            if (row := by_uid.get(uid)) is not None:
                groups.setdefault(group, {})[uid] = row
    # A previous alias whose route evidence disappeared must no longer
    # remain hidden by our migration. Do not group it with another entity
    # on the basis of its old marker alone.
    bound = {uid for members in groups.values() for uid in members}
    return tuple(tuple(members.values()) for members in groups.values()) + tuple(
        (row,)
        for uid, row in by_uid.items()
        if uid not in bound and row.options.get(DOMAIN, {}).get("canonical_alias_of")
    )


def canonical_sensor_primary(rows):
    """Keep the original primary; never select identity by live values."""
    claimed = {row.options.get(DOMAIN, {}).get("canonical_alias_of") for row in rows}
    primaries = [row for row in rows if row.unique_id in claimed]
    if len(primaries) == 1:
        return primaries[0]
    return min(
        rows,
        key=lambda row: (
            row.disabled_by is not None,
            row.hidden_by is not None,
            getattr(row, "created_at", None) is None,
            str(getattr(row, "created_at", "")),
            row.unique_id,
        ),
    )


def canonical_sensor_display_name(rows, primary):
    """Reuse an unambiguous readable user label without moving the primary."""
    if primary.name:
        return primary.name
    names = {row.name for row in rows if row.name}
    return next(iter(names)) if len(names) == 1 else None


def reconcile_sensor_presentation(registry, groups):
    """Hide redundant presentations without retiring historical entities.

    Native registry options record only the reversible visibility migration.
    An explicit user unhide stays respected, including across reloads.
    """
    for rows in groups:
        primary = canonical_sensor_primary(rows)
        for row in rows:
            options = dict(row.options.get(DOMAIN, {}))
            updated = dict(options)
            if row.unique_id == primary.unique_id:
                if updated.pop("canonical_alias_of", None) is None:
                    continue
                if (
                    updated.pop("canonical_hidden", False)
                    and row.hidden_by == er.RegistryEntryHider.INTEGRATION
                ):
                    registry.async_update_entity(row.entity_id, hidden_by=None)
            else:
                if row.name is not None:
                    if (
                        updated.pop("canonical_hidden", False)
                        and row.hidden_by == er.RegistryEntryHider.INTEGRATION
                    ):
                        registry.async_update_entity(row.entity_id, hidden_by=None)
                elif "canonical_alias_of" not in options and row.hidden_by is None:
                    registry.async_update_entity(
                        row.entity_id, hidden_by=er.RegistryEntryHider.INTEGRATION
                    )
                    updated["canonical_hidden"] = True
                updated["canonical_alias_of"] = primary.unique_id
            if updated != options:
                registry.async_update_entity_options(
                    row.entity_id, DOMAIN, updated or None
                )


def legacy_device_candidate(devices, rows_for_device, entry_id, owner, bindings):
    """Reuse only an exclusive, fully proven historical physical device."""
    matches = []
    for device in devices:
        if (
            device.config_entries != {entry_id}
            or device.connections
            or not device.identifiers
            or any(
                domain != DOMAIN or identifier.startswith(("vbus:", "gateway:"))
                for domain, identifier in device.identifiers
            )
        ):
            continue
        rows = rows_for_device(device.id)
        if rows and all(
            row.config_entry_id == entry_id
            and row.platform == DOMAIN
            and bindings.get((row.entity_id.split(".", 1)[0], row.unique_id)) == {owner}
            for row in rows
        ):
            matches.append(device)
    return matches[0] if len(matches) == 1 else None


def physical_registry_bindings(
    entry_id, current, owners, owned_ids, inventory, profile, controller
):
    """Exact entity ownership for additive registry migration, never write authority."""
    bindings = {}

    def add(kind, uid, owner):
        if owner is not None:
            bindings.setdefault((kind, uid), set()).add(owner)

    for key, endpoint in current.items():
        owner = owners.get(key)
        if owner is None:
            continue
        semantic = (
            profile.telemetry_binding(key, endpoint, controller)
            if profile and profile.telemetry_binding
            else None
        )
        if semantic is not None and semantic[0] != owner.address:
            continue
        route = http_field_identity(key, endpoint)
        if (
            route is None
            or sum(other.native_key == owner.native_key for other in inventory) != 1
        ):
            continue
        # Unclassified addressed commands are not physical ownership proof.
        if route[1][2] != 0x0100 and semantic is None:
            continue
        for uid in owned_ids[key]:
            add("sensor", uid, owner)
    if controller is None or profile is None:
        return bindings
    prefix = f"{controller.serial}_{controller.address:04X}"
    for group in profile.groups:
        owner = find_device(inventory, group.address)
        if owner is None or owner.serial != controller.serial:
            continue
        for number in range(1, len(group.indices) + 1):
            key = (
                f"R{number}" if group.key == "controller" else f"{group.key}_R{number}"
            )
            add("select", f"{prefix}_{key}_mode", owner)
    for setting in profile.settings:
        kind, address = setting.object_key(controller.address)
        if kind != "device":
            continue
        owner = find_device(inventory, address)
        if owner is not None and owner.serial == controller.serial:
            add(setting.kind, f"{prefix}_{setting.name}_configuration", owner)
    discovery = f"{entry_id}_configuration_discovery"
    add("button", discovery, controller)
    for suffix in ("status", "progress"):
        add("sensor", f"{discovery}_{suffix}", controller)
    return bindings


def reconcile_native_sensor_owners(registry, entry_devices, entry_id, bindings, uids):
    """Correct an exact native association without replacing entity or device IDs."""
    devices = {device.id: device for device in entry_devices}
    for uid in sorted(uids):
        owners = bindings.get(("sensor", uid), ())
        if len(owners) != 1:
            continue
        owner = next(iter(owners))
        identifier = (DOMAIN, f"vbus:{owner.native_key}")
        targets = [
            device for device in devices.values() if identifier in device.identifiers
        ]
        if len(targets) != 1:
            continue
        target = targets[0]
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, uid)
        row = registry.async_get(entity_id) if entity_id else None
        if (
            row is None
            or row.platform != DOMAIN
            or row.config_entry_id != entry_id
            or row.unique_id != uid
            or row.device_id == target.id
        ):
            continue
        if row.device_id is None:
            # Recover a proven orphan without replacing its entity identity.
            registry.async_update_entity(row.entity_id, device_id=target.id)
            continue
        old = devices.get(row.device_id)
        if old is None:
            continue
        # The preceding presentation reconciliation positively established
        # this compatibility alias. Its historical registry device link is
        # part of the retained identity, not an incorrect primary owner.
        if row.options.get(DOMAIN, {}).get("canonical_alias_of"):
            continue
        # A legacy source must not silently broaden a device/area assignment.
        # Keep customized or conflicting associations for explicit review.
        if (
            getattr(old, "name_by_user", None)
            or getattr(old, "area_id", None) != getattr(target, "area_id", None)
            or getattr(old, "labels", set()) != getattr(target, "labels", set())
            or getattr(old, "connections", set())
            or any(domain != DOMAIN for domain, _ in old.identifiers)
        ):
            continue
        registry.async_update_entity(row.entity_id, device_id=target.id)


def physical_registry_claim_available(devices, entry_id, identifier):
    """A free alias or an exclusive same-entry device may be used for registration."""
    claim = devices.async_get_device(identifiers={identifier})
    return claim is None or claim.config_entries == {entry_id}


def sensor_device_binding(hass, registry, entry_devices, entry_id, uid, source, owner):
    """Preserve the exact registry device link; use logical ownership for new IDs."""
    entity_id = registry.async_get_entity_id("sensor", DOMAIN, uid)
    row = registry.async_get(entity_id) if entity_id else None
    existing = (
        entry_devices.get(row.device_id)
        if row and row.config_entry_id == entry_id
        else None
    )
    if existing:
        identifiers = sorted(
            identifier for identifier in existing.identifiers if identifier[0] == DOMAIN
        )
        if identifiers:
            # This is preservation of a registered association, not proof
            # that an older transport device is the canonical physical owner.
            preferred = [
                physical_registry_identifiers(device, DOMAIN)[0]
                for device in (owner, source)
                if device is not None
            ]
            if source:
                preferred.append(physical_registry_identifiers(source, DOMAIN)[1])
            identifier = next(
                (item for item in preferred if item in identifiers), identifiers[0]
            )
            return identifier, existing.name
    if owner is not None:
        native = (DOMAIN, f"vbus:{owner.native_key}")
        matches = [
            device for device in entry_devices.values() if native in device.identifiers
        ]
        if len(matches) == 1:
            return native, matches[0].name or owner.source
    if source is not None:
        return physical_identifier(hass, source, "sensor", uid), source.source
    return None, None


async def async_setup_entry(
    hass: HomeAssistant,
    config: DeltasolConfigEntry,
    async_add_entities: AddEntitiesCallback,
):
    """Set up the Sensors."""
    coordinator = config.runtime_data.coordinator
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    product = coordinator.api.product_details
    gateway_identifier = (DOMAIN, f"gateway:{product['serial']}")
    gateway = devices.async_get_or_create(
        config_entry_id=config.entry_id,
        identifiers={gateway_identifier},
        name=product["name"],
        manufacturer=product["vendor"],
        model=product["name"],
        serial_number=product["serial"],
        sw_version=product["version"],
        hw_version=product["build"],
    )
    async_add_entities(
        [
            CommunicationDiagnosticSensor(config, gateway_identifier, kind)
            for kind in communication_diagnostic_kinds(config.runtime_data)
        ]
    )
    registered = {}
    discovery_registered = set()
    last_structure = None
    registry_dirty = True

    @callback
    def entity_registry_changed(event):
        nonlocal registry_dirty
        row = registry.async_get(event.data["entity_id"])
        if row is None or row.config_entry_id == config.entry_id:
            registry_dirty = True

    @callback
    def device_registry_changed(event):
        nonlocal registry_dirty
        device = devices.async_get(event.data["device_id"])
        if device is None or config.entry_id in device.config_entries:
            registry_dirty = True

    @callback
    def discover_entities():
        nonlocal last_structure, registry_dirty
        structure = coordinator.structure_revision
        if structure == last_structure and not registry_dirty:
            return
        current = coordinator.data or {} if coordinator.last_update_success else {}
        registry_dirty = False
        # Preserve existing hardware device IDs. Only live observations
        # can change the device hierarchy.
        inventory = coordinator.observed_inventory if current else {}
        known = {**coordinator.historical_data, **current}
        reconcile_sensor_presentation(
            registry,
            canonical_sensor_groups(
                er.async_entries_for_config_entry(registry, config.entry_id),
                config.entry_id,
                known,
                coordinator.equivalent_sensor_identity_groups,
            ),
        )
        known_inventory = device_inventory(known)
        profile, controller = find_profile(inventory)
        owned_ids = {
            key: registered_sensor_ids(
                registry, config.entry_id, endpoint.product_details["serial"], key
            )
            for key, endpoint in known.items()
        }
        owners = {
            key: telemetry_device_owner(key, endpoint, inventory, profile, controller)
            for key, endpoint in current.items()
        }
        related = (
            {group.address for group in profile.groups}
            | {setting.owner_address for setting in profile.settings}
            if profile
            else set()
        )
        bindings = physical_registry_bindings(
            config.entry_id, current, owners, owned_ids, inventory, profile, controller
        )
        controller_device = None
        entry_devices = dr.async_entries_for_config_entry(devices, config.entry_id)
        ordered = sorted(inventory, key=lambda device: device != controller)
        for device in ordered:
            native, legacy = physical_registry_identifiers(device, DOMAIN)
            # An ambiguous native address must not gain a shared registry alias.
            if sum(other.native_key == device.native_key for other in inventory) != 1:
                continue
            known_addresses = {
                other.native_key
                for other in known_inventory
                if other.serial == device.serial and other.source == device.source
            }
            unique_label = known_addresses == {device.native_key}
            native_matches = [
                registered
                for registered in entry_devices
                if native in registered.identifiers
            ]
            if len(native_matches) > 1 or not physical_registry_claim_available(
                devices, config.entry_id, native
            ):
                continue
            existing = native_matches[0] if native_matches else None
            legacy_matches = [
                registered
                for registered in entry_devices
                if legacy in registered.identifiers
            ]
            if existing is None and source_only_device(device, inventory, owners):
                # All current fields already have another observed physical
                # owner. Do not create a device solely for their packet source.
                continue
            if existing is None:
                candidate = legacy_device_candidate(
                    entry_devices,
                    lambda device_id: er.async_entries_for_device(
                        registry, device_id, include_disabled_entities=True
                    ),
                    config.entry_id,
                    device,
                    bindings,
                )
                if candidate is not None:
                    # Add only the proven identifier; preserve all registry links.
                    existing = devices.async_update_device(
                        candidate.id,
                        new_identifiers=candidate.identifiers | {native},
                    )
            identifiers = {native}
            if (
                unique_label
                and not legacy_matches
                and physical_registry_claim_available(devices, config.entry_id, legacy)
            ):
                identifiers.add(legacy)
            parent = (
                controller_device
                if controller_device
                and device.serial == controller.serial
                and device.address in related
                else gateway
            )
            if existing and not controller and existing.via_device_id:
                continue
            if existing is None:
                existing = devices.async_get_or_create(
                    config_entry_id=config.entry_id,
                    identifiers=identifiers,
                    name=device.source,
                )
            if existing.via_device_id != parent.id:
                existing = devices.async_update_device(
                    existing.id, via_device_id=parent.id
                )
            if device == controller:
                controller_device = existing
        if profile is not None and controller is not None:
            reconcile_native_sensor_owners(
                registry,
                exclusive_entry_devices(devices, config.entry_id),
                config.entry_id,
                bindings,
                {
                    uid
                    for key, endpoint in current.items()
                    if not module_command_field(profile, controller, key, endpoint)
                    for uid in owned_ids.get(key, ())
                },
            )
        new = []
        planned, _ = sensor_registration_plan(
            registry,
            config.entry_id,
            known,
            current,
            coordinator.equivalent_sensor_identity_groups,
            coordinator.unobserved_module_keys,
            profile,
            controller,
            registered=registered,
            owned_ids=owned_ids,
        )
        entry_devices = {
            device.id: device
            for device in dr.async_entries_for_config_entry(devices, config.entry_id)
        }
        for uid, key in planned.items():
            endpoint = known[key]
            identity = http_field_identity(key, endpoint)
            source = identity[0] if identity is not None else None
            identifier, device_name = sensor_device_binding(
                hass,
                registry,
                entry_devices,
                config.entry_id,
                uid,
                source,
                owners.get(key),
            )
            # Preserve established registry identities, but a new sensor must
            # never attach this entry to another entry's physical device.
            if uid not in owned_ids.get(key, ()):
                effective_identifier = identifier or (
                    DOMAIN,
                    endpoint.product_details["serial"] + "_" + endpoint.bus_src,
                )
                owner = owners.get(key)
                if not physical_registry_claim_available(
                    devices, config.entry_id, effective_identifier
                ) or (
                    owner is not None
                    and not physical_registry_claim_available(
                        devices, config.entry_id, (DOMAIN, f"vbus:{owner.native_key}")
                    )
                ):
                    continue
            new.append(
                DeltasolSensor(
                    coordinator,
                    uid,
                    endpoint,
                    data_key=key,
                    device_identifier=identifier,
                    device_name=device_name,
                    technical_command=bool(
                        module_command_field(profile, controller, key, endpoint)
                    ),
                )
            )
            registered[uid] = key
        if not current:
            _, controller = find_profile(device_inventory(coordinator.historical_data))
        if (
            coordinator.api.supports_parameter_access
            and controller
            and controller not in discovery_registered
        ):
            discovery_registered.add(controller)
            new.extend(
                [
                    DiscoveryStatusSensor(config, controller),
                    DiscoveryProgressSensor(config, controller),
                ]
            )
        if new:
            async_add_entities(new)
        last_structure = structure

    config.async_on_unload(
        hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, entity_registry_changed)
    )
    config.async_on_unload(
        hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, device_registry_changed)
    )
    config.async_on_unload(coordinator.async_add_listener(discover_entities))
    discover_entities()
    register_native_function_entities(config, async_add_entities)


def register_native_function_entities(entry, async_add_entities):
    """Project the existing parameter snapshot through the native HA lifecycle."""
    relay = entry.runtime_data.vbus_coordinator
    if relay is None:
        return
    telemetry = relay.telemetry
    registered = {}
    hardware_entities = {}
    last_snapshot = last_catalog = last_structure = last_current = None
    last_inventory = last_owner_functions = last_owners = None
    registry_dirty = True

    def invalidate_registration():
        registration = getattr(relay, "_native_function_device_registration", None)
        if registration is not None:
            registration.clear()

    @callback
    def registry_changed(event):
        nonlocal registry_dirty
        registry_dirty = True
        invalidate_registration()

    @callback
    def publish():
        nonlocal last_snapshot, last_catalog, last_structure, last_current
        nonlocal last_inventory, last_owner_functions, last_owners, registry_dirty
        snapshot = relay.data
        inventory = telemetry.observed_inventory
        profile, controller = find_profile(inventory)
        current = (
            snapshot is not None
            and relay.last_update_success
            and telemetry.last_update_success
            and controller is not None
            and snapshot.controller == controller
        )
        catalog = relay._configuration_catalog() if current else None
        structure = telemetry.structure_revision
        if (
            (
                snapshot is last_snapshot
                or (relay.defer_inventory_projection and current and last_current)
            )
            and catalog is last_catalog
            and structure == last_structure
            and current == last_current
            and not registry_dirty
        ):
            return
        functions = snapshot.native_functions(catalog) if current else {}
        configuration = snapshot.configuration if current else {}
        # An unknown/free/unpublishable slot cannot claim a registry owner.
        # A conflicting identity still changes this set because the canonical
        # native function projection marks every affected slot as conflicting.
        # Keep *all* slots for the inventory and unresolved presentation.
        owner_functions = {
            slot: {
                key: value for key, value in function.items() if key != "activity_mode"
            }
            for slot, function in functions.items()
            if native_function_publishable(profile, function)
        }
        # Ownership is structural. Reuse only the last successful native
        # publication, never command admission, when the exact identity,
        # function and registry evidence is unchanged. Configured activity
        # is presentation evidence; it does not select a registry owner.
        stable_ownership = (
            current
            and last_current
            and not registry_dirty
            and catalog is last_catalog
            and structure == last_structure
            and inventory == last_inventory
            and snapshot.controller == last_snapshot.controller
            and snapshot.profile is last_snapshot.profile
            and snapshot.changeset == last_snapshot.changeset
            and owner_functions == last_owner_functions
        )
        if stable_ownership:
            configuration = {
                uid: cap
                for uid, cap in configuration.items()
                if (prior := last_snapshot.configuration.get(uid)) is None
                or cap.setting != prior.setting
                or cap.controller != prior.controller
            }
        registry_dirty = False
        # Only completed publication establishes an incremental baseline.
        # A failed edit or entity handoff must force fresh admission.
        last_snapshot = last_current = None
        if not current:
            owners = {}
        elif stable_ownership:
            if configuration:
                owners = native_function_devices(
                    relay.hass,
                    entry.entry_id,
                    controller,
                    profile,
                    inventory,
                    functions,
                    configuration,
                    current_owners=last_owners,
                )
                invalidate_registration()
            else:
                owners = last_owners
        else:
            owners = native_function_devices(
                relay.hass,
                entry.entry_id,
                controller,
                profile,
                inventory,
                functions,
                configuration,
            )
            invalidate_registration()
        readable = (
            snapshot.native_readable_function_settings(
                catalog, {slot: functions[slot] for slot in owners}
            )
            if owners
            else {}
        )
        relationships = (
            snapshot.native_function_relationship_report(catalog, functions)
            if functions
            else {}
        )
        active = {}
        new = []
        if current:
            prefix = (
                f"{controller.serial}_{controller.channel:02X}_{controller.address:04X}"
            )
            registry = er.async_get(relay.hass)
            for slot, function in functions.items():
                uid = f"{prefix}_function_{slot}_inventory"
                if slot in owners:
                    continue
                # A known slot without an admitted current owner must not
                # expose current settings or relationships. Keep its original
                # registry identity and explicitly report unresolved ownership.
                entity_id = registry.async_get_entity_id("sensor", DOMAIN, uid)
                row = registry.async_get(entity_id) if entity_id else None
                if row is None or (
                    row.config_entry_id != entry.entry_id
                    or row.platform != DOMAIN
                    or row.unique_id != uid
                ):
                    continue
                historical = function
                if function["status"] == "configured":
                    historical = {**function, "ownership_unconfirmed": True}
                active[uid] = (historical, {}, [])
                if uid not in registered:
                    device = dr.async_get(relay.hass).async_get(row.device_id)
                    if device is None:
                        continue
                    identifiers = {
                        item for item in device.identifiers if item[0] == DOMAIN
                    }
                    if not identifiers:
                        continue
                    entity = NativeFunctionSensor(uid, min(identifiers), slot)
                    entity.update_function(*active[uid])
                    new.append(entity)
            for slot, owner in owners.items():
                uid = f"{prefix}_function_{slot}_inventory"
                identifiers = {item for item in owner.identifiers if item[0] == DOMAIN}
                identifier = min(identifiers)
                entity_id = registry.async_get_entity_id("sensor", DOMAIN, uid)
                row = registry.async_get(entity_id) if entity_id else None
                if row is not None:
                    if (
                        row.config_entry_id != entry.entry_id
                        or row.platform != DOMAIN
                        or row.unique_id != uid
                    ):
                        continue
                    if row.device_id != owner.id:
                        registry.async_update_entity(row.entity_id, device_id=owner.id)
                        invalidate_registration()
                active[uid] = (
                    functions[slot],
                    readable.get(slot, {}),
                    relationships.get(slot, []),
                )
                if uid in registered:
                    registered[uid]._attr_device_info = DeviceInfo(
                        identifiers={identifier}
                    )
                else:
                    entity = NativeFunctionSensor(uid, identifier, slot)
                    entity.update_function(*active[uid])
                    new.append(entity)
        for uid, entity in registered.items():
            entity.update_function(*active.get(uid, (None, {}, [])))

        active_hardware = {}
        if current and profile is not None:
            readable_hardware = snapshot.native_readable_hardware_settings(
                catalog, inventory
            )
            device_registry = dr.async_get(relay.hass)
            local = {
                device.id
                for device in exclusive_entry_devices(device_registry, entry.entry_id)
            }
            for group in profile.groups:
                relationships = (
                    snapshot.native_controller_relationship_report(
                        catalog, functions=functions
                    )
                    if group.key == "controller"
                    else []
                )
                settings = readable_hardware.get(group.key)
                if not settings and not relationships:
                    continue
                physical = find_device(inventory, group.address)
                if (
                    physical is None
                    or physical.serial != controller.serial
                    or physical.channel != controller.channel
                ):
                    continue
                target = native_read_only_owner(device_registry, local, physical)
                if target is None:
                    continue
                owner, identifier = target
                uid = (
                    f"{physical.serial}_{physical.channel:02X}_"
                    f"{physical.address:04X}_rpt_settings"
                )
                entity_id = registry.async_get_entity_id("sensor", DOMAIN, uid)
                row = registry.async_get(entity_id) if entity_id else None
                if row is not None:
                    if (
                        row.config_entry_id != entry.entry_id
                        or row.platform != DOMAIN
                        or row.unique_id != uid
                        or row.device_id not in local
                    ):
                        continue
                    if row.device_id != owner.id:
                        registry.async_update_entity(row.entity_id, device_id=owner.id)
                        invalidate_registration()
                active_hardware[uid] = (settings or {}, relationships)
                if uid in hardware_entities:
                    hardware_entities[uid]._attr_device_info = DeviceInfo(
                        identifiers={identifier}
                    )
                else:
                    entity = NativeFunctionSensor(uid, identifier, None)
                    entity.update_hardware(*active_hardware[uid])
                    new.append(entity)
        for uid, entity in hardware_entities.items():
            entity.update_hardware(*active_hardware.get(uid, (None, ())))
        if new:
            # Do not mark an entity registered before HA accepts the
            # handoff. A failed synchronous handoff must be retryable.
            async_add_entities(new)
            for entity in new:
                target = hardware_entities if entity.slot is None else registered
                target[entity.unique_id] = entity
        last_snapshot, last_catalog = snapshot, catalog
        last_structure, last_current = structure, current
        last_inventory, last_owner_functions, last_owners = (
            inventory,
            owner_functions,
            owners,
        )

    entry.async_on_unload(relay.async_add_listener(publish))
    entry.async_on_unload(telemetry.async_add_listener(publish))
    entry.async_on_unload(
        relay.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, registry_changed)
    )
    # A late native entity registration or a user registry edit can change
    # association evidence without changing the parameter snapshot.
    entry.async_on_unload(
        relay.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, registry_changed)
    )
    publish()


class NativeFunctionSensor(SensorEntity):
    """Read-only configured function state; never an assertion of runtime activity."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "configured_activity"
    _attr_available = False

    def __init__(self, uid, identifier, slot):
        self._attr_unique_id = uid
        self._attr_device_info = DeviceInfo(identifiers={identifier})
        self.slot = slot
        self._added = False
        self._attr_native_value = None
        self._attr_extra_state_attributes = (
            {"native_function_slot": slot} if slot is not None else {}
        )
        if slot is None:
            self._attr_translation_key = "rpt_read_only"
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self._added = True
        self.async_on_remove(lambda: setattr(self, "_added", False))

    @callback
    def update_function(self, function, settings=None, relationships=None):
        value = None
        attributes = {"native_function_slot": self.slot}
        if function:
            conflict = bool(function.get("identity_conflict"))
            unconfirmed = bool(function.get("ownership_unconfirmed"))
            unresolved = conflict or unconfirmed
            configured = function["status"] == "configured" and not unresolved
            value = (
                "unknown"
                if unresolved
                else function.get("activity_mode") or "configured"
                if configured
                else function["status"]
            )
            attributes.update(
                native_function_type=function["type"] if not unresolved else None,
                native_function_status="unknown" if unresolved else function["status"],
                native_function_family=function["family"],
                native_function_number=function["number"] if configured else None,
                configured_activity=function.get("activity_mode")
                if configured
                else None,
            )
            if conflict:
                attributes["identity_conflict"] = True
            if unconfirmed:
                attributes["ownership_unconfirmed"] = True
            if function.get("retained_identity") and function["status"] == "unknown":
                attributes["retained_identity"] = function["retained_identity"]
            if configured:
                if "initialized" in function:
                    attributes["initialized"] = function["initialized"]
                if settings:
                    attributes["rpt_settings"] = settings
                if relationships:
                    attributes["native_relationships"] = relationships
        self._publish_inventory(value, attributes, function is not None)

    @callback
    def update_hardware(self, settings, relationships=()):
        attributes = {"rpt_settings": settings} if settings else {}
        if relationships:
            attributes["native_relationships"] = relationships
        self._publish_inventory(
            len(settings or {}) if settings is not None else None,
            attributes,
            settings is not None,
        )

    @callback
    def _publish_inventory(self, value, attributes, available):
        if (
            value == self._attr_native_value
            and semantic_publication_projection(attributes)
            == semantic_publication_projection(self._attr_extra_state_attributes)
            and available == self._attr_available
        ):
            return
        self._attr_native_value = value
        self._attr_extra_state_attributes = attributes
        self._attr_available = available
        if self._added:
            self.async_write_ha_state()


class CommunicationDiagnosticSensor(SensorEntity):
    """One native entity per communication concern, with related attributes."""

    # The per-packet topology/receipt evidence is a live diagnostic snapshot.
    # Keep counters and connection state in history without archiving this trace.
    _unrecorded_attributes = frozenset(
        {"native_source_inventory", "passive_observation"}
    )

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = False

    def __init__(self, entry, gateway_identifier, kind):
        self.runtime = entry.runtime_data
        self.kind = kind
        self._attr_unique_id = f"{entry.entry_id}_{kind}"
        self._attr_device_info = DeviceInfo(identifiers={gateway_identifier})
        self._attr_translation_key = kind
        self._attr_icon = "mdi:gauge" if kind == "vbus_performance" else "mdi:network"
        self._refresh_summary()

    def _summary(self):
        if self.kind == "http_communication":
            return http_communication_summary(self.runtime.coordinator)
        if self.kind == "vbus_communication":
            return vbus_communication_summary(self.runtime)
        return performance_summary(
            self.runtime.performance_test,
            self.runtime.coordinator.api.parameter_timing(),
        )

    def _refresh_summary(self):
        """One coherent native state and attribute projection per notification."""
        attributes = self._summary()
        status = attributes.pop("status")
        if (
            status == self._attr_native_value
            and attributes == self._attr_extra_state_attributes
        ):
            return False
        self._attr_native_value = status
        self._attr_extra_state_attributes = attributes
        return True

    @callback
    def _publish_summary(self):
        if self._refresh_summary():
            self.async_write_ha_state()

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self._refresh_summary()
        self.async_on_remove(
            self.runtime.coordinator.async_add_listener(self._publish_summary)
        )
        relay = self.runtime.vbus_coordinator
        if relay and self.kind != "http_communication":
            self.async_on_remove(relay.async_add_listener(self._publish_summary))
        if self.kind == "vbus_performance":
            self.runtime.capture_listeners.add(self._publish_summary)
            self.async_on_remove(
                lambda: self.runtime.capture_listeners.discard(self._publish_summary)
            )


class DiscoverySensor(SensorEntity):
    """Push-only projection of the existing capture; no extra bus traffic."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = False

    def __init__(self, entry, controller, suffix):
        self.runtime = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_configuration_discovery_{suffix}"
        self._attr_device_info = DeviceInfo(
            identifiers={
                physical_identifier(
                    self.runtime.coordinator.hass,
                    controller,
                    "sensor",
                    self._attr_unique_id,
                )
            }
        )

    def _refresh_projection(self):
        """One coherent capture presentation, including its current evidence."""
        value, attributes = self._projection()
        if (
            value == self._attr_native_value
            and attributes == self._attr_extra_state_attributes
        ):
            return False
        self._attr_native_value = value
        self._attr_extra_state_attributes = attributes
        return True

    @callback
    def _publish_capture(self):
        if self._refresh_projection():
            self.async_write_ha_state()

    async def async_added_to_hass(self):
        self._refresh_projection()
        self.runtime.capture_listeners.add(self._publish_capture)
        self.async_on_remove(
            lambda: self.runtime.capture_listeners.discard(self._publish_capture)
        )


class DiscoveryStatusSensor(DiscoverySensor):
    """Capture lifecycle status with existing diagnostic attributes."""

    # The full engineering report duplicates detailed live registry evidence.
    # Keep lifecycle, progress and the separately published settings recorded.
    _unrecorded_attributes = frozenset({"hardware_discovery"})

    _attr_has_entity_name = True
    _attr_translation_key = "discovery_status"

    def __init__(self, entry, controller):
        super().__init__(entry, controller, "status")
        self.controller = controller
        self._hardware_context = None
        self._refresh_projection()

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(
            self.runtime.coordinator.async_add_listener(self._publish_capture)
        )
        relay = self.runtime.vbus_coordinator
        if relay:
            self.async_on_remove(
                relay.async_add_listener(self._publish_relay_inventory)
            )

    @callback
    def _publish_relay_inventory(self):
        if not self.runtime.vbus_coordinator.defer_inventory_projection:
            self._publish_capture()

    def _projection(self):
        capture = self.runtime.capture
        status = (
            "not_started"
            if not capture
            else "awaiting_controller"
            if self.runtime.capture_needs_confirmation
            else "pausing"
            if self.runtime.stop_capture and capture.status in ("running", "recovering")
            else capture.status
        )
        telemetry = self.runtime.coordinator
        relay = self.runtime.vbus_coordinator
        snapshot = relay.data if relay else None
        catalog = relay._configuration_catalog() if relay else None
        # These are precisely the independent source inputs to the hardware
        # report. The telemetry revision covers current and retained packet
        # identities and metadata, not ordinary measurement values.
        source = (
            telemetry.structure_revision,
            telemetry.last_update_success,
            frozenset(telemetry.stale_http_keys),
            frozenset(telemetry.unobserved_module_keys),
            # The report marks an admitted alternative as current even if
            # the HTTP packet remains stale. Source selection can change
            # without a new VBus snapshot or any packet structure change.
            frozenset(getattr(telemetry, "passive_keys", ())),
            frozenset(getattr(telemetry, "fallback_keys", ())),
            relay.last_update_success if relay else False,
            getattr(relay, "_last_reconciled_at", None),
            getattr(relay, "_hardware_refresh_after", None),
        )
        previous = self._hardware_context
        if (
            previous is not None
            and previous[0] is snapshot
            and previous[1] is catalog
            and previous[2] == source
        ):
            # Reuse the entity's own completed presentation, not a mutable
            # shared observation or a second diagnostic store.
            hardware = self._attr_extra_state_attributes["hardware_discovery"]
            controller_settings = self._attr_extra_state_attributes["rpt_settings"]
        else:
            hardware = controller_discovery_summary(self.runtime, self.controller)
            controller_settings = {
                **hardware.get("read_only_controller_settings", {}),
                **hardware.get("read_only_hardware_settings", {}).get("controller", {}),
            }
        attributes = {
            **(capture.summary() if capture else {}),
            "checkpoint_error": self.runtime.checkpoint_error,
            "hardware_discovery": hardware,
            "rpt_settings": controller_settings,
        }
        if capture:
            attributes["last_error"] = (
                ERROR_CODES.get(capture.error, "parameter_error")
                if capture.error
                else None
            )
        self._hardware_context = (snapshot, catalog, source)
        return status, attributes


class DiscoveryProgressSensor(DiscoverySensor):
    """Numeric progress for native dashboards and completion automations."""

    _attr_has_entity_name = True
    _attr_translation_key = "discovery_progress"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_icon = "mdi:progress-check"

    def __init__(self, entry, controller):
        super().__init__(entry, controller, "progress")
        self._refresh_projection()

    def _projection(self):
        capture = self.runtime.capture
        if self.runtime.capture_needs_confirmation:
            return None, None
        return (capture.progress_percent if capture else 0), None


def telemetry_name_translation(name, unit):
    """Translate exact vendor labels; never infer an installed hydraulic role."""
    name = "_".join(name.casefold().split())
    unit = unit.strip().casefold()
    if unit in ("°c", "°f"):
        for key, aliases in (
            (
                "outdoor_temperature",
                (
                    "aussentemperatur",
                    "outdoor_temperature",
                    "outside_temperature",
                    "température_extérieure",
                ),
            ),
            (
                "flow_temperature",
                ("vorlauftemperatur", "flow_temperature", "température_de_départ"),
            ),
            (
                "return_temperature",
                (
                    "rücklauftemperatur",
                    "ruecklauftemperatur",
                    "return_temperature",
                    "température_de_retour",
                ),
            ),
            (
                "storage_temperature",
                ("speichertemperatur", "storage_temperature", "température_du_ballon"),
            ),
            (
                "collector_temperature",
                (
                    "kollektortemperatur",
                    "collector_temperature",
                    "température_du_capteur",
                ),
            ),
            ("temperature", ("temperatur", "temperature", "température")),
        ):
            if name in aliases:
                return key, {}
        match = re.fullmatch(
            r"(?:temperatur|temperature|température|sensor|fühler|fuehler|sonde)_?([1-9][0-9]*)",
            name,
        )
        if not match:
            match = re.fullmatch(
                r"(?:temperatur|temperature|température)_s([1-9][0-9]*)", name
            )
        if match:
            return "temperature_channel", {"number": match[1]}
    if unit == "%":
        match = re.fullmatch(r"(?:relais|relay)_?([1-9][0-9]*)", name)
        if match:
            return "relay_output", {"number": match[1]}
    if unit in ("wh", "kwh", "mwh") and name in (
        "wärmemenge",
        "waermemenge",
        "heat_quantity",
        "heat_energy",
        "quantité_de_chaleur",
    ):
        return "heat_energy", {}
    if unit in ("w", "kw") and name in ("leistung", "power", "puissance"):
        return "power", {}
    if unit in ("l/h", "l/min", "m³/h") and name in (
        "volumenstrom",
        "volume_flow",
        "flow_rate",
        "débit",
    ):
        return "volume_flow", {}
    if unit in ("bar", "pa", "kpa", "psi") and name in (
        "druck",
        "pressure",
        "pression",
    ):
        return "pressure", {}
    return None, {}


class DeltasolSensor(CoordinatorEntity, SensorEntity):
    """Representation of a Resol sensor."""

    icon_mapper: ClassVar[defaultdict[str, str]] = defaultdict(
        lambda: "mdi:alert-circle",
        {
            "°C": "mdi:thermometer",
            "%": "mdi:flash",
            "l/h": "mdi:hydro-power",
            "bar": "mdi:car-brake-low-pressure",
            "%RH": "mdi:water-percent",
            "s": "mdi:timer",
            "Wh": "mdi:solar-power-variant-outline",
            "W": "mdi:flash",
        },
    )

    def __init__(
        self,
        coordinator: DeltasolTelemetryCoordinator,
        unique_id: str,
        endpoint: DeltasolEndpoint,
        *,
        data_key: str | None = None,
        device_identifier: tuple[str, str] | None = None,
        device_name: str | None = None,
        technical_command: bool = False,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)

        # Set correct type for coordinator
        self.coordinator: DeltasolTelemetryCoordinator = coordinator

        self._attr_unique_id = unique_id
        self.data_key = data_key if data_key is not None else unique_id
        self._endpoint = endpoint
        self._device_identifier = device_identifier
        self._device_name = device_name

        key, placeholders = telemetry_name_translation(endpoint.name, endpoint.unit)
        if key:
            self._attr_has_entity_name = True
            self._attr_translation_key = key
            self._attr_translation_placeholders = placeholders
        else:
            self._attr_name = endpoint.name
        self._attr_icon = DeltasolSensor.icon_mapper[endpoint.unit]

        self._unit = endpoint.unit
        # Transport command fields are not measured relay output. Default
        # disable applies only to new registry entries; existing choices stay.
        # Exact heating-circuit Betriebsstatus is operational evidence, not
        # an arbitrary unitless engineering word. Preserve existing registry
        # preferences and continue to disable transport command fields.
        identity = getattr(coordinator, "capability_identities", {}).get(
            self.data_key, ""
        )
        heating_reason = isinstance(identity, str) and identity.endswith(
            "/operating/status"
        )
        if technical_command or (not endpoint.unit and not heating_reason):
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
            self._attr_entity_registry_enabled_default = False
        self._last_published_projection: tuple[Any, ...] | None = (
            self._measurement_projection()
        )

    @property
    def _live_key(self):
        """Select current equivalent HTTP evidence without changing entity ID."""
        if self.data_key in getattr(self.coordinator, "unobserved_module_keys", ()):
            return None
        routes = self.coordinator.equivalent_sensor_routes
        if self.data_key in routes:
            return routes[self.data_key]
        # A retained identity alone is not evidence that the physical
        # module is still observed. Do not select aggregate-only data.
        if self.data_key in getattr(
            self.coordinator, "equivalent_sensor_identity_groups", {}
        ):
            return None
        if self.data_key in getattr(
            self.coordinator,
            "alternative_keys",
            getattr(self.coordinator, "fallback_keys", ()),
        ):
            return self.data_key
        if not self.coordinator.last_update_success:
            return None
        # A reported cached packet is a displayable observation, not fresh
        # action authority. The coordinator still rejects it for writes.
        return self.data_key

    @property
    def _live_endpoint(self):
        key = self._live_key
        if key in getattr(
            self.coordinator,
            "alternative_keys",
            getattr(self.coordinator, "fallback_keys", ()),
        ):
            return self.coordinator.telemetry_observations.get(key, (None, None))[0]
        return (self.coordinator.data or {}).get(key) if key else None

    @property
    def available(self):
        """Measurements expose last-known state; freshness is not availability."""
        return True

    @property
    def _live_available(self):
        """Only a valid current field or verified alternative is live."""
        return (
            (
                self.coordinator.last_update_success
                or self._live_key
                in getattr(
                    self.coordinator,
                    "alternative_keys",
                    getattr(self.coordinator, "fallback_keys", ()),
                )
            )
            and (endpoint := self._live_endpoint) is not None
            and endpoint.product_details["serial"]
            == self._endpoint.product_details["serial"]
            and (
                (
                    endpoint.bus_src == self._endpoint.bus_src
                    and endpoint.bus_dest == self._endpoint.bus_dest
                )
                or (
                    self._live_key != self.data_key
                    and self._live_key
                    in getattr(self.coordinator, "equivalent_sensor_groups", {}).get(
                        self.data_key, ()
                    )
                )
            )
            and measurement_value(endpoint, self._unit) is not None
        )

    @property
    def _observation_key(self):
        """Use one source for retained value, timestamp and provenance."""
        if self._live_available:
            return self._live_key
        # A proven group with no common historical observation is unresolved.
        # Do not silently give its aliases different individual route values.
        return self.coordinator.equivalent_sensor_history_routes.get(
            self.data_key, self.data_key
        )

    @property
    def _display_historical(self):
        if not self._live_available:
            return True
        key = self._observation_key
        prior = self.coordinator.telemetry_observations.get(key)
        # A cached HTTP packet cannot displace a newer verified VBus value.
        return bool(
            prior
            and getattr(prior[0], "parameter_mapping", None)
            and not getattr(self._live_endpoint, "parameter_mapping", None)
        )

    @property
    def _display_endpoint(self):
        if not self._display_historical:
            return self._live_endpoint
        prior = self.coordinator.telemetry_observations.get(self._observation_key)
        if not prior:
            return None
        endpoint = prior[0]
        if (
            endpoint.product_details["serial"]
            != self._endpoint.product_details["serial"]
        ):
            return None
        if (
            endpoint.bus_src != self._endpoint.bus_src
            or endpoint.bus_dest != self._endpoint.bus_dest
        ):
            key = self._observation_key
            equivalent = self.coordinator.equivalent_sensor_history_routes.get(
                self.data_key
            )
            if key != equivalent and key not in getattr(
                self.coordinator, "equivalent_sensor_groups", {}
            ).get(self.data_key, ()):
                return None
        return endpoint

    @property
    def _last_updated(self):
        observation = self.coordinator.telemetry_observations.get(self._observation_key)
        if (
            observation
            and self._display_endpoint is not None
            and measurement_value(observation[0], self._unit) is not None
        ):
            return observation[1]
        return None

    @property
    def _last_observed_value(self):
        observation = self.coordinator.telemetry_observations.get(self._observation_key)
        return self._value_from_endpoint(observation[0]) if observation else None

    @property
    def native_value(self):
        """Return the last valid observation; native attributes expose quality."""
        endpoint = self._display_endpoint
        return self._value_from_endpoint(endpoint) if endpoint is not None else None

    def _value_from_endpoint(self, endpoint):
        value = measurement_value(endpoint, self._unit)
        if value is not None and getattr(self, "_attr_name", None) in (
            "system_time",
            "heure",
        ):
            hours, minutes = divmod(value, 60)
            value = f"{hours:02d}:{minutes:02d}"
        return value

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit of measurement of this entity, if any."""
        return normalized_unit(self._unit) or None

    @property
    def device_class(self) -> SensorDeviceClass | None:
        """Return the device class of this entity, if any."""
        if self._unit in (UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT):
            return SensorDeviceClass.TEMPERATURE
        unit = normalized_unit(self._unit)
        if unit in EnergyConverter.VALID_UNITS:
            return SensorDeviceClass.ENERGY
        if unit in PowerConverter.VALID_UNITS:
            return SensorDeviceClass.POWER
        if unit in VolumeFlowRateConverter.VALID_UNITS:
            return SensorDeviceClass.VOLUME_FLOW_RATE
        # Relay speed and other percentages are not electrical power factor.
        # Use the current value when the field is present. Fall back to the creation-time value when it disappears.
        current = (
            self.coordinator.data.get(self.data_key) if self.coordinator.data else None
        )
        value = current.value if current is not None else self._endpoint.value
        if isinstance(value, date):
            return SensorDeviceClass.DATE
        return None

    @property
    def state_class(self) -> SensorStateClass | str | None:
        """Return the state class of this entity, if any."""
        device_class = self.device_class
        if device_class in (
            SensorDeviceClass.TEMPERATURE,
            SensorDeviceClass.POWER,
            SensorDeviceClass.VOLUME_FLOW_RATE,
        ):
            return SensorStateClass.MEASUREMENT
        if device_class == SensorDeviceClass.ENERGY:
            return SensorStateClass.TOTAL_INCREASING
        return None

    def _measurement_projection(self) -> tuple[Any, ...]:
        """Ignore timestamp-only refreshes; the native diagnostic keeps them."""
        attributes = dict(self.extra_state_attributes or {})
        attributes.pop("observed_at", None)
        attributes.pop("packet_at", None)
        return (
            self.native_value,
            self.available,
            self.native_unit_of_measurement,
            self.device_class,
            self.state_class,
            attributes,
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Publish only a semantic value, quality or source change."""
        projection = self._measurement_projection()
        if projection == self._last_published_projection:
            return
        self.async_write_ha_state()
        self._last_published_projection = projection

    @property
    def device_info(self) -> DeviceInfo:
        """Return device specific attributes."""
        # Device unique identifier is the serial + bus_src
        product_details = self._endpoint.product_details
        return DeviceInfo(
            identifiers={
                self._device_identifier
                or (DOMAIN, product_details["serial"] + "_" + self._endpoint.bus_src)
            },
            name=self._device_name or self._endpoint.bus_src,
            manufacturer=product_details["vendor"],
            model=product_details["name"],
            sw_version=product_details["version"],
            serial_number=product_details["serial"],
            hw_version=product_details["build"],
            model_id=product_details["features"],
        )

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return the state attributes of this device."""
        stamp = self._last_updated
        available = self._live_available and not self._display_historical
        key = self._observation_key
        endpoint = self._display_endpoint
        mapping = getattr(endpoint, "parameter_mapping", None)
        cached = (
            available
            and not mapping
            and key in getattr(self.coordinator, "stale_http_keys", ())
        )
        attr = {
            "source": (
                "vbus_passive"
                if isinstance(mapping, str) and mapping.startswith("broadcast/")
                else "vbus"
                if mapping
                else "http"
            ),
            "source_mapping": mapping
            or getattr(self.coordinator, "source_routes", {}).get(key, key),
            "property_identity": http_property_identity(self.data_key, self._endpoint),
            "capability_identity": self.coordinator.capability_identities.get(
                self.data_key
            ),
            "observed_at": stamp.isoformat() if stamp else None,
            "packet_at": (
                endpoint.packet_at.isoformat()
                if getattr(endpoint, "packet_at", None)
                else None
            ),
            "freshness": (
                "cached"
                if cached
                else "recent_wire_receipt"
                if available
                and isinstance(mapping, str)
                and mapping.startswith("broadcast/")
                else "unknown"
                if available
                else "stale_last_known"
                if stamp
                else "unknown"
            ),
        }
        # Gateway snapshot time is receipt evidence, not controller capture.
        if not available:
            presence = getattr(self.coordinator, "module_route_presence", {}).get(
                self.data_key
            )
            if presence == "previously_observed_unavailable":
                attr["Measurement status"] = presence
            elif presence == "not_observed" or self.data_key in getattr(
                self.coordinator, "unobserved_module_keys", ()
            ):
                attr["Measurement status"] = "module_not_observed"
            elif key is None:
                group = getattr(
                    self.coordinator, "equivalent_sensor_identity_groups", {}
                ).get(self.data_key, (self.data_key,))
                unconfirmed = normalized_unit(self._unit) in (
                    UnitOfTemperature.CELSIUS,
                    UnitOfTemperature.FAHRENHEIT,
                )
                if unconfirmed:
                    unconfirmed = not any(
                        measurement_value(candidate, self._unit) is not None
                        for alias in group
                        for candidate in (
                            (self.coordinator.data or {}).get(alias),
                            self.coordinator.telemetry_observations.get(
                                alias, (None, None)
                            )[0],
                        )
                        if candidate is not None
                    )
                attr["Measurement status"] = (
                    "input_unconfirmed"
                    if unconfirmed
                    else "equivalent_source_unavailable"
                )
            elif stamp is None and normalized_unit(self._unit) in (
                UnitOfTemperature.CELSIUS,
                UnitOfTemperature.FAHRENHEIT,
            ):
                # A never-confirmed input is not a failed measured sensor.
                attr["Measurement status"] = "input_unconfirmed"
            elif not self.coordinator.last_update_success:
                attr["Measurement status"] = "telemetry_unavailable"
            elif (
                current := (self.coordinator.data or {}).get(self.data_key)
            ) and reserved_temperature(current):
                # An error code alone does not establish a connected sensor.
                attr["Measurement status"] = (
                    "sensor_fault" if stamp is not None else "input_unconfirmed"
                )
            elif (
                self.data_key in self.coordinator.equivalent_sensor_routes
                and self.coordinator.equivalent_sensor_routes[self.data_key] is None
            ):
                attr["Measurement status"] = "equivalent_source_unavailable"
            elif self._live_available or self.data_key in getattr(
                self.coordinator, "stale_http_keys", ()
            ):
                # A retained VBus value can outlast an unchanged but valid
                # HTTP route. That is a renewal gap, not an invalid unit.
                attr["Measurement status"] = "packet_stale"
            elif not (self.coordinator.data or {}).get(self.data_key):
                attr["Measurement status"] = "field_missing"
            else:
                attr["Measurement status"] = "unit_mismatch"
            if stamp is not None:
                attr["last_observed_value"] = self._last_observed_value
        if self.coordinator.last_update_success and self.coordinator.data:
            endpoint = self._live_endpoint
            if endpoint and endpoint.unit != self._unit:
                attr["Source unit"] = endpoint.unit
        return attr
