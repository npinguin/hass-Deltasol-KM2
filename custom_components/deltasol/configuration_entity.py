"""Native entity projection of the existing parameter coordinator."""

import re

from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import physical_identifier
from .configuration import configured_activity, is_operating_control
from .const import DOMAIN
from .parameters import find_profile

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


def configuration_name(setting):
    """Localize exact everyday properties within their existing native device."""
    if key := _CONFIGURATION_NAMES.get(setting.name):
        return key, {}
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
    entities = {
        ("sensor", f"{prefix}_function_{slot}_inventory") for slot in unused
    }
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
        if not coordinator.data:
            return
        candidates = [
            (uid, capability)
            for uid, capability in coordinator.data.known_settings.items()
            if uid not in registered and capability.setting.kind == kind
        ]
        if not candidates:
            return
        obsolete, _ = obsolete_native_registrations(coordinator)
        registry = er.async_get(coordinator.hass)
        new = []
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
                uid not in coordinator.data.configuration
                or (kind, uid) in obsolete
            ):
                continue
            new.append(entity_type(coordinator, capability))
        registered.update(entity.unique_id for entity in new)
        if new:
            async_add_entities(new)

    entry.async_on_unload(coordinator.async_add_listener(add_discovered))
    add_discovered()


def native_meter_device(setting, binding, profile, inventory, visible_targets):
    """Reuse the profile's exact HQM telemetry owner, not its command owner.

    The HA mapper owns the unique registry target. This does not change
    the controller command binding or create a synthetic meter.
    """
    if (
        binding is None
        or profile is None
        or binding.controller.address != profile.address
    ):
        return None
    addresses = {
        candidate.owner_address
        for candidate in profile.settings
        if candidate.owner_address is not None
        and candidate.native_slot == setting.native_slot
        and candidate.installed_by == setting.installed_by
    }
    if len(addresses) != 1:
        return None
    address = next(iter(addresses))
    controller = binding.controller
    targets = {}
    for native in set(inventory) | {binding.device}:
        if (
            native.address != address
            or native.serial != controller.serial
            or native.channel != controller.channel
        ):
            continue
        for identifier in (
            f"vbus:{native.native_key}",
            f"{native.serial}_{native.source}",
        ):
            targets.update(visible_targets.get((DOMAIN, identifier), {}))
    return next(iter(targets.values())) if len(targets) == 1 else None


def configuration_meter_device(coordinator, capability):
    """Resolve the current HQM property to its existing same-entry device."""
    if capability is None:
        return None
    setting = capability.setting
    if not setting.native_slot or setting.native_slot[1] != "Wmz":
        return None
    telemetry = coordinator.telemetry
    snapshot = coordinator.data
    if (
        snapshot is None
        or not coordinator.last_update_success
        or not telemetry.last_update_success
        or snapshot.configuration.get(capability.unique_id) != capability
    ):
        return None
    inventory = telemetry.observed_inventory
    profile, controller = find_profile(inventory)
    if controller != capability.controller or snapshot.controller != controller:
        return None
    targets = {}
    registry = dr.async_get(coordinator.hass)
    for device in dr.async_entries_for_config_entry(registry, telemetry.entry_id):
        for identifier in device.identifiers:
            if identifier[0] == DOMAIN:
                targets.setdefault(identifier, {})[device.id] = device
    return native_meter_device(setting, capability, profile, inventory, targets)


def exclusive_entry_devices(registry, entry_id):
    """Never migrate a shared or unrelated device registry entry."""
    return [
        device
        for device in dr.async_entries_for_config_entry(registry, entry_id)
        if (
            device.config_entry_id == entry_id
            if hasattr(device, "config_entry_id")
            else device.config_entries == {entry_id}
        )
    ]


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
        name = f"RESOL {function['type']} {suffix}"
    matches = {
        device.id: device
        for identifier in identifiers
        if (device := registry.async_get_device(identifiers={identifier}))
    }
    if len(matches) > 1 or any(key not in local for key in matches):
        return None, None
    target = next(iter(matches.values()), None)
    if target is not None:
        identifier = next(item for item in identifiers if item in target.identifiers)
        return DeviceInfo(identifiers={identifier}), target
    return (
        DeviceInfo(
            identifiers={identifiers[0]},
            name=name,
            manufacturer="RESOL",
            model="Native controller function",
        ),
        None,
    )


