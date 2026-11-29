"""Sensor entities."""

import logging
import re
from collections import defaultdict
from collections.abc import Mapping
from datetime import date
from math import isfinite
from typing import Any, ClassVar

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import SOURCE_IMPORT
from homeassistant.const import (
    PERCENTAGE,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import (
    EnergyConverter,
    PowerConverter,
    TemperatureConverter,
    VolumeFlowRateConverter,
)

from . import DeltasolConfigEntry, DeltasolCoordinator
from .const import DOMAIN
from .deltasolapi import DeltasolEndpoint
from .diagnostics import ERROR_CODES
from .parameters import device_inventory, find_profile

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


def sensor_identity(registry, entry_id, serial, field):
    """Keep legacy registry identities; namespace newly discovered fields."""
    scoped = f"{serial}_{field}"
    legacy = registry.async_get_entity_id("sensor", DOMAIN, field)
    current = registry.async_get_entity_id("sensor", DOMAIN, scoped)
    if current:
        return scoped
    if legacy and registry.async_get(legacy).config_entry_id == entry_id:
        return field
    return scoped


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
    registered = set()

    @callback
    def discover_entities():
        if not coordinator.last_update_success or not coordinator.data:
            return
        # Preserve existing hardware device IDs. Only exact known modules
        # and meters are children of the positively observed controller.
        inventory = coordinator.observed_inventory
        profile, controller = find_profile(inventory)
        related = (
            {group.address for group in profile.groups}
            | {setting.owner_address for setting in profile.settings}
            if profile
            else set()
        )
        controller_device = None
        ordered = sorted(inventory, key=lambda device: device != controller)
        for device in ordered:
            identifiers = {(DOMAIN, f"{device.serial}_{device.source}")}
            if sum(other.source == device.source for other in inventory) != 1:
                continue
            existing = devices.async_get_device(identifiers=identifiers)
            parent = (
                controller_device
                if controller_device
                and device.serial == controller.serial
                and device.address in related
                else gateway
            )
            if existing and not controller and existing.via_device_id:
                continue
            if existing is None or existing.via_device_id != parent.id:
                existing = devices.async_get_or_create(
                    config_entry_id=config.entry_id,
                    identifiers=identifiers,
                    name=device.source,
                    via_device=(
                        gateway_identifier
                        if parent is gateway
                        else (DOMAIN, f"{controller.serial}_{controller.source}")
                    ),
                )
            if device == controller:
                controller_device = existing
        new = [
            DeltasolSensor(
                coordinator,
                sensor_identity(
                    registry,
                    config.entry_id,
                    endpoint.product_details["serial"],
                    key,
                ),
                endpoint,
                data_key=key,
            )
            for key, (endpoint, _) in coordinator.telemetry_observations.items()
            if key not in registered
            and (
                key in coordinator.data
                or registry.async_get_entity_id(
                    "sensor",
                    DOMAIN,
                    sensor_identity(registry, config.entry_id, product["serial"], key),
                )
            )
        ]
        registered.update(entity.data_key for entity in new)
        if new:
            async_add_entities(new)

    config.async_on_unload(coordinator.async_add_listener(discover_entities))
    discover_entities()
    if coordinator.api.supports_parameter_access:
        _, controller = find_profile(device_inventory(coordinator.data))
        if controller:
            async_add_entities(
                [
                    DiscoveryStatusSensor(config, controller),
                    DiscoveryProgressSensor(config, controller),
                ]
            )


class DiscoverySensor(SensorEntity):
    """Push-only projection of the existing capture; no extra bus traffic."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = False

    def __init__(self, entry, controller, suffix):
        self.runtime = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_configuration_discovery_{suffix}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{controller.serial}_{controller.source}")}
        )

    async def async_added_to_hass(self):
        self.runtime.capture_listeners.add(self.async_write_ha_state)
        self.async_on_remove(
            lambda: self.runtime.capture_listeners.discard(self.async_write_ha_state)
        )


class DiscoveryStatusSensor(DiscoverySensor):
    """Capture lifecycle status with existing diagnostic attributes."""

    _attr_has_entity_name = True
    _attr_translation_key = "discovery_status"

    def __init__(self, entry, controller):
        super().__init__(entry, controller, "status")

    @property
    def native_value(self):
        capture = self.runtime.capture
        if not capture:
            return "not_started"
        if self.runtime.capture_needs_confirmation:
            return "awaiting_controller"
        if self.runtime.stop_capture and capture.status in ("running", "recovering"):
            return "pausing"
        return capture.status

    @property
    def extra_state_attributes(self):
        capture = self.runtime.capture
        if not capture:
            return {"checkpoint_error": self.runtime.checkpoint_error}
        return {
            **capture.summary(),
            "checkpoint_error": self.runtime.checkpoint_error,
            "last_error": ERROR_CODES.get(capture.error, "parameter_error")
            if capture.error
            else None,
        }


class DiscoveryProgressSensor(DiscoverySensor):
    """Numeric progress for native dashboards and completion automations."""

    _attr_has_entity_name = True
    _attr_translation_key = "discovery_progress"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_icon = "mdi:progress-check"

    def __init__(self, entry, controller):
        super().__init__(entry, controller, "progress")

    @property
    def native_value(self):
        capture = self.runtime.capture
        if self.runtime.capture_needs_confirmation:
            return None
        return capture.progress_percent if capture else 0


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
        coordinator: DeltasolCoordinator,
        unique_id: str,
        endpoint: DeltasolEndpoint,
        *,
        data_key: str | None = None,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)

        # Set correct type for coordinator
        self.coordinator: DeltasolCoordinator = coordinator

        self._attr_unique_id = unique_id
        self.data_key = data_key if data_key is not None else unique_id
        self._endpoint = endpoint

        self._last_updated = None
        self._attr_unique_id = unique_id
        key, placeholders = telemetry_name_translation(endpoint.name, endpoint.unit)
        if key:
            self._attr_has_entity_name = True
            self._attr_translation_key = key
            self._attr_translation_placeholders = placeholders
        else:
            self._attr_name = endpoint.name
        self._attr_icon = DeltasolSensor.icon_mapper[endpoint.unit]

        self._unit = endpoint.unit
        self._last_observed_value = self.native_value
        historical = coordinator.telemetry_observations.get(self.data_key)
        if historical and self._compatible_measurement(historical[0]):
            self._last_observed_value = self._value_from_endpoint(historical[0])
            self._last_updated = historical[1]
        elif self._last_observed_value is not None:
            self._last_updated = dt_util.now()

        # Set entity category to diagnostic and disabled for sensors with no unit
        if not endpoint.unit:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
            self._attr_entity_registry_enabled_default = False

    @staticmethod
    def _normalized_unit(unit):
        if unit == UnitOfVolumeFlowRate.LITERS_PER_HOUR.lower():
            return UnitOfVolumeFlowRate.LITERS_PER_HOUR
        return unit

    def _unit_converter(self, source_unit):
        """Use HA converters only for positively compatible measurement units."""
        target = self._normalized_unit(self._unit)
        source = self._normalized_unit(source_unit)
        if not source or not target:
            return None
        temperatures = (UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT)
        if source in temperatures and target in temperatures:
            return TemperatureConverter
        for converter in (EnergyConverter, PowerConverter, VolumeFlowRateConverter):
            if source in converter.VALID_UNITS and target in converter.VALID_UNITS:
                return converter
        return None

    def _compatible_measurement(self, endpoint):
        if self._normalized_unit(endpoint.unit) == self._normalized_unit(self._unit):
            return True
        return (
            self._unit_converter(endpoint.unit) is not None
            and type(endpoint.value) in (int, float)
            and isfinite(endpoint.value)
        )

    @property
    def available(self):
        """Reject missing or dimensionally incompatible observations."""
        return (
            self.coordinator.last_update_success
            and self.coordinator.data is not None
            and (endpoint := self.coordinator.data.get(self.data_key)) is not None
            and self._compatible_measurement(endpoint)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        value = self.native_value
        if value is not None:
            self._last_observed_value = value
            self._last_updated = dt_util.now()
        _LOGGER.debug("Updating %s", self.name)
        self.async_write_ha_state()

    @property
    def native_value(self):
        """Return the latest value, or None when the source field is missing."""
        if not self.available:
            return None

        return self._value_from_endpoint(self.coordinator.data[self.data_key])

    def _value_from_endpoint(self, endpoint):
        value = endpoint.value
        source = self._normalized_unit(endpoint.unit)
        target = self._normalized_unit(self._unit)
        if source != target:
            value = self._unit_converter(source).convert(value, source, target)
        # ggf. hier noch die anderen sprachen?
        if getattr(self, "_attr_name", None) in ("system_time", "heure"):
            hours, minutes = divmod(value, 60)
            value = f"{hours:02d}:{minutes:02d}"
        return None if value == "" else value

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit of measurement of this entity, if any."""
        return self._normalized_unit(self._unit) or None

    @property
    def device_class(self) -> SensorDeviceClass | None:
        """Return the device class of this entity, if any."""
        if self._unit in (UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT):
            return SensorDeviceClass.TEMPERATURE
        if self._unit == PERCENTAGE:
            return SensorDeviceClass.POWER_FACTOR
        if self._unit == UnitOfEnergy.WATT_HOUR:
            return SensorDeviceClass.ENERGY
        if self._unit == UnitOfPower.WATT:
            return SensorDeviceClass.POWER
        if self._unit == UnitOfVolumeFlowRate.LITERS_PER_HOUR.lower():
            return SensorDeviceClass.VOLUME_FLOW_RATE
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
        if self._unit in (
            UnitOfTemperature.CELSIUS,
            UnitOfTemperature.FAHRENHEIT,
            UnitOfPower.WATT,
            UnitOfVolumeFlowRate.LITERS_PER_HOUR.lower(),
        ):
            return SensorStateClass.MEASUREMENT
        if self._unit == UnitOfEnergy.WATT_HOUR:
            return SensorStateClass.TOTAL_INCREASING
        return None

    @property
    def device_info(self) -> DeviceInfo:
        """Return device specific attributes."""
        # Device unique identifier is the serial + bus_src
        product_details = self._endpoint.product_details
        return DeviceInfo(
            identifiers={
                (DOMAIN, product_details["serial"] + "_" + self._endpoint.bus_src)
            },
            name=self._endpoint.bus_src,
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
        attr = {}
        if self._last_updated is not None:
            attr["Last Updated"] = self._last_updated
        if not self.available:
            if not self.coordinator.last_update_success:
                attr["Measurement status"] = "telemetry_unavailable"
            elif not (self.coordinator.data or {}).get(self.data_key):
                attr["Measurement status"] = "field_missing"
            else:
                attr["Measurement status"] = "unit_mismatch"
            if self._last_updated is not None:
                attr["last_observed_value"] = self._last_observed_value
                attr["last_observed_at"] = self._last_updated.isoformat()
        if self.coordinator.last_update_success and self.coordinator.data:
            endpoint = self.coordinator.data.get(self.data_key)
            if endpoint and endpoint.unit != self._unit:
                attr["Source unit"] = endpoint.unit
        return attr
