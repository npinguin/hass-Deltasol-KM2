"""Native on-demand engineering action; no configuration writes."""

from homeassistant.components.button import ButtonEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory

from . import async_toggle_configuration_capture, physical_identifier
from .const import DOMAIN
from .parameters import device_inventory, find_profile


async def async_setup_entry(hass, entry, async_add_entities):
    entities = [PerformanceTestButton(hass, entry)]
    if entry.runtime_data.coordinator.api.supports_parameter_access:
        entities.insert(0, DiscoveryButton(hass, entry))
    async_add_entities(entities)


def controller_device_info(hass, entry, unique_id):
    """Keep engineering actions on the existing physical controller device."""
    telemetry = entry.runtime_data.coordinator
    _, controller = find_profile(
        device_inventory(
            telemetry.data
            if telemetry.last_update_success
            else telemetry.historical_data
        )
    )
    if controller:
        return DeviceInfo(
            identifiers={physical_identifier(hass, controller, "button", unique_id)}
        )
    return None


class DiscoveryButton(ButtonEntity):
    """Start, pause or resume the configuration capture."""

    _attr_has_entity_name = True
    _attr_translation_key = "discover_configuration"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_configuration_discovery"
        self._attr_device_info = controller_device_info(
            hass, entry, self._attr_unique_id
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


class PerformanceTestButton(ButtonEntity):
    """Recalibrate communication through the existing HTTP and VBus owners."""

    _attr_has_entity_name = True
    _attr_translation_key = "vbus_performance_test"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hass, entry):
        self.entry = entry
        # Preserve the published button identity on VBus installations.
        self._attr_unique_id = f"{entry.entry_id}_vbus_performance_test"
        self._attr_device_info = controller_device_info(
            hass, entry, self._attr_unique_id
        )
        if self._attr_device_info is None:
            serial = entry.runtime_data.coordinator.api.product_details["serial"]
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, f"gateway:{serial}")}
            )

    @property
    def available(self):
        runtime = self.entry.runtime_data
        return not runtime.closing and runtime.coordinator.last_update_success

    @property
    def extra_state_attributes(self):
        runtime = self.entry.runtime_data
        test = runtime.performance_test
        http = runtime.coordinator.http_timing
        http_due = http.next_due()
        vbus_due = test.next_due() if runtime.relay_coordinator else None
        return {
            "http_status": http.status,
            "http_last_attempt": (
                http.last_result["finished_at"] if http.last_result else None
            ),
            "http_next_due": http_due.isoformat() if http_due else None,
            "vbus_next_due": vbus_due.isoformat() if vbus_due else None,
            "test_status": (
                test.status if runtime.relay_coordinator else "not_configured"
            ),
            "periodic": test.periodic,
            "wait_reason": test.wait_reason,
            "last_finished_at": test.latest["finished_at"] if test.latest else None,
            "maximum_verified_batch": (
                test.latest["maximum_verified_batch"] if test.latest else None
            ),
        }

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        runtime = self.entry.runtime_data
        self.async_on_remove(
            runtime.coordinator.async_add_listener(self.async_write_ha_state)
        )
        if runtime.relay_coordinator:
            self.async_on_remove(
                runtime.relay_coordinator.async_add_listener(self.async_write_ha_state)
            )

    async def async_press(self):
        await self.entry.runtime_data.coordinator.async_request_communication_recalibration()
