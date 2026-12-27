"""Native entity projection of the existing parameter coordinator."""

import re
from collections.abc import Mapping

from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import physical_identifier
from .bx_plus import bx_plus_function_property_name
from .configuration import (
    configured_activity,
    is_operating_control,
    physical_registry_identifiers,
)
from .const import DOMAIN
from .parameters import find_device, find_profile

# Exact existing profile parameter identities; presentation only.
_CONFIGURATION_NAMES = {
    "Display_Invertiert": "invert_display",
    "AutoSommerWinterzeit": "daylight_saving",
    "TemperatureHysteresisSelector": "display_temperature_unit",
    "FlowSelector": "display_flow_unit",
    "PressureSelector": "display_pressure_unit",
    "EnergySelector": "display_energy_unit",
    "SDKarte_Logging_Intervall": "logging_interval",
    "SDKarte_Logging_Methode": "logging_method",
    "Heizung_Heizkreis1_Betriebsart": "coupled_heating_mode",
    "Urlaubsfunktion_Tage": "holiday_remaining_days",
}
_OBSERVATION_TIME_ATTRIBUTES = frozenset(
    {
        "last_observed_at",
        "observed_at",
        "packet_at",
        "http_packet_at",
        "http_snapshot_at",
        "selector_observed_at",
    }
)


def semantic_publication_projection(value):
    """Exclude changing observation clocks from native semantic state."""
    if isinstance(value, Mapping):
        return {
            key: semantic_publication_projection(item)
            for key, item in value.items()
            if key not in _OBSERVATION_TIME_ATTRIBUTES
        }
    if isinstance(value, list):
        return [semantic_publication_projection(item) for item in value]
    if isinstance(value, tuple):
        return tuple(semantic_publication_projection(item) for item in value)
    return value


def configuration_name(setting):
    """Localize exact everyday properties within their existing native device."""
    if key := _CONFIGURATION_NAMES.get(setting.name):
        return key, {}
    if presentation := bx_plus_function_property_name(setting.name):
        return presentation["translation_key"], presentation["translation_placeholders"]
    if re.fullmatch(r"Heizung_Heizkreis[2-7]_Betriebsart", setting.name):
        return "heating_mode", {}
    if re.fullmatch(r"Heizung_Heizkreis[1-7]_TVorlaufVorgabe", setting.name):
        return "flow_setpoint", {}
    if re.fullmatch(r"Solar_Sp[1-5]_Tsoll", setting.name):
        return "store_setpoint", {}
    room = re.fullmatch(
        r"Heizung_Heizkreis[1-7]_Raumthermostat([1-5])_TRaum", setting.name
    )
    if room:
        return "room_setpoint", {"number": room[1]}
    return None, {}


def obsolete_native_registrations(coordinator):
    """Identify only positively released native slots on the current controller."""
    if coordinator is None or not coordinator.last_update_success:
        return set(), set()
    snapshot = coordinator.data
    telemetry = coordinator.telemetry
    if snapshot is None or not telemetry.last_update_success:
        return set(), set()
    profile, controller = find_profile(telemetry.observed_inventory)
    if profile is None or controller is None or snapshot.controller != controller:
        return set(), set()
    catalog = coordinator._configuration_catalog()
    functions = snapshot.native_functions(catalog)
    unused = {
        slot: function
        for slot, function in functions.items()
        if function["status"] == "unused" and not function.get("identity_conflict")
    }
    prefix = f"{controller.serial}_{controller.channel:02X}_{controller.address:04X}"
    entities = {("sensor", f"{prefix}_function_{slot}_inventory") for slot in unused}
    identifiers = set()
    for slot, function in unused.items():
        if function["family"] == "weekly":
            identifiers.add((DOMAIN, f"{prefix}_weekly_{function['slot']}"))
        elif function["family"] != "heat_meter":
            # Never retire an HQM telemetry source or a dedicated alias
            # merely because its generic registration slot is released.
            identifiers.add((DOMAIN, f"{prefix}_function_{slot}"))
    for uid, capability in snapshot.known_settings.items():
        if (
            uid not in snapshot.configuration
            and capability.controller == controller
            and capability.changeset == snapshot.changeset
            and native_setting_root(capability.setting) in unused
        ):
            entities.add((capability.setting.kind, uid))
    return entities, identifiers


