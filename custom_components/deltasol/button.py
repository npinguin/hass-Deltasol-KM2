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

    async def async_press(self):
        await async_toggle_configuration_capture(self.hass, self.entry)
