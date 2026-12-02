"""Native on-demand engineering action; no configuration writes."""

from homeassistant.components.button import ButtonEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory

from . import async_toggle_configuration_capture, physical_identifier
from .parameters import device_inventory, find_profile


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.runtime_data.coordinator.api.supports_parameter_access:
        async_add_entities([DiscoveryButton(hass, entry)])


class DiscoveryButton(ButtonEntity):
    """Start, pause or resume the configuration capture."""

    _attr_has_entity_name = True
    _attr_translation_key = "discover_configuration"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_configuration_discovery"
        telemetry = entry.runtime_data.coordinator
        _, controller = find_profile(
            device_inventory(
                telemetry.data
                if telemetry.last_update_success
                else telemetry.historical_data
            )
        )
        if controller:
            self._attr_device_info = DeviceInfo(
                identifiers={
                    physical_identifier(
                        hass, controller, "button", self._attr_unique_id
                    )
                }
            )

    @property
    def available(self):
        runtime = self.entry.runtime_data
        # Preserve the ability to cancel an ongoing or blocked capture.
        if runtime.capture_task and not runtime.capture_task.done():
            return True
        if (
            runtime.capture
            and runtime.capture.authentication_blocked
            and runtime.resume_on_load
        ):
            return True
        telemetry = runtime.coordinator
        return bool(
            telemetry.last_update_success
            and find_profile(telemetry.observed_inventory)[0]
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        runtime = self.entry.runtime_data
        self.async_on_remove(
            runtime.coordinator.async_add_listener(self.async_write_ha_state)
        )
        runtime.capture_listeners.add(self.async_write_ha_state)
        self.async_on_remove(
            lambda: runtime.capture_listeners.discard(self.async_write_ha_state)
        )

    async def async_press(self):
        await async_toggle_configuration_capture(self.hass, self.entry)