def register_configuration_entities(entry, async_add_entities, kind, entity_type):
    coordinator = entry.runtime_data.vbus_coordinator
    if coordinator is None:
        return
    registered = set()

    @callback
    def add_discovered():
        snapshot = coordinator.data
        if not snapshot:
            return
        # The platform owns its registered IDs. Do not construct a merged
        # historical/live inventory on every progressive property update.
        # Preserve known_settings' retained-first order and live override.
        # This also preserves default ID allocation when names collide.
        candidates = []
        for uid, (retained, _) in snapshot.retained_settings.items():
            if uid in registered:
                continue
            capability = snapshot.configuration.get(uid, retained)
            if capability.setting.kind == kind:
                candidates.append((uid, capability))
        candidates.extend(
            (uid, capability)
            for uid, capability in snapshot.configuration.items()
            if uid not in registered
            and uid not in snapshot.retained_settings
            and capability.setting.kind == kind
        )
        if not candidates:
            return
        obsolete, _ = obsolete_native_registrations(coordinator)
        registry = er.async_get(coordinator.hass)
        new = []
        # A synchronous registration turn has one native topology and
        # registry context. Resolve it once, not once per added property.
        registration = {}
        for uid, capability in candidates:
            entity_id = registry.async_get_entity_id(kind, DOMAIN, uid)
            row = registry.async_get(entity_id) if entity_id else None
            if row is not None and (
                row.config_entry_id != entry.entry_id
                or row.platform != DOMAIN
                or row.unique_id != uid
            ):
                continue
            # A retained checkpoint can restore an existing identity, but
            # cannot resurrect a deleted registration before live discovery.
            if row is None and (
                uid not in coordinator.data.configuration or (kind, uid) in obsolete
            ):
                continue
            new.append(entity_type(coordinator, capability, registration=registration))
        if new:
            async_add_entities(new)
            registered.update(entity.unique_id for entity in new)

    entry.async_on_unload(coordinator.async_add_listener(add_discovered))
    add_discovered()


def exclusive_entry_devices(registry, entry_id):
    """Never migrate a shared or unrelated device registry entry."""
    return [
        device
        for device in dr.async_entries_for_config_entry(registry, entry_id)
        if (
            device.config_entry_id == entry_id
            if hasattr(device, "config_entry_id")
            and not getattr(device, "is_composite_device", False)
            else getattr(device, "config_entries", set()) == {entry_id}
        )
    ]


def native_registry_matches(registry, identifiers):
    """Resolve all current claims, retaining legacy HA compatibility."""
    if callable(lookup := getattr(registry, "async_get_devices", None)):
        return {device.id: device for device in lookup(identifiers=set(identifiers))}
    return {
        device.id: device
        for identifier in identifiers
        if (device := registry.async_get_device(identifiers={identifier}))
    }


def native_physical_matches(registry, physical):
    """Exact native and legacy registry claims, including nonlocal conflicts."""
    identifiers = physical_registry_identifiers(physical, DOMAIN)
    return identifiers, native_registry_matches(registry, identifiers)


def native_read_only_owner(registry, local, physical):
    """Use one unambiguous existing physical HA owner, including legacy aliases."""
    (native, legacy), matches = native_physical_matches(registry, physical)
    if len(matches) != 1:
        return None
    device = next(iter(matches.values()))
    if device.id not in local:
        return None
    return device, native if native in device.identifiers else legacy