def native_function_device_plan(registry, local, controller, profile, functions):
    """Resolve all current claims before reusing or creating a logical HA owner."""
    candidates = {}
    claims = {}
    for slot, function in functions.items():
        if (
            function["family"] == "heat_meter"
            or not native_function_publishable(profile, function)
        ):
            continue
        info, target = logical_function_device_info(
            registry, local, controller, slot, function
        )
        if info is None:
            continue
        candidates[slot] = (info, target)
        key = (
            ("device", target.id)
            if target is not None
            else ("identifiers", frozenset(info["identifiers"]))
        )
        claims.setdefault(key, set()).add(slot)
    # A legacy registry device may carry identifiers for two otherwise
    # distinct current native functions. Neither may claim it until that
    # ambiguity is resolved. Preserve the device and its existing entities.
    ambiguous = {
        slot for slots in claims.values() if len(slots) > 1 for slot in slots
    }
    return {
        slot: candidate
        for slot, candidate in candidates.items()
        if slot not in ambiguous
    }


def current_logical_device_info(coordinator, capability):
    """Use the same identity even when a native control registers first."""
    setting = capability.setting
    root = native_setting_root(setting)
    if root is None or (setting.native_slot and setting.native_slot[1] == "Wmz"):
        return None
    snapshot = coordinator.data
    telemetry = coordinator.telemetry
    if (
        snapshot is None
        or not coordinator.last_update_success
        or not telemetry.last_update_success
        or snapshot.configuration.get(capability.unique_id) != capability
    ):
        return None
    profile, controller = find_profile(telemetry.observed_inventory)
    if (
        profile is None
        or controller is None
        or controller != capability.controller
        or snapshot.controller != controller
    ):
        return None
    functions = snapshot.native_functions(coordinator._configuration_catalog())
    matches = [
        (slot, function)
        for slot, function in functions.items()
        if root in (slot, function.get("native_alias"))
        and native_function_publishable(profile, function)
        and current_function_matches(setting, slot, function)
    ]
    if len(matches) != 1:
        return None
    slot, _ = matches[0]
    registry = dr.async_get(coordinator.hass)
    local = {
        device.id for device in exclusive_entry_devices(registry, telemetry.entry_id)
    }
    plan = native_function_device_plan(
        registry, local, controller, profile, functions
    )
    return plan.get(slot, (None, None))[0]


def native_function_devices(
    hass, entry_id, controller, profile, inventory, functions, configuration
):
    """Publish proven function identities in the native registry, not the dashboard.

    Reuse existing function/weekly identifiers and the exact observed HQM
    device. A conflicting identity never creates or claims a device.
    """
    registry = dr.async_get(hass)
    entry_devices = exclusive_entry_devices(registry, entry_id)
    local = {device.id for device in entry_devices}
    targets = {}
    for device in entry_devices:
        for identifier in device.identifiers:
            if identifier[0] == DOMAIN:
                targets.setdefault(identifier, {})[device.id] = device

    def unique_target(identifiers):
        matches = {}
        for identifier in identifiers:
            matches.update(targets.get(identifier, {}))
        return next(iter(matches.values())) if len(matches) == 1 else None

    parent = unique_target(
        (
            (DOMAIN, f"vbus:{controller.native_key}"),
            (DOMAIN, f"{controller.serial}_{controller.source}"),
        )
    )
    if parent is None:
        return {}
    result = {}
    plan = native_function_device_plan(
        registry, local, controller, profile, functions
    )
    for slot, function in functions.items():
        if not native_function_publishable(profile, function):
            continue
        if function["family"] == "heat_meter":
            selector = slot + "_Type"
            addresses = {
                setting.owner_address
                for setting in profile.settings
                if setting.owner_address is not None
                and setting.native_slot
                and setting.native_slot[0] == slot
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
            meter = meters[0]
            target = unique_target(
                (
                    (DOMAIN, f"vbus:{meter.native_key}"),
                    (DOMAIN, f"{meter.serial}_{meter.source}"),
                )
            )
            if target is not None and target.id != parent.id:
                result[slot] = target
            continue
        info, target = plan.get(slot, (None, None))
        if info is None:
            continue
        if target is None:
            target = registry.async_get_or_create(
                config_entry_id=entry_id,
                **info,
                via_device=next(
                    identifier
                    for identifier in (
                        (DOMAIN, f"vbus:{controller.native_key}"),
                        (DOMAIN, f"{controller.serial}_{controller.source}"),
                    )
                    if identifier in parent.identifiers
                ),
            )
        elif target.id == parent.id:
            continue
        elif target.via_device_id != parent.id:
            target = registry.async_update_device(target.id, via_device_id=parent.id)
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
            or row.config_entry_id != entry_id
            or row.platform != DOMAIN
            or row.unique_id != uid
            or row.device_id != parent.id
            or row.device_id == owner.id
        ):
            continue
        entities.async_update_entity(row.entity_id, device_id=owner.id)
    return result


