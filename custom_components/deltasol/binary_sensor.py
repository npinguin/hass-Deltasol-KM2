"""Native read-only logical switch states from the existing input registry."""

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo

from .configuration_entity import (
    native_switch_registration_plan,
    semantic_publication_projection,
)
from .const import DOMAIN
from .parameters import find_profile


async def async_setup_entry(hass, entry, async_add_entities):
    """Publish native switch entities without another parameter poller."""
    relay = entry.runtime_data.vbus_coordinator
    if relay is None:
        return
    telemetry = relay.telemetry
    registered = {}
    last_snapshot = last_catalog = last_structure = last_current = None
    dirty = True

    @callback
    def registry_changed(event):
        nonlocal dirty
        dirty = True

    @callback
    def publish():
        nonlocal last_snapshot, last_catalog, last_structure, last_current, dirty
        snapshot = relay.data
        inventory = telemetry.observed_inventory
        profile, controller = find_profile(inventory)
        current = bool(
            snapshot is not None
            and relay.last_update_success
            and telemetry.last_update_success
            and controller is not None
            and snapshot.controller == controller
            and snapshot.profile == profile
        )
        catalog = relay._configuration_catalog() if current else None
        structure = telemetry.structure_revision
        if (
            snapshot is last_snapshot
            and catalog is last_catalog
            and structure == last_structure
            and current == last_current
            and not dirty
        ):
            return
        dirty = False
        last_snapshot, last_catalog = snapshot, catalog
        last_structure, last_current = structure, current
        plan = (
            native_switch_registration_plan(
                hass, entry.entry_id, controller, inventory, snapshot, catalog
            )[0]
            if current
            else {}
        )
        registry = er.async_get(hass)
        new = []
        for uid, (owner, identifier, evidence) in plan.items():
            entity_id = registry.async_get_entity_id("binary_sensor", DOMAIN, uid)
            row = registry.async_get(entity_id) if entity_id else None
            if row is not None and row.device_id != owner.id:
                registry.async_update_entity(entity_id, device_id=owner.id)
            entity = registered.get(uid)
            if entity is None:
                entity = NativeSwitchSensor(uid, identifier, evidence["port"])
                registered[uid] = entity
                new.append(entity)
            else:
                entity._attr_device_info = DeviceInfo(identifiers={identifier})
            entity.update_observation(evidence)
        for uid, entity in registered.items():
            if uid not in plan:
                entity.update_observation(None)
        if new:
            async_add_entities(new)

    entry.async_on_unload(relay.async_add_listener(publish))
    entry.async_on_unload(telemetry.async_add_listener(publish))
    entry.async_on_unload(
        hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, registry_changed)
    )
    entry.async_on_unload(
        hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, registry_changed)
    )
    publish()


class NativeSwitchSensor(BinarySensorEntity):
    """Controller-reported logical input state, never a command or raw contact."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "native_switch_state"
    _attr_available = False
    _attr_is_on = None

    def __init__(self, uid, identifier, port):
        self._attr_unique_id = uid
        self._attr_device_info = DeviceInfo(identifiers={identifier})
        self._attr_translation_placeholders = {"port": port.rsplit("/", 1)[-1]}
        self._attr_extra_state_attributes = {"native_port": port}
        self._port = port
        self._added = False

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self._added = True
        self.async_on_remove(lambda: setattr(self, "_added", False))

    @callback
    def update_observation(self, evidence):
        value = evidence.get("value") if evidence else None
        attributes = {"native_port": self._port}
        if evidence:
            attributes.update(
                native_switch_parameter=evidence["parameter"],
                native_slot=evidence["slot"],
                observation_quality=evidence["status"],
                observed_at=evidence["observed_at"],
            )
        available = type(value) is bool
        if (
            available == self._attr_available
            and value == self._attr_is_on
            and semantic_publication_projection(attributes)
            == semantic_publication_projection(self._attr_extra_state_attributes)
        ):
            return
        self._attr_available = available
        self._attr_is_on = value
        self._attr_extra_state_attributes = attributes
        if self._added:
            self.async_write_ha_state()