def native_switch_registration_plan(
    hass, entry_id, controller, inventory, snapshot, catalog
):
    """Reuse exact native switch evidence and existing physical HA owners."""
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    local = {device.id for device in exclusive_entry_devices(devices, entry_id)}
    candidates = {}
    for evidence in snapshot.native_switch_observations(catalog, inventory).values():
        address, port = evidence["address"], evidence["port"]
        if address is None or not port or not evidence["enum_verified"]:
            continue
        uid = (
            f"{controller.serial}_{controller.channel:02X}_{address:04X}_"
            f"{port.replace('/', '_')}_switch_state"
        )
        candidates.setdefault(uid, []).append(evidence)
    plan, blocked = {}, set()
    for uid, rows in candidates.items():
        entity_id = registry.async_get_entity_id("binary_sensor", DOMAIN, uid)
        registered = registry.async_get(entity_id) if entity_id else None
        configured = [row for row in rows if row["configured"] is True]
        if not configured and registered is None:
            continue
        selected = configured or rows
        if len(selected) != 1:
            blocked.add(uid)
            continue
        evidence = selected[0]
        if evidence["status"] == "ownership_unconfirmed" or (
            registered is not None
            and (
                registered.config_entry_id != entry_id
                or registered.platform != DOMAIN
                or registered.unique_id != uid
                or (
                    registered.device_id is not None
                    and registered.device_id not in local
                )
            )
        ):
            blocked.add(uid)
            continue
        physical = find_device(inventory, evidence["address"])
        target = (
            native_read_only_owner(devices, local, physical)
            if physical is not None and evidence["source_observed"]
            else None
        )
        if target is None:
            if configured:
                blocked.add(uid)
            continue
        owner, identifier = target
        if registered is not None and (
            registered.device_id not in (None, owner.id)
            or (registered.device_id is None and not configured)
        ):
            blocked.add(uid)
            continue
        plan[uid] = (owner, identifier, evidence)
    return plan, blocked


def native_setting_root(setting):
    """The native logical slot of a property, not its command destination."""
    if setting.weekly_slot is not None:
        return f"Wsu{setting.weekly_slot}"
    return setting.native_slot[0] if setting.native_slot else None


def native_function_publishable(profile, function):
    """A confirmed slot is a device; an unverified instance number is not guessed."""
    return (
        function["status"] == "configured"
        and not function.get("identity_conflict")
        and function.get("type") is not None
        and (
            function.get("number") is not None
            or not profile.native_function_alias
            or profile.native_function_alias(function["family"], function["type"], 1)
            is None
        )
    )


def current_function_matches(setting, slot, function):
    """Require the positive native setting type for publication and migration."""
    return (
        not setting.native_slot
        or setting.installed_by is None
        or setting.installed_by.name != slot + "_Type"
        or (
            setting.installed_by.index == function.get("type_index")
            and setting.installed_by.matches(
                {setting.installed_by.name: function.get("type_value")}
            )
        )
    )