def configuration_device_info(hass, capability):
    """Preserve existing hardware identities; group new native function controls.

    HQM uses the verified, observed vendor telemetry device, not a synthetic
    meter. Configuration transactions still target its owning controller.
    """
    setting = capability.setting
    physical = physical_identifier(
        hass, capability.device, setting.kind, capability.unique_id
    )
    controller = capability.controller
    kind, native_id = setting.object_key(controller.address)
    if kind == "device":
        return DeviceInfo(identifiers={physical})
    prefix = f"{controller.serial}_{controller.channel:02X}_{controller.address:04X}"
    if kind == "weekly":
        return DeviceInfo(
            identifiers={(DOMAIN, f"{prefix}_weekly_{native_id}")},
            name=f"RESOL Weekly program {native_id}",
            translation_key="weekly_program",
            translation_placeholders={"number": str(native_id)},
            manufacturer="RESOL",
            model="Native weekly program",
        )
    slot_id, family, number = setting.native_slot
    label = {
        "Anlage_Wf": "Arrangement function",
        "Solar_Wf": "Solar optional function",
        "Solar_Sp": "Solar store",
        "Solar_Kol": "Solar collector",
        "Solar_Bypass": "Solar bypass",
        "Solar_CsBypass": "Solar CS bypass",
        "Solar_Zieltemperatur": "Solar target temperature",
        "Solar_Roehrenkollektor": "Solar tube collector",
        "Solar_ExtWT": "Solar external heat exchanger",
        "Heizung_Wf": "Heating optional function",
        "Heizung_Heizkreis": "Heating circuit",
    }[family]
    return DeviceInfo(
        identifiers={(DOMAIN, f"{prefix}_function_{slot_id}")},
        name=f"RESOL {label} {number}",
        translation_key=f"function_{family.lower()}",
        translation_placeholders={"number": str(number)},
        manufacturer="RESOL",
        model="Native controller function",
    )


class ConfigurationEntity(CoordinatorEntity):
    """One native configuration projection of a positively discovered setting."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, capability):
        super().__init__(coordinator)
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
        meter = configuration_meter_device(coordinator, capability)
        logical = current_logical_device_info(coordinator, capability)
        self._attr_device_info = (
            DeviceInfo(identifiers=meter.identifiers)
            if meter is not None
            else logical or configuration_device_info(coordinator.hass, capability)
        )
        controller = capability.controller
        self._parent_identifier = (
            physical_identifier(coordinator.hass, controller)
            if logical is not None
            or self.setting.object_key(controller.address)[0] != "device"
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
        meter = configuration_meter_device(self.coordinator, self.capability)
        if meter is not None:
            self._attr_device_info = DeviceInfo(identifiers=meter.identifiers)
            if row.device_id != meter.id:
                registry.async_update_entity(row.entity_id, device_id=meter.id)

    @callback
    def _handle_coordinator_update(self):
        self._reconcile_meter_owner()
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
        capability = self.capability
        snapshot = self.coordinator.data
        known, stamp = (
            snapshot.last_observation(self.unique_id) if snapshot else (None, None)
        )
        attributes = {
            "last_observed_value": known.value if known else None,
            "last_observed_at": stamp.isoformat() if stamp else None,
            "observation_quality": (
                "available"
                if capability
                else "parameter_unavailable"
                if not self.coordinator.last_update_success
                or not self.coordinator.telemetry.last_update_success
                else "requirements_not_confirmed"
                if not snapshot or self.unique_id in snapshot.configuration
                else snapshot.property_quality(self.unique_id)
            ),
            "command_identity_current": (
                self.coordinator.command_binding(self.unique_id) is not None
            ),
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
            current = (
                self.coordinator.last_update_success
                and self.coordinator.telemetry.last_update_success
                and find_profile(self.coordinator.telemetry.observed_inventory)[1]
                == snapshot.controller
            )
            activity = configured_activity(
                self._native_setting,
                capability,
                attributes["observation_quality"],
                current,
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
        return attributes

    async def async_set_value(self, value):
        await self.coordinator.async_set_configuration(self.unique_id, value)