def logical_function_device_info(registry, local, controller, slot, function):
    """One exact native registry identity for inventory and configuration entities."""
    prefix = f"{controller.serial}_{controller.channel:02X}_{controller.address:04X}"
    if function["family"] == "weekly":
        identifiers = ((DOMAIN, f"{prefix}_weekly_{function['slot']}"),)
        name = f"RESOL Weekly program {function['number']}"
    else:
        alias = function.get("native_alias")
        identifiers = tuple(
            (DOMAIN, f"{prefix}_function_{root}")
            for root in dict.fromkeys((alias or slot, slot))
        )
        number = function.get("number")
        suffix = str(number) if number is not None else f"(slot {function['slot']})"
        label = {
            "Parallelrelais": "Parallel relay",
            "Mischer": "Mixer",
            "Boilerladung": "Zone loading",
            "Fehlerrelais": "Error relay",
            "Waermeaustausch": "Heat exchange",
            "Feststoffkessel": "Solid fuel boiler",
            "ZirkulationDeprecated": "Circulation",
            "Ruecklaufanhebung": "Return temperature boost",
            "Funktionsblock": "Function block",
            "Strahlungsschalter": "Irradiation switch",
            "RLBeimischung": "Return mixing",
            "Volumenstromueberwachung": "Flow monitoring",
            "ThDesinfektion": "Thermal disinfection",
            "ThBwErwaermung": "DHW heating",
            "BwVorerwaermung": "DHW preheating",
            "Zirkulation": "Circulation",
            "Intern": "Heating circuit",
            "Roehrenkollektor": "Tube collector",
            "CsBypass": "CS bypass",
            "Zieltemperatur": "Target temperature",
            "Frostschutz": "Frost protection",
            "NhUnterdrueckung": "Supplementary heating suppression",
            "Bereitschaft": "Standby",
            "ExtWT": "External heat exchanger",
            "Zwillingspumpe": "Twin pump",
            "Ueberwaerme": "Excess heat dissipation",
            "Druckueberwachung": "Pressure monitoring",
            "heating_demand": "Heating demand",
            "heating_pump": "Heating pump",
            "heating_valve": "Heating valve",
        }.get(function["type"], function["type"])
        name = f"{label} {suffix}"
    matches = native_registry_matches(registry, identifiers)
    claims = {("identifier", identifier) for identifier in identifiers} | {
        ("device", key) for key in matches
    }
    if len(matches) > 1 or any(key not in local for key in matches):
        return None, None, claims
    target = next(iter(matches.values()), None)
    if target is not None:
        identifier = next(item for item in identifiers if item in target.identifiers)
        return DeviceInfo(identifiers={identifier}, name=name), target, claims
    return (
        DeviceInfo(
            identifiers={identifiers[0]},
            name=name,
            manufacturer="RESOL",
            model="Native controller function",
        ),
        None,
        claims,
    )


def native_function_device_plan(
    registry, local, controller, profile, inventory, functions
):
    """Resolve current native owners without creating or changing registry rows."""
    parent = native_read_only_owner(registry, local, controller)
    if parent is None:
        return {}
    candidates = {}
    claims = {}
    for slot, function in functions.items():
        if not native_function_publishable(profile, function):
            continue
        if function["family"] == "heat_meter":
            selector = slot + "_Type"
            addresses = {
                setting.owner_address
                for setting in profile.dependent_settings(
                    profile.configuration_changeset, selector
                )
                if setting.owner_address is not None
                and setting.native_slot
                and setting.native_slot[0] == slot
                and setting.installed_by is not None
                and setting.installed_by.name == selector
                and setting.installed_by.index == function.get("type_index")
                and setting.installed_by.matches({selector: function.get("type_value")})
            }
            meters = [
                native
                for native in inventory
                if len(addresses) == 1
                and native.address in addresses
                and native.serial == controller.serial
                and native.channel == controller.channel
            ]
            if len(meters) != 1:
                continue
            identifiers, matches = native_physical_matches(registry, meters[0])
            identities = {("identifier", identifier) for identifier in identifiers} | {
                ("device", key) for key in matches
            }
            target = next(iter(matches.values()), None) if len(matches) == 1 else None
            info = None
            if target is not None and target.id in local:
                identifier = next(
                    item for item in identifiers if item in target.identifiers
                )
                info = DeviceInfo(identifiers={identifier})
                label = {"Wmz": "Heat meter", "Impulszaehler": "Impulse counter"}.get(
                    function["type"]
                )
                if label and function.get("number") is not None:
                    info["name"] = f"{label} {function['number']}"
        else:
            info, target, identities = logical_function_device_info(
                registry, local, controller, slot, function
            )
        if target is not None and target.id == parent[0].id:
            info = None
        # Even an internally ambiguous or foreign slot claim may compete
        # with another slot. Do not lose that evidence by discarding it early.
        for identity in identities:
            claims.setdefault(identity, set()).add(slot)
        if info is not None:
            candidates[slot] = (info, target)
    # A legacy registry device may carry identifiers for two otherwise
    # distinct current native functions. Neither may claim it until that
    # ambiguity is resolved. Preserve the device and its existing entities.
    ambiguous = {slot for slots in claims.values() if len(slots) > 1 for slot in slots}
    return {
        slot: candidate
        for slot, candidate in candidates.items()
        if slot not in ambiguous
    }


def configuration_owner_admitted(row, entry_id, uid, controller_id, owner_id):
    """Admit only new, detached, exact legacy or already-correct associations."""
    return row is None or (
        row.config_entry_id == entry_id
        and row.platform == DOMAIN
        and row.unique_id == uid
        and row.device_id in (None, controller_id, owner_id)
    )


def current_function_device(coordinator, capability, *, registration=None):
    """Resolve native ownership; share only the synchronous registration turn."""
    if capability is None:
        return None, None
    setting = capability.setting
    root = native_setting_root(setting)
    if root is None:
        return None, None
    snapshot = coordinator.data
    telemetry = coordinator.telemetry
    if (
        snapshot is None
        or not coordinator.last_update_success
        or not telemetry.last_update_success
        or snapshot.configuration.get(capability.unique_id) != capability
    ):
        return None, None
    inventory = telemetry.observed_inventory
    catalog = coordinator._configuration_catalog()
    # A registration or listener batch shares this derivation synchronously;
    # each new listener batch starts with fresh registry evidence.
    registration = {} if registration is None else registration
    if (
        registration.get("snapshot") is not snapshot
        or registration.get("inventory") is not inventory
        or registration.get("catalog") is not catalog
    ):
        registration.clear()
        profile, controller = find_profile(inventory)
        if profile is None or controller is None or snapshot.controller != controller:
            return None, None
        functions = snapshot.native_functions(catalog)
        roots = {}
        for slot, function in functions.items():
            if native_function_publishable(profile, function):
                for key in {slot, function.get("native_alias") or slot}:
                    roots.setdefault(key, []).append((slot, function))
        registration.update(
            snapshot=snapshot,
            inventory=inventory,
            catalog=catalog,
            profile=profile,
            controller=controller,
            functions=functions,
            roots=roots,
        )
    profile, controller = registration["profile"], registration["controller"]
    if controller != capability.controller:
        return None, None
    functions = registration["functions"]
    matches = [
        (slot, function)
        for slot, function in registration["roots"].get(root, ())
        if current_function_matches(setting, slot, function)
    ]
    if len(matches) != 1:
        return None, None
    slot, _ = matches[0]
    if "plan" not in registration:
        registry = dr.async_get(coordinator.hass)
        local = {
            device.id
            for device in exclusive_entry_devices(registry, telemetry.entry_id)
        }
        registration["parent"] = native_read_only_owner(registry, local, controller)
        registration["plan"] = native_function_device_plan(
            registry, local, controller, profile, inventory, functions
        )
    info, target = registration["plan"].get(slot, (None, None))
    parent = registration["parent"]
    if info is None or parent is None:
        return None, None
    entities = er.async_get(coordinator.hass)
    entity_id = entities.async_get_entity_id(setting.kind, DOMAIN, capability.unique_id)
    row = entities.async_get(entity_id) if entity_id else None
    if not configuration_owner_admitted(
        row,
        telemetry.entry_id,
        capability.unique_id,
        parent[0].id,
        target.id if target is not None else None,
    ):
        return None, None
    # Existing entities only claim the already reconciled device identity.
    if target is not None:
        info = DeviceInfo(identifiers=info["identifiers"])
    return info, target


def native_function_devices(
    hass,
    entry_id,
    controller,
    profile,
    inventory,
    functions,
    configuration,
    *,
    current_owners=None,
):
    """Publish proven function identities in the native registry, not the dashboard.

    Reuse existing function/weekly identifiers and the exact observed HQM
    device. A conflicting identity never creates or claims a device.
    """
    registry = dr.async_get(hass)
    local = {device.id for device in exclusive_entry_devices(registry, entry_id)}
    parent_owner = native_read_only_owner(registry, local, controller)
    if parent_owner is None:
        return {}
    parent, parent_identifier = parent_owner
    result = current_owners
    if result is None:
        result = {}
        plan = native_function_device_plan(
            registry, local, controller, profile, inventory, functions
        )
        for slot, (info, target) in plan.items():
            if functions[slot]["family"] == "heat_meter":
                # The meter retains its physical VBus identity and gateway link.
                # Only the verified native default name is reconciled here.
                if info.get("name") and target.name != info["name"]:
                    target = registry.async_update_device(target.id, name=info["name"])
                result[slot] = target
                continue
            if target is None:
                target = registry.async_get_or_create(
                    config_entry_id=entry_id,
                    **info,
                    via_device=parent_identifier,
                )
            elif target.id == parent.id:
                continue
            else:
                updates = {}
                if target.via_device_id != parent.id:
                    updates["via_device_id"] = parent.id
                # A partial arrangement identity may reuse its existing device,
                # but must not replace an established name with a transient slot
                # label. The dashboard still projects the current partial identity.
                if (
                    getattr(target, "name", None) != info.get("name")
                    and info.get("name")
                    and (
                        functions[slot]["family"] != "arrangement"
                        or functions[slot]["number"] is not None
                    )
                ):
                    # HA name_by_user is a separate field and is never changed.
                    updates["name"] = info["name"]
                if updates:
                    target = registry.async_update_device(target.id, **updates)
            result[slot] = target
            local.add(target.id)

    # Reconcile current native property owners once per structural projection.
    # Preserve the entity's unique ID, command owner, name and history.
    roots = {}
    for slot, owner in result.items():
        function = functions[slot]
        for root in {slot, function.get("native_alias") or slot}:
            roots.setdefault(root, []).append((slot, owner))
    entities = er.async_get(hass)
    for uid, cap in configuration.items():
        setting = cap.setting
        candidates = roots.get(native_setting_root(setting), ())
        if len(candidates) != 1 or cap.controller != controller:
            continue
        slot, owner = candidates[0]
        function = functions[slot]
        if not current_function_matches(setting, slot, function):
            continue
        entity_id = entities.async_get_entity_id(setting.kind, DOMAIN, uid)
        row = entities.async_get(entity_id) if entity_id else None
        if (
            row is None
            or not configuration_owner_admitted(row, entry_id, uid, parent.id, owner.id)
            or row.device_id == owner.id
        ):
            continue
        entities.async_update_entity(row.entity_id, device_id=owner.id)
    return result


def configuration_device_info(coordinator, capability):
    """Retain a registered control or its physical owner until topology is proven.

    The native function and HQM mappers are the only paths that may select
    a new logical device. A valid command binding does not establish a
    unique current logical registry owner.
    """
    hass = coordinator.hass
    setting = capability.setting
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(setting.kind, DOMAIN, capability.unique_id)
    row = registry.async_get(entity_id) if entity_id else None
    if (
        row is not None
        and row.config_entry_id == coordinator.telemetry.entry_id
        and row.platform == DOMAIN
        and row.unique_id == capability.unique_id
        and row.device_id is not None
    ):
        device = dr.async_get(hass).async_get(row.device_id)
        if device is not None:
            identifiers = {item for item in device.identifiers if item[0] == DOMAIN}
            if identifiers:
                # The existing entity owns this historical association.
                # Preserve it even if current logical ownership is ambiguous.
                return DeviceInfo(identifiers={min(identifiers)})
    controller = capability.controller
    physical = (
        controller if native_setting_root(setting) is not None else capability.device
    )
    return DeviceInfo(
        identifiers={
            physical_identifier(hass, physical, setting.kind, capability.unique_id)
        }
    )


def control_publication_changed(entity, *, projection=None):
    """Compare only native presentation; live command checks remain independent."""
    if projection is None:
        projection = entity._control_projection()
    projection = semantic_publication_projection(projection)
    if projection == getattr(entity, "_last_control_publication", None):
        return False
    entity._last_control_publication = projection
    return True


class ConfigurationEntity(CoordinatorEntity):
    """One native configuration projection of a positively discovered setting."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, capability, *, registration=None):
        slot = capability.setting.native_slot
        context = (
            ("deltasol_configuration", capability.unique_id)
            if not slot or slot[1] != "Wmz"
            else None
        )
        super().__init__(coordinator, context=context)
        self.setting = capability.setting
        if is_operating_control(self.setting):
            self._attr_entity_category = None
        self._attr_unique_id = capability.unique_id
        key, placeholders = configuration_name(self.setting)
        if key:
            self._attr_translation_key = key
            self._attr_translation_placeholders = placeholders
        elif self.setting.weekly_slot is not None:
            day = self.setting.name.removesuffix("_Daten").rsplit("_Tag", 1)[-1]
            key = {
                "Mo": "monday",
                "Di": "tuesday",
                "Mi": "wednesday",
                "Do": "thursday",
                "Fr": "friday",
                "Sa": "saturday",
                "So": "sunday",
            }.get(day)
            if key:
                self._attr_translation_key = key
            else:
                self._attr_name = self.setting.label
        else:
            self._attr_name = self.setting.label
        info, _ = current_function_device(
            coordinator, capability, registration=registration
        )
        self._attr_device_info = info or configuration_device_info(
            coordinator, capability
        )
        slot = self.setting.native_slot
        self._parent_identifier = (
            physical_identifier(coordinator.hass, capability.controller)
            if info is not None and not (slot and slot[1] == "Wmz")
            else None
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self._reconcile_meter_owner()
        row = self.registry_entry
        if not self._parent_identifier or not row or not row.device_id:
            return
        registry = dr.async_get(self.hass)
        parents = [
            device
            for device in dr.async_entries_for_config_entry(
                registry, row.config_entry_id
            )
            if self._parent_identifier in device.identifiers
        ]
        device = registry.async_get(row.device_id)
        if (
            len(parents) == 1
            and device
            and device.id != parents[0].id
            and device.via_device_id != parents[0].id
        ):
            registry.async_update_device(device.id, via_device_id=parents[0].id)

    @callback
    def _reconcile_meter_owner(self):
        """Correct a verified legacy HQM association without changing its ID."""
        slot = self.setting.native_slot
        if not slot or slot[1] != "Wmz":
            return
        registry = er.async_get(self.hass)
        row = registry.async_get(self.entity_id)
        if (
            row is None
            or row.config_entry_id != self.coordinator.telemetry.entry_id
            or row.platform != DOMAIN
            or row.unique_id != self.unique_id
        ):
            return
        capability = self.capability
        if capability is None:
            return
        # The registry is the association owner. Once the entity's existing
        # device metadata names that same non-controller device, another
        # full function plan cannot authorize a different association: the
        # admission rule permits only detached or exact legacy controller
        # rows to move. Keep all current checks when either identity changes
        # or when the structural mapper has just attached a new owner.
        if row.device_id is not None:
            devices = dr.async_get(self.hass)
            identifiers = (getattr(self, "_attr_device_info", None) or {}).get(
                "identifiers", ()
            )
            if identifiers:
                attached = devices.async_get_device(identifiers=identifiers)
                if attached is not None and attached.id == row.device_id:
                    _, controller_claims = native_physical_matches(
                        devices, capability.controller
                    )
                    if controller_claims and row.device_id not in controller_claims:
                        return
        info, meter = current_function_device(
            self.coordinator,
            capability,
            registration=self.coordinator._native_function_device_registration,
        )
        if meter is None:
            return
        self._attr_device_info = info
        if row.device_id != meter.id:
            registry.async_update_entity(row.entity_id, device_id=meter.id)
            registration = self.coordinator._native_function_device_registration
            if registration is not None:
                registration.clear()

    @callback
    def _handle_coordinator_update(self):
        self._reconcile_meter_owner()
        projection = self._control_projection(changed_only=True)
        if projection is not None and control_publication_changed(
            self, projection=projection
        ):
            super()._handle_coordinator_update()

    @property
    def capability(self):
        binding = self.coordinator.command_binding(self.unique_id)
        if binding is None:
            return None
        return self.coordinator.data.configuration.get(self.unique_id)

    @property
    def _native_setting(self):
        """Current verified metadata; fallback is presentation only."""
        binding = self.coordinator.command_binding(self.unique_id)
        return binding.setting if binding else self.setting

    @property
    def available(self):
        return self.coordinator.command_binding(self.unique_id) is not None

    @property
    def extra_state_attributes(self):
        return self._control_projection()[2]

    def _control_projection(self, *, changed_only=False):
        binding = self.coordinator.command_binding(self.unique_id)
        snapshot = self.coordinator.data
        capability = snapshot.configuration.get(self.unique_id) if binding else None
        known, stamp = (
            snapshot.last_observation(self.unique_id) if snapshot else (None, None)
        )
        quality = (
            "available"
            if capability
            else "parameter_unavailable"
            if not self.coordinator.last_update_success
            or not self.coordinator.telemetry.last_update_success
            else "requirements_not_confirmed"
            if not snapshot or self.unique_id in snapshot.configuration
            else snapshot.property_quality(self.unique_id)
        )
        activity = None
        if snapshot:
            activity = configured_activity(
                binding.setting if binding else self.setting,
                capability,
                quality,
                True,
            )
            if activity is not None and not (
                self.coordinator.last_update_success
                and self.coordinator.telemetry.last_update_success
                and find_profile(self.coordinator.telemetry.observed_inventory)[1]
                == snapshot.controller
            ):
                activity = None
        if changed_only:
            name = getattr(getattr(known, "setting", None), "name", None)
            inputs = (
                snapshot is not None,
                self.setting,
                binding,
                capability,
                known,
                quality,
                activity,
                snapshot.retry_counts.get(name, 0) if name else 0,
                snapshot.property_reasons.get(name) if name else None,
            )
            if inputs == getattr(self, "_last_control_inputs", None):
                return None
        attributes = {
            "last_observed_value": known.value if known else None,
            "last_observed_at": stamp.isoformat() if stamp else None,
            "observation_quality": quality,
            "command_identity_current": binding is not None,
            "parameter": self.setting.name,
            "native_function_slot": (
                self.setting.native_slot[0] if self.setting.native_slot else None
            ),
            "storage_action": "save" if self.setting.save else "volatile",
            "changeset": f"{capability.changeset:08X}" if capability else None,
        }
        if snapshot:
            attributes.update(
                snapshot.source_attributes(
                    self.unique_id, available=capability is not None
                )
            )
            if activity is not None:
                attributes["configured_activity"] = activity
        if self.setting.timer_reference:
            attributes["weekly_program_reference"] = (
                capability.program_reference if capability else None
            )
        if self.setting.weekly_slot is not None:
            attributes.update(
                weekly_program=self.setting.weekly_slot,
                observed_references=list(capability.owners) if capability else [],
                active_references=list(capability.active_owners) if capability else [],
                reference_coverage="known_live_links_full_check_on_edit",
            )
        if changed_only:
            self._last_control_inputs = inputs
        return binding, capability, attributes

    async def async_set_value(self, value):
        await self.coordinator.async_set_configuration(self.unique_id, value)
