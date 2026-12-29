"""The Resol KM1/KM2, DL2/DL2Plus/DL3, VBus/LAN, VBus/USB component.

Gets sensor data from Resol KM1/KM2, DL2/DL2Plus/DL3, VBus/LAN, VBus/USB using api
Author: dm82m
https://github.com/dm82m/hass-Deltasol-KM2"""

import asyncio
import hashlib
import logging
from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from datetime import UTC, datetime, timedelta
from functools import partial
from math import ceil, isfinite
from threading import Event, Lock
from time import monotonic
from uuid import uuid4

import voluptuous as vol
from homeassistant.components.sensor import PLATFORM_SCHEMA_BASE
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import (
    CONF_API_KEY,
    CONF_HOST,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
    UnitOfTemperature,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryError,
    ConfigEntryNotReady,
    HomeAssistantError,
    IntegrationError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.loader import async_get_integration
from homeassistant.util.unit_conversion import (
    EnergyConverter,
    PowerConverter,
    TemperatureConverter,
    VolumeFlowRateConverter,
)

from .catalog import (
    Catalog,
    CatalogError,
    CatalogMissing,
    CatalogUnavailable,
    download_catalog,
    load_catalog,
    load_packet_catalog,
    source_for,
)
from .configuration import (
    change_observation,
    configuration_change_view,
    encode_action,
    http_packet_field,
    is_operating_control,
    physical_registry_identifiers,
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
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TIMEOUT,
    DOMAIN,
    MIN_SCAN_INTERVAL,
    TIMING_OPTIONS,
    communication_options,
    timing_option,
)
from .deltasolapi import DeltasolApi, DeltasolEndpoint
from .discovery import (
    PERFORMANCE_REPEATS,
    CheckpointError,
    ConfigurationCapture,
    HttpTiming,
    VBusPerformanceTest,
    capture_batches,
    capture_identity,
    performance_parameters,
)
from .grant_protocol import (
    GrantCompletion,
    GrantCycle,
    GrantNotReady,
    plan_identity,
    transport_requires_control_recovery,
)
from .parameters import (
    OBSERVED_MODES,
    STATIC_PROPERTY_REFRESH_INTERVAL,
    ConfigurationConstraintRejected,
    ConfigurationWriteUncertain,
    OperatingTarget,
    RefreshScope,
    RelayDiscovery,
    SelectorReadPlan,
    device_inventory,
    equivalent_packet_groups,
    find_device,
    find_profile,
    http_field_identity,
    http_route_alias,
    identity_telemetry,
    module_route_presence,
    module_temperature_groups,
    parameter_read_slot,
    parse_protocol_test,
    raw_mutation,
    reconcile_capture_selectors,
    reconcile_http_routes,
    refresh_relay_modes,
    run_parameter_job,
    telemetry_capability_identities,
    telemetry_equivalence_groups,
    telemetry_read_guards,
    telemetry_read_observation,
    telemetry_read_plan,
    telemetry_structure_signature,
    unobserved_module_routes,
)
from .vbus import (
    CONTROLLER_INACTIVITY_SECONDS,
    ERROR_CODES,
    VBusError,
    VBusTransientError,
)

_LOGGER = logging.getLogger(__name__)
DISCOVERY_BATCH_GAP_SECONDS = MIN_SCAN_INTERVAL
DISCOVERY_START_RETRY_SECONDS = 60
OBSERVATION_SAVE_INTERVAL = 60
MEASUREMENT_RETRY_BACKOFF_SECONDS = 30
# Retain the proven provisional operating target until the actual complete
# operating cohort provides its measured interval. These are scheduling
# targets, not permission to bypass the serialized transport or load cap.
OPERATIONAL_REFRESH_INTERVAL = timedelta(seconds=15)
OPERATIONAL_REFRESH_LEAD = timedelta(seconds=3.5)
INVENTORY_REFRESH_INTERVAL = timedelta(seconds=900)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SELECT,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SWITCH,
    Platform.TEXT,
]

PLATFORM_SCHEMA = PLATFORM_SCHEMA_BASE.extend(
    {
        vol.Optional(CONF_NAME, default=DEFAULT_NAME): cv.string,
        vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): vol.All(
            vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL)
        ),
        vol.Required(CONF_HOST): cv.string,
        vol.Required(CONF_PORT): cv.port,
        vol.Optional(CONF_USERNAME): cv.string,
        vol.Optional(CONF_PASSWORD): cv.string,
        vol.Optional(CONF_API_KEY): cv.string,
    }
)

type DeltasolConfigEntry = ConfigEntry[RuntimeData]


@dataclass
class RuntimeData:
    """Class to hold your data."""

    coordinator: DataUpdateCoordinator
    vbus_coordinator: "DeltasolVBusCoordinator | None" = None
    command_only: bool = False
    performance_test: VBusPerformanceTest = dataclass_field(
        default_factory=VBusPerformanceTest
    )
    # One verified catalogue, independent of historical capture compatibility.
    catalogue_identity: tuple[object, int, Catalog] | None = None
    catalogue_lock: asyncio.Lock = dataclass_field(default_factory=asyncio.Lock)
    capture: ConfigurationCapture | None = None
    capture_needs_confirmation: bool = False
    previous_capture: ConfigurationCapture | None = None
    rejected_previous: dict | None = None
    rejected_capture: dict | None = None
    capture_task: asyncio.Task | None = None
    capture_foreground: bool = False
    capture_lock: asyncio.Lock = dataclass_field(default_factory=asyncio.Lock)
    stop_capture: bool = False
    capture_wakeup: asyncio.Event = dataclass_field(default_factory=asyncio.Event)
    capture_listeners: set = dataclass_field(default_factory=set)
    capture_store: Store | None = None
    configuration_changes: dict = dataclass_field(default_factory=dict)
    storage_lock: asyncio.Lock = dataclass_field(default_factory=asyncio.Lock)
    observation_task: asyncio.Task | None = None
    last_observation_save: float = 0.0
    checkpoint_error: str | None = None
    checkpoint_rejection_reason: str | None = None
    resume_on_load: bool = False
    auto_start_task: asyncio.Task | None = None
    discovery_retry_after: float | None = None
    parameter_start_task: asyncio.Task | None = None
    passive_catalog_task: asyncio.Task | None = None
    closing: bool = False
    dashboard_registered: bool = False
    registry_reset_in_progress: bool = False
    registry_reset_result: tuple[dict, dict] | None = dataclass_field(
        default=None, repr=False
    )
    reload_config: tuple | None = dataclass_field(default=None, repr=False)

    def notify_capture(self):
        for listener in tuple(self.capture_listeners):
            listener()


async def async_setup(hass: HomeAssistant, config):
    """Set up yaml entry."""

    # This function can be removed in a future version when migration to config flow completed.
    return True


async def async_setup_entry(
    hass: HomeAssistant, config_entry: DeltasolConfigEntry
) -> bool:
    """Set up Example Integration from a config entry."""

    # Initialise the coordinator that manages data updates from your api.
    # This is defined in below
    options = communication_options(config_entry.options)
    if options != config_entry.options:
        hass.config_entries.async_update_entry(config_entry, options=options)
    coordinator = DeltasolTelemetryCoordinator(hass, config_entry)
    try:
        return await _async_setup_coordinator(hass, config_entry, coordinator)
    except BaseException:
        runtime = getattr(config_entry, "runtime_data", None)
        if runtime and runtime.coordinator is coordinator:
            runtime.closing = True
            if runtime.vbus_coordinator:
                runtime.vbus_coordinator.api.wake_parameter_offer()
            coordinator.stop_passive_publication()
            task = runtime.passive_catalog_task
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        await run_parameter_job(hass, coordinator.api.close_http_connection)
        raise


async def _async_setup_coordinator(hass, config_entry, coordinator):
    store = Store(hass, 1, f"deltasol.{config_entry.entry_id}.discovery", private=True)
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady:
        # Only a previously verified identity at this exact endpoint permits
        # offline setup. A first installation still uses HA's normal retry.
        try:
            stored = await store.async_load()
        except (OSError, ValueError, HomeAssistantError):
            stored = None
        if not isinstance(stored, dict) or not coordinator.api.restore_gateway(
            stored.get("gateway")
        ):
            raise
        coordinator.last_update_success = False

    if not coordinator.api.product_details:
        raise ConfigEntryNotReady

    # Reject a second parameter owner on the same physical gateway, including
    # aliases of the same IP. No new owner or sensor registry is introduced.
    if coordinator.api.supports_parameter_access:
        serial = coordinator.api.product_details.get("serial")
        for other in hass.config_entries.async_entries(DOMAIN):
            existing = getattr(other, "runtime_data", None)
            if (
                other.entry_id != config_entry.entry_id
                and other.state
                in (
                    ConfigEntryState.LOADED,
                    ConfigEntryState.SETUP_IN_PROGRESS,
                    ConfigEntryState.UNLOAD_IN_PROGRESS,
                    ConfigEntryState.FAILED_UNLOAD,
                )
                and existing
                and existing.coordinator.api.supports_parameter_access
                and existing.coordinator.api.product_details.get("serial") == serial
            ):
                raise ConfigEntryError("RESOL gateway already has a parameter owner")

    # Attribute measurements to the actual installed manifest version.
    integration = await async_get_integration(hass, DOMAIN)
    config_entry.runtime_data = RuntimeData(
        coordinator,
        capture_store=store,
        reload_config=_reload_config(config_entry),
        command_only=config_entry.options.get(CONF_VBUS_COMMAND_ONLY) is True,
        performance_test=VBusPerformanceTest(
            periodic=config_entry.options.get(CONF_VBUS_PERFORMANCE, True),
            recurrence=timedelta(
                days=timing_option(config_entry.options, CONF_PERFORMANCE_DAYS)
            ),
            keep_connected=(
                config_entry.options.get(CONF_KEEP_CONNECTED, True)
                and not coordinator.api.dedicated_passive_stream
            ),
            maximum_load=config_entry.options.get(CONF_VBUS_MAX_LOAD, 0),
            release_version=str(integration.version) if integration.version else None,
            gateway_revision=tuple(
                coordinator.api.product_details.get(key)
                for key in ("product", "version", "build")
            ),
        ),
    )

    config_entry.async_on_unload(config_entry.add_update_listener(_async_reload_entry))

    # Setup platforms (based on the list of entity types in PLATFORMS defined above)
    # This calls the async_setup method in each of your entity type files.
    runtime = config_entry.runtime_data
    if coordinator.api.supports_parameter_access:
        runtime.vbus_coordinator = DeltasolVBusCoordinator(hass, coordinator, runtime)

    async def save_on_stop(_event):
        # HA shutdown cancels background tasks and fires STOP; it does not
        # unload each config entry. Flush the same observations as on unload.
        runtime.closing = True
        relay = runtime.vbus_coordinator
        if relay:
            relay.closing = True
            relay.api.wake_parameter_offer()
            relay.stop_protocol_test()
        if runtime.observation_task:
            await asyncio.gather(runtime.observation_task, return_exceptions=True)
        if relay:
            task = relay._protocol_test_task
            if task is not None:
                await asyncio.gather(task, return_exceptions=True)
            async with relay._lock:
                await run_parameter_job(hass, relay.api.close_parameter_connection)
                await _async_save_observations(runtime)
        else:
            await _async_save_observations(runtime)
        await run_parameter_job(hass, coordinator.api.close_passive_connection)

    config_entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, save_on_stop)
    )
    # Restore history and select the HTTP owner's initial polling policy.
    # Completed native polls, not setup, own the actual calibration windows.
    await _async_restore_observations(hass, runtime, telemetry_only=True)
    coordinator.prepare_http_timing(runtime)
    # Start receive-only observation before native platform registration can
    # schedule active parameter discovery. Initial HTTP identity and route
    # evidence are still mandatory; neither optional task blocks HA setup.
    coordinator.schedule_passive_connection()
    coordinator.schedule_passive_catalog()
    if runtime.vbus_coordinator:
        config_entry.async_on_unload(
            coordinator.async_add_listener(
                runtime.vbus_coordinator.async_telemetry_updated
            )
        )
    reconcile_registered_routes(hass, config_entry.entry_id, coordinator)
    await hass.config_entries.async_forward_entry_setups(config_entry, PLATFORMS)
    if not runtime.vbus_coordinator:
        _listen_for_observation_saves(hass, config_entry, runtime)
    if config_entry.options.get(CONF_DASHBOARD, False):
        from .dashboard import async_setup_dashboard

        await async_setup_dashboard(hass, config_entry.entry_id)
        runtime.dashboard_registered = True
    if runtime.vbus_coordinator:
        runtime.checkpoint_error = "checkpoint_waiting_for_controller"
        runtime.parameter_start_task = config_entry.async_create_background_task(
            hass,
            _async_start_parameters(hass, config_entry, runtime),
            "deltasol_parameter_start",
        )
    return True


async def _async_start_parameters(hass, entry, runtime):
    """Start the existing parameter coordinator without blocking HA setup."""
    if runtime.closing:
        return
    relay = runtime.vbus_coordinator
    # The first refresh owns history restoration, including when a native
    # listener schedules it before this background task runs.
    await relay.async_refresh()
    if runtime.closing:
        return
    if (
        relay.last_update_success
        and relay._control_recovery
        and not relay._pending_relay_recovery
    ):
        # The first verified override is already published by HA. Restore
        # the remaining operating controls before normal startup continues.
        # A failed grant remains with the existing autonomous retry cadence.
        await relay.async_refresh()
        if runtime.closing:
            return
    restore_pending = not (
        relay.last_update_success and relay.data and relay.data.controller
    )
    if not restore_pending:
        await _async_restore_and_resume(hass, entry, runtime)
    else:
        # A compatible persisted capture can be displayed as historical
        # evidence even when live parameter communication is down.
        async with runtime.capture_lock:
            if (
                not runtime.closing
                and runtime.capture is None
                and await _async_restore_capture(hass, runtime, historical=True)
            ):
                runtime.notify_capture()
    if runtime.closing:
        return
    if (
        relay.last_update_success
        and relay.data
        and relay.data.controller is None
        and runtime.checkpoint_error == "checkpoint_waiting_for_controller"
        and runtime.capture is None
    ):
        # No controller profile is required for a telemetry-only installation.
        runtime.checkpoint_error = None

    @callback
    def remove_recovery_listener():
        # HA's coordinator unsubscribe is not idempotent. Remove the one
        # existing recovery listener exactly once on entry unload.
        nonlocal unsubscribe
        if unsubscribe is not None:
            remove = unsubscribe
            unsubscribe = None
            remove()

    @callback
    def restore_when_ready():
        nonlocal restore_pending
        if runtime.closing:
            return
        if not relay.last_update_success or not relay.data or not relay.data.controller:
            return
        retry_due = (
            runtime.discovery_retry_after is not None
            and monotonic() >= runtime.discovery_retry_after
            and (runtime.capture is None or runtime.capture_needs_confirmation)
            and (runtime.auto_start_task is None or runtime.auto_start_task.done())
            and (
                runtime.parameter_start_task is None
                or runtime.parameter_start_task.done()
            )
        )
        access_recovered = (
            runtime.capture is not None
            and runtime.capture.authentication_blocked
            and runtime.resume_on_load
            and runtime.capture.controller == relay.data.controller
            and runtime.capture.changeset == relay.data.changeset
            and (runtime.capture_task is None or runtime.capture_task.done())
            and (
                runtime.parameter_start_task is None
                or runtime.parameter_start_task.done()
            )
        )
        if restore_pending or retry_due or access_recovered:
            restore_pending = False
            runtime.discovery_retry_after = None
            runtime.parameter_start_task = entry.async_create_background_task(
                hass,
                _async_restore_and_resume(hass, entry, runtime),
                "deltasol_restore_capture",
            )

    unsubscribe = relay.async_add_listener(restore_when_ready)
    entry.async_on_unload(remove_recovery_listener)
    # The controller may have recovered during the archive load.
    restore_when_ready()
    _listen_for_observation_saves(hass, entry, runtime)


def _reload_config(entry):
    """Compare only configuration that requires a new integration instance."""
    options = {
        CONF_VBUS_PASSWORD: "",
        CONF_KEEP_CONNECTED: True,
        CONF_DASHBOARD: False,
        **entry.options,
    }
    options = communication_options(options)
    for key, (default, _, _) in TIMING_OPTIONS.items():
        options.setdefault(key, default)
    options.setdefault(CONF_VBUS_MAX_LOAD, 0)
    options.setdefault(CONF_VBUS_COMMAND_ONLY, False)
    options.setdefault(
        CONF_SCAN_INTERVAL,
        entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_HTTP_MINIMUM_INTERVAL),
    )
    options.pop(CONF_VBUS_PERFORMANCE, None)
    options.pop(CONF_ENGINEERING, None)
    return dict(entry.data), options


async def _async_reload_entry(hass, entry):
    runtime = entry.runtime_data
    if runtime.closing or runtime.reload_config != _reload_config(entry):
        await hass.config_entries.async_reload(entry.entry_id)
        return
    # Engineering permission is already resolved from the current entry.
    # A recurrence toggle changes demand, not transport or native readiness.
    runtime.performance_test.periodic = entry.options.get(CONF_VBUS_PERFORMANCE, True)
    telemetry = runtime.coordinator
    telemetry.http_timing.periodic = runtime.performance_test.periodic
    runtime.notify_capture()


async def async_unload_entry(
    hass: HomeAssistant, config_entry: DeltasolConfigEntry
) -> bool:
    """Unload a config entry."""
    # This is called when you remove your integration or shutdown HA.
    # If you have created any custom services, they need to be removed here too.

    # Unload platforms and return result
    runtime = config_entry.runtime_data
    runtime.closing = True
    if runtime.vbus_coordinator:
        runtime.vbus_coordinator.api.wake_parameter_offer()
    runtime.coordinator.stop_passive_publication()
    if runtime.passive_catalog_task and not runtime.passive_catalog_task.done():
        runtime.passive_catalog_task.cancel()
        await asyncio.gather(runtime.passive_catalog_task, return_exceptions=True)
    if runtime.vbus_coordinator:
        # Close admission before draining any existing operation or task.
        runtime.vbus_coordinator.closing = True
        runtime.vbus_coordinator.stop_protocol_test()
    # Signal discovery before waiting for startup/restore. A pending bus grant
    # may finish and commit, but unloading must not start another grant.
    if runtime.capture_task and not runtime.capture_task.done():
        runtime.resume_on_load = not runtime.stop_capture
        runtime.stop_capture = True
        runtime.capture_wakeup.set()
        runtime.vbus_coordinator._capture_turn.set()
    if runtime.parameter_start_task and not runtime.parameter_start_task.done():
        await runtime.parameter_start_task
    async with runtime.capture_lock:
        if runtime.capture_task and not runtime.capture_task.done():
            await runtime.capture_task
        if runtime.capture:
            await _async_save_capture(runtime)
    if runtime.vbus_coordinator:
        await runtime.vbus_coordinator.async_close()
        if runtime.performance_test.active:
            runtime.performance_test.finish("entry_unloaded", datetime.now(UTC))
    if runtime.observation_task and not runtime.observation_task.done():
        await runtime.observation_task
    await _async_save_observations(runtime)
    unloaded = await hass.config_entries.async_unload_platforms(config_entry, PLATFORMS)
    if not unloaded:
        runtime.closing = False
        if runtime.vbus_coordinator:
            runtime.vbus_coordinator.closing = False
    else:
        await run_parameter_job(hass, runtime.coordinator.api.close_http_connection)
        if runtime.dashboard_registered:
            from .dashboard import async_remove_dashboard

            await async_remove_dashboard(hass, config_entry.entry_id)
    return unloaded


async def async_remove_entry(hass, entry):
    """Remove only this entry's private discovery checkpoint."""
    await Store(
        hass, 1, f"deltasol.{entry.entry_id}.discovery", private=True
    ).async_remove()


def telemetry_checkpoint(observations, serial):
    """Keep the existing endpoint evidence, excluding gateway credentials."""
    rows = {}
    for key, (endpoint, stamp) in observations.items():
        if endpoint.product_details["serial"] != serial:
            continue
        value = endpoint.value
        date_value = isinstance(value, datetime)
        if date_value:
            value = value.isoformat()
        elif type(value) not in (str, int, float, bool, type(None)) or (
            type(value) is float and not isfinite(value)
        ):
            continue
        rows[key] = {
            "fields": [
                endpoint.name,
                endpoint.unit,
                endpoint.description,
                endpoint.bus_dest,
                endpoint.bus_src,
            ],
            "value": value,
            "date": date_value,
            "observed_at": stamp.isoformat(),
        }
        if packet_at := getattr(endpoint, "packet_at", None):
            rows[key]["packet_at"] = packet_at.isoformat()
        if mapping := getattr(endpoint, "parameter_mapping", None):
            rows[key]["parameter_mapping"] = mapping
        if http_packet_at := getattr(endpoint, "http_packet_at", None):
            rows[key]["http_packet_at"] = http_packet_at.isoformat()
    return {"serial": serial, "fields": rows}


def restore_telemetry(stored, product):
    """Recreate historical endpoints only within the verified gateway identity."""
    if not isinstance(stored, dict) or stored.get("serial") != product["serial"]:
        return {}
    rows = stored.get("fields")
    if not isinstance(rows, dict):
        return {}
    observations = {}
    for key, row in rows.items():
        try:
            fields = row["fields"]
            if (
                not isinstance(key, str)
                or "__" not in key
                or not isinstance(fields, list)
                or len(fields) != 5
                or any(not isinstance(value, str) for value in fields)
                or type(row["date"]) is not bool
            ):
                continue
            stamp = datetime.fromisoformat(row["observed_at"])
            if stamp.tzinfo is None:
                continue
            value = row["value"]
            if row["date"]:
                value = datetime.fromisoformat(value)
                if value.tzinfo is None:
                    continue
            elif type(value) not in (str, int, float, bool, type(None)) or (
                type(value) is float and not isfinite(value)
            ):
                continue
            name, unit, description, destination, source = fields
            endpoint = DeltasolEndpoint(
                name, value, unit, description, destination, source, product
            )
            # Retain exact identity/packet metadata, not a legacy fault code
            # as a valid last-known temperature.
            if reserved_temperature(endpoint):
                endpoint = endpoint._replace(value=None)
            if row.get("packet_at"):
                packet_at = datetime.fromisoformat(row["packet_at"])
                if packet_at.tzinfo is None:
                    continue
                endpoint = endpoint._replace(packet_at=packet_at)
            if mapping := row.get("parameter_mapping"):
                if not isinstance(mapping, str):
                    continue
                endpoint = endpoint._replace(parameter_mapping=mapping)
            if row.get("http_packet_at"):
                http_packet_at = datetime.fromisoformat(row["http_packet_at"])
                if http_packet_at.tzinfo is None:
                    continue
                endpoint = endpoint._replace(http_packet_at=http_packet_at)
            observations[key] = (endpoint, stamp)
        except (KeyError, TypeError, ValueError):
            continue
    return observations


async def _async_merge_checkpoint(runtime, changes):
    """Serialize updates to the existing private Store without dropping siblings."""
    async with runtime.storage_lock:
        stored = await runtime.capture_store.async_load()
        if stored is not None and not isinstance(stored, dict):
            raise ValueError("Invalid checkpoint format")
        # Rebinding without the catalogue can produce a smaller live
        # inventory. Preserve unmatched historical rows in the same epoch.
        old = (stored or {}).get("native_observations")
        new = changes.get("native_observations")
        if (
            isinstance(old, dict)
            and isinstance(new, dict)
            and old.get("controller") == new.get("controller")
            and old.get("changeset") == new.get("changeset")
            and isinstance(old.get("inventory"), dict)
            and isinstance(new.get("inventory"), dict)
        ):
            inventory = dict(new["inventory"])
            for kind, fields in (
                ("relays", ("group", "number")),
                ("settings", ("name",)),
            ):
                rows = {}
                for source in (old["inventory"], new["inventory"]):
                    entries = source.get(kind)
                    if not isinstance(entries, list):
                        continue
                    for row in entries:
                        try:
                            key = tuple(row[field] for field in fields)
                            raw_stamp = row["observed_at"]
                            stamp = (
                                datetime.fromisoformat(raw_stamp)
                                if raw_stamp is not None
                                else None
                            )
                            if stamp is not None and stamp.tzinfo is None:
                                continue
                            previous = rows.get(key)
                        except (KeyError, TypeError, ValueError):
                            continue
                        if previous is None or (
                            stamp is not None
                            and (previous[0] is None or stamp > previous[0])
                        ):
                            rows[key] = (stamp, row)
                inventory[kind] = [row for _, row in rows.values()]
            old_hardware = old["inventory"].get("hardware")
            new_hardware = new["inventory"].get("hardware")
            if isinstance(old_hardware, dict) and isinstance(new_hardware, dict):
                hardware = dict(new_hardware)
                old_digest = old_hardware.get("catalog_digest")
                new_digest = new_hardware.get("catalog_digest")
                # A missing optional catalogue must not erase the existing
                # input checkpoint. A changed digest cannot inherit it.
                if new_digest is None and old_digest is not None:
                    hardware["catalog_digest"] = old_digest
                    hardware["input_cursor"] = old_hardware.get("input_cursor", 0)
                for kind in ("outputs", "inputs"):
                    if (
                        kind == "inputs"
                        and new_digest is not None
                        and new_digest != old_digest
                    ):
                        continue
                    rows = {}
                    for source in (old_hardware, new_hardware):
                        entries = source.get(kind)
                        if not isinstance(entries, dict):
                            continue
                        for name, row in entries.items():
                            try:
                                if not isinstance(row, list) or len(row) != 4:
                                    continue
                                stamp = datetime.fromisoformat(row[3])
                                if stamp.tzinfo is None:
                                    continue
                            except (TypeError, ValueError):
                                continue
                            prior = rows.get(name)
                            if prior is None or stamp >= prior[0]:
                                rows[name] = (stamp, row)
                    hardware[kind] = {name: row for name, (_, row) in rows.items()}
                inventory["hardware"] = hardware
            changes = {
                **changes,
                "native_observations": {**new, "inventory": inventory},
            }
        if stored is not None and all(
            key in stored and stored[key] == value for key, value in changes.items()
        ):
            return
        await runtime.capture_store.async_save({**(stored or {}), **changes})


async def _async_save_observations(runtime):
    """Persist independently from capture, using existing coordinator evidence."""
    try:
        telemetry = runtime.coordinator
        product = telemetry.api.product_details
        gateway = telemetry.api.gateway_checkpoint()
        if not product:
            return
        changes = {
            "http_timing": telemetry.http_timing.checkpoint(),
            "telemetry_observations": telemetry_checkpoint(
                telemetry.telemetry_observations, product["serial"]
            ),
        }
        if gateway:
            changes["gateway"] = gateway
        relay = runtime.vbus_coordinator
        snapshot = relay.data if relay else None
        if relay:
            rejected = telemetry.api.parameter_timing().get("rejected_report")
            if rejected:
                runtime.performance_test.reject_timing(rejected)
            changes["vbus_performance"] = runtime.performance_test.checkpoint(
                product["serial"]
            )
        if snapshot and snapshot.controller and snapshot.changeset is not None:
            controller = snapshot.controller
            # Scoped recovery has individual observation stamps, even
            # without a full-discovery stamp. History alone is not evidence
            # of a live observation in the current controller epoch.
            if (
                product["serial"] == controller.serial
                and find_profile(telemetry.observed_inventory)[1] == controller
                and (
                    any(
                        snapshot.last_observation(uid)[1] is not None
                        for uid in snapshot.capabilities.keys()
                        | snapshot.configuration.keys()
                    )
                    or (
                        getattr(relay, "last_update_success", False)
                        and any(
                            (kind, name) not in snapshot.cached_hardware
                            for kind, roles in (
                                ("input", snapshot.input_roles),
                                ("output", snapshot.output_roles),
                            )
                            for name in roles
                        )
                    )
                )
            ):
                changes["native_observations"] = {
                    "controller": [
                        controller.channel,
                        controller.address,
                        controller.source,
                        controller.serial,
                    ],
                    "changeset": snapshot.changeset,
                    "inventory": snapshot.inventory_checkpoint(
                        reconciled_at=getattr(relay, "_last_reconciled_at", None)
                    ),
                }
        await _async_merge_checkpoint(runtime, changes)
        runtime.last_observation_save = monotonic()
    except (OSError, ValueError, HomeAssistantError):
        _LOGGER.warning("Could not save RESOL observation checkpoint")


def _listen_for_observation_saves(hass, entry, runtime):
    """Use normal coordinator updates; no separate polling or timer."""

    @callback
    def save_if_due():
        if (
            runtime.closing
            or (runtime.observation_task and not runtime.observation_task.done())
            or (
                runtime.last_observation_save
                and monotonic() - runtime.last_observation_save
                < OBSERVATION_SAVE_INTERVAL
            )
        ):
            return
        runtime.observation_task = entry.async_create_background_task(
            hass, _async_save_observations(runtime), "deltasol_save_observations"
        )

    entry.async_on_unload(runtime.coordinator.async_add_listener(save_if_due))
    if runtime.vbus_coordinator:
        entry.async_on_unload(runtime.vbus_coordinator.async_add_listener(save_if_due))
    save_if_due()


async def _async_restore_observations(hass, runtime, *, telemetry_only=False):
    """Restore historical evidence; return whether a catalogue rebind is needed."""
    try:
        stored = await runtime.capture_store.async_load()
        if not isinstance(stored, dict):
            return False
        telemetry = runtime.coordinator
        if telemetry_only:
            runtime.performance_test.restore(
                stored.get("vbus_performance"), telemetry.api.product_details["serial"]
            )
            changes = stored.get("configuration_changes", {})
            if isinstance(changes, dict):
                runtime.configuration_changes = changes
            historical = restore_telemetry(
                stored.get("telemetry_observations"), telemetry.api.product_details
            )
            telemetry.restore_observations(historical)
            context, _, _ = telemetry.http_timing_evidence(telemetry.data or {})
            if telemetry.last_update_success and context:
                telemetry.http_timing.restore(stored.get("http_timing"), context)
            return
        native = stored.get("native_observations")
        legacy = native is None and stored.get("native_inventory") is not None
        if not isinstance(native, dict) and not legacy:
            # A cold entry has no durable history to rebind when its first
            # catalogue arrives. Do not restore its own later checkpoint.
            return False
        relay = runtime.vbus_coordinator
        inventory = (
            telemetry.observed_inventory
            if telemetry.last_update_success
            else device_inventory(telemetry.historical_data)
        )
        profile, controller = find_profile(inventory)
        if not relay or not controller:
            return True
        if legacy:
            changeset = stored["capture"]["changeset"]
            payload = stored["native_inventory"]
        elif isinstance(native, dict) and native["controller"] == [
            controller.channel,
            controller.address,
            controller.source,
            controller.serial,
        ]:
            changeset = native["changeset"]
            payload = native["inventory"]
        else:
            return True
        if type(changeset) is not int:
            return False
        catalog = None
        if changeset == profile.configuration_changeset:
            try:
                source = source_for(controller.address, changeset)
                catalog = await _async_catalog(hass, source, runtime=runtime)
                # A capture-only or incompatible catalogue cannot bind native
                # history. Retain the verified static-profile fallback and
                # leave exact catalogue rebind pending, without live authority.
                if not catalog.matches(controller.address, changeset):
                    catalog = None
            except (CatalogError, OSError, ValueError):
                # Static verified profile contracts remain usable as historical
                # metadata even when the optional local archive is missing.
                pass
        if legacy and catalog is None:
            return True
        if runtime.closing:
            return False
        needs_rebind = catalog is None and changeset == profile.configuration_changeset

        def restore_inventory():
            # Legacy inventory requires its exact capture contract. Both
            # validations operate only on persisted evidence and static bindings.
            if legacy:
                ConfigurationCapture.restore(
                    stored["capture"], catalog, controller, changeset
                )
            return RelayDiscovery.restore_inventory(
                payload, profile, controller, changeset, catalog
            )

        inventory = await hass.async_add_executor_job(restore_inventory)
        if runtime.closing:
            return False
        current_inventory = (
            telemetry.observed_inventory
            if telemetry.last_update_success
            else device_inventory(telemetry.historical_data)
        )
        if find_profile(current_inventory)[1] != controller:
            # HTTP may have identified another controller during validation.
            # Do not publish even historical inventory under a new identity.
            return True
        changed = relay.data is None
        if changed:
            relay.last_update_success = False
            relay.data = inventory
        else:
            # A returned catalogue can rebind rows that could not be decoded
            # on startup. Keep the current live snapshot and all newer evidence.
            previous = relay.data
            merged = previous.merge_restored_inventory(inventory)
            if merged is not previous:
                changed = True
                newly_bound = (
                    merged.known_relays.keys() - previous.known_relays.keys()
                ) | (merged.known_settings.keys() - previous.known_settings.keys())
                relay.data = merged
                relay._prioritize_restored_overrides(only=newly_bound)
        if (
            catalog is not None
            and telemetry.last_update_success
            and find_profile(telemetry.observed_inventory)[1] == controller
        ):
            # The pinned static catalogue has already been parsed and bound.
            # Retain it once; the next grant still verifies the live layout.
            _remember_catalogue(runtime, controller, source, catalog)
        if changed:
            relay.async_update_listeners()
        return needs_rebind
    except (CatalogError, OSError, ValueError, TypeError, KeyError, HomeAssistantError):
        _LOGGER.warning("Could not restore RESOL observation checkpoint")
        return not telemetry_only


async def _async_save_capture(runtime):
    if runtime.capture is None or runtime.capture_needs_confirmation:
        return
    try:
        capture = runtime.capture
        await _async_merge_checkpoint(
            runtime,
            {
                "capture": capture.storage_checkpoint(),
                "previous": runtime.previous_capture.storage_checkpoint()
                if runtime.previous_capture
                else runtime.rejected_previous,
                "rejected_capture": runtime.rejected_capture,
                "resume": (
                    capture.status not in ("complete", "incomplete")
                    or capture.authentication_blocked
                )
                and (
                    runtime.resume_on_load
                    or capture.status in ("running", "recovering")
                ),
            },
        )
        runtime.checkpoint_error = None
    except (OSError, ValueError, HomeAssistantError):
        runtime.checkpoint_error = "checkpoint_save_failed"
        _LOGGER.warning("Could not save RESOL Discovery checkpoint")


def _catalog_identity(runtime):
    relay = runtime.vbus_coordinator
    controller = capture_identity(runtime.coordinator.data)
    if (
        not runtime.coordinator.last_update_success
        or not relay
        or not relay.last_update_success
        or not relay.data
        or relay.data.controller != controller
        or relay.data.changeset is None
    ):
        raise CatalogError("Controller catalogue identity not confirmed")
    return controller, source_for(controller.address, relay.data.changeset)


async def _async_catalog(hass, source, *, acquire=False, runtime=None):
    if runtime and runtime.catalogue_identity:
        _, changeset, catalog = runtime.catalogue_identity
        if changeset == source.changeset and catalog.matches(
            source.address, source.changeset
        ):
            return catalog
    async with runtime.catalogue_lock if runtime else asyncio.Lock():
        if runtime and runtime.catalogue_identity:
            _, changeset, catalog = runtime.catalogue_identity
            if changeset == source.changeset and catalog.matches(
                source.address, source.changeset
            ):
                return catalog
        path = hass.config.path("deltasol", source.filename)

        def load():
            try:
                catalog = load_catalog(path, source)
            except CatalogMissing:
                if not acquire:
                    raise
                catalog = download_catalog(path, source)
            # Static binding can take seconds. Compile on the existing executor,
            # not on HA's event loop during the next entity refresh.
            if catalog.matches(source.address, source.changeset):
                from .parameters import PROFILES

                for profile in PROFILES:
                    if profile.address == source.address:
                        profile.settings_for(source.changeset, catalog)
            return catalog

        return await run_parameter_job(hass, load)


def _remember_catalogue(runtime, controller, source, catalog):
    """Keep the exact catalogue independently of snapshot restore success."""
    if catalog.matches(controller.address, source.changeset):
        identity = (controller, source.changeset, catalog)
        if runtime.catalogue_identity != identity:
            runtime.catalogue_identity = identity
            # Rebind only unresolved historical evidence, not the current
            # owner's own saved observations. Live layout still needs review.
            relay = runtime.vbus_coordinator
            if relay._observations_rebind_pending:
                relay._observations_restored = False
            relay.invalidate_inventory_refresh()
            return True
    return False


async def _async_restore_capture(hass, runtime, *, catalog=None, historical=False):
    """Validate persisted evidence; only live confirmation permits resuming."""
    if not runtime.coordinator.api.supports_parameter_access:
        return False
    stored = None
    runtime.checkpoint_rejection_reason = None
    try:
        stored = await runtime.capture_store.async_load()
        if stored is None or (isinstance(stored, dict) and "capture" not in stored):
            if not historical:
                runtime.checkpoint_error = None
            return False
        if historical:
            telemetry = runtime.coordinator
            try:
                controller = capture_identity(
                    telemetry.data
                    if telemetry.last_update_success
                    else telemetry.historical_data
                )
            except VBusError:
                return False
            source = source_for(controller.address, stored["capture"]["changeset"])
        else:
            controller, source = _catalog_identity(runtime)
        if isinstance(stored, dict):
            runtime.rejected_capture = stored.get("rejected_capture")
        if catalog is None:
            try:
                catalog = await _async_catalog(hass, source, runtime=runtime)
            except CatalogMissing:
                raise
            except CatalogUnavailable:
                runtime.checkpoint_error = "checkpoint_catalogue_unavailable"
                runtime.discovery_retry_after = (
                    monotonic() + DISCOVERY_START_RETRY_SECONDS
                )
                return False
            except (CatalogError, OSError, ValueError):
                runtime.checkpoint_error = "checkpoint_catalogue_unavailable"
                return False

        def current_identity():
            if runtime.closing:
                return False
            try:
                if historical:
                    telemetry = runtime.coordinator
                    return (
                        capture_identity(
                            telemetry.data
                            if telemetry.last_update_success
                            else telemetry.historical_data
                        )
                        == controller
                    )
                return _catalog_identity(runtime) == (controller, source)
            except (CatalogError, VBusError):
                return False

        def wait_for_identity():
            if not runtime.closing:
                runtime.checkpoint_error = "checkpoint_waiting_for_controller"
                runtime.discovery_retry_after = (
                    monotonic() + DISCOVERY_START_RETRY_SECONDS
                )
            return False

        if not current_identity():
            return wait_for_identity()
        # Retain the verified static catalogue even if a checkpoint is corrupt.
        catalogue_changed = not historical and _remember_catalogue(
            runtime, controller, source, catalog
        )

        def restore_captures():
            capture = ConfigurationCapture.restore(
                stored["capture"], catalog, controller, source.changeset
            )
            previous = stored.get("previous")
            baseline = rejected = None
            if previous:
                try:
                    baseline = ConfigurationCapture.restore(
                        previous, catalog, controller, source.changeset
                    )
                except (CatalogError, ValueError, TypeError, KeyError):
                    # An invalid comparison baseline must not discard a valid
                    # current capture or overwrite the stored baseline.
                    rejected = previous
            return capture, baseline, rejected

        # A complete capture can hold thousands of observations. Its strict
        # validation is CPU work, not HA state or registry access.
        capture, baseline, rejected = await hass.async_add_executor_job(
            restore_captures
        )
        if not current_identity():
            return wait_for_identity()
        runtime.previous_capture = baseline
        if rejected is not None:
            runtime.rejected_previous = rejected
        runtime.capture = capture
        runtime.capture_needs_confirmation = historical
        if not historical and not catalogue_changed:
            # An older compatible complete capture adds no inventory demand.
            reconciled = getattr(runtime.vbus_coordinator, "_last_reconciled_at", None)
            try:
                finished = datetime.fromisoformat(capture.finished_at)
                already_reconciled = (
                    capture.status == "complete"
                    and not capture.extension_pending
                    and reconciled is not None
                    and finished <= reconciled
                )
            except (TypeError, ValueError):
                already_reconciled = False
            if not already_reconciled:
                runtime.vbus_coordinator.invalidate_inventory_refresh()
        runtime.resume_on_load = (
            stored.get("resume") is True or capture.extension_pending
        )
        runtime.checkpoint_error = (
            "checkpoint_waiting_for_controller" if historical else None
        )
        return True
    except CatalogMissing:
        runtime.checkpoint_error = "checkpoint_catalogue_missing"
        return False
    except (
        CatalogError,
        VBusError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        HomeAssistantError,
    ) as error:
        # Expose a stable reason, never arbitrary parser/exception contents.
        runtime.checkpoint_rejection_reason = (
            error.reason
            if isinstance(error, CheckpointError)
            else "missing_field"
            if isinstance(error, KeyError)
            else "storage_unavailable"
            if isinstance(error, (OSError, HomeAssistantError))
            else "invalid_format"
        )
        if isinstance(stored, dict) and isinstance(stored.get("capture"), dict):
            runtime.rejected_capture = stored["capture"]
        runtime.checkpoint_error = "checkpoint_incompatible"
        if runtime.checkpoint_rejection_reason in (
            "changeset",
            "catalogue_digest",
            "controller_identity",
        ):
            _LOGGER.info("RESOL Discovery checkpoint requires reconciliation")
        else:
            _LOGGER.warning("RESOL Discovery checkpoint unavailable or incompatible")
        return False


async def _async_restore_and_resume(hass, entry, runtime):
    """Restore once or schedule initial Discovery after confirmed access."""
    async with runtime.capture_lock:
        if runtime.closing:
            return
        if getattr(runtime, "command_only", False):
            # Keep the existing capture and resume intention without acquiring
            # another parameter grant in the isolation experiment.
            if runtime.capture is None or runtime.capture_needs_confirmation:
                await _async_restore_capture(hass, runtime)
            runtime.notify_capture()
            return
        # The verified native bootstrap already established live identity and
        # scalar seed controls. Prefer real commissioning before optional
        # catalogue acquisition/resume, including first recovery from offline.
        await runtime.vbus_coordinator.async_commission()
        if runtime.closing:
            return
        runtime.discovery_retry_after = None
        if runtime.capture_needs_confirmation:
            # Revalidate the original stored evidence against the live layout;
            # never promote an unconfirmed snapshot by changing its status.
            runtime.capture = runtime.previous_capture = None
            runtime.capture_needs_confirmation = False
        elif runtime.capture is not None:
            if (
                runtime.capture.authentication_blocked
                and runtime.resume_on_load
                and (runtime.capture_task is None or runtime.capture_task.done())
            ):
                try:
                    controller, source = _catalog_identity(runtime)
                except (CatalogError, VBusError):
                    return
                if (
                    runtime.capture.controller == controller
                    and runtime.capture.changeset == source.changeset
                ):
                    await _start_capture(hass, entry, runtime)
            return
        if await _async_restore_capture(hass, runtime):
            if (
                not runtime.closing
                and runtime.resume_on_load
                and (
                    runtime.capture.status == "paused"
                    or runtime.capture.authentication_blocked
                )
            ):
                await _start_capture(hass, entry, runtime)
            runtime.notify_capture()
        elif (
            not runtime.closing
            and runtime.checkpoint_error
            in (None, "checkpoint_catalogue_missing", "checkpoint_incompatible")
            and (runtime.auto_start_task is None or runtime.auto_start_task.done())
            and not (
                runtime.checkpoint_error == "checkpoint_incompatible"
                and runtime.catalogue_identity is not None
            )
        ):
            runtime.auto_start_task = entry.async_create_background_task(
                hass,
                _async_start_initial_capture(hass, entry, runtime),
                "deltasol_initial_discovery",
            )
        else:
            runtime.notify_capture()


async def _async_start_initial_capture(hass, entry, runtime):
    """Acquire the pinned catalogue outside setup; never replace a checkpoint."""
    async with runtime.capture_lock:
        if (
            runtime.closing
            or runtime.capture is not None
            or getattr(runtime, "command_only", False)
        ):
            return
        restore_required = runtime.checkpoint_error == "checkpoint_catalogue_missing"
        incompatible = runtime.checkpoint_error == "checkpoint_incompatible"
        try:
            controller, source = _catalog_identity(runtime)
        except (CatalogError, VBusError):
            runtime.checkpoint_error = "discovery_controller_unverified"
            if not runtime.vbus_coordinator.last_update_success:
                runtime.discovery_retry_after = (
                    monotonic() + DISCOVERY_START_RETRY_SECONDS
                )
            runtime.notify_capture()
            return
        try:
            catalog = await _async_catalog(hass, source, acquire=True, runtime=runtime)
        except CatalogUnavailable:
            runtime.checkpoint_error = "discovery_catalogue_unavailable"
            runtime.discovery_retry_after = monotonic() + DISCOVERY_START_RETRY_SECONDS
            runtime.notify_capture()
            return
        except (CatalogError, OSError, ValueError):
            runtime.checkpoint_error = "discovery_catalogue_unavailable"
            runtime.notify_capture()
            return
        if runtime.closing:
            return
        # Acquisition may take time; repeat identity verification before
        # committing the capture, rather than scanning a changed controller.
        try:
            current_controller, current_source = _catalog_identity(runtime)
        except (CatalogError, VBusError):
            runtime.checkpoint_error = "discovery_controller_unverified"
            runtime.discovery_retry_after = monotonic() + DISCOVERY_START_RETRY_SECONDS
            runtime.notify_capture()
            return
        if (current_controller, current_source) != (controller, source):
            runtime.checkpoint_error = "discovery_controller_unverified"
            runtime.discovery_retry_after = monotonic() + DISCOVERY_START_RETRY_SECONDS
            runtime.notify_capture()
            return
        _remember_catalogue(runtime, controller, source, catalog)
        if incompatible:
            # Keep the rejected checkpoint untouched. Operational selectors
            # now progress in normal bounded refreshes without a full scan.
            runtime.notify_capture()
            return
        if restore_required:
            if (
                await _async_restore_capture(hass, runtime, catalog=catalog)
                and runtime.resume_on_load
                and (
                    runtime.capture.status == "paused"
                    or runtime.capture.authentication_blocked
                )
            ):
                await _start_capture(hass, entry, runtime)
            runtime.notify_capture()
            return
        runtime.capture = ConfigurationCapture(catalog, controller, source.changeset)
        await _start_capture(hass, entry, runtime)


async def async_toggle_configuration_capture(hass, entry):
    """Start/resume or request a stop at the next batch boundary."""
    runtime = entry.runtime_data
    async with runtime.capture_lock:
        if runtime.closing:
            raise HomeAssistantError("Controller entry is unloading")
        await _async_toggle_capture_locked(hass, entry, runtime)


async def _async_toggle_capture_locked(hass, entry, runtime):
    if runtime.capture_task and not runtime.capture_task.done():
        runtime.stop_capture = True
        runtime.capture_wakeup.set()
        runtime.vbus_coordinator._capture_turn.set()
        runtime.notify_capture()
        return
    if (
        runtime.capture
        and runtime.capture.authentication_blocked
        and runtime.resume_on_load
    ):
        # A user can cancel pending automatic recovery even while offline.
        runtime.resume_on_load = False
        runtime.capture.status = "paused"
        await _async_save_capture(runtime)
        runtime.notify_capture()
        return
    if getattr(runtime, "command_only", False):
        raise HomeAssistantError("Discovery paused in Active VBus command-only test")
    telemetry = runtime.coordinator
    if not telemetry.last_update_success or not telemetry.api.supports_parameter_access:
        raise HomeAssistantError("Controller parameter access is unavailable")
    try:
        controller, source = _catalog_identity(runtime)
        catalog = await _async_catalog(hass, source, acquire=True, runtime=runtime)
        if runtime.closing or _catalog_identity(runtime) != (controller, source):
            raise HomeAssistantError("Controller catalogue identity not confirmed")
    except (CatalogError, VBusError) as err:
        raise HomeAssistantError(str(err)) from err
    _remember_catalogue(runtime, controller, source, catalog)
    if runtime.capture_needs_confirmation:
        runtime.capture = runtime.previous_capture = None
        runtime.capture_needs_confirmation = False
    if runtime.capture is None:
        await _async_restore_capture(hass, runtime, catalog=catalog)
    try:
        if runtime.closing or _catalog_identity(runtime) != (controller, source):
            raise HomeAssistantError("Controller catalogue identity not confirmed")
    except (CatalogError, VBusError) as err:
        raise HomeAssistantError(str(err)) from err
    capture = runtime.capture
    if (
        capture is None
        or capture.status == "complete"
        or capture.controller != controller
        or capture.catalog.digest != catalog.digest
        or capture.changeset != source.changeset
    ):
        runtime.rejected_previous = None
        runtime.previous_capture = (
            capture
            if capture
            and capture.status == "complete"
            and capture.controller == controller
            and capture.catalog.digest == catalog.digest
            and capture.changeset == source.changeset
            else None
        )
        capture = ConfigurationCapture(catalog, controller, source.changeset)
        runtime.capture = capture
    await _start_capture(hass, entry, runtime, foreground=True)


async def _start_capture(hass, entry, runtime, *, foreground=False):
    if getattr(runtime, "command_only", False):
        return
    capture = runtime.capture
    runtime.capture_foreground = foreground
    runtime.discovery_retry_after = None
    capture.status = "running"
    capture.error = None
    runtime.resume_on_load = False
    runtime.stop_capture = False
    runtime.capture_wakeup.clear()
    capture.consecutive_failures = 0
    await _async_save_capture(runtime)
    runtime.notify_capture()

    async def save():
        await _async_save_capture(runtime)

    async def capture_and_replan():
        await capture_batches(runtime, save)
        if capture.status == "complete" and runtime.capture is capture:
            # A completed inventory may reveal properties absent from the
            # previous live snapshot. Due-only polling cannot discover them.
            runtime.vbus_coordinator.invalidate_inventory_refresh()

    runtime.capture_task = entry.async_create_background_task(
        hass, capture_and_replan(), "deltasol_configuration_capture"
    )


def registered_route_aliases(registry, devices, entry_id, current, historical):
    """Recover a verified registry route even without its old checkpoint.

    Only the documented protocol-10 spelling may change. The existing
    entity must belong to this entry and the exact native physical device.
    Never choose between two already registered identities.
    """
    aliases = {}
    known = {**historical, **current}

    def entries(field, serial):
        return [
            row
            for uid in (f"{serial}_{field}", field)
            if (eid := registry.async_get_entity_id("sensor", DOMAIN, uid))
            and (row := registry.async_get(eid))
            and row.config_entry_id == entry_id
        ]

    for key, endpoint in current.items():
        alternate = http_route_alias(key, endpoint)
        if alternate is None or alternate in known:
            continue
        identity = http_field_identity(key, endpoint)[0]
        if entries(key, identity.serial):
            continue
        candidates = entries(alternate, identity.serial)
        if len(candidates) != 1 or not candidates[0].device_id:
            continue
        device = devices.async_get(candidates[0].device_id)
        if device and (DOMAIN, f"vbus:{identity.native_key}") in device.identifiers:
            aliases[key] = alternate
    return aliases


def reconcile_registered_routes(hass, entry_id, coordinator):
    """Keep the original registry identity before native platform setup."""
    if not coordinator.last_update_success:
        return
    aliases = registered_route_aliases(
        er.async_get(hass),
        dr.async_get(hass),
        entry_id,
        coordinator.data or {},
        coordinator.historical_data,
    )
    coordinator.rebind_registered_routes(aliases)


def physical_identifier(hass, device, platform=None, unique_id=None):
    """Use the native physical alias without moving an existing legacy entity."""
    native, legacy = physical_registry_identifiers(device, DOMAIN)
    devices = dr.async_get(hass)
    if platform and unique_id:
        entities = er.async_get(hass)
        entity_id = entities.async_get_entity_id(platform, DOMAIN, unique_id)
        row = entities.async_get(entity_id) if entity_id else None
        existing = devices.async_get(row.device_id) if row and row.device_id else None
        if existing:
            if native in existing.identifiers:
                return native
            if legacy in existing.identifiers:
                return legacy
    if devices.async_get_device(identifiers={native}):
        return native
    return legacy


def normalized_unit(unit):
    """Keep the existing native flow-unit convention."""
    if unit == UnitOfVolumeFlowRate.LITERS_PER_HOUR.lower():
        return UnitOfVolumeFlowRate.LITERS_PER_HOUR
    return unit


def reserved_temperature(endpoint):
    """RESOL error codes are not measured temperatures (scaled VBus values)."""
    return (
        endpoint.unit in ("°C", "°F")
        and type(endpoint.value) in (int, float)
        and any(abs(abs(endpoint.value) - code) < 1e-6 for code in (888.8, 999.9))
    )


def measurement_value(endpoint, target_unit):
    """Return valid evidence in the stable native unit, or no observation."""
    value = endpoint.value
    if value is None or value == "" or (type(value) is float and not isfinite(value)):
        return None
    source = normalized_unit(endpoint.unit)
    target = normalized_unit(target_unit)
    temperatures = (UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT)
    if target in temperatures and (
        type(value) not in (int, float) or reserved_temperature(endpoint)
    ):
        return None
    if target in (
        "Wh",
        "kWh",
        "MWh",
        "GWh",
        "W",
        "kW",
        "l",
        "L",
        "%",
        "L/h",
        "l/h",
        "bar",
        "W/qm",
        "W/m²",
    ) and type(value) not in (int, float):
        return None
    if source == target or {source, target} == {"l", "L"}:
        return value
    if type(value) not in (int, float) or not source or not target:
        return None
    if source in temperatures and target in temperatures:
        return TemperatureConverter.convert(value, source, target)
    for converter in (EnergyConverter, PowerConverter, VolumeFlowRateConverter):
        if source in converter.VALID_UNITS and target in converter.VALID_UNITS:
            return converter.convert(value, source, target)
    return None


def select_equivalent_sensor_routes(
    current,
    groups,
    stale,
    fallback=(),
    *,
    allow_cached=False,
    history=None,
    passive_receipts=None,
):
    """Choose one observation per proven equivalent native property.

    Temperature routes compare in Celsius; spelling-only aliases keep their
    exact reported unit. Prefer already admitted exact passive observations
    over asynchronous HTTP for monitoring, not for write admission.
    Unknown packet timing otherwise cannot resolve live conflicts.
    Ordered receipts of valid observations with incomparable packet times
    select last-known history only, never physical sample order or authority.
    """
    selected = {}
    for group in dict.fromkeys(groups.values()):
        present = [key for key in group if key in current]
        alternatives = [key for key in group if key in fallback]
        values = {}
        if present:
            unit = current[present[0]].unit
            if unit in ("°C", "°F"):
                unit = UnitOfTemperature.CELSIUS
            values = {
                key: value
                for key in present
                if (value := measurement_value(current[key], unit)) is not None
            }
        # Validity precedes freshness. A newer invalid field is not evidence
        # against an otherwise usable equivalent source.
        candidates = [key for key in values if key not in stale]
        if allow_cached and not candidates and not alternatives:
            candidates = list(values)
        if candidates:
            passive = [
                key
                for key in candidates
                if passive_receipts and key in passive_receipts
            ]
            stamps = [getattr(current[key], "packet_at", None) for key in candidates]
            if passive:
                # Exact source and receipt freshness were already checked by
                # select_passive_observations. HTTP may sample another instant.
                latest = max(passive_receipts[key][0] for key in passive)
                candidates = [
                    key for key in passive if passive_receipts[key][0] == latest
                ]
            elif all(stamp is not None for stamp in stamps):
                latest = max(stamps)
                candidates = [
                    key for key in candidates if current[key].packet_at == latest
                ]
            elif history is not None and all(
                key in history and history[key][1] for key in candidates
            ):
                # These are accepted observations of the same verified
                # property, but their packet clocks cannot be compared.
                # Preserve the last local receipt only for history; equal
                # receipts still require agreement. No live authority.
                latest = max(history[key][1] for key in candidates)
                candidates = [key for key in candidates if history[key][1] == latest]
            comparable = [values[key] for key in candidates]
            if all(type(value) in (int, float) for value in comparable):
                agrees = max(comparable) - min(comparable) <= 1e-9
            else:
                agrees = all(
                    type(value) is type(comparable[0]) and value == comparable[0]
                    for value in comparable
                )
            chosen = candidates[0] if agrees else None
        else:
            chosen = alternatives[0] if len(alternatives) == 1 else None
        selected.update(dict.fromkeys(group, chosen))
    return selected


def temperature_route_needs_fallback(key, previous, current, routes):
    """Only a missing or invalid value on an unambiguous exact route."""
    route = http_field_identity(key, previous)
    if route is None or previous.unit not in ("°C", "°F"):
        return False
    if key not in current:
        return route not in routes
    if routes.get(route) != [key]:
        return False
    endpoint = current[key]
    # An incompatible current unit is conflicting evidence, not absence.
    if endpoint.unit not in ("°C", "°F") or endpoint.bus_dest != previous.bus_dest:
        return False
    return measurement_value(endpoint, previous.unit) is None


def temperature_fallback_candidates(previous, current, stale, controller):
    """Plan one verified alternative read per missing temperature capability.

    Current HTTP conflicts must not be hidden by a VBus read. Module presence
    requires a current non-stale native device packet, not aggregate values or
    historical topology. No module fallback during total HTTP loss.
    """
    if controller is None:
        return ()
    historical = {key: endpoint for key, (endpoint, _) in previous.items()}
    # A retained error code from an older release is not evidence that an
    # input ever measured anything. Do not probe it just because it exists.
    measured = {
        key
        for key, endpoint in historical.items()
        if measurement_value(endpoint, endpoint.unit) is not None
    }
    live_routes = {}
    known_routes = {}
    for key, endpoint in current.items():
        live_routes.setdefault(http_field_identity(key, endpoint), []).append(key)
    for key, endpoint in historical.items():
        route = http_field_identity(key, endpoint)
        known_routes.setdefault(route, []).append(key)
    exact = equivalent_packet_groups({**historical, **current})

    def missing(key):
        if key not in historical or historical[key].unit not in ("°C", "°F"):
            return False
        endpoint = historical[key]
        route = http_field_identity(key, endpoint)
        if route is None:
            return False
        if group := exact.get(key):
            # All known spellings must represent the exact same route, and
            # every live spelling must be absent or invalid. Age is metadata.
            return (
                set(known_routes[route]).issubset(group)
                and set(live_routes.get(route, ())).issubset(group)
                and all(
                    alias not in current
                    or (
                        http_field_identity(alias, current[alias]) == route
                        and current[alias].bus_dest == endpoint.bus_dest
                        and current[alias].unit in ("°C", "°F")
                        and measurement_value(current[alias], endpoint.unit) is None
                    )
                    for alias in group
                )
            )
        return len(known_routes[route]) == 1 and temperature_route_needs_fallback(
            key, endpoint, current, live_routes
        )

    candidates = [
        key
        for key, endpoint in historical.items()
        if key in measured
        and missing(key)
        and http_field_identity(key, endpoint)[0] == controller
        and (
            key not in exact
            or key == next(alias for alias in exact[key] if alias in measured)
        )
    ]
    fresh_inventory = device_inventory(
        {key: endpoint for key, endpoint in current.items() if key not in stale}
    )
    groups = module_temperature_groups(current, historical, historical_bindings=True)
    profile, actual = find_profile(device_inventory(current))
    if actual != controller or not profile or not profile.telemetry_binding:
        return tuple(sorted(candidates))
    for group in dict.fromkeys(groups.values()):
        if not all(missing(key) for key in group):
            continue
        key = next((key for key in group if key in measured), None)
        if key is None:
            continue
        address, _ = profile.telemetry_binding(key, historical[key], controller)
        device = find_device(fresh_inventory, address)
        if device and device.serial == controller.serial:
            candidates.append(key)
    return tuple(sorted(candidates))


def telemetry_fallback_candidates(previous, current, stale, controller):
    """One demand plan for positively observed temperatures, meters and outputs."""
    candidates = list(
        temperature_fallback_candidates(previous, current, stale, controller)
    )
    if controller is None or not current:
        return tuple(candidates)
    inventory = device_inventory(current)
    profile, actual = find_profile(inventory)
    if actual != controller or not profile or not profile.telemetry_binding:
        return tuple(candidates)
    fresh_inventory = device_inventory(
        {key: endpoint for key, endpoint in current.items() if key not in stale}
    )
    historical = {key: endpoint for key, (endpoint, _) in previous.items()}
    known = {**historical, **current}
    groups = {}
    native_routes = {}
    for key, endpoint in historical.items():
        binding = profile.telemetry_binding(key, endpoint, controller)
        route = http_field_identity(key, endpoint)
        if (
            binding
            and route is not None
            and (
                binding[1].startswith("output/")
                or (
                    binding[0] == controller.address
                    and binding[1]
                    in (
                        "input/S10/irradiance",
                        "input/S9/flow",
                        "input/S11/flow",
                        "input/S12/flow",
                        "input/S11/pressure",
                        "input/S11/temperature",
                        "input/S12/temperature",
                    )
                )
                or (
                    profile.telemetry_route_role is not None
                    and profile.telemetry_route_role(binding, route[0].address)
                    in ("heat_meter", "heating_circuit")
                )
            )
        ):
            if binding[1] == "operating/status" and (
                type(endpoint.value) not in (int, float)
                or endpoint.value not in range(22)
            ):
                continue
            groups.setdefault(binding, []).append(key)
            native_routes.setdefault(route, set()).add(binding)
    if not groups:
        return tuple(sorted(set(candidates)))

    # Reuse exact route and binding evidence across all meter properties.
    # Current metadata wins over historical metadata, including conflicts.
    related_routes = {binding: set(keys) for binding, keys in groups.items()}
    bindings = {}
    for key, endpoint in known.items():
        route = http_field_identity(key, endpoint)
        binding = profile.telemetry_binding(key, endpoint, controller)
        bindings[key] = binding
        for related in native_routes.get(route, ()):
            related_routes[related].add(key)
        if binding in related_routes:
            related_routes[binding].add(key)

    equivalent = None
    for binding, keys in groups.items():
        owner = find_device(fresh_inventory, binding[0])
        if (
            owner is None
            or owner.serial != controller.serial
            or owner.channel != controller.channel
        ):
            continue
        fallback_on_stale = binding[1].startswith(("output/", "input/")) or binding[
            1
        ] in (
            "flow/target_temperature",
            "operating/status",
        )
        # A conflicting current route must not be hidden by an alternative.
        routes = related_routes[binding]
        if any(
            key in current
            and (
                bindings[key] != binding
                or current[key].bus_dest != historical.get(key, current[key]).bus_dest
                or (
                    type(current[key].value) in (int, float)
                    and isfinite(current[key].value)
                    and not reserved_temperature(current[key])
                    and (
                        binding[1] != "operating/status"
                        or current[key].value in range(22)
                    )
                    and (not fallback_on_stale or key not in stale)
                )
                or (
                    binding[1] == "operating/status"
                    and isinstance(current[key].value, str)
                    and current[key].value.strip()
                    and current[key].value.casefold() not in ("unknown", "unavailable")
                    and key not in stale
                )
            )
            for key in routes
        ):
            continue
        # Only exact spellings of a single route are interchangeable. A
        # different native route claiming the property needs separate proof.
        if len(routes) > 1:
            if equivalent is None:
                equivalent = equivalent_packet_groups(known)
            if set(equivalent.get(keys[0], ())) != routes:
                continue
        candidates.append(min(keys))
    return tuple(sorted(set(candidates)))


def measurement_read_due(plans, retries, context, observations, now, first_due=None):
    """Keep exact demand, its original age, and its existing retry deadline."""
    for key, record in tuple(retries.items()):
        prior_context, plan, stamp, *attempts, deadline = record
        if (
            key not in plans
            or prior_context != context
            or plan != plans[key]
            or stamp != observations[key][1]
            or (not attempts and now >= deadline)
        ):
            retries.pop(key)
    due = {
        key: plan
        for key, plan in plans.items()
        if key not in retries or now >= retries[key][-1]
    }
    if first_due is None:
        return due
    for key, (identity, _) in tuple(first_due.items()):
        if key not in plans or identity != (context, plans[key], observations[key][1]):
            first_due.pop(key)
    for key, plan in due.items():
        first_due.setdefault(key, ((context, plan, observations[key][1]), now))
    return {
        key: due[key]
        for key in sorted(due, key=lambda key: (first_due[key][1], str(key)))
    }


def bounded_measurement_plan(missing, promoted, kind):
    """Select the same oldest bounded semantic plans for dispatch and projection."""
    if kind == "promoted_measurement":
        selected = {key: plan for key, plan in missing.items() if key in promoted}
        remaining_count = len(selected)
        selected = dict(list(selected.items())[:1])
    else:
        selected = {key: plan for key, plan in missing.items() if key not in promoted}
        remaining_count = len(selected)
    bounded = {}
    words = set()
    for key, plan in selected.items():
        members = set(plan[1])
        if words and len(words | members) > 16:
            continue
        bounded[key] = plan
        words.update(members)
    return bounded, remaining_count > len(bounded)


def measurement_plan_identity(controller, changeset, catalog, plans, http_failed):
    """Identify the exact physical measurement plan used by the existing owner."""
    return plan_identity(
        "measurement",
        controller,
        changeset,
        tuple(sorted((str(key), plan) for key, plan in plans.items())),
        id(catalog),
        http_failed,
    )


def capture_read_plan(capture, names):
    """Describe the exact existing capture batch without entering VBus."""
    packed = {
        name: capture.packed_days[name] for name in names if name in capture.packed_days
    }
    return (
        plan_identity(
            "capture",
            capture.controller,
            capture.changeset,
            tuple(sorted(names.items())),
            tuple(sorted(packed.items())),
            id(capture.catalog),
        ),
        packed,
    )


def measurement_lookup_unresolved(plan, observed):
    """Only a correlated unresolved semantic lookup warrants slower retry."""
    return any(
        (row := observed.get(name)) is not None
        and row.status == "not_resolved"
        and row.index is None
        for name, _ in plan[1]
    )


def native_monitoring_disabled(row, devices):
    """Native registry state, not a second monitoring preference."""
    device = devices.async_get(row.device_id) if row.device_id else None
    return row.disabled_by is not None or (
        device is not None and getattr(device, "disabled_by", None) is not None
    )


def disabled_static_setting_names(snapshot, rows, devices, entry_id):
    """Suspend only optional static leaves with positive native disable evidence."""
    if snapshot.profile is None or snapshot.controller is None:
        return frozenset()
    registry_states = {}
    for row in rows:
        if row.config_entry_id == entry_id and row.platform == DOMAIN:
            registry_states.setdefault(row.unique_id, []).append(
                native_monitoring_disabled(row, devices)
            )
    disabled = {uid for uid, states in registry_states.items() if all(states)}
    if not disabled:
        return frozenset()
    by_name = {}
    for uid, cap in snapshot.known_settings.items():
        by_name.setdefault(cap.setting.name, []).append((uid, cap))
    result = set()
    for name, entries in by_name.items():
        if not all(
            uid in disabled
            and cap.setting.save
            and not is_operating_control(cap.setting)
            and cap.setting.weekly_slot is None
            and cap.setting.owner_relay is None
            and not cap.setting.timer_reference
            and not any(cap.setting.actor_references())
            and not any(cap.setting.weekly_references())
            and not any(cap.setting.function_selections())
            and not cap.setting.requested_conditions
            and not cap.assignment_observations
            for uid, cap in entries
        ):
            continue
        dependents, _, owners = snapshot.affected_configuration(name)
        if not dependents and not owners:
            result.add(name)
    return frozenset(result)


def disabled_temperature_routes(rows, devices, entry_id, serial, candidates, groups):
    """Suppress optional reads only for positively disabled native projections.

    A route may have both historical and scoped registry IDs, and a proven
    module input may have multiple packet routes. One enabled alias is enough
    to retain monitoring. Missing or foreign registry evidence is not disable.
    """
    projections = {}
    for row in rows:
        if (
            row.config_entry_id != entry_id
            or row.platform != DOMAIN
            or not row.entity_id.startswith("sensor.")
        ):
            continue
        key = row.unique_id.removeprefix(f"{serial}_")
        projections.setdefault(key, []).append(native_monitoring_disabled(row, devices))
    suppressed = set()
    for key in candidates:
        states = [
            disabled
            for route in groups.get(key, (key,))
            for disabled in projections.get(route, ())
        ]
        if states and all(states):
            suppressed.add(key)
    return suppressed


def packet_observation_order(previous, current):
    """Compare only known packet times on the same verified gateway route."""
    old = getattr(previous, "packet_at", None) or getattr(
        previous, "http_packet_at", None
    )
    new = getattr(current, "packet_at", None)
    if old is None or new is None:
        return None
    return (new > old) - (new < old)


def current_telemetry(previous, current, *, clock_candidates=None, rebased=None):
    """Reject stale packets; recover an advancing lower gateway packet epoch.

    A lower packet alone is insufficient: require two consecutive advancing
    packet and gateway snapshot times in the lower epoch. This establishes
    progress in the returned stream, not proof of physical capture time.
    """
    valid = {}
    next_candidates = {}
    for key, endpoint in current.items():
        if key in previous:
            prior = previous[key][0]
            if (
                prior.product_details["serial"] == endpoint.product_details["serial"]
                and prior.bus_src == endpoint.bus_src
                and prior.bus_dest == endpoint.bus_dest
            ):
                order = packet_observation_order(prior, endpoint)
                if order == -1:
                    # A single delayed packet must not replace newer evidence.
                    # Recover only after the next poll advances the lower epoch.
                    if clock_candidates is None or rebased is None:
                        continue
                    if measurement_value(endpoint, prior.unit) is None:
                        continue
                    stamp = endpoint.packet_at
                    snapshot = getattr(endpoint, "snapshot_at", None)
                    watermark = prior.packet_at or getattr(
                        prior, "http_packet_at", None
                    )
                    if snapshot is None or not stamp <= snapshot < watermark:
                        # Delayed packet in a current snapshot, or no usable
                        # gateway-clock evidence: never infer a reset.
                        continue
                    candidate = clock_candidates.get(key)
                    if (
                        candidate is not None
                        and candidate[0] < stamp
                        and candidate[1] < snapshot
                    ):
                        rebased.add(key)
                    else:
                        next_candidates[key] = (stamp, snapshot)
                        continue
                elif order == 0:
                    mapping = getattr(prior, "parameter_mapping", None)
                    # A verified VBus observation and an HTTP packet can
                    # differ at the same HTTP watermark. Retain the exact
                    # reported route for identity; it is not a renewed value.
                    if (
                        not mapping
                        and measurement_value(endpoint, prior.unit) != prior.value
                    ):
                        continue
        valid[key] = endpoint
    if clock_candidates is not None:
        clock_candidates.clear()
        clock_candidates.update(next_candidates)
    return valid


def stale_packet_keys(
    previous, current, received_at, *, verified_interval=0, maximum_age_seconds=0
):
    """Detect cached gateway packets, not the age of physical measurements.

    The gateway snapshot and packet timestamps share one clock. A repeated
    packet may also be timed from its original local receipt. Do not compare
    the gateway clock directly with Home Assistant's wall clock.
    """
    # An explicit measurement age is distinct from the polling preference.
    # The action path independently uses the original verified source bound.
    maximum_age = timedelta(
        seconds=maximum_age_seconds or max(2 * MIN_SCAN_INTERVAL, verified_interval)
    )
    stale = set()
    for key, endpoint in current.items():
        packet = getattr(endpoint, "packet_at", None)
        snapshot = getattr(endpoint, "snapshot_at", None)
        if packet is None:
            continue
        if snapshot is not None and snapshot - packet > maximum_age:
            stale.add(key)
            continue
        prior = previous.get(key)
        if (
            prior
            and prior[0].product_details["serial"] == endpoint.product_details["serial"]
            and prior[0].bus_src == endpoint.bus_src
            and prior[0].bus_dest == endpoint.bus_dest
            and packet_observation_order(prior[0], endpoint) == 0
            and (
                received_at - prior[1] > maximum_age
                or getattr(prior[0], "parameter_mapping", None)
            )
        ):
            # A newer passive receipt never renews the independent HTTP packet.
            stale.add(key)
    return stale


def http_renewal_evidence(previous, current, packet_times, excluded, *, owner=None):
    """Compare sampled packet timestamps, once per physical source route."""
    observations = {}
    for key, endpoint in current.items():
        if key in excluded or key not in previous or key not in packet_times:
            continue
        identity = http_field_identity(key, endpoint)
        if (
            identity is None
            or identity[1][2] == 0x0200
            or (owner is not None and identity[0] != owner)
        ):
            continue
        old, old_snapshot = previous[key]
        new, snapshot = packet_times[key]
        if (
            old is None
            or new is None
            or snapshot is None
            or old_snapshot is None
            or snapshot <= old_snapshot
            or new < old
            or old > old_snapshot
            or new > snapshot
        ):
            continue
        route = identity[0], identity[1][:3]
        sample = (new - old).total_seconds(), (snapshot - new).total_seconds()
        if route in observations and observations[route] != sample:
            # Conflicting field timestamps cannot establish packet renewal.
            observations[route] = None
        else:
            observations[route] = sample
    observed = [sample[0] for sample in observations.values() if sample is not None]
    renewed = [value for value in observed if value > 0]
    return {
        "compared_packets": len(observed),
        "renewed_packets": len(renewed),
        "minimum_advance_seconds": min(renewed, default=None),
        "maximum_advance_seconds": max(renewed, default=None),
        # Age and renewal are independent evidence. Expose protocol routes
        # only; never export the gateway serial or a private device label.
        "routes": [
            {
                "channel": f"{device.channel:02X}",
                "source_address": f"{device.address:04X}",
                "destination": f"{destination:04X}",
                "protocol": f"{protocol:02X}",
                "command": f"{command:04X}",
                "advance_seconds": sample[0] if sample is not None else None,
                "packet_age_seconds": sample[1] if sample is not None else None,
                "status": (
                    "conflicting_timestamps"
                    if sample is None
                    else "renewed"
                    if sample[0] > 0
                    else "not_renewed"
                ),
            }
            for (
                device,
                (destination, protocol, command),
            ), sample in observations.items()
        ],
    }


def http_recovery_reason(current, expected_controller=None):
    """Distinguish a missing commissioned owner from old packet evidence."""
    if not current:
        return "empty_snapshot"
    if (
        expected_controller is not None
        and find_profile(device_inventory(current))[1] is None
    ):
        # An HTTP response can succeed while the commissioned controller
        # source is missing or ambiguous. Do not treat unknown generic
        # installations or absent optional module routes as an outage.
        return "controller_identity_unconfirmed"
    return None


def reconcile_telemetry(
    previous, current, serial, observed_at, *, rebased=(), stale=()
):
    """Keep prior observations only within the same verified gateway identity.

    This is historical evidence, not a replacement for the live HTTP snapshot.
    A newly received cached packet can be retained with its actual receipt
    time. Repeated, rejected or missing packets never renew an observation.
    Fresh write authority is evaluated separately.
    """
    observations = {
        key: observation
        for key, observation in previous.items()
        if observation[0].product_details["serial"] == serial
    }
    for key, endpoint in current.items():
        if endpoint.product_details["serial"] != serial:
            continue
        prior = observations.get(key)
        if prior and (
            prior[0].bus_src != endpoint.bus_src
            or prior[0].bus_dest != endpoint.bus_dest
        ):
            continue
        # Cached HTTP packets do not establish that they are newer than a
        # verified VBus read. Retain the last value and its real provenance.
        if prior and key in stale and getattr(prior[0], "parameter_mapping", None):
            continue
        unit = prior[0].unit if prior else endpoint.unit
        value = measurement_value(endpoint, unit)
        if (
            prior
            and key not in rebased
            and packet_observation_order(prior[0], endpoint) in (-1, 0)
        ):
            # A repeated packet is not a new observation, even when HTTP
            # successfully returned it again.
            continue
        if value is not None:
            observations[key] = (
                endpoint._replace(value=value, unit=unit),
                observed_at,
            )
    return observations


def passive_route_index(data, serial, excluded):
    """Index the current exact routes for one comparison, not a second store."""
    index = {}
    for key, endpoint in data.items():
        identity = http_field_identity(key, endpoint)
        if identity is None or key in excluded:
            continue
        device, (destination, protocol, command, field_id) = identity
        if device.serial != serial:
            continue
        route = (device.channel, device.address, destination, protocol, command)
        fields = index.setdefault(route, {})
        fields.setdefault(field_id, []).append((key, endpoint))
    return index


class DeltasolTelemetryCoordinator(DataUpdateCoordinator):
    """Own canonical telemetry, source reconciliation and publication."""

    data: dict[str, DeltasolEndpoint]

    def __init__(self, hass: HomeAssistant, config: DeltasolConfigEntry) -> None:
        """Initialize coordinator."""
        self.hass = hass
        self.entry_id = config.entry_id
        self.http_packet_freshness_seconds = timing_option(
            config.options, CONF_HTTP_PACKET_FRESHNESS
        )
        self.operational_minimum_seconds = timing_option(
            config.options, CONF_VBUS_OPERATIONAL_MINIMUM
        )
        self.static_refresh_interval = timedelta(
            seconds=timing_option(config.options, CONF_STATIC_REFRESH)
        )
        self.structural_refresh_interval = timedelta(
            seconds=timing_option(config.options, CONF_STRUCTURAL_REFRESH)
        )
        self._inventory_source = None
        self._inventory = {}
        self._module_groups_data = None
        self._module_groups_observations = None
        self._equivalent_groups = {}
        self._equivalent_identity_groups = {}
        self._equivalent_routes = {}
        self._equivalent_history_routes = {}
        self._capability_identities = {}
        self._module_route_presence = {}
        self._projection_success = None
        self._projection_fallback = frozenset()
        self._projection_stale = frozenset()
        self._projection_structure = None
        self._structure_revision = 0
        self._history_groups = {}
        self.telemetry_observations = {}
        self.source_routes = {}
        self._passive_catalog = None
        self._passive_catalog_status = "not_started"
        self._passive_catalog_attempts = 0
        self._passive_catalog_retry_at = 0
        self._passive_connection_task = None
        self._passive_receipts = {}
        self._passive_expiry_handle = None
        self._passive_notification_lock = Lock()
        self._passive_notification_pending = False
        self._passive_publish_handle = None
        self.passive_observation = {"status": "not_started"}
        # Live alternative-route authority is never restored from checkpoint.
        self.fallback_keys = set()
        self.stale_http_keys = set()
        self.unobserved_module_keys = set()
        self.http_recovery_reason = None
        self.http_revision = 0
        self.http_packet_times = {}
        self.http_poll_evidence = None
        self.http_statistics = {
            "successful_polls": 0,
            "failed_polls": 0,
            "last_spacing_seconds": None,
            "last_duration_seconds": None,
            "maximum_duration_seconds": None,
            "total_duration_seconds": 0.0,
            "last_success_at": None,
            "last_error": None,
            "renewal_evidence": None,
            "comparable_poll_windows": 0,
        }
        self._http_started = None
        self._normal_http_interval = None
        self.http_timing = HttpTiming(
            minimum_interval=max(
                config.options.get(
                    CONF_SCAN_INTERVAL,
                    config.data.get(CONF_SCAN_INTERVAL, DEFAULT_HTTP_MINIMUM_INTERVAL),
                ),
                0,
            ),
            periodic=config.options.get(CONF_VBUS_PERFORMANCE, True),
            recurrence=timedelta(
                days=timing_option(config.options, CONF_PERFORMANCE_DAYS)
            ),
        )
        self.http_startup_trial = False
        self._http_runtime = None
        # Ephemeral evidence only; never restore a pending lower clock epoch.
        self.packet_clock_candidates = {}
        self.api = DeltasolApi(
            host=config.data.get(CONF_HOST),
            port=config.data.get(CONF_PORT),
            username=config.data.get(CONF_USERNAME),
            password=config.data.get(CONF_PASSWORD),
            api_key=config.data.get(CONF_API_KEY),
            vbus_password=config.options.get(CONF_VBUS_PASSWORD),
            keep_connected=config.options.get(CONF_KEEP_CONNECTED, True),
            maximum_load=config.options.get(CONF_VBUS_MAX_LOAD, 0),
        )
        super().__init__(
            hass,
            _LOGGER,
            name="deltasol_sensor",
            update_method=self.async_update_data,
            # Polling interval. Will only be polled if there are subscribers.
            update_interval=timedelta(seconds=self.http_timing.fallback_interval),
        )

    def http_timing_evidence(self, data):
        """Use only the currently verified gateway and independently timed sources."""
        product = self.api.product_details
        if not product or not product.get("serial"):
            return None, 0, None
        routes = set()
        ages = []
        for key, endpoint in data.items():
            if key in self.unobserved_module_keys:
                continue
            identity = http_field_identity(key, endpoint)
            packet, snapshot = self.http_packet_times.get(key, (None, None))
            if (
                identity is None
                or identity[1][2] == 0x0200
                or packet is None
                or snapshot is None
                or snapshot < packet
            ):
                continue
            routes.add(repr((identity[0], identity[1][:3])))
            ages.append((snapshot - packet).total_seconds())
        if not routes:
            return None, 0, None
        context = hashlib.sha256(
            repr(
                (
                    tuple(
                        product.get(key)
                        for key in ("serial", "product", "version", "build")
                    ),
                    sorted(routes),
                )
            ).encode()
        ).hexdigest()
        return context, len(routes), max(ages)

    def _apply_http_timing(self, context):
        interval = timedelta(seconds=self.http_timing.interval(context))
        if self.http_recovery_reason:
            self._normal_http_interval = interval
        else:
            self.update_interval = interval

    def _http_timing_allowed(self):
        """HTTP measurement admission depends only on its own lifecycle."""
        runtime = self._http_runtime
        return runtime is not None and not runtime.closing

    def prepare_http_timing(self, runtime):
        """Prepare a bounded startup trial on the existing native poller."""
        self._http_runtime = runtime
        timing = self.http_timing
        now = datetime.now(UTC)
        if not self.last_update_success:
            timing.status = "deferred"
            return
        context, count, _ = self.http_timing_evidence(self.data or {})
        if timing.recovery_at is not None and now < timing.recovery_at:
            self._apply_http_timing(context)
            return
        if not self._http_timing_allowed() or self.http_recovery_reason:
            timing.status = "deferred"
        else:
            self.http_startup_trial = timing.start(
                context,
                count,
                now,
                duration=self.http_statistics["last_duration_seconds"],
                revalidate=not timing.requested,
            )
            self._bound_http_startup(now)
        self._apply_http_timing(context)

    def _bound_http_startup(self, now):
        """Retain the existing startup budget without a separate refresh loop."""
        if self.http_startup_trial:
            timing = self.http_timing
            if timing.active and not timing.budget_available(
                now, include_next=True, startup=True
            ):
                timing.finish(now, "startup_budget_exhausted")
            self.http_startup_trial = timing.active

    async def async_request_communication_recalibration(self):
        """Queue both protocols independently on their existing owners."""
        runtime = self._http_runtime
        if runtime is None or runtime.closing:
            raise HomeAssistantError("Communication owner is unavailable")
        self.http_timing.request()
        if runtime.vbus_coordinator and not getattr(runtime, "command_only", False):
            runtime.performance_test.request_recalibration()
            # The existing VBus coordinator owns restoration and its read
            # workload. Queue its refresh without making the independent HTTP
            # action wait for inventory or cancel that work on service timeout.
            self.hass.async_create_task(
                runtime.vbus_coordinator.async_request_refresh()
            )
        await self.async_request_refresh()

    def _observe_http_timing(self, data):
        """Retune on existing HTTP polls; no additional periodic task."""
        if self._http_runtime is None:
            return
        # HTTP cadence is independent of the last verified mutation.
        timing = self.http_timing
        now = datetime.now(UTC)
        context, count, age = self.http_timing_evidence(data or {})
        stats = self.http_statistics
        evidence = stats["renewal_evidence"]
        spacing = stats["last_spacing_seconds"]
        duration = stats["last_duration_seconds"]
        if timing.active:
            if not self._http_timing_allowed() or self.http_recovery_reason:
                timing.finish(now, "source_recovery", startup=self.http_startup_trial)
                if self.http_startup_trial:
                    # Required startup verification is not a periodic preference.
                    timing.request()
                    timing.status = "deferred"
            else:
                timing.observe(context, count, evidence, spacing, duration, age, now)
            self._bound_http_startup(now)
            self._apply_http_timing(context)
            return
        startup = self.http_startup_trial or timing.status == "deferred"
        if timing.check_health(context, count, evidence, spacing, duration, age, now):
            if timing.status in ("renewal_degraded", "no_supported_interval"):
                stats["last_timing_rejection"] = {
                    **timing.last_result,
                    "poll": self.http_poll_evidence,
                }
            self._apply_http_timing(context)
        if (
            self._http_timing_allowed()
            and not self.http_recovery_reason
            and timing.due(now)
        ):
            # A healthy untimed source is a completed insufficient-evidence
            # attempt, not an indefinitely queued request.
            started = timing.start(
                context,
                count,
                now,
                duration=duration,
                revalidate=startup and not timing.requested,
            )
            self.http_startup_trial = startup and started
            self._bound_http_startup(now)
            self._apply_http_timing(context)
        elif startup:
            self.http_startup_trial = False
            if timing.status == "queued":
                timing.status = "deferred"

    def _stop_http_timing_on_failure(self):
        timing = self.http_timing
        changed = timing.observe_failure(
            datetime.now(UTC), startup=self.http_startup_trial
        )
        if self.http_startup_trial:
            self.http_startup_trial = False
            if changed and timing.recovery_at is None:
                timing.request()
                timing.status = "deferred"
        if changed:
            self._apply_http_timing(timing.context)

    def _update_http_cadence(self, reason):
        """Use the existing poller at its safe minimum during source loss."""
        self.http_recovery_reason = reason
        if reason:
            if self._normal_http_interval is None:
                self._normal_http_interval = self.update_interval
            self.update_interval = timedelta(seconds=MIN_SCAN_INTERVAL)
        elif self._normal_http_interval is not None:
            self.update_interval = self._normal_http_interval
            self._normal_http_interval = None

    def http_freshness_limits(self, current):
        """Resolve the configured measurement age and independent action bound."""
        context, count, _ = self.http_timing_evidence(current)
        profile = self.http_timing.latest
        verified_interval = (
            profile["interval_seconds"]
            if profile
            and profile["context"] == context
            and profile["route_count"] == count
            else 0
        )
        action_limit = max(2 * MIN_SCAN_INTERVAL, verified_interval)
        configured = getattr(self, "http_packet_freshness_seconds", 0)
        return configured or action_limit, action_limit

    def _stale_packet_keys(self, previous, current, received_at, *, action=False):
        measurement_limit, action_limit = self.http_freshness_limits(current)
        return stale_packet_keys(
            previous,
            current,
            received_at,
            maximum_age_seconds=(
                min(measurement_limit, action_limit) if action else measurement_limit
            ),
        )

    @property
    def action_telemetry(self):
        """Use current packet evidence for renewal monitoring, not identity."""
        if not self.last_update_success:
            return {}
        live = self.data or {}
        stale = self.stale_http_keys | self._stale_packet_keys(
            self.telemetry_observations, live, datetime.now(UTC), action=True
        )
        return {
            key: endpoint
            for key, endpoint in live.items()
            if key not in stale and key not in self.unobserved_module_keys
        }

    def _has_current_module_presence(self, capability):
        """Require direct module evidence, independent of measurement renewal."""
        device = capability.device
        if device in device_inventory(self.action_telemetry):
            return True
        # The existing KM2 reader can independently establish direct presence
        # when the bulk gateway packet is cached. It never replaces a missing
        # or conflicting current HTTP identity, or authorizes a write itself.
        api = getattr(self, "api", None)
        if (
            api is None
            or not api.dedicated_passive_stream
            or device.channel != 0
            or (api.product_details or {}).get("serial") != device.serial
            or find_device(self.observed_inventory, device.address) != device
        ):
            return False
        routes = set()
        for key in self.observed_inventory[device]:
            endpoint = self.data[key]
            identity = http_field_identity(key, endpoint)
            if identity is not None and identity[0] == device:
                destination, protocol, command, _field = identity[1]
                if protocol == 0x10 and command == 0x0100:
                    routes.add((destination, command))
        if not routes:
            return False
        snapshot = api.passive_broadcast_snapshot()
        if snapshot is None:
            return False
        _, _, packets, _ = snapshot
        now = monotonic()
        return any(
            packet.source == device.address
            and (packet.destination, packet.command) in routes
            and received is not None
            and 0 <= now - received < 2 * MIN_SCAN_INTERVAL
            for packet, received, _ in packets
        )

    def action_binding(self, capability):
        """Stable identity for the existing live VBus contract check."""
        if not self.last_update_success:
            return None
        if getattr(
            capability, "registration_source", None
        ) == "activation_and_observed_module" and not self._has_current_module_presence(
            capability
        ):
            return None
        return identity_telemetry(
            self.data,
            self.telemetry_observations,
            capability,
            inventory=self.observed_inventory,
        )

    def has_action_identity(self, capability, data=None):
        """Identity admission is separate from fresh packet renewal evidence."""
        if data is not None:
            return identity_telemetry(data, {}, capability) is not None
        if not self.last_update_success:
            return False
        # The activation-only exception has time-dependent packet evidence.
        # Neither it nor the independent write preflight uses this projection.
        if (
            getattr(capability, "registration_source", None)
            == "activation_and_observed_module"
        ):
            return self.action_binding(capability) is not None
        inventory = self.observed_inventory
        observations = self.telemetry_observations
        projection = getattr(self, "_identity_projection", None)
        if (
            projection is None
            or projection[0] is not inventory
            or projection[1] is not observations
        ):
            projection = self._identity_projection = (inventory, observations, {})
        key = (capability.controller, capability.device)
        if key not in projection[2]:
            projection[2][key] = self.action_binding(capability) is not None
        return projection[2][key]

    def post_write_packet_baseline(self, capability):
        """Keep only timed packets belonging to the actual mutation owner."""
        baseline = {}
        for key, endpoint in (self.data or {}).items():
            identity = http_field_identity(key, endpoint)
            packet, snapshot = self.http_packet_times.get(
                key, (endpoint.packet_at, endpoint.snapshot_at)
            )
            if (
                identity is not None
                and identity[0] in (capability.controller, capability.device)
                and identity[1][2] != 0x0200
                and key not in self.unobserved_module_keys
                and packet is not None
                and snapshot is not None
                and packet <= snapshot
            ):
                baseline.setdefault(identity[0], {})[key] = (packet, snapshot)
        return baseline

    def post_write_renewed(
        self, capability, baseline, released_at, *, controller_only=False
    ):
        """A new HTTP response is not itself proof of a renewed packet."""
        live = self.action_telemetry
        poll = self.http_poll_evidence
        if not poll or datetime.fromisoformat(poll["started_at"]) < released_at:
            return False
        if controller_only:
            if (
                not baseline.get(capability.controller)
                or find_profile(device_inventory(live))[1] != capability.controller
            ):
                return False
        elif not self.has_action_identity(capability, live):
            return False
        for device, previous in baseline.items():
            if controller_only and device != capability.controller:
                continue
            # The baseline contains only positively identified, timed inbound
            # fields. Compare the full packet cohort, not one packet per device.
            # Several fields or the alternative protocol-10 key spelling are
            # still one route; missing/invalid routes cannot disappear from
            # the denominator when action_telemetry excludes stale packets.
            expected = {
                (route[1], route[3], route[4])
                for key in previous
                if (route := http_packet_field(key)) is not None
            }
            evidence = http_renewal_evidence(
                previous,
                live,
                self.http_packet_times,
                self.unobserved_module_keys,
                owner=device,
            )
            if not expected or evidence["renewed_packets"] != len(expected):
                return False
        return True

    async def async_action_telemetry(self, capability, *, refresh=False):
        """Revalidate the independent source only when registration depends on it."""
        if refresh or (
            self.last_update_success
            and getattr(capability, "registration_source", None)
            == "activation_and_observed_module"
        ):
            await self.async_refresh()
        binding = self.action_binding(capability)
        if binding is None:
            raise HomeAssistantError("Controller telemetry is unavailable")
        return binding

    async def async_passive_catalog(self):
        """Acquire the pinned packet specification off the HA event loop."""
        path = self.hass.config.path("deltasol", "vbus_specification.vsf")
        return await self.hass.async_add_executor_job(
            lambda: load_packet_catalog(path, acquire=True)
        )

    def _gateway_probe_allowed(self):
        """Optional capability evidence must not compete with recovery/calibration."""
        if (
            not self._http_timing_allowed()
            or not self.api.gateway_discovery_pending
            or self.http_timing.active
            or self.http_recovery_reason
        ):
            return False
        runtime = self._http_runtime
        relay = runtime.vbus_coordinator
        return not (
            runtime.performance_test.active
            or (relay and (relay._post_write is not None or relay._control_recovery))
        )

    def schedule_passive_connection(self, *, gateway_probe=False):
        """Reuse one existing background task, never another poller."""
        task = self._passive_connection_task
        if not self._http_timing_allowed() or (task is not None and not task.done()):
            return
        passive = self.api.dedicated_passive_stream or (
            task is not None and self.api.supports_parameter_access
        )
        probe = gateway_probe and self._gateway_probe_allowed()
        if not passive and not probe:
            return
        if passive:
            performance = self._http_runtime.performance_test
            retain = (
                self.api.parameter_timing().get("connection_retention")
                == "until_fault_or_unload"
            )
            if performance.keep_connected != retain:
                if performance.active:
                    performance.finish("context_changed", datetime.now(UTC))
                performance.keep_connected = retain
                self.api.configure_parameter_timing(None)

        async def maintain():
            if passive:
                await run_parameter_job(
                    self.hass,
                    self.api.refresh_passive_connection,
                    self.notify_passive_activity,
                )
                # Buffered frames may have arrived before the socket was attached.
                self.notify_passive_activity()
            # A pending action or calibration may have started while connecting.
            if probe and self._gateway_probe_allowed():
                await self.hass.async_add_executor_job(
                    self.api.discover_gateway_capabilities
                )

        self._passive_connection_task = self.hass.async_create_task(maintain())

    def schedule_passive_catalog(self):
        """Reuse the entry's bootstrap task on successful HTTP recovery."""
        if (
            not self._http_timing_allowed()
            or not self.api.product
            or not self.api.supports_parameter_access
            or self._passive_catalog is not None
            or self._passive_catalog_status == "rejected"
            or self._passive_catalog_attempts >= 3
            or monotonic() < self._passive_catalog_retry_at
        ):
            return
        runtime = self._http_runtime
        task = runtime.passive_catalog_task
        if task is not None and not task.done():
            return
        entry = self.hass.config_entries.async_get_entry(self.entry_id)
        if entry is not None:
            runtime.passive_catalog_task = entry.async_create_background_task(
                self.hass,
                self.async_prepare_passive_observation(),
                "deltasol_discovery_bootstrap",
            )

    async def async_prepare_passive_observation(self):
        """Acquire the pinned VSF independently of the observer and active owner."""
        if not self._http_timing_allowed():
            return
        self._passive_catalog_attempts += 1
        self._passive_catalog_status = "loading"
        self.passive_observation["catalogue_status"] = self._passive_catalog_status
        try:
            catalog = await self.async_passive_catalog()
        except (CatalogMissing, CatalogUnavailable):
            self._passive_catalog_status = "unavailable"
            self._passive_catalog_retry_at = (
                monotonic()
                + DISCOVERY_START_RETRY_SECONDS * self._passive_catalog_attempts
            )
        except CatalogError:
            self._passive_catalog_status = "rejected"
        else:
            if not self._http_timing_allowed():
                return
            self._passive_catalog = catalog
            self._passive_catalog_status = "verified"
        if not self._http_timing_allowed():
            return
        self.passive_observation["catalogue_status"] = self._passive_catalog_status
        self.passive_observation["catalogue_available"] = (
            self._passive_catalog is not None
        )
        self.async_update_listeners()
        if self.api.dedicated_passive_stream:
            self.notify_passive_activity()

    def notify_passive_activity(self):
        """Reader-thread wakeup only; coalesce bursts before entering HA's loop."""
        with self._passive_notification_lock:
            if self._passive_notification_pending:
                return
            self._passive_notification_pending = True
        try:
            self.hass.loop.call_soon_threadsafe(self._schedule_passive_publication)
        except RuntimeError:
            # The HA loop may already be closed during transport teardown.
            self._release_passive_notification()

    def _release_passive_notification(self):
        with self._passive_notification_lock:
            self._passive_notification_pending = False

    @callback
    def _schedule_passive_publication(self):
        if not self._http_timing_allowed():
            self._release_passive_notification()
            return
        self._passive_publish_handle = self.hass.loop.call_later(
            1, self._publish_passive_activity
        )

    @callback
    def _publish_passive_activity(self):
        """Use the same canonical selector as a completed HTTP refresh."""
        self._passive_publish_handle = None
        # Release before taking the snapshot: arrivals during the comparison
        # can schedule the next turn without losing the latest reader evidence.
        self._release_passive_notification()
        if not self._http_timing_allowed() or not self.last_update_success:
            return

        # A pending HTTP request does not invalidate its last committed
        # exact identity. Publish the independent receive-only stream against
        # that snapshot; the HTTP commit is synchronous on the same event loop.
        def topology_signature():
            observation = self.passive_observation
            return (
                observation.get("status"),
                observation.get("source"),
                observation.get("catalogue_status"),
                frozenset(
                    (
                        row["channel"],
                        row["source_address"],
                        row["destination_address"],
                        row["protocol"],
                        row["command"],
                        row["device_match"],
                        row["device_label"],
                    )
                    for row in observation.get("topology", ())
                ),
            )

        previous = self.telemetry_observations
        selected = frozenset(self.passive_keys)
        topology = topology_signature()
        self.compare_passive_broadcasts(self.data or {})
        if (
            self.telemetry_observations is not previous
            or selected != self.passive_keys
            or topology != topology_signature()
        ):
            self.async_update_listeners()

    def stop_passive_publication(self):
        """Cancel local callbacks before transport shutdown."""
        if self._passive_publish_handle is not None:
            self._passive_publish_handle.cancel()
            self._passive_publish_handle = None
        self._release_passive_notification()
        self.clear_passive_selection()

    @property
    def passive_keys(self):
        """Runtime selection only, never restored from checkpoint."""
        return self._passive_receipts.keys()

    @property
    def alternative_keys(self):
        return self.fallback_keys | self.passive_keys

    def clear_passive_selection(self):
        """Withdraw live broadcast selection while retaining actual history."""
        if self._passive_expiry_handle is not None:
            self._passive_expiry_handle.cancel()
            self._passive_expiry_handle = None
        self._passive_receipts.clear()
        if "selected_sensor_fields" in self.passive_observation:
            self.passive_observation.update(
                selected_sensor_fields=0, live_authority=False
            )

    def _schedule_passive_expiry(self):
        if self._passive_expiry_handle is not None:
            self._passive_expiry_handle.cancel()
            self._passive_expiry_handle = None
        if self._passive_receipts:
            deadline = min(at for at, _ in self._passive_receipts.values())
            delay = max(0, deadline + 2 * MIN_SCAN_INTERVAL - monotonic())
            self._passive_expiry_handle = self.hass.loop.call_later(
                delay, self.expire_passive_selection
            )

    def expire_passive_selection(self):
        """Local authority expiry, not a network poll."""
        self._passive_expiry_handle = None
        now = monotonic()
        expired = {
            key
            for key, (at, _) in self._passive_receipts.items()
            if now - at >= 2 * MIN_SCAN_INTERVAL
        }
        for key in expired:
            self._passive_receipts.pop(key)
        self.passive_observation.update(
            selected_sensor_fields=len(self._passive_receipts),
            live_authority=bool(self._passive_receipts),
        )
        self._schedule_passive_expiry()
        if expired and self._http_timing_allowed():
            self.async_update_listeners()

    def select_passive_observations(self, data, candidates, now):
        """Use directly bound recent sensor broadcasts, not action evidence."""
        if not self.api.dedicated_passive_stream or not self._http_timing_allowed():
            self.clear_passive_selection()
            return 0
        profile, controller = find_profile(device_inventory(data))
        if not profile or not controller or not profile.telemetry_binding:
            self.clear_passive_selection()
            return 0
        observations = dict(self.telemetry_observations)
        selected = {}
        changed = False
        for key, (candidate, at) in candidates.items():
            endpoint = data.get(key)
            age = now - at
            if (
                endpoint is None
                or not 0 <= age < 2 * MIN_SCAN_INTERVAL
                or key in self.unobserved_module_keys
                or not profile.telemetry_binding(key, endpoint, controller)
                or http_field_identity(key, endpoint)
                != http_field_identity(key, candidate)
            ):
                continue
            mapping = f"broadcast/{key}"
            prior = observations.get(key)
            earlier = self._passive_receipts.get(key)
            cached_http = (
                prior is not None
                and key in self.stale_http_keys
                and not getattr(prior[0], "parameter_mapping", None)
            )
            if earlier is not None and at <= earlier[0]:
                if (
                    at == earlier[0]
                    and prior is not None
                    and prior[0].parameter_mapping == mapping
                    and prior[1] == earlier[1]
                ):
                    selected[key] = earlier
                    continue
                if at < earlier[0] or not cached_http:
                    continue
            stamp = datetime.now(UTC) - timedelta(seconds=age)
            if prior is not None and stamp <= prior[1] and not cached_http:
                # A later HTTP receipt is not a later measurement when the
                # exact packet is cached. Prefer a qualified recent wire
                # observation in that case, never overwrite newer VBus data.
                continue
            observations[key] = (
                candidate._replace(parameter_mapping=mapping),
                stamp,
            )
            selected[key] = (at, stamp)
            changed = True
        self._passive_receipts = selected
        self.fallback_keys.difference_update(selected)
        if changed:
            self.telemetry_observations = observations
        self._schedule_passive_expiry()
        return len(selected)

    def compare_passive_broadcasts(self, data):
        """Compare ingress and select exact recent sensor routes, never writes."""
        if not self.api.supports_parameter_access:
            self.clear_passive_selection()
            return
        snapshot = self.api.passive_broadcast_snapshot()
        serial = (self.api.product_details or {}).get("serial")
        if snapshot is None or not serial:
            self.clear_passive_selection()
            if (
                self._passive_catalog is not None
                or "topology" in self.passive_observation
            ):
                self.passive_observation = {
                    "status": "stream_unavailable",
                    "catalogue_status": self._passive_catalog_status,
                    "catalogue_available": self._passive_catalog is not None,
                }
            return
        count, evictions, packets, other_routes = snapshot
        reader_source = (
            "dedicated_passive_socket"
            if self.api.dedicated_passive_stream
            else "shared_active_socket"
        )
        receipt_times = [at for _, at, _ in packets if at is not None]
        receipt_times.extend(at for _, _, _, _, at in other_routes)
        latest_receipt = max(receipt_times, default=None)
        previous = self.passive_observation
        previous_receipt = (
            previous.get("last_wire_receipt_monotonic")
            if previous.get("source") == reader_source
            else None
        )
        receipt_renewal = (
            "not_observed"
            if latest_receipt is None
            else "first_observation"
            if previous_receipt is None
            else "renewed"
            if latest_receipt > previous_receipt
            else "not_renewed"
        )
        topology = []
        latest_fields = {}
        routes = (
            passive_route_index(data, serial, self.unobserved_module_keys)
            if self._passive_catalog is not None
            else {}
        )
        now = monotonic()
        for packet, received_at, _sequence in packets:
            if received_at is None:
                continue
            match, label = (
                self._passive_catalog.device_name(packet.source, packet.destination)
                if self._passive_catalog is not None
                else ("catalog_unavailable", None)
            )
            # Project the existing bounded reader inventory. No second cache,
            # identity registration or assertion of installed hardware.
            topology.append(
                {
                    "channel": 0,
                    "source_address": f"0x{packet.source:04X}",
                    "destination_address": f"0x{packet.destination:04X}",
                    "protocol": "0x10",
                    "evidence": "decoded_packet",
                    "command": f"0x{packet.command:04X}",
                    "device_match": match,
                    "device_label": label,
                    "receipt_age_seconds": max(0, now - received_at),
                }
            )
            if self._passive_catalog is None:
                continue
            candidates = self.passive_packet_candidates(
                self._passive_catalog, packet, 0, serial, data=data, routes=routes
            )
            if not candidates:
                continue
            for key, candidate in candidates.items():
                prior = latest_fields.get(key)
                selectable = packet.destination == 0x0010 and packet.command == 0x0100
                if prior is None or received_at > prior[1]:
                    latest_fields[key] = (candidate, received_at, selectable)
                elif received_at == prior[1] and (
                    prior[0] is None
                    or prior[0].value != candidate.value
                    or prior[0].unit != candidate.unit
                    or prior[2] != selectable
                ):
                    # Equal-time contradictory evidence is not a newer
                    # measurement. A later positive receipt may resolve it.
                    latest_fields[key] = (None, received_at, False)
        for source, destination, protocol, command, received_at in other_routes:
            topology.append(
                {
                    "channel": 0,
                    "source_address": f"0x{source:04X}",
                    "destination_address": f"0x{destination:04X}",
                    "protocol": f"0x{protocol:02X}",
                    "command": f"0x{command:04X}",
                    "evidence": "recent_wire_trace",
                    "device_match": "semantic_mapping_unconfirmed",
                    "device_label": None,
                    "receipt_age_seconds": max(0, now - received_at),
                }
            )
        relevant = {
            key
            for key, endpoint in data.items()
            if key not in self.unobserved_module_keys
            and http_field_identity(key, endpoint) is not None
        }
        equal = set()
        different = set()
        ages = []
        wire_candidates = {}
        for key, (candidate, received_at, selectable) in latest_fields.items():
            if candidate is None:
                continue
            ages.append(max(0, now - received_at))
            if selectable:
                wire_candidates[key] = (candidate, received_at)
            current = measurement_value(data[key], candidate.unit)
            if current is not None:
                (equal if current == candidate.value else different).add(key)
        selected_count = self.select_passive_observations(data, wire_candidates, now)
        self.passive_observation = {
            "status": (
                "waiting_for_broadcast"
                if not topology
                else "observed_no_renewal"
                if receipt_renewal == "not_renewed"
                else "observing"
            ),
            "source": reader_source,
            # Receipt progression between comparisons, not sample freshness.
            "receipt_renewal": receipt_renewal,
            "last_wire_receipt_monotonic": latest_receipt,
            "newest_wire_receipt_seconds": (
                max(0, now - latest_receipt) if latest_receipt is not None else None
            ),
            "channel": 0,
            "channel_evidence": "default_data_mode",
            "observed_wire_protocols": sorted({row["protocol"] for row in topology}),
            "packet_count": count,
            "route_count": len(packets),
            "route_evictions": evictions,
            "topology": topology,
            "catalogue_status": self._passive_catalog_status,
            "catalogue_available": self._passive_catalog is not None,
            "matched_field_count": len(latest_fields),
            "ambiguous_field_count": sum(
                candidate is None for candidate, _, _ in latest_fields.values()
            ),
            "selectable_field_count": len(wire_candidates),
            "relevant_http_field_count": len(relevant),
            "equal_value_count": len(equal),
            "different_value_count": len(different),
            "oldest_matched_receipt_seconds": max(ages, default=None),
            "newest_matched_receipt_seconds": min(ages, default=None),
            "comparison": "not_time_synchronized",
            "selected_sensor_fields": selected_count,
            "live_authority": bool(selected_count),
            "command_authority": False,
        }

    def passive_packet_candidates(
        self, catalog, packet, channel, gateway_serial, *, data=None, routes=None
    ):
        """Bind decoded fields to existing exact routes for source parity.

        The caller supplies verified gateway/session identity and channel.
        These candidates are not live authority; no HTTP packet timestamp is
        invented and no existing sensor, history or action state is mutated.
        """
        if (
            (data is None and not self.last_update_success)
            or not self.api.product
            or gateway_serial != (self.api.product_details or {}).get("serial")
            or not gateway_serial
        ):
            return {}
        if routes is None:
            routes = passive_route_index(
                self.data or {} if data is None else data,
                gateway_serial,
                self.unobserved_module_keys,
            )
        matches = routes.get(
            (channel, packet.source, packet.destination, 0x10, packet.command), {}
        )
        if not matches:
            return {}
        candidates = {}
        for field, value in catalog.decode_fields(packet):
            bindings = matches.get(field.field_id, ())
            if len(bindings) != 1:
                continue
            key, endpoint = bindings[0]
            if field.unit_code is None or field.unit_text is None:
                continue
            typed = endpoint
            if endpoint.value is None:
                prior = getattr(self, "telemetry_observations", {}).get(key)
                if (
                    prior
                    and prior[0].unit == endpoint.unit
                    and http_field_identity(key, prior[0])
                    == http_field_identity(key, endpoint)
                ):
                    typed = prior[0]
            if field.type_id == 5:
                # The native specification uses seconds since 2001-01-01.
                if not isinstance(typed.value, datetime):
                    continue
                try:
                    value = datetime(2001, 1, 1, tzinfo=UTC) + timedelta(seconds=value)
                except (OverflowError, ValueError):
                    continue
            elif field.type_id not in (1, 3, 4) or type(typed.value) not in (
                int,
                float,
            ):
                continue
            candidate = endpoint._replace(
                value=value,
                unit=field.unit_text.strip(),
                packet_at=None,
                snapshot_at=None,
                parameter_mapping=None,
                http_packet_at=endpoint.packet_at or endpoint.http_packet_at,
            )
            value = measurement_value(candidate, endpoint.unit)
            if value is not None:
                candidates[key] = candidate._replace(value=value, unit=endpoint.unit)
        return candidates

    def restore_observations(self, historical):
        """Restore retained evidence without creating a second live source."""
        # The initial live fetch must not replace a compatible saved unit
        # or the last valid observation with an empty/incompatible field.
        current = self.telemetry_observations
        if current:
            stamp = next(iter(current.values()))[1]
            # The first HTTP fetch precedes loading the checkpoint. Bind
            # exact spelling aliases to saved keys before HA registers entities.
            live, routes = reconcile_http_routes(
                {key: endpoint for key, (endpoint, _) in historical.items()},
                self.data or {},
            )
            rebased = set()
            live = current_telemetry(
                historical,
                live,
                clock_candidates=self.packet_clock_candidates,
                rebased=rebased,
            )
            self.unobserved_module_keys = unobserved_module_routes(live)
            self.stale_http_keys = self._stale_packet_keys(historical, live, stamp)
            self._update_http_cadence(http_recovery_reason(live))
            self.data = live
            self.source_routes = {
                key: self.source_routes.get(route, route)
                for key, route in routes.items()
            }
            historical = reconcile_telemetry(
                historical,
                {
                    key: endpoint
                    for key, endpoint in live.items()
                    if key not in self.unobserved_module_keys
                },
                self.api.product_details["serial"],
                stamp,
                rebased=rebased,
                stale=self.stale_http_keys,
            )
        self.telemetry_observations = historical

    def rebind_registered_routes(self, aliases):
        """Retain the existing entity identity and invalidate its projections."""
        for key, alternate in aliases.items():
            # A usable observation is required to anchor subsequent route refresh.
            if key not in self.telemetry_observations:
                continue
            self.data[alternate] = self.data.pop(key)
            self.telemetry_observations[alternate] = self.telemetry_observations.pop(
                key
            )
            self.source_routes[alternate] = self.source_routes.pop(key, key)
            if key in self.stale_http_keys:
                self.stale_http_keys.remove(key)
                self.stale_http_keys.add(alternate)
            if key in self.packet_clock_candidates:
                self.packet_clock_candidates[alternate] = (
                    self.packet_clock_candidates.pop(key)
                )
        if aliases:
            self.clear_passive_selection()
            self._inventory_source = None
            self._module_groups_data = None

    def withdraw_parameter_fallbacks(self, keys=None):
        """Withdraw live active-read authority without erasing history."""
        obsolete = self.fallback_keys if keys is None else self.fallback_keys & keys
        if obsolete:
            self.fallback_keys.difference_update(obsolete)
            self.async_update_listeners()

    def publish_parameter_fallbacks(self, requested, decoded, identity, changeset):
        """Reconcile verified active-read results in the canonical observation owner."""
        self.fallback_keys.difference_update(requested)
        stamp = datetime.now(UTC)
        observations = dict(self.telemetry_observations)
        for key, (name, index, value, unit) in decoded.items():
            if key in getattr(self, "passive_keys", ()):
                continue
            prior = observations[key][0]
            value = measurement_value(
                prior._replace(value=value, unit=unit), prior.unit
            )
            if value is None:
                continue
            endpoint = prior._replace(
                value=value,
                packet_at=None,
                snapshot_at=None,
                parameter_mapping=(
                    f"{identity.address:04X}/{changeset & 0xFFFFFFFF:08X}/{name}/{index}"
                ),
                http_packet_at=prior.packet_at or prior.http_packet_at,
            )
            observations[key] = (endpoint, stamp)
            self.fallback_keys.add(key)
        self.telemetry_observations = observations
        self.async_update_listeners()

    @property
    def historical_data(self):
        """Project retained evidence, never present it as a live observation."""
        return {
            key: endpoint for key, (endpoint, _) in self.telemetry_observations.items()
        }

    @property
    def observed_inventory(self):
        """Derive identity once per published telemetry snapshot.

        Entity projections reuse the current canonical endpoint mapping;
        parameter commands still perform
        their independent live identity and contract checks.
        """
        if self._inventory_source is not self.data:
            self._inventory = device_inventory(self.data)
            self._inventory_source = self.data
        return self._inventory

    def _refresh_telemetry_projection(self):
        """Derive source selection and identities once per existing snapshot."""
        alternatives = getattr(self, "alternative_keys", self.fallback_keys)
        if (
            self._module_groups_data is self.data
            and self._module_groups_observations is self.telemetry_observations
            and self._projection_success == self.last_update_success
            and self._projection_fallback == alternatives
            and self._projection_stale == self.stale_http_keys
        ):
            return
        fallback = frozenset(alternatives)
        stale = frozenset(self.stale_http_keys)
        current = self.data or {} if self.last_update_success else {}
        historical = self.historical_data
        structure = (
            telemetry_structure_signature(current),
            telemetry_structure_signature(historical),
        )
        if self._projection_structure != structure:
            self._equivalent_identity_groups, self._equivalent_groups = (
                telemetry_equivalence_groups(current, historical)
            )
            # Historical identity is not live observation or command authority.
            _, self._history_groups = telemetry_equivalence_groups(historical, {})
            self._capability_identities = telemetry_capability_identities(
                current, historical
            )
            self._module_route_presence = module_route_presence(current, historical)
            self._projection_structure = structure
            self._structure_revision += 1
        passive = getattr(self, "passive_keys", ())
        selected_current = (
            {**current, **{key: historical[key] for key in passive if key in current}}
            if passive
            else current
        )
        self._equivalent_routes = select_equivalent_sensor_routes(
            selected_current,
            self._equivalent_groups,
            stale.difference(passive),
            fallback,
            allow_cached=True,
            passive_receipts=getattr(self, "_passive_receipts", None),
        )
        self._equivalent_history_routes = select_equivalent_sensor_routes(
            historical, self._history_groups, (), history=self.telemetry_observations
        )
        self._module_groups_data = self.data
        self._module_groups_observations = self.telemetry_observations
        self._projection_success = self.last_update_success
        self._projection_fallback = fallback
        self._projection_stale = stale

    @property
    def structure_revision(self):
        """Revision of packet identity and metadata, not of measurement values."""
        self._refresh_telemetry_projection()
        return self._structure_revision

    @property
    def equivalent_sensor_groups(self):
        self._refresh_telemetry_projection()
        return self._equivalent_groups

    @property
    def equivalent_sensor_identity_groups(self):
        """Retained verified identities, not current observation authority."""
        self._refresh_telemetry_projection()
        return self._equivalent_identity_groups

    @property
    def equivalent_sensor_routes(self):
        self._refresh_telemetry_projection()
        return self._equivalent_routes

    @property
    def equivalent_sensor_history_routes(self):
        self._refresh_telemetry_projection()
        return self._equivalent_history_routes

    @property
    def module_route_presence(self):
        self._refresh_telemetry_projection()
        return self._module_route_presence

    @property
    def capability_identities(self):
        self._refresh_telemetry_projection()
        return self._capability_identities

    async def async_update_data(self):
        """Measure completed bulk polls without additional network activity."""
        started = monotonic()
        stats = self.http_statistics
        if self._http_started is not None:
            stats["last_spacing_seconds"] = round(started - self._http_started, 3)
        self._http_started = started
        error = None
        completed = False
        try:
            data = await self._async_fetch_snapshot()
        except TimeoutError:
            error = "http_timeout"
            self._update_http_cadence(error)
            raise
        except UpdateFailed:
            error = "http_error"
            raise
        else:
            completed = True
            stats["successful_polls"] += 1
            stats["last_success_at"] = datetime.now(UTC).isoformat()
            self.compare_passive_broadcasts(data or {})
            return data
        finally:
            if error is not None:
                self.clear_passive_selection()
                if self.api.supports_parameter_access:
                    self.passive_observation = {
                        "status": "http_identity_unavailable",
                        "catalogue_status": self._passive_catalog_status,
                        "catalogue_available": self._passive_catalog is not None,
                    }
                stats["failed_polls"] += 1
                stats["last_error"] = error
                stats["comparable_poll_windows"] = 0
            if error is not None or completed:
                duration = round(monotonic() - started, 3)
                stats["last_duration_seconds"] = duration
                stats["maximum_duration_seconds"] = max(
                    duration, stats["maximum_duration_seconds"] or 0
                )
                stats["total_duration_seconds"] += duration
                stats["recent_outcomes"] = (
                    *stats.get("recent_outcomes", ())[-99:],
                    (datetime.now(UTC).isoformat(), error is not None),
                )
            if completed:
                self._observe_http_timing(data)
            elif error is not None:
                self._stop_http_timing_on_failure()
            if error is not None or completed:
                self.schedule_passive_connection(gateway_probe=completed)
            if completed:
                self.schedule_passive_catalog()

    async def _async_fetch_snapshot(self):
        """Fetch data through the existing single HTTP poller."""
        self.http_revision += 1
        started = datetime.now(UTC)
        before = self.api.parameter_transport_health() or {}
        previous_packet_times = self.http_packet_times
        async with asyncio.timeout(DEFAULT_TIMEOUT):
            try:
                try:
                    data = await self.hass.async_add_executor_job(self.api.fetch_data)
                finally:
                    # The prior completed poll remains valid evidence while
                    # the executor is waiting, including for a concurrent
                    # mutation baseline. A failed/cancelled fetch withdraws it.
                    self.http_packet_times = {}
                    self.http_poll_evidence = None
            except IntegrationError as error:
                self.packet_clock_candidates.clear()
                self.fallback_keys.clear()
                self.stale_http_keys.clear()
                self.unobserved_module_keys.clear()
                self._update_http_cadence("http_error")
                raise UpdateFailed(str(error)) from error
            else:
                if data is not None and self.api.product_details:
                    data, routes = reconcile_http_routes(self.historical_data, data)
                    # Preserve timing even when a cached packet is rejected by
                    # the live projection. No additional poll or value cache.
                    self.http_packet_times = {
                        key: (endpoint.packet_at, endpoint.snapshot_at)
                        for key, endpoint in data.items()
                        if endpoint.packet_at is not None
                    }
                    after = self.api.parameter_transport_health() or {}
                    self.http_poll_evidence = {
                        "started_at": started.isoformat(),
                        "received_at": datetime.now(UTC).isoformat(),
                        "sessions_before": before.get("sessions"),
                        "sessions_after": after.get("sessions"),
                        "active_session_before": before.get(
                            "active_session_started_at"
                        ),
                        "active_session_after": after.get("active_session_started_at"),
                        "last_session_finished_at": after.get(
                            "last_session_finished_at"
                        ),
                    }
                    rebased = set()
                    data = current_telemetry(
                        self.telemetry_observations,
                        data,
                        clock_candidates=self.packet_clock_candidates,
                        rebased=rebased,
                    )
                    received_at = datetime.now(UTC)
                    self.unobserved_module_keys = unobserved_module_routes(data)
                    self.stale_http_keys = self._stale_packet_keys(
                        self.telemetry_observations, data, received_at
                    )
                    evidence = http_renewal_evidence(
                        previous_packet_times,
                        data,
                        self.http_packet_times,
                        self.unobserved_module_keys,
                    )
                    stats = self.http_statistics
                    stats["renewal_evidence"] = evidence
                    desired = (
                        self._normal_http_interval or self.update_interval
                    ).total_seconds()
                    spacing = stats["last_spacing_seconds"]
                    if (
                        not self.http_recovery_reason
                        and spacing is not None
                        and 0.8 * desired <= spacing <= 1.5 * desired
                        and evidence["compared_packets"] > 0
                        and evidence["renewed_packets"] == evidence["compared_packets"]
                    ):
                        stats["comparable_poll_windows"] += 1
                    else:
                        stats["comparable_poll_windows"] = 0
                    _, controller = find_profile(device_inventory(data))
                    if self.fallback_keys:
                        self.fallback_keys.intersection_update(
                            telemetry_fallback_candidates(
                                self.telemetry_observations,
                                data,
                                self.stale_http_keys,
                                controller,
                            )
                        )
                    self.source_routes.update(
                        {key: route for key, route in routes.items() if key in data}
                    )
                    self.telemetry_observations = reconcile_telemetry(
                        self.telemetry_observations,
                        {
                            key: endpoint
                            for key, endpoint in data.items()
                            if key not in self.unobserved_module_keys
                        },
                        self.api.product_details["serial"],
                        received_at,
                        rebased=rebased,
                        stale=self.stale_http_keys,
                    )
                else:
                    self.packet_clock_candidates.clear()
                    self.fallback_keys.clear()
                    self.stale_http_keys.clear()
                    self.unobserved_module_keys.clear()
                    self.http_statistics["comparable_poll_windows"] = 0
                    self.http_statistics["renewal_evidence"] = None
                runtime = self._http_runtime
                relay = runtime.vbus_coordinator if runtime else None
                expected = relay.data.controller if relay and relay.data else None
                self._update_http_cadence(http_recovery_reason(data, expected))
                return data


def _parameter_grant_failed(error):
    """Distinguish an unresolved grant failure from a confirmed readback."""
    if isinstance(error, ConfigurationWriteUncertain) and error.observed is not None:
        return False
    cause = (
        error
        if isinstance(error, VBusTransientError)
        else getattr(error, "__cause__", None)
    )
    return isinstance(cause, VBusTransientError) and cause.phase != "telemetry"


class RefreshSuperseded(VBusError):
    """A newer verified action superseded an in-flight read sequence."""


class DeltasolVBusCoordinator(DataUpdateCoordinator):
    """Native owner of every supported VBus parameter read and write.

    Shares gateway identity with HTTP, not its polling or write ownership.
    All parameter controls, discovery and recovery use one serialized owner.
    """

    def __init__(self, hass, telemetry, runtime):
        self.telemetry = telemetry
        self.runtime = runtime
        self.api = telemetry.api
        self._lock = asyncio.Lock()
        self._local_refusal_scope = None
        self._post_write_transport_cap = None
        self._grant_cycle = GrantCycle(coordinator=self)
        self.api.bind_parameter_grant_owner(self)
        self.closing = False
        self.initial_refresh = True
        self.defer_inventory_projection = False
        self._progress_control_context = None
        self._native_function_device_registration = None
        self._command_only_bootstrapped = False
        self._protocol_test_stop = None
        self._protocol_test_task = None
        self._protocol_test_run_id = None
        self._protocol_test_user = None
        self._protocol_test_guard = None
        self._protocol_test_result = None
        self._observations_restored = False
        self._observations_rebind_pending = True
        self._queued_actions = 0
        self._capture_waiting = 0
        self._capture_turn = asyncio.Event()
        self._pending_names = set()
        self._pending_relay_recovery = set()
        self._post_write = None
        self.post_write_status = None
        self._control_recovery = False
        self._pending_weekly_owners = set()
        self._last_full_attempt = None
        self._last_reconciled_at = None
        self._hardware_refresh_after = None
        self._inventory_revision = 0
        self._measurement_retries = {}
        self._measurement_first_due = {}
        self._operating_targets = {}
        self._operating_target_context = None
        self._next_operating_projection = None
        self._operating_timing_context = None
        self._operating_timing_pending = set()
        self._operating_timing_elapsed = 0.0
        self._operating_timing_occupied = 0.0
        self._operating_timing_cycles = []
        self.operational_minimum_seconds = telemetry.operational_minimum_seconds
        self.static_refresh_interval = telemetry.static_refresh_interval
        self.structural_refresh_interval = telemetry.structural_refresh_interval
        self._commissioning = False
        self.last_relay_action = None
        self.recent_relay_actions = ()
        self._pending_relay_actions = {}
        super().__init__(
            hass,
            _LOGGER,
            name="deltasol_vbus",
            update_interval=timedelta(seconds=MIN_SCAN_INTERVAL),
        )

    def has_priority_control_work(self, *, attempted=None):
        """Keep actual hard work ahead of ordinary kinds.

        An exact already-attempted locally refused scope may yield a fair
        ordinary opportunity, but never hides newly arrived hard demand.
        """
        if attempted is None and self._local_refusal_scope is not None:
            controller, layout, scope = self._local_refusal_scope
            if self.data and (self.data.controller, self.data.changeset) == (
                controller,
                layout,
            ):
                attempted = scope
        names = attempted.names if attempted is not None else ()
        owners = attempted.owners if attempted is not None else ()
        relays = attempted.recovery_relays if attempted is not None else ()
        return bool(
            getattr(self, "_queued_actions", 0)
            or self._control_recovery
            or self._pending_relay_recovery.difference(relays)
            or self._pending_names.difference(names)
            or self._pending_weekly_owners.difference(owners)
            or (
                self.data
                and (
                    not self._observations_restored
                    or (
                        self.telemetry.last_update_success
                        and self.data.returning_relay_recovery(
                            self.telemetry.observed_inventory
                        ).difference(relays)
                    )
                    or self.data.restoration_read_names(
                        first_attempt=True,
                        inventory=self.telemetry.observed_inventory,
                        catalog=self._configuration_catalog(),
                        priority="P1",
                    ).difference(names)
                )
            )
        )

    def command_binding(self, unique_id):
        """One native admission projection, independent of value availability."""
        if self.closing or not self.last_update_success or self.data is None:
            return None
        cap = self.data.command_binding(unique_id)
        return (
            cap
            if cap
            and not self._command_recovery_pending(unique_id, cap)
            and self.telemetry.has_action_identity(cap)
            else None
        )

    def _command_recovery_pending(self, unique_id, capability):
        """Withdraw only the exact binding whose recovery evidence is pending."""
        if unique_id in self._pending_relay_recovery:
            return True
        setting = getattr(capability, "setting", None)
        return bool(
            setting
            and (
                setting.name in self._pending_names
                or set(getattr(capability, "owners", ())) & self._pending_weekly_owners
            )
        )

    def _check_open(self):
        if self.closing:
            raise VBusError("Parameter owner is unloading")

    def invalidate_inventory_refresh(self):
        """New selector evidence requires a fresh inventory plan."""
        self._inventory_revision += 1
        self._last_full_attempt = None
        self._last_reconciled_at = None
        self._hardware_refresh_after = datetime.now(UTC)
        self._measurement_retries.clear()

    def _sync_transport_timing(self, snapshot):
        """Reconcile one verified profile with current owner and source context."""
        test = self.runtime.performance_test
        timing = self.api.parameter_timing()
        if timing.get("rejected_report"):
            test.reject_timing(timing["rejected_report"])
        test.gateway_revision = tuple(
            (self.api.product_details or {}).get(key)
            for key in ("product", "version", "build")
        )
        current = bool(
            snapshot
            and snapshot.controller
            and self.telemetry.last_update_success
            and find_profile(self.telemetry.observed_inventory)[1]
            == snapshot.controller
            and not self._control_recovery
            and not self._pending_relay_recovery
        )
        profile = None
        if timing and current:
            test.reconcile_live_context(
                snapshot, timing.get("rejected_report"), datetime.now(UTC)
            )
            profile = test.measured_transport_profile(
                snapshot,
                timing["minimum_cooldown_seconds"],
                timing["default_idle_seconds"],
            )
        self.api.configure_parameter_timing(profile)
        if self._operating_timing_context is not None and (
            not current
            or self._operating_timing_context
            != self._operating_timing_key(snapshot, self.api.parameter_timing())
        ):
            self._reset_operating_timing()

    def _background_read_gap(self):
        timing = self.api.parameter_timing()
        gap = timing.get("background_gap_seconds")
        if gap is None:
            gap = timing.get("cooldown_seconds", DISCOVERY_BATCH_GAP_SECONDS)
        health = self.api.parameter_transport_health() or {}
        service = (
            health.get("phase_timings", {}).get("session", {}).get("last_seconds", 0)
        )
        if (
            service >= MIN_SCAN_INTERVAL
            and health.get("last_release_confirmation")
            and not health.get("consecutive_transport_failures", 0)
        ):
            # Give broadcasts room after long, successfully released reads.
            # Use the measured service time of this actual grant, not a
            # fixed HTTP deadline or an extended freshness timeout.
            gap = max(gap, service)
        return gap

    def _reset_operating_timing(self):
        self._operating_timing_context = None
        self._operating_timing_pending.clear()
        self._operating_timing_elapsed = self._operating_timing_occupied = 0.0
        self._operating_timing_cycles.clear()

    @staticmethod
    def _operating_ids(snapshot):
        return set(snapshot.capabilities) | {
            uid
            for uid, cap in snapshot.configuration.items()
            if is_operating_control(cap.setting)
            and snapshot.property_reasons.get(cap.setting.name) != "monitoring_disabled"
        }

    def _operating_timing_key(self, snapshot, timing):
        """Bind measured operating cost to the actual live cohort and policy."""
        gap = timing.get("background_gap_seconds")
        if gap is None:
            gap = timing.get("cooldown_seconds")
        if gap is None or not snapshot or not snapshot.controller:
            return None
        return (
            snapshot.controller,
            snapshot.changeset,
            timing.get("report"),
            gap,
            timing.get("communication_load", {}).get("target_percent"),
            frozenset(self._operating_ids(snapshot)),
        )

    def _observe_operating_timing(self, previous, result, scope, metrics):
        """Measure routine grant cost for each completely renewed operating cohort."""
        context = self._operating_timing_key(result, self.api.parameter_timing())
        if context is None or not previous:
            self._reset_operating_timing()
            return
        _, _, _, gap, load, ids = context
        if self._operating_timing_context != context:
            self._reset_operating_timing()
            self._operating_timing_context = context
            self._operating_timing_pending = set(ids)
        if (
            not ids
            or not scope
            or not scope.routine
            or scope.objects
            or previous.controller != result.controller
            or previous.changeset != result.changeset
            or ids != self._operating_ids(previous)
            or metrics["faulted"]
        ):
            # Never complete a cohort using a failed or changed operating scope.
            # Unrelated retained inventory failures are not grant failures.
            self._operating_timing_pending = set(ids)
            self._operating_timing_elapsed = self._operating_timing_occupied = 0.0
            return
        renewed = {
            uid
            for uid in ids
            if (stamp := result.observation_times.get(uid)) is not None
            and (
                (prior := previous.observation_times.get(uid)) is None or stamp > prior
            )
        }
        selected = {
            uid
            for uid, cap in previous.configuration.items()
            if uid in ids and cap.setting.name in scope.names
        }
        if scope.relays:
            selected.update(previous.capabilities)
        renewed.intersection_update(selected)
        if selected - renewed and not metrics["deferred"]:
            # An admitted read that fails to renew its selected scope cannot
            # establish a complete operating sample. A bounded deferral is
            # different: already verified grants remain real progress.
            self._operating_timing_pending = set(ids)
            self._operating_timing_elapsed = self._operating_timing_occupied = 0.0
            return
        if not renewed:
            return
        if metrics["deferred"] and not (self._operating_timing_pending - renewed):
            # A deferred turn cannot establish the completed cohort boundary.
            return
        # Count only the exact, positively renewed operating properties.
        # A load-budget deferral can split a cohort across refreshes; retain
        # its confirmed grants without counting any unattempted property.
        # Optional inventory and measurement grants remain separate.
        occupied = metrics["occupied_seconds"]
        elapsed = metrics["elapsed_seconds"]
        if occupied <= 0 or elapsed <= 0:
            return
        self._operating_timing_pending.difference_update(renewed)
        self._operating_timing_elapsed += elapsed + metrics.get(
            "spacing_seconds", metrics["sessions"] * gap
        )
        self._operating_timing_occupied += occupied
        if self._operating_timing_pending:
            return
        # Use the actual routine grant costs and verified spacing, not the
        # occupancy of a different benchmark. Respect an explicit load cap.
        service = self._operating_timing_elapsed
        duration = service
        if load:
            duration = max(duration, self._operating_timing_occupied * 100 / load)
        self._operating_timing_cycles = [
            *self._operating_timing_cycles[-1:],
            (max(1, ceil(duration * 1.15)), ceil(service)),
        ]
        self._operating_timing_pending = set(ids)
        self._operating_timing_elapsed = self._operating_timing_occupied = 0.0

    def _anchor_operating_targets(
        self,
        snapshot,
        *,
        now=None,
        clock=None,
        interval=None,
        lead=None,
        member_projection=None,
        persist=True,
    ):
        """Keep each exact successful observation's planned age independent."""
        now = now or datetime.now(UTC)
        clock = monotonic() if clock is None else clock
        interval = interval or self._operational_refresh_interval()
        lead = lead if lead is not None else self._operational_refresh_lead()
        ids = self._operating_ids(snapshot)
        context = snapshot.controller
        targets = self._operating_targets if persist else dict(self._operating_targets)
        if context != self._operating_target_context:
            if persist:
                targets.clear()
                self._operating_target_context = context
            else:
                targets = {}
        known = (
            snapshot.capabilities.keys()
            | snapshot.configuration.keys()
            | snapshot.retained_relays.keys()
            | snapshot.retained_settings.keys()
        )
        if not snapshot.incomplete:
            for uid in tuple(targets):
                if uid not in known:
                    targets.pop(uid)
        for uid in ids:
            member_interval, member_lead = interval, lead
            if member_projection and uid in member_projection:
                finish, floor = member_projection[uid]
                minimum = timedelta(
                    seconds=max(0, getattr(self, "operational_minimum_seconds", 0))
                )
                cycles = getattr(self, "_operating_timing_cycles", ())
                qualified_floor = (
                    timedelta(seconds=max(target for target, _ in cycles))
                    if len(cycles) == 2
                    else timedelta(0)
                )
                member_interval = max(
                    minimum,
                    qualified_floor,
                    timedelta(seconds=max(finish, floor)),
                )
                member_lead = min(member_interval, timedelta(seconds=finish))
            stamp = snapshot.observation_times.get(uid)
            if stamp is None:
                continue
            cap = snapshot.configuration.get(uid)
            if cap is not None:
                contract = (
                    "setting",
                    cap.controller,
                    cap.device,
                    cap.setting.observation_contract,
                    cap.owners,
                    cap.active_owners,
                    cap.program_reference,
                    cap.reference_context,
                    cap.assignment_observations,
                )
            else:
                cap = snapshot.capabilities[uid]
                contract = (
                    "relay",
                    cap.controller,
                    cap.device,
                    cap.group,
                    cap.number,
                    cap.index,
                    cap.speed_control,
                    cap.registration_source,
                )
            target = targets.get(uid)
            if (
                target is None
                or target.observation_at != stamp
                or target.contract != contract
            ):
                due = stamp + member_interval
                eligible = due - member_lead
                age = (now - stamp).total_seconds()
                observed = clock - age if age >= 0 else None
                due_monotonic = (
                    observed if observed is not None else clock
                ) + member_interval.total_seconds()
                eligible_monotonic = due_monotonic - member_lead.total_seconds()
                targets[uid] = OperatingTarget(
                    stamp,
                    due,
                    eligible,
                    contract,
                    observed,
                    due_monotonic,
                    eligible_monotonic,
                    clock >= eligible_monotonic,
                )
            else:
                due_monotonic = target.due_monotonic
                eligible_monotonic = target.eligible_monotonic
                if target.observed_monotonic is not None and not target.latched:
                    proposed_due = (
                        target.observed_monotonic + member_interval.total_seconds()
                    )
                    proposed_eligible = proposed_due - member_lead.total_seconds()
                    due_monotonic = min(due_monotonic, proposed_due)
                    eligible_monotonic = min(eligible_monotonic, proposed_eligible)
                due_at = target.due_at
                eligible_at = target.eligible_at
                if target.observed_monotonic is not None:
                    due_at = stamp + timedelta(
                        seconds=due_monotonic - target.observed_monotonic
                    )
                    eligible_at = stamp + timedelta(
                        seconds=eligible_monotonic - target.observed_monotonic
                    )
                latched = target.latched or clock >= eligible_monotonic
                if (
                    due_monotonic != target.due_monotonic
                    or eligible_monotonic != target.eligible_monotonic
                    or due_at != target.due_at
                    or eligible_at != target.eligible_at
                    or latched != target.latched
                ):
                    targets[uid] = replace(
                        target,
                        due_at=due_at,
                        eligible_at=eligible_at,
                        due_monotonic=due_monotonic,
                        eligible_monotonic=eligible_monotonic,
                        latched=latched,
                    )
        return targets

    def _operational_refresh_interval(self):
        minimum = timedelta(seconds=getattr(self, "operational_minimum_seconds", 0))
        if len(self._operating_timing_cycles) == 2:
            return max(
                minimum,
                timedelta(
                    seconds=max(target for target, _ in self._operating_timing_cycles)
                ),
            )
        return max(minimum, OPERATIONAL_REFRESH_INTERVAL)

    def _operational_refresh_lead(self):
        """Start before expiry, using the existing bounded scheduling margin."""
        if len(self._operating_timing_cycles) == 2:
            return min(
                self._operational_refresh_interval() - timedelta(seconds=1),
                timedelta(
                    seconds=max(cost for _, cost in self._operating_timing_cycles)
                ),
            )
        return OPERATIONAL_REFRESH_LEAD

    def _operating_projection_grants(self, snapshot, scope, targets):
        """Map exact operating members to currently decidable physical grants."""
        if not scope or not (scope.names or scope.relay_members):
            return None, None, None, "member_scope_unknown"
        plans = self.api.planned_relay_discovery_grants(
            self.telemetry.data or {},
            configuration_hints=self._configuration_hints(),
            catalog=self._configuration_catalog(),
            previous=snapshot,
            scope=scope,
        )
        if not plans:
            return None, None, None, "exact_plan_unknown"
        eligible = {
            uid
            for uid, cap in snapshot.configuration.items()
            if cap.setting.name in scope.names and is_operating_control(cap.setting)
        }
        if scope.relays:
            _, relay_identities = self._discovery_member_identities(snapshot, scope)
            relay_members = frozenset(relay_identities)
            if not relay_members or plans[0][1]:
                return None, None, None, "member_scope_unknown"
            eligible.update(relay_members)
            planned = ((plans[0][0], relay_members),)
        else:
            planned = tuple(
                (
                    identity,
                    frozenset(
                        uid
                        for uid in eligible
                        if snapshot.configuration[uid].setting in settings
                    ),
                )
                for identity, settings in plans
            )
        members = frozenset().union(*(group for _, group in planned))
        if not members or (not scope.relays and eligible - members):
            return None, None, None, "member_scope_unknown"
        return planned, frozenset(eligible), targets, None

    def _recovery_interval(self):
        """Retry at the next safe bus opportunity, not a second fixed delay."""
        return timedelta(seconds=max(1, self.api.parameter_cooldown_remaining()))

    def _next_operating_projection_plan(self, snapshot, requests, now):
        """Resolve the known operating closures from their current planner."""
        clock = monotonic()
        targets = self._anchor_operating_targets(
            snapshot, now=now, clock=clock, persist=False
        )
        scope = requests.get("operating")
        if scope is None:
            operating_ids = self._operating_ids(snapshot)
            candidates = {
                uid: target
                for uid, target in targets.items()
                if uid in operating_ids
                and target.observation_at == snapshot.observation_times.get(uid)
            }
            if not candidates:
                return None
            next_due = min(target.eligible_monotonic for target in candidates.values())
            eligible_at = now + timedelta(seconds=max(0, next_due - clock))
            disabled = disabled_static_setting_names(
                snapshot,
                er.async_entries_for_config_entry(
                    er.async_get(self.hass), self.telemetry.entry_id
                ),
                dr.async_get(self.hass),
                self.telemetry.entry_id,
            )
            due = snapshot.due_scope(
                eligible_at,
                self._operational_refresh_interval(),
                self.static_refresh_interval,
                lead=self._operational_refresh_lead(),
                excluded_names=disabled,
                planned=targets,
                clock=next_due,
            )
            operating_names = frozenset(
                cap.setting.name
                for cap in snapshot.configuration.values()
                if cap.setting.name in due.names and is_operating_control(cap.setting)
            )
            scope = RefreshScope(
                names=operating_names,
                relays=bool(due.relay_members),
                relay_members=due.relay_members,
                routine=True,
            )
        if not scope or not (scope.names or scope.relay_members):
            return None
        planned, eligible, targets, reason = self._operating_projection_grants(
            snapshot, scope, targets
        )
        return None if reason else (planned, eligible, targets)

    def _ordinary_projection_costs(self, snapshot, requests, kind, catalog):
        """Price only exact remaining plans from each existing workload owner."""
        if kind in ("operating", "static", "promoted_static", "inventory"):
            scope = requests.get(kind)
            if scope is None:
                return None
            if not (
                scope.names
                or scope.relays
                or scope.objects
                or scope.owners
                or scope.rotate_inventory
                or scope.hardware_only
                or scope.recovery_relays
            ):
                return ()
            plans = self.api.planned_relay_discovery_grants(
                self.telemetry.data or {},
                configuration_hints=self._configuration_hints(),
                catalog=catalog,
                previous=snapshot,
                scope=scope,
            )
            if plans is None:
                return None
            if not plans:
                return None
            costs = [
                self.api.parameter_qualified_cost(identity) for identity, _ in plans
            ]
            if scope.relays or scope.rotate_inventory or scope.hardware_only:
                costs.append(None)
            return costs

        if kind in ("measurement", "promoted_measurement"):
            retries = dict(self._measurement_retries)
            _, missing, _ = self._due_measurement_plans(
                snapshot.controller,
                self.telemetry.data or {},
                catalog,
                http_failed=False,
                retries=retries,
                first_due=dict(self._measurement_first_due),
            )
            promoted = self._promoted_measurements(missing, retries=retries)
            missing = self._protected_measurement_plans(
                snapshot, catalog, missing, promoted, kind
            )
            costs = []
            while missing:
                plans, remaining = bounded_measurement_plan(missing, promoted, kind)
                if not plans:
                    return None
                identity = measurement_plan_identity(
                    snapshot.controller,
                    snapshot.changeset,
                    catalog,
                    plans,
                    False,
                )
                costs.append(self.api.parameter_qualified_cost(identity))
                missing = {
                    key: plan for key, plan in missing.items() if key not in plans
                }
                if not remaining:
                    break
            return costs

        if kind in ("foreground", "capture"):
            current = self._capture_wait_identity(snapshot, kind)
            capture = self.runtime.capture
            if current is None or capture is None:
                return None
            costs = []
            first_identity = None
            for batch in capture.planned_batches():
                names = {definition.name: definition.index for definition in batch}
                identity, _ = capture_read_plan(capture, names)
                if first_identity is None:
                    first_identity = identity
                cost = self.api.parameter_qualified_cost(identity)
                costs.append(cost)
                if cost is None:
                    # Projection stops at the first unqualified grant.
                    break
            return costs if costs and first_identity == current[0] else None

        if kind == "calibration":
            current = self._calibration_wait_identity(snapshot)
            if current is None:
                return None
            return [
                self.api.parameter_qualified_cost(current[0]),
                None,
            ]
        return None

    def _required_read_scope(self, snapshot, *, names=(), owners=(), relays=()):
        """Bind exact semantic recovery intent for both preview and dispatch."""
        capability = self._post_write_transport_cap
        health = self.api.parameter_transport_health() or {}
        if (
            capability is not None
            and health.get("post_write_recovery")
            and (capability.controller, capability.changeset)
            == (snapshot.controller, snapshot.changeset)
        ):
            if hasattr(capability, "setting"):
                return RefreshScope(
                    names=frozenset({capability.setting.name}),
                    intent="uncertain_write",
                )
            return RefreshScope(
                recovery_relays=frozenset({capability.unique_id}),
                control_recovery=not self.last_update_success,
                intent="uncertain_write",
            )
        if relays:
            batch = (
                snapshot.recovery_relay_batch(relays, self.telemetry.observed_inventory)
                if len(relays) > 1
                else relays
            )
            return RefreshScope(
                recovery_relays=frozenset(batch),
                control_recovery=not self.last_update_success,
                intent="control_recovery",
            )
        return RefreshScope(
            names=frozenset(names),
            owners=frozenset(owners),
            relays=self._control_recovery,
            control_recovery=self._control_recovery,
            intent="control_recovery",
        )

    def _mandatory_projection_costs(self, snapshot, catalog):
        """Project only currently exact hard work; unknown continuations stop."""
        if self._queued_actions or not self._observations_restored:
            return None
        inventory = self.telemetry.observed_inventory
        relays = set(self._pending_relay_recovery)
        relays.update(snapshot.returning_relay_recovery(inventory))
        if relays:
            batch = (
                snapshot.recovery_relay_batch(relays, inventory)
                if len(relays) > 1
                else relays
            )
            if not batch:
                return None
            scope = self._required_read_scope(snapshot, relays=batch)
            more_hard = (
                len(relays) > len(batch)
                or bool(self._pending_names or self._pending_weekly_owners)
                or bool(self._control_recovery and snapshot.recovery_setting_names())
            )
        elif self._control_recovery:
            names = set(self._pending_names)
            names.update(snapshot.recovery_setting_names())
            owners = set(self._pending_weekly_owners)
            if not names and not owners:
                return None
            scope = self._required_read_scope(snapshot, names=names, owners=owners)
            more_hard = False
        elif self._pending_names or self._pending_weekly_owners:
            scope = self._required_read_scope(
                snapshot,
                names=self._pending_names,
                owners=self._pending_weekly_owners,
            )
            more_hard = self.has_priority_control_work(attempted=scope)
        else:
            names = snapshot.restoration_read_names(
                first_attempt=True,
                inventory=inventory,
                catalog=catalog,
                priority="P1",
            )
            if not names:
                return None
            scope = self._required_read_scope(snapshot, names=names)
            more_hard = self.has_priority_control_work(attempted=scope)

        plans = self.api.planned_relay_discovery_grants(
            self.telemetry.data or {},
            configuration_hints=self._configuration_hints(),
            catalog=catalog,
            previous=snapshot,
            scope=scope,
        )
        if not plans:
            return None
        costs = [self.api.parameter_qualified_cost(identity) for identity, _ in plans]
        if scope.recovery_relays or more_hard:
            costs.append(None)
        return costs

    def _project_next_operating_grant(self, snapshot, requests, now):
        """Project exact current work ahead of the next operating closure."""
        result = {
            "as_of": now.isoformat(),
            "scope": "next_exact_operating_slice",
            "status": "unknown",
            "guarantee": False,
            "assumption": "currently_known_demand_only",
            "oldest_observation_age_seconds": None,
            "fallback_target_shortfall_seconds": None,
            "projection_complete": False,
        }
        if snapshot is None or not snapshot.controller:
            return {**result, "reason": "owner_unknown"}
        health = self.api.parameter_transport_health() or {}
        if transport_requires_control_recovery(health):
            return {**result, "reason": "transport_recovery"}
        mandatory = ()
        if self.has_priority_control_work():
            mandatory = self._mandatory_projection_costs(
                snapshot, self._configuration_catalog()
            )
            if mandatory is None:
                return {**result, "reason": "hard_work_pending"}
        scope = requests.get("operating")
        if scope is None:
            plan = self._next_operating_projection_plan(snapshot, requests, now)
            if plan is None:
                return {**result, "reason": "member_scope_unknown"}
            planned, eligible, targets = plan
            members = frozenset().union(*(group for _, group in planned))
        else:
            plan = self._operating_projection_grants(
                snapshot, scope, self._operating_targets
            )
            planned, eligible, targets, reason = plan
            if reason:
                return {**result, "reason": reason}
            members = frozenset().union(*(group for _, group in planned))
        if not planned:
            return {**result, "reason": "exact_plan_unknown"}
        identities = [identity for identity, _ in planned]
        groups = [group for _, group in planned]
        if len(set().union(*groups)) != sum(map(len, groups)):
            return {**result, "reason": "member_scope_unknown"}
        clock = monotonic()
        ages = [
            clock - target.observed_monotonic
            for uid in members
            if (target := targets.get(uid)) is not None
            and target.observation_at == snapshot.observation_times.get(uid)
            and target.observed_monotonic is not None
        ]
        result.update(
            members=len(members),
            remaining_members=len(eligible - members),
            projection_complete=not (eligible - members),
            oldest_observation_age_seconds=(
                max(ages) if len(ages) == len(members) and min(ages) >= 0 else None
            ),
        )
        target_costs = [
            self.api.parameter_qualified_cost(identity) for identity in identities
        ]
        history = self.api.parameter_load_history()
        if history is None:
            return {**result, "reason": "load_history_unknown"}
        timing = self.api.parameter_timing()
        target = timing.get("communication_load", {}).get("target_percent")
        load = target / 100 if target is not None else None
        gap = self._background_read_gap()
        available = clock + self.api.parameter_cooldown_remaining(gap)

        if (
            target_costs
            and target_costs[0] is None
            and not mandatory
            and self._grant_cycle.shared_wait is None
        ):
            # No target member can be projected beyond its first unknown cost.
            projected = self._grant_cycle.projection(
                {kind: [None] for kind in requests if kind != "operating"},
                target_costs,
                gap,
                load,
                history,
                clock,
                available,
                target_members=groups,
            )
            if projected is None:
                return {**result, "reason": "preceding_work_or_invalid_evidence"}
            return {
                **result,
                "member_targets": {},
                "reason": "compatible_cost_unknown",
            }

        def current_wait(kind):
            return self._ordinary_wait_members(snapshot, requests, kind)

        competing = {}
        catalog = self._configuration_catalog()
        for kind in requests:
            if kind == "operating":
                continue
            candidate_costs = self._ordinary_projection_costs(
                snapshot, requests, kind, catalog
            )
            if candidate_costs is None:
                competing[kind] = [None]
            elif candidate_costs:
                competing[kind] = candidate_costs

        def gap_after(_kind, _occupied, service):
            healthy = timing.get("healthy_cooldown_seconds")
            if healthy is None:
                return None
            last_session = round(service, 3)
            return max(
                healthy,
                last_session if last_session >= MIN_SCAN_INTERVAL else 0,
            )

        projected = self._grant_cycle.projection(
            competing,
            target_costs,
            gap,
            load,
            history,
            clock,
            available,
            target_members=groups,
            target_kind="operating",
            mandatory=mandatory,
            gap_after=gap_after,
            current_wait=current_wait,
        )
        if projected is None:
            return {**result, "reason": "preceding_work_or_invalid_evidence"}
        member_targets = {
            uid: projected[uid] for uid in members if projected.get(uid) is not None
        }
        if any(cost is None for cost in target_costs) or len(member_targets) != len(
            members
        ):
            reason = (
                "compatible_cost_unknown"
                if any(cost is None for cost in target_costs)
                else "preceding_work_or_invalid_evidence"
            )
            return {
                **result,
                "member_targets": member_targets,
                "reason": reason,
            }
        elapsed = max(projected[uid][0] for uid in members)
        floor = max(projected[uid][1] for uid in members)
        if all(
            (target := targets.get(uid)) is not None
            and target.observation_at == snapshot.observation_times.get(uid)
            and target.observed_monotonic is not None
            for uid in members
        ):
            result["fallback_target_shortfall_seconds"] = max(
                0.0,
                max(
                    projected[uid][0] - (targets[uid].due_monotonic - clock)
                    for uid in members
                ),
            )
        return {
            **result,
            "status": "estimated",
            "plan_identity": identities[0] if len(identities) == 1 else None,
            "plan_count": len(identities),
            "occupied_seconds": sum(cost[0] for cost in target_costs),
            "service_seconds": sum(cost[1] for cost in target_costs),
            "projected_finish_seconds": elapsed,
            "resource_floor_seconds": floor,
            "member_targets": member_targets,
        }

    def _next_refresh_interval(self, result):
        self._next_operating_projection = None
        if result.controller is None:
            return timedelta(seconds=30)
        # Use actual observation deadlines but never spin on an overdue
        # routine read. Explicit actions and recovery use their existing paths.
        now = datetime.now(UTC)
        clock = monotonic()
        requests = self._ordinary_requests(result, now=now)
        interval = result.operational_deadline(
            now,
            self._operational_refresh_interval(),
            lead=self._operational_refresh_lead(),
            planned=self._operating_targets,
            clock=clock,
        )
        # Static reads have their own age-based deadline. Keep the existing
        # bounded polling floor for an overdue optional backlog.
        interval = min(
            interval,
            max(
                MIN_SCAN_INTERVAL,
                result.static_deadline(
                    now,
                    getattr(
                        self,
                        "static_refresh_interval",
                        STATIC_PROPERTY_REFRESH_INTERVAL,
                    ),
                ),
            ),
        )
        if result.restoration_read_names(
            first_attempt=True,
            inventory=self.telemetry.observed_inventory,
            catalog=self._configuration_catalog(),
            priority="P3",
        ):
            # Retained P3 work is already due. Re-enter the existing
            # coordinator at the next safe transport opportunity instead of
            # imposing an extra five-second wait after each bounded grant.
            # Actual admission still checks higher classes and rolling load.
            interval = min(
                interval,
                max(
                    1,
                    self.api.parameter_cooldown_remaining(self._background_read_gap()),
                    self.api.parameter_load_wait(),
                ),
            )
        if result.hardware_pending or result.inventory_rotation_pending(
            getattr(self, "_hardware_refresh_after", None)
        ):
            # Finish the admitted bounded inventory rotation, without
            # postponing an earlier operating observation deadline.
            return timedelta(seconds=max(1, min(MIN_SCAN_INTERVAL, interval)))
        if self._last_full_attempt is not None:
            # A scoped read must not reset the full-scan deadline.
            remaining = getattr(
                self, "structural_refresh_interval", INVENTORY_REFRESH_INTERVAL
            ).total_seconds() - (monotonic() - self._last_full_attempt)
            interval = min(interval, remaining)
        if requests:
            interval = min(
                interval,
                max(
                    1,
                    self.api.parameter_cooldown_remaining(self._background_read_gap()),
                ),
            )
        test = self.runtime.performance_test
        if test.due(now):
            # Manual and automatic calibration use identical dispatch cadence,
            # regardless of whether the HTTP peer publishes timestamps.
            interval = min(interval, MIN_SCAN_INTERVAL)
        elif (deadline := test.next_due()) is not None:
            interval = min(interval, (deadline - now).total_seconds())
        return timedelta(seconds=max(1, interval))

    @callback
    def async_add_listener(self, update_callback, context=None):
        """Keep HA subscription lifecycle; narrow verified progress callbacks."""
        if (
            isinstance(context, tuple)
            and len(context) == 2
            and context[0] in ("deltasol_configuration", "deltasol_relay")
        ):
            kind, uid = context
            published_snapshot = None
            published_inventory = None

            @callback
            def configuration_update():
                nonlocal published_snapshot, published_inventory
                progress = self._progress_control_context
                inventory = self.telemetry.observed_inventory
                if (
                    progress is not None
                    and published_snapshot is progress[0]
                    and published_inventory is inventory
                    and self._unchanged_progress_control(uid, kind)
                ):
                    published_snapshot = progress[1]
                    return
                # A successful full publication is also an exact baseline.
                # A failed callback, source change or missed snapshot is not.
                published_snapshot = published_inventory = None
                snapshot = self.data
                update_callback()
                if (
                    self.data is snapshot
                    and self.telemetry.observed_inventory is inventory
                    and self._progress_control_source_current(uid, kind)
                ):
                    published_snapshot = snapshot
                    published_inventory = inventory

            return super().async_add_listener(configuration_update, context)
        return super().async_add_listener(update_callback, context)

    @callback
    def async_update_listeners(self):
        """Share one current ownership projection across this listener batch."""
        previous = self._native_function_device_registration
        self._native_function_device_registration = {}
        try:
            super().async_update_listeners()
        finally:
            self._native_function_device_registration = previous
            self._progress_control_context = None

    def _progress_control_source_current(self, uid, kind):
        """A missing source or recovery must not establish a skip baseline."""
        current = self.data
        if (
            current is None
            or self.closing
            or not self.last_update_success
            or not self.telemetry.last_update_success
        ):
            return False
        relay = kind == "deltasol_relay"
        if relay and (self.recent_relay_actions or uid in self._pending_relay_recovery):
            return False
        live = current.capabilities if relay else current.configuration
        cap = live.get(uid)
        if cap is None:
            return False
        if cap.device == current.controller:
            return self.telemetry.has_action_identity(cap)
        # Do not suppress a module relay's independent presence/recovery
        # checks, or rely on retained module identity for a setting.
        return (
            not relay
            and find_device(self.telemetry.observed_inventory, cap.device.address)
            == cap.device
            and self.telemetry.has_action_identity(cap)
        )

    def _unchanged_progress_control(self, uid, kind):
        """Prove unchanged live presentation, never reuse action authority."""
        previous, current = self._progress_control_context
        if self.data is not current or not self._progress_control_source_current(
            uid, kind
        ):
            return False
        relay = kind == "deltasol_relay"
        live = current.capabilities if relay else current.configuration
        prior = previous.capabilities if relay else previous.configuration
        cap = live[uid]
        old = prior.get(uid)
        if (
            old is None
            or (cap is not old and cap != old)
            or current.command_binding(uid) is not cap
            or previous.command_binding(uid) is not old
            or current.last_observation(uid)[1] != previous.last_observation(uid)[1]
        ):
            return False
        if relay:
            return True
        name = cap.setting.name
        return current.retry_counts.get(name, 0) == previous.retry_counts.get(
            name, 0
        ) and current.property_reasons.get(name) == previous.property_reasons.get(name)

    def _notify_progress(self, previous):
        """Notify immediate controls; coalesce unchanged-context read-only reports."""
        current = self.data
        try:
            verified_context = bool(
                previous
                and not self.closing
                and self.last_update_success
                and self.telemetry.last_update_success
                and current.controller == previous.controller
                and current.profile is previous.profile
                and current.changeset == previous.changeset
                and current.controller is not None
                and find_profile(self.telemetry.observed_inventory)[1]
                == current.controller
            )
            self.defer_inventory_projection = bool(
                verified_context
                and isinstance(current.selector_plan, SelectorReadPlan)
                and current.selector_plan.same_inventory_structure(
                    previous.selector_plan, current, previous
                )
                and current.group_status == previous.group_status
                and current.module_flags == previous.module_flags
                and current.input_catalog_digest == previous.input_catalog_digest
                and current.input_catalog_status == previous.input_catalog_status
                and current.input_layout == previous.input_layout
                and current.cached_hardware == previous.cached_hardware
                # A typed property may acquire or lose its exact native owner
                # without changing the function identity or structural layout.
                # Do not leave an earlier read-only copy beside a live control.
                and (
                    current is previous
                    or current.native_observed_setting_names(
                        current.selector_plan.catalog
                    )
                    == previous.native_observed_setting_names(
                        previous.selector_plan.catalog
                    )
                )
            )
            self._progress_control_context = (
                (previous, current) if verified_context else None
            )
            self.async_update_listeners()
        finally:
            # Final coordinator notification and unrelated source events
            # always publish the actual latest inventory.
            self._progress_control_context = None
            self.defer_inventory_projection = False

    def _publish_action(self, snapshot):
        # The verified action updates the existing snapshot, not the polling
        # clock. HA's async_set_updated_data cancels/restarts that clock.
        # Keep an already scheduled poll and any queued native refresh.
        self.data = snapshot
        self._measurement_retries.clear()
        self.update_interval = (
            self._recovery_interval()
            if self._control_recovery or self._pending_relay_recovery
            else self._next_refresh_interval(snapshot)
        )
        self.async_update_listeners()

    def _publish_verified_action(
        self, unique_id, verified, dependents, uncertain=None, *, owners=()
    ):
        """Commit a readback only to the still-current native owner."""
        if (
            self.closing
            or self.runtime.closing
            or not self.last_update_success
            or self.data is None
            or verified.unique_id != unique_id
            or verified.controller != self.data.controller
            or verified.changeset != self.data.changeset
            or not self.telemetry.has_action_identity(verified)
        ):
            error = uncertain or VBusError("Readback confirmed")
            if (
                not self.closing
                and not self.runtime.closing
                and self.data
                and verified.unique_id == unique_id
                and verified.controller == self.data.controller
                and verified.changeset == self.data.changeset
            ):
                # Keep the actual readback as historical evidence if its
                # owner is no longer live. A missing module is not a failure
                # of the other positively identified controls.
                self.data = self.data.after_action(verified, dependents)
                self._pending_names.update(dependents)
                self._pending_weekly_owners.update(owners)
                self._invalidate_uncertain_control(unique_id, verified, error)
            else:
                self.async_set_update_error(error)
            raise HomeAssistantError(
                f"{error}; live identity no longer current"
            ) from error
        self._publish_action(self.data.after_action(verified, dependents))

    def _known_manual_relays(self):
        known = self.data.known_relays if self.data else {}
        return {
            uid
            for uid, cap in known.items()
            if OBSERVED_MODES.get(cap.value) not in (None, "Auto")
        }

    def _prioritize_restored_overrides(self, *, only=None):
        """Restore explicit read demand, never live authority or a mutation."""
        manual = self._known_manual_relays()
        if only is not None:
            manual.intersection_update(only)
        self._pending_relay_recovery.update(manual)
        for uid, record in self.runtime.configuration_changes.items():
            if only is not None and uid not in only:
                continue
            cap = self.data.known_settings.get(uid)
            if cap is not None and isinstance(record, dict) and record.get("pending"):
                self._pending_names.add(cap.setting.name)
                self._pending_weekly_owners.update(cap.owners)
        if self._pending_relay_recovery:
            first_fault = not self._control_recovery
            self._control_recovery = True
            if first_fault:
                self.api.wake_parameter_offer()

    def _prioritize_control_recovery(self, *, request_telemetry=True):
        """Retain exact relay demands, independently of transport counters."""
        first_fault = not self._control_recovery
        self._control_recovery = True
        if first_fault:
            self.api.wake_parameter_offer()
        if first_fault or not self.last_update_success:
            self._pending_relay_recovery.update(self._known_manual_relays())
            if not self._pending_relay_recovery and self.data:
                self._pending_relay_recovery.update(self.data.known_relays)
        # A later property-grant failure must not restart the manual pass
        # while the positively recovered observations are still current.
        self.update_interval = self._recovery_interval()
        if first_fault and request_telemetry and not self.runtime.closing:
            # One request to the existing independent HTTP coordinator.
            # Do not delay the next legal control grant behind HTTP polling.
            self.hass.async_create_task(self.telemetry.async_request_refresh())

    def _request_control_recovery(self, *, scoped=False):
        """Queue read-only recovery, without widening a local fault."""
        if scoped:
            self.update_interval = self._recovery_interval()
        else:
            self._prioritize_control_recovery()
        if not self.runtime.closing:
            self.hass.async_create_task(self.async_request_refresh())

    def _hard_entry_guard(self):
        """Do not start a new physical grant on a closing owner."""
        if self.closing or self.runtime.closing:
            raise GrantNotReady("Owner closing before physical grant entry")

    def _ordinary_entry_guard(self):
        """Yield an unentered ordinary grant to runnable hard work."""
        self._hard_entry_guard()
        if self._queued_actions or (
            self._control_recovery and self.telemetry.last_update_success
        ):
            raise GrantNotReady("Hard work arrived before ordinary grant entry")

    async def _async_physical_grant(
        self,
        kind,
        operation,
        *args,
        scope=None,
        continuation=None,
        plan_identity=None,
        hard_reason=None,
        controller=None,
        changeset=None,
        entry_check=None,
    ):
        """One permit and terminal receipt under the existing async owner."""
        self._check_open()
        if self.runtime.closing:
            raise VBusError("Parameter owner is unloading")
        snapshot = self.data
        base, effective = {
            "operating": ("P1", "P1"),
            "foreground": ("P1", "P1"),
            "promoted_measurement": ("P2", "P1"),
            "measurement": ("P2", "P2"),
            "promoted_static": ("P3", "P2"),
            "static": ("P3", "P3"),
            "inventory": ("P3", "P3"),
            "capture": ("P3", "P3"),
            "calibration": ("P3", "P3"),
        }.get(
            kind,
            ("P0", "P0")
            if hard_reason
            in (
                "action",
                "protocol_test",
                "action_dependency",
                "uncertain_write",
            )
            else ("P1", "P1"),
        )

        def check_ordinary_entry():
            self._ordinary_entry_guard()
            if entry_check is not None:
                entry_check()

        authority = {
            "attempt_id": uuid4().hex,
            "coordinator": self,
            "controller": (
                controller
                if controller is not None
                else getattr(snapshot, "controller", None)
            ),
            "changeset": (
                changeset
                if changeset is not None
                else getattr(snapshot, "changeset", None)
            ),
            "scope": scope if scope is not None else (operation, args),
            "kind": kind,
            "base_priority": base,
            "effective_priority": effective,
            "generation": id(snapshot),
            "hard_reason": hard_reason,
            "continuation": continuation,
            "plan_identity": plan_identity,
            "entry_guard": (
                check_ordinary_entry if kind is not None else self._hard_entry_guard
            ),
        }
        permit = self.api.parameter_permit(**authority)
        before = self.api.parameter_transport_health() or {}
        members = frozenset()
        if kind is not None and self._grant_cycle.shared_wait is not None:
            requests = self._ordinary_requests(snapshot)
            plan = self._ordinary_plan_identity(snapshot, requests, kind)
            if (
                plan is not None
                and plan_identity is not None
                and plan[0] == plan_identity
            ):
                members = plan[1]
        try:
            return await run_parameter_job(
                self.hass, self.api.execute_parameter_grant, permit, operation, *args
            )
        finally:
            # run_parameter_job drains a canceled worker before returning.
            # Account only its actual receipt, including semantic supersession.
            after = self.api.parameter_transport_health() or {}
            served = self._grant_cycle.observe(
                kind, before, after, plan_identity, permit=permit, members=members
            )
            if served and kind is not None:
                self._local_refusal_scope = None
            if self._capture_waiting:
                self._capture_turn.set()
            task = asyncio.current_task()
            if (
                served
                and not self.closing
                and not self.runtime.closing
                and task is not None
                and not task.cancelling()
                and (
                    self._capture_waiting
                    or (
                        kind is not None
                        and (
                            self.has_priority_control_work()
                            or self._ordinary_kind(self.data) is not None
                        )
                    )
                )
            ):
                self.hass.async_create_task(self.async_refresh())

    async def _async_read_ordinary(
        self,
        kind,
        prepare,
        admission,
        *,
        gap,
        wakeup=None,
        shared_wait=None,
        entry_check=None,
    ):
        """Run an exact read and at most one separately admitted resync.

        prepare() derives the live physical operation. It may withdraw the
        demand entirely; cancellation, hard preemption, layout or source
        supersession cannot turn the old attempt into new read authority.
        """
        continuation = None
        original = None
        generation = None
        failure = None

        def candidate():
            plan = prepare()
            return plan[0] if plan else None

        while True:
            async with parameter_read_slot(
                self._lock,
                self.api,
                gap,
                wakeup=wakeup,
                budgeted=True,
                defer_budget=True,
                admission=lambda wait, continuation=continuation: admission(
                    wait, continuation
                ),
                plan_identity=candidate,
                shared_wait=shared_wait if continuation is None else None,
            ) as admitted:
                if not admitted:
                    if failure is not None:
                        raise failure
                    return None
                plan = prepare()
                if plan is None:
                    if failure is not None:
                        raise failure
                    return None
                if continuation is not None:
                    if id(self.data) != generation or plan[0] != original[0]:
                        raise failure
                    plan = original
                else:
                    original = plan
                    generation = id(self.data)
                identity, operation, args = plan
                try:
                    return await self._async_physical_grant(
                        kind,
                        operation,
                        *args,
                        plan_identity=identity,
                        scope=identity,
                        continuation=continuation,
                        entry_check=entry_check,
                    )
                except GrantNotReady:
                    pass
                except VBusTransientError as error:
                    if continuation is not None or error.read_resync is None:
                        raise
                    failure = error
                    continuation = error.read_resync
            # The async owner has been released before any second admission.
            await asyncio.sleep(0)

    async def _async_hard_grant(self, operation, *args, guard=None, **authority):
        """A hard continuation retains logical action, not physical ownership."""
        while True:
            self._check_open()
            if guard is not None:
                guard()
            delay = self.api.parameter_cooldown_remaining()
            if delay > 0:
                await asyncio.sleep(delay)
                continue
            try:
                return await self._async_physical_grant(
                    None, operation, *args, **authority
                )
            except GrantNotReady:
                await asyncio.sleep(0)

    async def _async_mutation_job(
        self, capability, operation, *args, grant_steps=False
    ):
        """Record source renewal evidence for the last positively released write."""
        before = self.api.parameter_transport_health() or {}
        self._post_write_transport_cap = capability
        baseline = self.telemetry.post_write_packet_baseline(capability)

        def guard():
            if not self.telemetry.has_action_identity(capability):
                raise VBusTransientError(
                    "Controller telemetry is unavailable", "telemetry"
                )

        if grant_steps:
            steps = operation(*args, grant_steps=True)
            response = None
            try:
                while True:
                    try:
                        step = (
                            steps.throw(response)
                            if isinstance(response, BaseException)
                            else steps.send(response)
                        )
                    except StopIteration as finished:
                        result = finished.value
                        break
                    try:
                        response = await self._async_hard_grant(
                            step,
                            guard=guard,
                            scope=(capability.unique_id, step.__name__),
                            controller=capability.controller,
                            changeset=capability.changeset,
                            hard_reason="action",
                        )
                    except (OSError, VBusError) as error:
                        response = error
            finally:
                steps.close()
        else:
            result = await self._async_hard_grant(
                operation,
                *args,
                guard=guard,
                scope=capability.unique_id,
                controller=capability.controller,
                changeset=capability.changeset,
                hard_reason="protocol_test",
            )
        after = self.api.parameter_transport_health() or {}
        count = after.get("sessions", 0) - before.get("sessions", 0)
        sessions = after.get("recent_sessions", ())[-count:] if count > 0 else ()
        if (
            sessions
            and any(row["mutation_requests"] for row in sessions)
            and sessions[-1]["success"]
            and sessions[-1]["release_confirmation"]
            in ("controller_offer", "controller_live_packet")
        ):
            # A poll during the transaction may already have renewed a packet.
            # Do not let that intermediate observation satisfy the next grant.
            for device, packets in self.telemetry.post_write_packet_baseline(
                capability
            ).items():
                baseline.setdefault(device, {}).update(packets)
            released_at = datetime.fromisoformat(sessions[-1]["finished_at"])
            self._post_write = capability, baseline, released_at
            self.post_write_status = {
                "status": "waiting_for_renewal",
                "released_at": released_at.isoformat(),
                "timed_sources": len(baseline),
            }
        return result

    @callback
    def async_telemetry_updated(self):
        """Project independent HTTP renewal in the existing listener turn."""
        if self.telemetry.last_update_success:
            self._post_write_ready()
            if self._control_recovery:
                self.api.wake_parameter_offer()
        self.async_update_listeners()

    def _post_write_ready(self):
        """Observe renewal without gating other commands or ordinary reads."""
        if self._post_write is None:
            return True
        capability, baseline, released_at = self._post_write
        observed = find_profile(device_inventory(self.telemetry.action_telemetry))[1]
        replaced = observed is not None and observed != capability.controller
        renewed = not replaced and self.telemetry.post_write_renewed(
            capability, baseline, released_at
        )
        now = datetime.now(UTC)
        # A genuinely missing module must not indefinitely block independent
        # controls once the physical controller has resumed broadcasting.
        # The affected target still needs exact identity and read recovery.
        target_unavailable = (
            not replaced
            and not renewed
            and capability.device != capability.controller
            and now - released_at >= timedelta(seconds=CONTROLLER_INACTIVITY_SECONDS)
            and not self.telemetry.has_action_identity(
                capability, self.telemetry.action_telemetry
            )
            and self.telemetry.post_write_renewed(
                capability, baseline, released_at, controller_only=True
            )
        )
        if not (replaced or renewed or target_unavailable):
            return False
        self._post_write = None
        self.post_write_status = {
            **self.post_write_status,
            "status": (
                "owner_changed"
                if replaced
                else "controller_renewed_target_unavailable"
                if target_unavailable
                else "renewed"
                if baseline
                else "identity_only_untimed"
            ),
            "finished_at": now.isoformat(),
        }
        # HTTP renewal describes monitoring only. It cannot revoke an
        # independently verified VBus value or an established command binding.
        return True

    async def _async_confirm_action_dependencies(
        self, names, owners, *, mutation_verified=True
    ):
        """Reconcile the exact affected observations, without another mutation."""
        if not names and not owners:
            return
        if getattr(self.runtime, "command_only", False):
            # Keep affected controls invalidated and their exact read debt.
            # A confirmed write is not evidence that dependent values changed.
            self._pending_names.update(names)
            self._pending_weekly_owners.update(owners)
            return
        outcome = "Mutation verified" if mutation_verified else "Request rejected"
        # The caller already owns the same coordinator lock as polling and
        # discovery. Do not send a debounced refresh request and return before
        # its dependent controls are ready, or start a competing bus owner.
        previous = self.data
        identity = previous.controller

        def guard():
            self._check_open()
            if (
                self.runtime.closing
                or not self.last_update_success
                or not self.telemetry.last_update_success
                or find_profile(self.telemetry.observed_inventory)[1] != identity
                or self.data is not previous
            ):
                raise VBusError("Action dependency observations superseded")

        try:
            result = await refresh_relay_modes(
                self.telemetry,
                guard=guard,
                interrupt_on_failure=True,
                configuration_hints=self._configuration_hints(),
                catalog=self._configuration_catalog(),
                previous=previous,
                scope=RefreshScope(
                    names=frozenset(names),
                    owners=frozenset(owners),
                    intent="action_dependency",
                ),
                dispatch=partial(
                    self._async_physical_grant,
                    None,
                    hard_reason="action_dependency",
                    controller=identity,
                    changeset=previous.changeset,
                ),
            )
            guard()
            if result.controller != identity or result.changeset != previous.changeset:
                raise VBusError("Controller identity changed during dependency refresh")
        except asyncio.CancelledError:
            if not self.closing and not self.runtime.closing:
                self._pending_names.update(names)
                self._pending_weekly_owners.update(owners)
                self.hass.async_create_task(self.async_request_refresh())
            raise
        except VBusError as error:
            # The write already has independent readback. Do not replay it
            # or report an uncertain write solely because a dependent read
            # failed. Preserve verified readback on a transient secondary
            # failure; an identity/layout failure still withdraws authority.
            observed = find_profile(self.telemetry.observed_inventory)[1]
            missing = observed is None or not self.telemetry.last_update_success
            if observed == identity or missing:
                self._pending_names.update(names)
                self._pending_weekly_owners.update(owners)
            if missing:
                # The verified mutation survives a temporary loss of its
                # owner. Withdraw live authority, retaining only read demand.
                self.async_set_update_error(error)
                self._request_control_recovery()
            elif observed == identity and (
                isinstance(error, VBusTransientError)
                or ERROR_CODES.get(str(error))
                in ("unsupported_parameter", "read_refused")
            ):
                self._request_control_recovery(scoped=True)
            else:
                self.async_set_update_error(error)
            raise HomeAssistantError(
                f"{outcome}; dependent reconciliation incomplete"
            ) from error
        snapshot = result.reconcile(previous)
        known_names = {cap.setting.name for cap in previous.known_settings.values()}
        failed = {
            name
            for name, reason in snapshot.property_reasons.items()
            if (
                reason == "parameter_unavailable"
                or (
                    name in known_names
                    and reason in ("read_refused", "layout_mismatch")
                )
            )
            and (name in names or previous.property_reasons.get(name) != reason)
        }
        # A known dependent with no new observation is not reconciled
        # merely because the scoped grant returned without throwing.
        failed.update(
            snapshot.unresolved_control_reads(previous, names, include_deferred=True)
        )
        unresolved_owners = snapshot.unresolved_weekly_owners(previous, owners)
        if failed or unresolved_owners:
            self._pending_names.difference_update(names)
            # Missing physical owners are still incomplete action evidence,
            # but cannot consume repeated urgent grants. The existing
            # restoration planner re-admits them on valid owner return.
            self._pending_names.update(
                name
                for name in failed
                if snapshot.property_reasons.get(name) != "module_not_observed"
                and not snapshot.discovery_suspended(name)
            )
            self._pending_weekly_owners.difference_update(owners)
            self._pending_weekly_owners.update(unresolved_owners)
            health = self.api.parameter_transport_health() or {}
            if (
                self._pending_names
                or self._pending_weekly_owners
                or health.get("consecutive_transport_failures", 0)
            ):
                self._request_control_recovery(
                    scoped=not health.get("consecutive_transport_failures", 0)
                )
            self._publish_action(snapshot)
            raise HomeAssistantError(f"{outcome}; dependent reconciliation incomplete")
        # Exact reads have settled this debt. Clear it before publication so
        # command-authority listeners do not keep the recovered entities
        # unavailable while native platforms register their new projection.
        self._pending_names.difference_update(names)
        self._pending_weekly_owners.difference_update(owners)
        self._publish_action(snapshot)
        try:
            await self._async_wait_action_entities(
                snapshot,
                {
                    uid
                    for uid in snapshot.configuration.keys()
                    - previous.configuration.keys()
                    if snapshot.configuration[uid].setting.name in names
                    or owners.intersection(snapshot.configuration[uid].owners)
                },
            )
        except asyncio.CancelledError:
            self._pending_names.update(names)
            self._pending_weekly_owners.update(owners)
            self._publish_action(snapshot)
            raise
        except (TimeoutError, VBusError) as error:
            self._pending_names.update(names)
            self._pending_weekly_owners.update(owners)
            self._publish_action(snapshot)
            raise HomeAssistantError(
                f"{outcome}; dependent native entities not ready"
            ) from error

    async def _async_wait_action_entities(self, snapshot, uids):
        """Wait for native platform registration, not a second refresh or write."""
        if not uids:
            return
        registry = er.async_get(self.hass)
        changed = asyncio.Event()

        @callback
        def wake(_event):
            changed.set()

        def ready():
            self._check_open()
            if self.data is not snapshot or not self.telemetry.last_update_success:
                raise VBusError("Dependent entity projection superseded")
            for uid in uids:
                capability = snapshot.configuration[uid]
                entity_id = registry.async_get_entity_id(
                    capability.setting.kind, DOMAIN, uid
                )
                if entity_id is None:
                    return False
                row = registry.async_get(entity_id)
                if row is not None and row.disabled_by is not None:
                    continue
                state = self.hass.states.get(entity_id)
                if state is None or state.state in ("unknown", "unavailable"):
                    return False
            return True

        if ready():
            return
        remove_state = self.hass.bus.async_listen("state_changed", wake)
        remove_registry = self.hass.bus.async_listen("entity_registry_updated", wake)
        try:
            async with asyncio.timeout(10):
                while not ready():
                    await changed.wait()
                    changed.clear()
        finally:
            remove_state()
            remove_registry()

    async def async_close(self):
        self.closing = True
        self.api.wake_parameter_offer()
        self.stop_protocol_test()
        task = self._protocol_test_task
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
        # Drain any already-running command; do not let a replacement owner
        # reconnect before the physical gateway cooldown has elapsed.
        async with self._lock:
            await run_parameter_job(self.hass, self.api.close_parameter_connection)
            await asyncio.sleep(self.api.parameter_cooldown_remaining())

    def _configuration_catalog(self):
        """Resolve static metadata independently from historical observations."""
        identity = self.runtime.catalogue_identity
        if identity is None or not self.data:
            return None
        owner, changeset, catalog = identity
        _, controller = find_profile(self.telemetry.observed_inventory)
        if (
            owner != controller
            or self.data.controller != controller
            or self.data.changeset != changeset
            or not catalog.matches(owner.address, changeset)
        ):
            return None
        return catalog

    def _configuration_hints(self):
        if self.runtime.capture_needs_confirmation:
            return {}
        profile, controller = find_profile(self.telemetry.observed_inventory)
        if not profile:
            return {}
        captures = tuple(
            capture
            for capture in (self.runtime.previous_capture, self.runtime.capture)
            if capture
            and capture.controller == controller
            and capture.changeset == profile.configuration_changeset
        )
        if not captures:
            return {}
        selectors = profile.capture_hint_selectors(self._configuration_catalog())
        hints = {}
        # The previous completed capture avoids temporarily losing controls
        # during a new scan. The newer observations replace previous hints.
        for capture in captures:
            hints.update(
                (name, capture.results[name])
                for name in selectors
                if name in capture.results
            )
        return hints

    def _measurement_plans(self, identity, live, catalog, *, http_failed):
        telemetry = self.telemetry
        # Reuse the same source eligibility plan for reads and HTTP recovery.
        # The catalogue is a typed contract, not authority to assume a module.
        inventory = (
            None
            if http_failed
            else device_inventory(
                {
                    key: endpoint
                    for key, endpoint in live.items()
                    if key not in telemetry.stale_http_keys
                }
            )
        )
        capture = None
        if not self.runtime.capture_needs_confirmation:
            capture = next(
                (
                    candidate
                    for candidate in (
                        self.runtime.capture,
                        self.runtime.previous_capture,
                    )
                    if candidate
                    and candidate.status == "complete"
                    and candidate.controller == identity
                    and candidate.changeset == self.data.changeset
                ),
                None,
            )
        candidates = telemetry_fallback_candidates(
            telemetry.telemetry_observations,
            live,
            telemetry.stale_http_keys,
            identity,
        )
        suppressed = (
            disabled_temperature_routes(
                er.async_entries_for_config_entry(
                    er.async_get(self.hass), telemetry.entry_id
                ),
                dr.async_get(self.hass),
                telemetry.entry_id,
                identity.serial,
                candidates,
                telemetry.equivalent_sensor_groups,
            )
            if candidates
            else set()
        )
        missing = {}
        for key in candidates:
            if key in suppressed or key in getattr(telemetry, "passive_keys", ()):
                continue
            endpoint = telemetry.telemetry_observations[key][0]
            binding = telemetry_read_plan(
                key,
                endpoint,
                identity,
                self.data.changeset,
                catalog,
                inventory,
                capture,
            )
            if binding:
                missing[key] = binding
        return missing

    def _due_measurement_plans(
        self, identity, live, catalog, *, http_failed, retries=None, first_due=None
    ):
        """Use the same eligibility and retry decision for planning and reading."""
        telemetry = self.telemetry
        plans = self._measurement_plans(
            identity, live, catalog, http_failed=http_failed
        )
        context = (
            identity,
            self.data.changeset,
            http_failed,
            getattr(catalog, "digest", None),
        )
        due = measurement_read_due(
            plans,
            self._measurement_retries if retries is None else retries,
            context,
            telemetry.telemetry_observations,
            monotonic(),
            self._measurement_first_due if first_due is None else first_due,
        )
        return plans, due, context

    async def _async_refresh_missing_measurements(
        self,
        identity,
        *,
        http_failed=False,
        attempted=None,
        selected_kind="measurement",
    ):
        """Return exact still-current demand served by a completed read grant."""
        if getattr(self.runtime, "command_only", False):
            return {}
        telemetry = self.telemetry

        def control_pending():
            return self._ordinary_kind(self.data, attempted=attempted) != selected_kind

        if (
            identity is None
            or telemetry.last_update_success == http_failed
            or not self.data
            or self.data.controller != identity
            or (not http_failed and control_pending())
        ):
            return {}
        revision = telemetry.http_revision
        if http_failed:
            owner, layout, catalog = self.runtime.catalogue_identity or (
                None,
                None,
                None,
            )
            if owner != identity or layout != self.data.changeset:
                return {}
            live = {}
        else:
            catalog = self._configuration_catalog()
            live = telemetry.data or {}
        plans, missing, context = self._due_measurement_plans(
            identity, live, catalog, http_failed=http_failed
        )
        telemetry.withdraw_parameter_fallbacks(
            telemetry.fallback_keys.difference(plans)
        )
        if not missing:
            return {}
        changeset = self.data.changeset
        retries = self._measurement_retries
        promoted = self._promoted_measurements(missing) if not http_failed else set()
        if not http_failed:
            missing = self._protected_measurement_plans(
                self.data, catalog, missing, promoted, selected_kind
            )
        missing, _ = bounded_measurement_plan(missing, promoted, selected_kind)
        if not missing:
            return {}
        prior_observations = {
            key: telemetry.telemetry_observations[key] for key in missing
        }

        def still_missing(plans, current):
            if (
                find_profile(telemetry.observed_inventory)[1] != identity
                or self._configuration_catalog() is not catalog
            ):
                return {}
            current_plans = self._measurement_plans(
                identity, current, catalog, http_failed=False
            )
            return {
                key: plan
                for key, plan in plans.items()
                if current_plans.get(key) == plan
                and telemetry.telemetry_observations.get(key) == prior_observations[key]
            }

        def admit_measurement(wait, continuation):
            if (
                self.runtime.closing
                or telemetry.last_update_success == http_failed
                or not self.data
                or self.data.controller != identity
                or self.data.changeset != changeset
            ):
                return False
            if http_failed:
                return telemetry.http_revision == revision
            if continuation is not None:
                return not self.has_priority_control_work(attempted=attempted)
            return not control_pending()

        prepared_missing = {}

        def check_measurement_entry():
            # The worker may still be waiting for an offer after prepare().
            # Compare only the selected evidence, never run HA planners here.
            if telemetry.last_update_success == http_failed or (
                http_failed and telemetry.http_revision != revision
            ):
                raise GrantNotReady("Measurement source changed before entry")
            observations = telemetry.telemetry_observations
            if any(
                observations.get(key) != prior_observations[key]
                for key in prepared_missing
            ):
                raise GrantNotReady("Measurement renewed before physical entry")

        def prepare():
            nonlocal prepared_missing
            if (
                not self.data
                or self.data.controller != identity
                or self.data.changeset != changeset
            ):
                return None
            live = telemetry.data or {}
            current = (
                {
                    key: plan
                    for key, plan in missing.items()
                    if telemetry.telemetry_observations.get(key)
                    == prior_observations[key]
                }
                if http_failed
                else still_missing(missing, live)
            )
            if not current:
                return None
            prepared_missing = current
            names = dict(
                component
                for _, components in current.values()
                for component in components
            )
            stable = telemetry_read_guards(current.values())
            physical = measurement_plan_identity(
                identity, changeset, catalog, current, http_failed
            )
            completion_members = self._measurement_member_identities(
                self.data, catalog, current
            )

            def confirm_measurements(observations):
                completed = set()
                for key, plan in current.items():
                    prior, _ = prior_observations[key]
                    if (
                        telemetry_read_observation(
                            plan, observations, prior.unit, catalog
                        )
                        is not None
                    ):
                        completed.add(completion_members[key])
                return GrantCompletion(
                    physical,
                    frozenset(completion_members.values()),
                    frozenset(completed),
                )

            if http_failed:
                return (
                    physical,
                    partial(
                        self.api.read_temperatures_during_http_failure,
                        completion=confirm_measurements,
                    ),
                    (
                        telemetry.historical_data,
                        identity,
                        names,
                        changeset,
                        catalog,
                        stable or None,
                    ),
                )
            read = partial(
                self.api.read_configuration_batch,
                completion=confirm_measurements,
            )
            catalogue_kinds = (
                "output_percent",
                "heating_target",
                "heating_reason",
                "specialized_input",
            )
            if any(kind in catalogue_kinds for kind, _ in current.values()):
                semantic_names = {
                    name
                    for kind, components in current.values()
                    if kind not in catalogue_kinds
                    for name, _ in components
                }
                read = partial(read, catalog=catalog, semantic_names=semantic_names)
            return (
                physical,
                read,
                (live, identity, names, changeset, None, stable or None),
            )

        def remember_wait(physical):
            current = self._measurement_wait_identity(self.data, selected_kind)
            if current is not None and current[0] == physical:
                self._grant_cycle.defer_shared(selected_kind, current[1])

        try:
            observed = await self._async_read_ordinary(
                selected_kind,
                prepare,
                admit_measurement,
                gap=None if http_failed else self._background_read_gap,
                shared_wait=None if http_failed else remember_wait,
                entry_check=check_measurement_entry,
            )
            if observed is None:
                return {}
        except VBusError:
            observed = {}
        missing = prepared_missing
        # A newer poll is not necessarily a newer measurement. A long grant
        # can span several identical cached HTTP packets.
        if (
            self.runtime.closing
            or telemetry.last_update_success == http_failed
            or (http_failed and telemetry.http_revision != revision)
            or not self.data
            or self.data.controller != identity
            or self.data.changeset != changeset
        ):
            return {}
        if not http_failed:
            missing = still_missing(missing, telemetry.data or {})
        if not missing:
            return {}
        results = {}
        for key, plan in missing.items():
            prior, stamp = telemetry.telemetry_observations[key]
            decoded = telemetry_read_observation(plan, observed, prior.unit, catalog)
            if decoded is None:
                retry = retries.get(key, ())
                exact_read = any(
                    (row := observed.get(name)) is not None
                    and row.status == "read_refused"
                    and row.index == index
                    for name, index in plan[1]
                )
                if not http_failed and exact_read and stamp is not None:
                    attempts = 2 if len(retry) == 5 else 1
                    self._measurement_retries[key] = (
                        context,
                        plan,
                        stamp,
                        attempts,
                        monotonic()
                        + (MEASUREMENT_RETRY_BACKOFF_SECONDS if attempts == 2 else 0),
                    )
                elif len(retry) == 5:
                    # An attempted but still incomplete promoted demand is
                    # ordinary P2 again. Preserve its original observation.
                    self._measurement_retries[key] = (
                        context,
                        plan,
                        stamp,
                        2,
                        monotonic()
                        + (
                            MEASUREMENT_RETRY_BACKOFF_SECONDS
                            if measurement_lookup_unresolved(plan, observed)
                            else 0
                        ),
                    )
                elif measurement_lookup_unresolved(plan, observed):
                    self._measurement_retries[key] = (
                        context,
                        plan,
                        stamp,
                        monotonic() + MEASUREMENT_RETRY_BACKOFF_SECONDS,
                    )
                continue
            retries.pop(key, None)
            results[key] = decoded
        telemetry.publish_parameter_fallbacks(missing, results, identity, changeset)
        # Match the canonical observation after publication. A receipt is
        # service evidence, not an extension of observation freshness.
        return {
            key: (context, plan, telemetry.telemetry_observations[key])
            for key, plan in missing.items()
            if all(name in observed for name, _ in plan[1])
        }

    def _ordinary_requests(self, snapshot, *, now=None):
        """Use the shared fair projection to adapt exact operating targets."""
        now = now or datetime.now(UTC)
        interval = self._operational_refresh_interval()
        lead = self._operational_refresh_lead()
        preparation = {}
        preview = self._ordinary_requests_for_interval(
            snapshot,
            now=now,
            interval=interval,
            lead=lead,
            persist_targets=False,
            preparation=preparation,
        )
        project = getattr(self, "_project_next_operating_grant", None)
        projection = project(snapshot, preview, now) if callable(project) else None
        member_projection = projection.get("member_targets", {}) if projection else {}
        self._next_operating_projection = (
            {key: value for key, value in projection.items() if key != "member_targets"}
            if projection
            else projection
        )
        return self._ordinary_requests_for_interval(
            snapshot,
            now=now,
            interval=interval,
            lead=lead,
            member_projection=member_projection,
            preparation=preparation,
        )

    def _ordinary_requests_for_interval(
        self,
        snapshot,
        *,
        now=None,
        interval,
        lead,
        persist_targets=True,
        member_projection=None,
        preparation=None,
    ):
        """Derive runnable exact work from the existing observation owners.

        This is a projection, not a second request queue. In particular a
        source event can withdraw a missing measurement before acquisition.
        """
        if (
            snapshot is None
            or not snapshot.controller
            or not self.telemetry.last_update_success
            or getattr(self.runtime, "command_only", False)
        ):
            return {}
        now = now or datetime.now(UTC)
        clock = monotonic()
        # Preview and projected targets share one synchronous live context.
        # Never retain this preparation beyond the current request evaluation.
        if preparation is None:
            preparation = {}
        if "disabled" not in preparation:
            preparation["disabled"] = disabled_static_setting_names(
                snapshot,
                er.async_entries_for_config_entry(
                    er.async_get(self.hass), self.telemetry.entry_id
                ),
                dr.async_get(self.hass),
                self.telemetry.entry_id,
            )
        disabled = preparation["disabled"]
        resumed = {
            name
            for name, reason in snapshot.property_reasons.items()
            if reason == "monitoring_disabled" and name not in disabled
        }
        live = self.telemetry.observed_inventory
        catalog = self._configuration_catalog()
        if "restored_static" not in preparation:
            preparation["restored_static"] = snapshot.restoration_read_names(
                first_attempt=True,
                inventory=live,
                catalog=catalog,
                resumed_names=resumed,
                priority="P3",
            )
        restored_static = preparation["restored_static"]
        targets = self._anchor_operating_targets(
            snapshot,
            now=now,
            clock=clock,
            interval=interval,
            lead=lead,
            member_projection=member_projection,
            persist=persist_targets,
        )
        due = snapshot.due_scope(
            now,
            interval,
            self.static_refresh_interval,
            lead=lead,
            excluded_names=disabled,
            restored_static=restored_static,
            planned=targets,
            clock=clock,
        )
        if "recovery" not in preparation:
            objects, retry_names = snapshot.failed_recovery_scope(
                disabled, inventory=live, catalog=catalog, resumed_names=resumed
            )
            promoted_names, promoted_objects = (
                snapshot.first_refused_read_retry(
                    disabled,
                    inventory=live,
                    catalog=catalog,
                    resumed_names=resumed,
                    operating_names=retry_names,
                )
                if snapshot.retry_counts
                else (frozenset(), frozenset())
            )
            preparation["recovery"] = (
                objects,
                retry_names,
                promoted_names,
                promoted_objects,
            )
        objects, retry_names, promoted_names, promoted_objects = preparation["recovery"]
        requests = {}
        operating = (due.names - due.static_names) | retry_names
        if operating or due.relays:
            requests["operating"] = RefreshScope(
                names=operating,
                relays=due.relays,
                relay_members=due.relay_members,
                monitoring_disabled=disabled,
                routine=True,
            )
        static = due.static_names - retry_names - promoted_names
        disabled_pending = any(
            cap.setting.name in disabled
            and snapshot.property_reasons.get(cap.setting.name)
            not in ("monitoring_disabled", "inactive", "layout_mismatch")
            for cap in snapshot.configuration.values()
        )
        if static or disabled_pending:
            requests["static"] = RefreshScope(
                names=static, monitoring_disabled=disabled, routine=True
            )
        if promoted_names:
            requests["promoted_static"] = RefreshScope(
                names=promoted_names,
                monitoring_disabled=disabled,
                routine=True,
            )
        boundary = self._hardware_refresh_after
        if boundary is None:
            saved_boundary = snapshot.hardware_refresh_after
            boundary = (
                saved_boundary
                if saved_boundary is not None
                and (
                    snapshot.inventory_rotation_pending(saved_boundary)
                    or snapshot.hardware_pending
                )
                else None
            )
        full_due = (
            self._last_full_attempt is None
            or snapshot.inventory_rotation_pending(boundary)
            or monotonic() - self._last_full_attempt
            >= self.structural_refresh_interval.total_seconds()
        )
        rotate = full_due
        hardware_only = snapshot.hardware_pending and not rotate
        if rotate and boundary is None:
            boundary = now
        objects = objects - promoted_objects
        if rotate or hardware_only or objects:
            requests["inventory"] = RefreshScope(
                objects=frozenset() if rotate or hardware_only else objects,
                relays=(
                    rotate
                    and snapshot.inventory_cursor is None
                    and snapshot.inventory_pending is None
                    and (
                        not snapshot.capabilities
                        or (
                            not snapshot.selector_coverage["pending"]
                            and not snapshot.cached_selectors
                        )
                    )
                ),
                rotate_inventory=rotate,
                hardware_only=hardware_only,
                hardware_refresh_after=boundary if rotate or hardware_only else None,
                selector_renew_after=boundary if rotate else None,
                monitoring_disabled=disabled,
                routine=True,
            )
        if "measurement" not in preparation:
            _, missing, _ = self._due_measurement_plans(
                snapshot.controller,
                self.telemetry.data or {},
                catalog,
                http_failed=False,
            )
            preparation["measurement"] = (
                missing,
                self._promoted_measurements(missing),
            )
        missing, promoted = preparation["measurement"]
        if promoted:
            requests["promoted_measurement"] = None
        if missing.keys() - promoted:
            requests["measurement"] = None
        if self._capture_waiting:
            requests["foreground" if self.runtime.capture_foreground else "capture"] = (
                None
            )
        if "calibration" not in preparation:
            preparation["calibration"] = bool(
                self.runtime.performance_test.due(now)
                and not self._calibration_block_reason(snapshot)
                and self.runtime.performance_test.peek_plan(snapshot, live, now)
            )
        if preparation["calibration"]:
            requests["calibration"] = None
        if self._grant_cycle.shared_wait is not None:
            kind, _ = self._grant_cycle.shared_wait
            if kind in ("operating", "static", "promoted_static") and kind in requests:
                requests[kind] = self._protected_discovery_scope(
                    snapshot, kind, requests[kind]
                )
        return requests

    def _measurement_member_identities(self, snapshot, catalog, missing):
        return {
            key: plan_identity(
                "measurement_member",
                snapshot.controller,
                snapshot.changeset,
                id(catalog),
                str(key),
                plan,
                self.telemetry.telemetry_observations[key],
            )
            for key, plan in missing.items()
        }

    def _protected_measurement_plans(self, snapshot, catalog, missing, promoted, kind):
        wait = self._grant_cycle.shared_wait
        if wait is None or wait[0] != kind:
            return missing
        identities = self._measurement_member_identities(snapshot, catalog, missing)
        protected = {
            key: plan
            for key, plan in missing.items()
            if identities[key] in wait[1]
            and (key in promoted) == (kind == "promoted_measurement")
        }
        return protected or missing

    def _measurement_wait_identity(self, snapshot, kind):
        """Re-derive the exact currently eligible measurement and its generation."""
        if (
            kind not in ("measurement", "promoted_measurement")
            or snapshot is None
            or self.data is None
            or not self.telemetry.last_update_success
            or snapshot.controller != self.data.controller
            or snapshot.changeset != self.data.changeset
        ):
            return None
        catalog = self._configuration_catalog()
        retries = dict(self._measurement_retries)
        _, missing, _ = self._due_measurement_plans(
            snapshot.controller,
            self.telemetry.data or {},
            catalog,
            http_failed=False,
            retries=retries,
            first_due=dict(self._measurement_first_due),
        )
        promoted = self._promoted_measurements(missing, retries=retries)
        identities = self._measurement_member_identities(snapshot, catalog, missing)
        protected = self._protected_measurement_plans(
            snapshot, catalog, missing, promoted, kind
        )
        plans, _ = bounded_measurement_plan(protected, promoted, kind)
        if not plans:
            return None
        physical = measurement_plan_identity(
            snapshot.controller, snapshot.changeset, catalog, plans, False
        )
        eligible = {
            key: plan
            for key, plan in missing.items()
            if (key in promoted) == (kind == "promoted_measurement")
        }

        selected_members = frozenset(identities[key] for key in plans)
        eligible_members = frozenset(identities[key] for key in eligible)
        return physical, selected_members, eligible_members

    def _discovery_member_identities(self, snapshot, scope):
        """Identify due generations using the same evidence as wait selection."""
        relays = {}
        if scope.relays:
            inventory = device_inventory(self.telemetry.data or {})
            relays = {
                uid: plan_identity(
                    "relay_member",
                    snapshot.controller,
                    uid,
                    snapshot.capabilities[uid],
                    snapshot.observation_times.get(uid),
                )
                for uid in scope.relay_members
                if uid in snapshot.capabilities
                and snapshot.capabilities[uid].controller == snapshot.controller
                and find_device(inventory, snapshot.capabilities[uid].group.address)
                == snapshot.capabilities[uid].device
            }
        members = {}
        for uid, cap in snapshot.known_settings.items():
            if cap.setting.name not in scope.names:
                continue
            stamp = snapshot.observation_times.get(uid)
            if uid in snapshot.retained_settings and uid not in snapshot.configuration:
                stamp = snapshot.retained_settings[uid][1]
            members[uid] = plan_identity(
                "setting_member",
                snapshot.controller,
                uid,
                cap.setting.observation_contract,
                cap.controller,
                cap.device,
                cap.owners,
                cap.active_owners,
                cap.program_reference,
                cap.reference_context,
                cap.assignment_observations,
                stamp,
            )
        return members, relays

    def _protected_discovery_scope(self, snapshot, kind, scope):
        wait = self._grant_cycle.shared_wait
        if wait is None or wait[0] != kind:
            return scope
        settings, relays = self._discovery_member_identities(snapshot, scope)
        names = frozenset(
            snapshot.known_settings[uid].setting.name
            for uid, identity in settings.items()
            if identity in wait[1]
        )
        relay_members = frozenset(
            uid for uid, identity in relays.items() if identity in wait[1]
        )
        if not names and not relay_members:
            return scope
        return replace(
            scope,
            names=names,
            relays=bool(relay_members),
            relay_members=relay_members,
            static_names=scope.static_names & names,
        )

    def _discovery_wait_identity(self, snapshot, kind, requests):
        """Re-derive exact due members of the first physical discovery grant."""
        if (
            kind not in ("operating", "static", "promoted_static")
            or snapshot is None
            or self.data is None
            or not self.telemetry.last_update_success
            or snapshot.controller != self.data.controller
            or snapshot.changeset != self.data.changeset
        ):
            return None
        scope = requests.get(kind)
        if scope is None or not (scope.names or scope.relay_members):
            return None
        catalog = self._configuration_catalog()
        plans = self.api.planned_relay_discovery_grants(
            self.telemetry.data or {},
            configuration_hints=self._configuration_hints(),
            catalog=catalog,
            previous=snapshot,
            scope=scope,
        )
        if not plans:
            return None
        physical, settings = plans[0]
        members, relays = self._discovery_member_identities(snapshot, scope)
        if not settings and scope.relays:
            identities = frozenset(relays.values())
            return (physical, identities, identities) if identities else None
        selected = set()
        for uid, cap in snapshot.known_settings.items():
            if uid not in members:
                continue
            if cap.setting in settings:
                selected.add(uid)
        if not selected:
            return None
        return (
            physical,
            frozenset(members[uid] for uid in selected),
            frozenset(members.values()),
        )

    def _calibration_wait_identity(self, snapshot):
        """Preview the existing calibration owner's exact current trial."""
        if (
            snapshot is None
            or self.data is None
            or not self.telemetry.last_update_success
            or snapshot.controller != self.data.controller
            or snapshot.changeset != self.data.changeset
        ):
            return None
        test = self.runtime.performance_test
        now = datetime.now(UTC)
        if not test.due(now) or self._calibration_block_reason(snapshot):
            return None
        names = test.peek_plan(snapshot, self.telemetry.observed_inventory, now)
        if not names:
            return None
        timing = self.api.parameter_timing()
        candidate = (
            test.peek_probe_candidate(
                snapshot,
                timing["minimum_cooldown_seconds"],
                timing["default_idle_seconds"],
            )
            if timing
            else None
        )
        physical = plan_identity(
            "calibration",
            snapshot.controller,
            snapshot.changeset,
            tuple(sorted(names.items())),
            candidate,
        )
        member = plan_identity(
            "calibration_member",
            id(test),
            test.request_generation,
            test.started_at,
            test.active_profile_context,
            test.recovery_at,
            len(test.samples),
            physical,
        )
        members = frozenset({member})
        return physical, members, members

    def _capture_wait_identity(self, snapshot, kind):
        """Re-derive the current batch from the existing capture owner."""
        capture = self.runtime.capture
        task = self.runtime.capture_task
        expected = "foreground" if self.runtime.capture_foreground else "capture"
        if (
            kind != expected
            or not self._capture_waiting
            or self.runtime.stop_capture
            or not self.telemetry.last_update_success
            or snapshot is None
            or self.data is None
            or capture is None
            or task is None
            or task.done()
            or (capture.controller, capture.changeset)
            != (snapshot.controller, snapshot.changeset)
            or (snapshot.controller, snapshot.changeset)
            != (self.data.controller, self.data.changeset)
        ):
            return None
        batch = capture.next_batch()
        if not batch:
            return None
        names = {definition.name: definition.index for definition in batch}
        physical, _ = capture_read_plan(capture, names)
        member = plan_identity("capture_batch", id(capture), capture.offset, physical)
        members = frozenset({member})
        return physical, members, members

    def _promoted_measurements(self, missing, *, retries=None):
        if retries is None:
            retries = self._measurement_retries
        return {
            key
            for key in missing
            if len(retries.get(key, ())) == 5 and retries[key][-2] == 1
        }

    def _ordinary_plan_identity(self, snapshot, requests, kind):
        """Re-derive the selected physical plan from its existing owner."""
        if kind in ("measurement", "promoted_measurement"):
            return self._measurement_wait_identity(snapshot, kind)
        if kind == "calibration":
            return self._calibration_wait_identity(snapshot)
        if kind in ("foreground", "capture"):
            return self._capture_wait_identity(snapshot, kind)
        return self._discovery_wait_identity(snapshot, kind, requests)

    def _ordinary_wait_members(self, snapshot, requests, kind):
        plan = self._ordinary_plan_identity(snapshot, requests, kind)
        return plan[1] if plan is not None else frozenset()

    def _ordinary_kind(self, snapshot, *, attempted=None, requests=None):
        """Only actual healthy ordinary receipts may advance the fair cursor."""
        if self.has_priority_control_work(attempted=attempted):
            return None
        health = self.api.parameter_transport_health() or {}
        if transport_requires_control_recovery(health):
            return None
        requests = self._ordinary_requests(snapshot) if requests is None else requests
        if self._grant_cycle.shared_wait is not None:

            def current(kind):
                return self._ordinary_wait_members(snapshot, requests, kind)

            return self._grant_cycle.choose(requests, current_wait=current)
        return self._grant_cycle.choose(requests)

    def _calibration_block_reason(self, snapshot):
        """One eligibility policy for commissioning, reservation and execution."""
        if self._control_recovery or self._pending_relay_recovery:
            return "transport_fault"
        if self.has_priority_control_work() or (
            self.api.parameter_transport_health() or {}
        ).get("post_write_recovery", False):
            return "control_work_pending"
        if (
            not snapshot
            or not snapshot.controller
            or not self.telemetry.last_update_success
        ):
            return "http_not_current"
        # Optional unresolved inventory is not a failed live control.
        # Known missing controls and an unscoped incomplete refresh still
        # block calibration; do not make a new scan the prerequisite.
        if (snapshot.incomplete or snapshot.failed_objects) and (
            not snapshot.failed_objects
            or snapshot.restoration_read_names(priority="P1")
            or snapshot.known_relays.keys() - snapshot.capabilities.keys()
        ):
            return "unresolved_controls"
        if any(cap.current_option != "Auto" for cap in snapshot.known_relays.values()):
            return "manual_override"
        # A confirmed mutation's HTTP packet-renewal observation is separate
        # from exact write verification and transport recovery. On a currently
        # untimed source it cannot become a runnable timed obligation. Keep
        # the pending renewal evidence truthful, but do not deny read-only
        # calibration forever waiting for an unavailable timestamp.
        if (
            self._post_write is not None
            and self.telemetry.http_timing_evidence(self.telemetry.data or {})[0]
            is not None
        ):
            return "control_work_pending"
        if self.telemetry.http_timing.active:
            return "http_calibration"
        return None

    async def async_commission(self):
        """Prioritize the existing bounded read-only benchmark before capture."""
        if getattr(self.runtime, "command_only", False):
            return
        test = self.runtime.performance_test
        async with self._lock:
            if test.commissioning_status != "not_started":
                return
            snapshot = self.data
            if self.runtime.closing or self.closing:
                test.commissioning_status = "deferred"
                return
            # A temporary recovery or manual override defers commissioning,
            # even when recurring recalibration is disabled.
            test.request()
            if (
                not self.last_update_success
                or not self.telemetry.last_update_success
                or self._calibration_block_reason(snapshot)
            ):
                test.commissioning_status = "deferred"
                return
            self._sync_transport_timing(snapshot)
            warm = test.prepare_warm_verification(snapshot, self.api.parameter_timing())
            self._commissioning = True
            test.commissioning_status = "running"
            previous = test.latest

        try:
            # Warm startup rechecks the retained setting with three real
            # grants. Cold startup can explore the existing four stages.
            # Unfinished evidence continues through ordinary polling.
            limit = PERFORMANCE_REPEATS if warm else 4 * PERFORMANCE_REPEATS
            for _ in range(limit):
                if self.runtime.closing or self.closing:
                    break
                if self.api.parameter_load_wait() > 0:
                    test.wait_reason = "communication_load_limit"
                    return
                before = len(test.samples)
                try:
                    await self._async_performance_step(
                        snapshot, snapshot, commissioning=True
                    )
                except UpdateFailed:
                    # An optional measurement failure must not block native
                    # startup. The existing recovery path owns actual faults.
                    test.commissioning_status = "deferred"
                    return
                if test.latest is not previous:
                    return
                if len(test.samples) <= before:
                    break
        finally:
            self._commissioning = False
            if test.commissioning_status == "running":
                if test.active and (self.runtime.closing or self.closing):
                    test.finish("entry_unloaded", datetime.now(UTC))
                test.commissioning_status = "deferred"

    async def _async_performance_cycle(self, snapshot, expected_snapshot):
        """Offer one probe only; a subsequent probe must win selection again."""
        return await self._async_performance_step(snapshot, expected_snapshot)

    def _complete_performance(self, snapshot, candidate, transport):
        test = self.runtime.performance_test
        test.prepare_margin_confirmation(
            snapshot,
            candidate,
            transport.get("default_idle_seconds", 10),
        )
        self._sync_transport_timing(snapshot)
        test.resolve_commissioning(self.api.parameter_timing())
        if not test.requested and test.recovery_at is None:
            test.clear_probe_retry()
        # Publish the applied profile before another grant or HTTP poll.
        self.runtime.notify_capture()

    async def _async_performance_step(
        self,
        snapshot,
        expected_snapshot,
        *,
        commissioning=False,
    ):
        """One bounded benchmark grant through the existing parameter owner."""
        if getattr(self.runtime, "command_only", False):
            return
        test = self.runtime.performance_test
        now = datetime.now(UTC)
        if not test.due(now):
            return
        if self.runtime.closing:
            return
        reason = self._calibration_block_reason(snapshot)
        if reason in ("transport_fault", "manual_override", "http_not_current"):
            test.finish(reason, now)
            return
        if reason or self._lock.locked():
            test.wait_reason = reason or "control_work_pending"
            return
        transport = self.api.parameter_timing()
        # No verified HTTP timing profile is required for a VBus trial.
        # A concurrent optional HTTP calibration is deferred by the shared
        # eligibility rule, not by a second scheduling mechanism.
        candidate = None
        if transport:
            candidate = test.probe_candidate(
                snapshot,
                transport["minimum_cooldown_seconds"],
                transport["default_idle_seconds"],
            )
        admission_reason = None

        def admit_probe(wait):
            nonlocal admission_reason
            admission_reason = None
            if self.runtime.closing or self.data is not expected_snapshot:
                admission_reason = "context_changed"
            elif reason := self._calibration_block_reason(snapshot):
                admission_reason = reason
            elif self._ordinary_kind(snapshot) != "calibration":
                admission_reason = "ordinary_grant_owed"
            return admission_reason is None

        def probe_identity(names):
            return plan_identity(
                "calibration",
                snapshot.controller,
                snapshot.changeset,
                tuple(sorted(names.items())),
                candidate,
            )

        def confirm_calibration(observations):
            identity = probe_identity(names)
            expected = {
                plan_identity("calibration_member", identity, name, index)
                for name, index in names.items()
            }
            completed = {
                plan_identity("calibration_member", identity, name, index)
                for name, index in names.items()
                if (
                    (row := observations.get(name)) is not None
                    and row.status == "read"
                    and row.index == index
                    and type(row.value) is int
                )
            }
            return GrantCompletion(identity, frozenset(expected), frozenset(completed))

        def candidate_identity():
            return probe_identity(
                test.peek_plan(
                    snapshot,
                    device_inventory(self.telemetry.data or {}),
                    datetime.now(UTC),
                )
            )

        def remember_wait(physical):
            current = self._calibration_wait_identity(self.data)
            if current is not None and current[0] == physical:
                self._grant_cycle.defer_shared("calibration", current[1])

        async with parameter_read_slot(
            self._lock,
            self.api,
            None if commissioning else self._background_read_gap,
            budgeted=True,
            defer_budget=True,
            admission=admit_probe,
            plan_identity=candidate_identity,
            shared_wait=remember_wait,
            **({"probe_gap": candidate} if candidate is not None else {}),
        ) as admitted:
            if not admitted:
                test.wait_reason = admission_reason or "communication_load_limit"
                return
            # This is read-only and the native VBus batch independently
            # verifies controller, schema and exact parameter indices. A
            # valid cached HTTP observation is not fresh write authority,
            # but ageing during a slow grant is not a communication fault.
            live = (
                self.telemetry.data or {} if self.telemetry.last_update_success else {}
            )
            inventory = device_inventory(live)
            if (
                not snapshot.controller
                or find_profile(inventory)[1] != snapshot.controller
            ):
                test.finish("http_not_current", now)
                return
            names = test.plan(snapshot, inventory, now)
            if not names:
                return
            before = self.api.parameter_transport_health() or {}

            def http_coverage(data):
                fields = (
                    set(data)
                    - self.telemetry.unobserved_module_keys
                    - self.telemetry.fallback_keys
                )
                return fields, fields & self.telemetry.stale_http_keys

            fields_before, stale_before = http_coverage(live)
            started = monotonic()
            observations = {}
            error = None
            reason = None
            try:
                observations = await self._async_physical_grant(
                    "calibration",
                    partial(
                        self.api.read_configuration_batch,
                        catalog=self._configuration_catalog(),
                        completion=confirm_calibration,
                    ),
                    live,
                    snapshot.controller,
                    names,
                    snapshot.changeset,
                    *(() if candidate is None else (None, None, candidate)),
                    plan_identity=probe_identity(names),
                )
            except GrantNotReady:
                test.wait_reason = "transport_wait"
                return
            except VBusTransientError as caught:
                error = caught
                reason = "transport_fault"
            except VBusError as caught:
                error = caught
                reason = "parameter_access_error"
            after = self.api.parameter_transport_health() or {}
            live_after = (
                self.telemetry.data or {} if self.telemetry.last_update_success else {}
            )
            inventory_after = device_inventory(live_after)
            if (
                not self.telemetry.last_update_success
                or find_profile(inventory_after)[1] != snapshot.controller
            ):
                reason = reason or "http_not_current"
            elif not set(names.items()) <= set(
                performance_parameters(snapshot, inventory_after)
            ):
                _LOGGER.debug("VBus benchmark parameter mapping changed during grant")
                reason = reason or "context_changed"
            fields_after, stale_after = http_coverage(live_after)
            if fields_before - fields_after or (
                (stale_after - stale_before) & fields_before
            ):
                reason = reason or "http_coverage_degraded"
            actual_gap = after.get("last_inter_grant_seconds")
            probe_receipt = next(
                (
                    row
                    for row in reversed(after.get("recent_sessions", ()))
                    if row.get("attempt_id") == before.get("sessions", 0) + 1
                ),
                None,
            )
            receipt_identity = (
                probe_receipt.get("plan_identity")
                if probe_receipt is not None
                else None
            )
            probe = None
            if (
                candidate is not None
                and actual_gap is not None
                and after.get("sessions", 0) == before.get("sessions", 0) + 1
                and probe_receipt is not None
                and probe_receipt.get("request_kind") == "calibration"
                and probe_receipt.get("physical_grants") == 1
                and probe_receipt.get("healthy_grant") is True
                and probe_receipt.get("timing_probe_gap") == candidate
                and isinstance(receipt_identity, tuple)
                and len(receipt_identity) == 2
                and receipt_identity[0] == probe_identity(names)
            ):
                probe = {
                    "candidate": candidate,
                    "actual_gap": actual_gap,
                    "probe_gap_applied": True,
                    "margin_confirmed": test.margin_confirmed(candidate),
                }
            test.record(
                names,
                observations,
                before,
                after,
                monotonic() - started,
                (len(fields_before), len(stale_before)),
                (len(fields_after), len(stale_after)),
                reason,
                timing=probe,
            )
            if not test.active:
                if (
                    candidate is not None
                    and self.telemetry.last_update_success
                    and find_profile(inventory_after)[1] == snapshot.controller
                    and (
                        getattr(error, "phase", None)
                        in ("acquire", "response", "release")
                        or after.get("read_resync_attempts", 0)
                        > before.get("read_resync_attempts", 0)
                    )
                ):
                    test.retry_after_timing_fault(
                        snapshot, candidate, datetime.now(UTC)
                    )
                elif test.latest and test.latest["reason"] == "context_changed":
                    test.clear_probe_retry()
                    test.request()
                elif test.latest and test.latest["status"] == "complete":
                    self._complete_performance(snapshot, candidate, transport)
            safe_no_entry = bool(
                after.get("sessions", 0) > before.get("sessions", 0)
                and after.get("consecutive_transport_failures", 0)
                and not transport_requires_control_recovery(after)
            )
            if transport_requires_control_recovery(after) or (
                _parameter_grant_failed(error) and not safe_no_entry
            ):
                self._prioritize_control_recovery()
            elif error is not None and safe_no_entry:
                _LOGGER.warning("Ordinary VBus grant did not enter: %s", error)
            elif error is not None:
                raise UpdateFailed(str(error)) from error
            return after.get("sessions", 0) > before.get("sessions", 0)

    async def _async_restore_initial_observations(self):
        """Restore history once; rebind only unresolved archived observations."""
        if not self._observations_restored:
            catalogue = self.runtime.catalogue_identity
            self._observations_rebind_pending = await _async_restore_observations(
                self.hass, self.runtime
            )
            # Catalogue acquisition may finish while the executor is decoding
            # the previous evidence. Preserve the requested next rebind.
            self._observations_restored = not (
                self._observations_rebind_pending
                and self.runtime.catalogue_identity != catalogue
            )

    async def _async_update_data(self):
        def disabled_settings(snapshot):
            return disabled_static_setting_names(
                snapshot,
                er.async_entries_for_config_entry(
                    er.async_get(self.hass), self.telemetry.entry_id
                ),
                dr.async_get(self.hass),
                self.telemetry.entry_id,
            )

        # The explicitly enabled isolation test admits bootstrap once, then
        # only foreground commands. A failed or invalidated state is never
        # promoted to live authority simply by returning retained data.
        if getattr(self.runtime, "command_only", False) and (
            self._command_only_bootstrapped
        ):
            async with self._lock:
                if (
                    self.closing
                    or self.runtime.closing
                    or not self.last_update_success
                    or not self.telemetry.last_update_success
                    or self.data is None
                    or self.data.controller
                    != find_profile(self.telemetry.observed_inventory)[1]
                ):
                    raise UpdateFailed(
                        "Command-only test requires current bootstrap identity"
                    )
                return self.data
        # Planning and fault decisions use the completed action, not the
        # health of an intermediate transport session.
        if self.runtime.closing:
            raise UpdateFailed("Parameter owner is unloading")
        async with self._lock:
            if self.runtime.closing:
                raise UpdateFailed("Parameter owner is unloading")
            # HTTP renewal is observation evidence, not VBus grant authority.
            self._post_write_ready()
            await self._async_restore_initial_observations()
            if self.runtime.closing:
                raise UpdateFailed("Parameter owner is unloading")
            test = self.runtime.performance_test
            if test.active:
                if self._control_recovery or self._pending_relay_recovery:
                    test.finish("transport_fault", datetime.now(UTC))
                elif not self.telemetry.last_update_success:
                    test.finish("http_not_current", datetime.now(UTC))
                elif not self.last_update_success:
                    test.finish("parameter_access_error", datetime.now(UTC))
            http_failed = not self.telemetry.last_update_success
            if http_failed:
                self._sync_transport_timing(None)
            # Control recovery needs a current bulk HTTP identity and cannot
            # progress during its outage. The independent read-only fallback
            # re-identifies the gateway and checks the live parameter layout.
            # Pending control demand neither grants nor blocks that read.
            fallback_identity = (
                self.data.controller if http_failed and self.data else None
            )
        if http_failed:
            # The independent HTTP owner can recover while waiting for the
            # optional, positively re-identified temperature grant.
            if fallback_identity is not None:
                await self._async_refresh_missing_measurements(
                    fallback_identity, http_failed=True
                )
            async with self._lock:
                if not self.telemetry.last_update_success:
                    # Use the existing HTTP outage cadence; do not drive a
                    # second bulk poll loop while control recovery is blocked.
                    self.update_interval = timedelta(seconds=MIN_SCAN_INTERVAL)
                    raise UpdateFailed(
                        "Controller telemetry is unavailable"
                    ) from VBusTransientError(
                        "Controller telemetry is unavailable", "telemetry"
                    )

        async with self._lock:
            if self.runtime.closing or self.closing:
                raise UpdateFailed("Parameter owner is unloading")
            if not self.telemetry.last_update_success:
                raise UpdateFailed(
                    "Controller telemetry is unavailable"
                ) from VBusTransientError(
                    "Controller telemetry is unavailable", "telemetry"
                )
            if (
                self.data
                and self.data.controller is not None
                and self.data.controller
                == find_profile(self.telemetry.observed_inventory)[1]
            ):
                # A returning exact owner rejoins P1 before either capture
                # handoff or commissioning can yield this turn.
                self._pending_relay_recovery.update(
                    self.data.returning_relay_recovery(
                        self.telemetry.observed_inventory
                    )
                )
            # A replaced controller or temporarily missing local archive can
            # recover on normal polling. No additional VBus session is opened.
            if (
                self.data
                and self.data.controller
                and not self._control_recovery
                and not self._pending_relay_recovery
                and self._configuration_catalog() is None
            ):
                try:
                    controller, source = _catalog_identity(self.runtime)
                    catalog = await _async_catalog(
                        self.hass, source, runtime=self.runtime
                    )
                    if _remember_catalogue(self.runtime, controller, source, catalog):
                        await self._async_restore_initial_observations()
                except (CatalogError, VBusError, OSError, ValueError):
                    # Keep the last valid catalogue and historical checkpoint
                    # intact; normal telemetry and relay refresh remain independent.
                    pass
            previous = self.data
            identity = find_profile(self.telemetry.observed_inventory)[1]
            same_owner = previous is not None and previous.controller == identity
            if previous and previous.controller and identity is None:
                # Missing or ambiguous evidence cannot authorize a command,
                # but it is not proof that the original owner was replaced.
                # Preserve all pending reads until that owner can be checked.
                self._sync_transport_timing(None)
                self._prioritize_control_recovery()
                self.update_interval = timedelta(seconds=MIN_SCAN_INTERVAL)
                raise UpdateFailed("Controller telemetry is unavailable")
            self._sync_transport_timing(previous)
            health = self.api.parameter_transport_health() or {}
            if same_owner and health.get("post_write_recovery", False):
                capability = self._post_write_transport_cap
                if capability is not None and (
                    capability.controller,
                    capability.changeset,
                ) == (previous.controller, previous.changeset):
                    if hasattr(capability, "setting"):
                        self._pending_names.add(capability.setting.name)
                    else:
                        self._pending_relay_recovery.add(capability.unique_id)
                else:
                    self._control_recovery = True
            elif same_owner and transport_requires_control_recovery(health):
                self._control_recovery = True
            inventory_revision = self._inventory_revision
            was_current = self.last_update_success
            refusal_requests = None
            refusal_kind = None
            if (
                same_owner
                and was_current
                and not self.initial_refresh
                and self._local_refusal_scope is not None
                and (previous.controller, previous.changeset)
                == self._local_refusal_scope[:2]
                and not getattr(self.runtime, "command_only", False)
            ):
                refusal_requests = self._ordinary_requests(previous)
                refusal_kind = self._ordinary_kind(previous, requests=refusal_requests)
            names = self._pending_names.copy() if refusal_kind is None else set()
            owners = (
                self._pending_weekly_owners.copy() if refusal_kind is None else set()
            )
            requested_names = names.copy()
            requested_owners = owners.copy()
            if refusal_kind is None:
                self._pending_names.clear()
                self._pending_weekly_owners.clear()
            scope = None
            kind = None
            routine = False
            skip_discovery = False
            if same_owner:
                if self.initial_refresh:
                    # Restore read priority only after matching the live owner.
                    # Loading history alone must not block HTTP-outage fallback.
                    self._prioritize_restored_overrides()
                    # Include the recovered journal demand in this turn, so
                    # the initial layout check cannot consume or lose it.
                    names.update(self._pending_names)
                    if self._pending_relay_recovery:
                        names.update(previous.startup_recovery_setting_names())
                    owners.update(self._pending_weekly_owners)
                    requested_names.update(names)
                    requested_owners.update(owners)
                elif not was_current:
                    cause = getattr(self.last_exception, "__cause__", None)
                    recovered_http = (
                        bool(previous.known_relays)
                        and isinstance(cause, VBusTransientError)
                        and cause.phase == "telemetry"
                    )
                    if recovered_http:
                        # Current identity is already established by HTTP.
                        self._prioritize_control_recovery(request_telemetry=False)
                    elif self._control_recovery or _parameter_grant_failed(
                        self.last_exception
                    ):
                        self._prioritize_control_recovery()
            else:
                self._hardware_refresh_after = None
                self._control_recovery = False
                self._pending_relay_recovery.clear()
                if previous and previous.controller:
                    self._grant_cycle = GrantCycle(coordinator=self)
                    self._local_refusal_scope = None
                    self._post_write_transport_cap = None
                    # A different positively observed owner must not inherit
                    # the original owner's pending configuration demands.
                    names.clear()
                    owners.clear()
                    requested_names.clear()
                    requested_owners.clear()
            recovery = (
                self._pending_relay_recovery.copy() if refusal_kind is None else set()
            )
            if same_owner and len(recovery) > 1:
                recovery = previous.recovery_relay_batch(
                    recovery, self.telemetry.observed_inventory
                )
            # Preserve the remaining recovery queue across grants and actions.
            self._pending_relay_recovery.difference_update(recovery)
            recovering_controls = False
            restoring_controls = False
            if refusal_kind is not None:
                kind = refusal_kind
                scope = refusal_requests[kind]
                routine = True
            elif same_owner and recovery:
                # An uncertain action is recovered before any broad scan. Do not
                # restore unrelated stale capabilities from the old snapshot.
                recovering_controls = True
                scope = self._required_read_scope(
                    previous, names=names, owners=owners, relays=recovery
                )
                self._pending_names.update(names)
                self._pending_weekly_owners.update(owners)
                self._pending_relay_recovery.update(recovery)
                names = set()
                owners = set()
            elif same_owner and self._control_recovery:
                # The first verified relay read is already available. Restore
                # other installed relays and their operating context before inventory.
                recovering_controls = True
                names.update(previous.recovery_setting_names())
                self._pending_names.update(requested_names)
                self._pending_weekly_owners.update(requested_owners)
                scope = self._required_read_scope(previous, names=names, owners=owners)
            elif same_owner and was_current:
                # Use bounded inventory turns for a verified VBus owner even
                # after inventory invalidation, so optional work can progress.
                disabled = disabled_settings(previous)
                # Re-enabled native leaves are recovery work, even while
                # another retained control still needs restoration.
                resumed = {
                    name
                    for name, reason in previous.property_reasons.items()
                    if reason == "monitoring_disabled" and name not in disabled
                }
                # An explicit action demand is not replaced by an overdue scan.
                # Keep failed-object recovery separate from the action's properties.
                if names or owners:
                    scope = self._required_read_scope(
                        previous, names=names, owners=owners
                    )
                    # Keep admitted P0 visible to optional capture at every grant.
                    self._pending_names.update(names)
                    self._pending_weekly_owners.update(owners)
                elif restored_names := previous.restoration_read_names(
                    first_attempt=True,
                    inventory=self.telemetry.observed_inventory,
                    catalog=self._configuration_catalog(),
                    resumed_names=resumed,
                    priority="P1",
                ):
                    # Necessary operating context and explicitly re-enabled
                    # properties are recovery work, not static rotation. The existing
                    # scoped planner still verifies every live contract.
                    restoring_controls = True
                    scope = RefreshScope(
                        names=frozenset(restored_names - disabled),
                        monitoring_disabled=disabled,
                        intent="control_recovery",
                    )
                else:
                    requests = self._ordinary_requests(previous)
                    kind = self._ordinary_kind(previous, requests=requests)
                    scope = requests.get(kind)
                    if scope and scope.rotate_inventory:
                        self._hardware_refresh_after = scope.hardware_refresh_after
                    routine = True
                    skip_discovery = scope is None
            if not (
                same_owner
                and was_current
                and not recovering_controls
                and not restoring_controls
                and not names
                and not owners
            ):
                routine = False
                kind = None
            timing_scope = scope if kind == "operating" else None
        expected_snapshot = previous

        def guard():
            self._check_open()
            if self.runtime.closing:
                raise VBusError("Parameter owner is unloading")
            if not self.telemetry.last_update_success:
                raise VBusTransientError(
                    "Controller telemetry is unavailable", "telemetry"
                )
            observed = find_profile(self.telemetry.observed_inventory)[1]
            if identity is not None and observed is None:
                raise VBusTransientError(
                    "Controller telemetry is unavailable", "telemetry"
                )
            if observed != identity:
                raise VBusError("Controller identity changed during discovery")
            if self.data is not expected_snapshot or (
                was_current and not self.last_update_success
            ):
                raise RefreshSuperseded("Parameter refresh superseded by action")

        def publish_progress(snapshot, *, reconciled=False):
            nonlocal expected_snapshot
            guard()
            if snapshot.controller is None and self.data and self.data.controller:
                raise VBusError("Controller parameter access is unavailable")
            previous_snapshot = expected_snapshot
            # The final read result may already have been reconciled under
            # this same guarded owner lock for timing and recovery decisions.
            self.data = (
                snapshot if reconciled else snapshot.reconcile(previous_snapshot)
            )
            expected_snapshot = self.data
            # Routine turns admit one grant; the coordinator publishes its
            # final snapshot after this update returns.
            if not routine:
                self._notify_progress(previous_snapshot)

        try:
            grant_metrics = {
                "sessions": 0,
                "elapsed_seconds": 0.0,
                "occupied_seconds": 0.0,
                "spacing_seconds": 0.0,
                "faulted": False,
                "deferred": False,
            }

            async def read_scope(
                active_scope, baseline, *, ordinary_kind=None, attempted=None
            ):
                def admit(*, wait=0, continuation=None):
                    if continuation is not None:
                        return not self.has_priority_control_work(attempted=attempted)
                    return (
                        self._ordinary_kind(self.data, attempted=attempted)
                        == ordinary_kind
                    )

                def remember_wait(physical):
                    requests = self._ordinary_requests(self.data)
                    current = self._discovery_wait_identity(
                        self.data, ordinary_kind, requests
                    )
                    if current is not None and current[0] == physical:
                        self._grant_cycle.defer_shared(ordinary_kind, current[1])

                return await refresh_relay_modes(
                    self.telemetry,
                    self._lock,
                    guard=guard,
                    initial=self.initial_refresh,
                    interrupt_on_failure=same_owner,
                    configuration_hints=self._configuration_hints(),
                    catalog=self._configuration_catalog(),
                    previous=baseline,
                    scope=active_scope,
                    background_gap=(
                        self._background_read_gap
                        if ordinary_kind
                        or (
                            was_current
                            and not self.initial_refresh
                            and not restoring_controls
                            and active_scope
                            and active_scope.control_recovery
                            and not active_scope.recovery_relays
                            and not requested_names
                            and not requested_owners
                        )
                        else None
                    ),
                    progress=(
                        publish_progress
                        if was_current and not self.initial_refresh
                        else None
                    ),
                    grant_metrics=grant_metrics,
                    dispatch=partial(
                        self._async_physical_grant,
                        ordinary_kind,
                        scope=active_scope,
                        hard_reason=(
                            None
                            if ordinary_kind
                            else active_scope.intent
                            if active_scope is not None and active_scope.intent
                            else "control_recovery"
                        ),
                        controller=identity,
                        changeset=getattr(baseline, "changeset", None),
                    ),
                    **(
                        {
                            "admission": admit,
                            "one_physical_grant": True,
                            "shared_wait": remember_wait,
                        }
                        if ordinary_kind
                        else {}
                    ),
                )

            async def ordinary_turn(selected, selected_scope, *, attempted=None):
                if selected in ("measurement", "promoted_measurement"):
                    await self._async_refresh_missing_measurements(
                        identity, attempted=attempted, selected_kind=selected
                    )
                elif selected == "calibration":
                    await self._async_performance_cycle(self.data, expected_snapshot)
                elif selected in ("foreground", "capture"):
                    self._capture_turn.set()
                elif selected_scope is not None:
                    return await read_scope(
                        selected_scope,
                        expected_snapshot,
                        ordinary_kind=selected,
                        attempted=attempted,
                    )
                return self.data

            result = (
                await ordinary_turn(kind, scope)
                if routine
                else self.data
                if skip_discovery
                else await read_scope(scope, previous)
            )
            dependency_baseline = None
            local_priority = bool(
                scope
                and not scope.routine
                and not scope.control_recovery
                and was_current
                and not self._control_recovery
                and result.controller == identity
                and result.changeset == previous.changeset
                and (scope.recovery_relays or requested_names or requested_owners)
            )
            if (
                local_priority
                and scope.recovery_relays
                and (requested_names or requested_owners)
            ):
                async with self._lock:
                    guard()
                    health = self.api.parameter_transport_health() or {}
                    if not (
                        health.get("consecutive_transport_failures", 0)
                        or health.get("post_write_recovery", False)
                    ):
                        # An unresolved local relay must not monopolize other
                        # already admitted exact dependency demand.
                        publish_progress(result)
                        dependency_baseline = self.data
                if dependency_baseline is not None:
                    result = await read_scope(
                        RefreshScope(
                            names=frozenset(requested_names),
                            owners=frozenset(requested_owners),
                        ),
                        dependency_baseline,
                    )
            # A correlated local refusal can remain unresolved even though
            # the controller and the released bus grant are healthy. Give
            # the existing due-control planner a turn after that priority
            # read, rather than starving independently observed siblings.
            needs_fair_turn = bool(
                scope
                and not scope.routine
                and not scope.control_recovery
                and was_current
                and result.controller == identity
                and result.changeset == previous.changeset
                and (local_priority or result.capabilities or result.configuration)
                and (
                    scope.recovery_relays - result.capabilities.keys()
                    or (
                        scope.names
                        and (
                            result.unresolved_control_reads(previous, scope.names)
                            or result.unresolved_selector_reads(previous, scope.names)
                        )
                    )
                    or (
                        scope.owners
                        and result.unresolved_weekly_owners(previous, scope.owners)
                    )
                    or (
                        dependency_baseline is not None
                        and (
                            result.unresolved_control_reads(
                                dependency_baseline, requested_names
                            )
                            or result.unresolved_selector_reads(
                                dependency_baseline, requested_names
                            )
                            or result.unresolved_weekly_owners(
                                dependency_baseline, requested_owners
                            )
                        )
                    )
                )
            )
            async with self._lock:
                guard()
                if result.controller is None and self.data and self.data.controller:
                    raise VBusError("Controller parameter access is unavailable")
                if result is not self.data:
                    result = result.reconcile(self.data)
                    publish_progress(result, reconciled=True)
                    result = self.data
                health = self.api.parameter_transport_health() or {}
                if timing_scope is not None:
                    self._observe_operating_timing(
                        previous, result, timing_scope, grant_metrics
                    )
                attempted = None
                if (
                    needs_fair_turn
                    and any(
                        receipt.get("healthy_grant")
                        and receipt.get("physical_grants") == 1
                        for receipt in health.get("recent_sessions", ())[
                            -grant_metrics["sessions"] :
                        ]
                    )
                    and grant_metrics["sessions"] > 0
                    and not health.get("consecutive_transport_failures", 0)
                    and not health.get("post_write_recovery", False)
                ):
                    attempted = RefreshScope(
                        recovery_relays=scope.recovery_relays,
                        names=frozenset(requested_names) | scope.names,
                        owners=frozenset(requested_owners) | scope.owners,
                    )
                    self._local_refusal_scope = (identity, result.changeset, attempted)
                followup = (
                    self._ordinary_kind(result, attempted=attempted)
                    if not routine
                    and attempted is not None
                    and not getattr(self.runtime, "command_only", False)
                    else None
                )
                followup_scope = (
                    self._ordinary_requests(result).get(followup) if followup else None
                )
            if followup:
                # The exact locally refused recovery remains pending. Its one
                # ordinary opportunity uses the same class cursor as all work.
                result = await ordinary_turn(
                    followup, followup_scope, attempted=attempted
                )

            async with self._lock:
                guard()
                if scope is None and not routine:
                    self._hardware_refresh_after = (
                        getattr(result, "hardware_refresh_after", None)
                        if self.initial_refresh
                        and previous is None
                        and inventory_revision == self._inventory_revision
                        else None
                    )
                    # Initial readiness is bounded; it is not a full discovery.
                    # On restart, the next ordinary refresh must revalidate the
                    # retained inventory before switching to due-only polling.
                    # A capture restored or completed during the grant sequence
                    # must not have its pending inventory scan consumed by it.
                    restored_at = getattr(result, "inventory_reconciled_at", None)
                    if (
                        self.initial_refresh
                        and inventory_revision == self._inventory_revision
                        and restored_at is not None
                    ):
                        age = max(0, (datetime.now(UTC) - restored_at).total_seconds())
                        self._last_full_attempt = monotonic() - age
                        self._last_reconciled_at = restored_at
                    else:
                        self._last_full_attempt = (
                            None
                            if self.initial_refresh
                            or inventory_revision != self._inventory_revision
                            else monotonic()
                        )
                        self._last_reconciled_at = None
                    # A baseline revalidation without a relay recovery scope
                    # can omit an explicitly requested configuration property.
                    # Retain exact read demand once, only for the same layout.
                    if (
                        (names or owners)
                        and previous is not None
                        and result.controller == previous.controller
                        and result.changeset == previous.changeset
                    ):
                        self._pending_names.update(names)
                        self._pending_weekly_owners.update(owners)
                if (
                    scope
                    and scope.rotate_inventory
                    and not grant_metrics["deferred"]
                    and not result.inventory_rotation_pending(
                        scope.selector_renew_after
                    )
                    and inventory_revision == self._inventory_revision
                ):
                    self._last_full_attempt = monotonic()
                    self._last_reconciled_at = None
                if (
                    scope
                    and (scope.rotate_inventory or scope.hardware_only)
                    and self._last_full_attempt is not None
                    and inventory_revision == self._inventory_revision
                    and not grant_metrics["deferred"]
                    and not result.inventory_rotation_pending(
                        self._hardware_refresh_after
                    )
                    and not result.hardware_pending
                ):
                    # End the attempted hardware cohort even when individual
                    # properties still need their existing retry path. A later
                    # periodic scan must not inherit this cycle's boundary.
                    self._hardware_refresh_after = None
                    if (
                        self._last_reconciled_at is None
                        and not grant_metrics["faulted"]
                        and not result.incomplete
                        and not result.failed_objects
                        and not result.cached_hardware
                    ):
                        self._last_reconciled_at = datetime.now(UTC)
                if getattr(self, "_pending_relay_actions", None):
                    self._reconcile_relay_actions(result)
                scoped_demand = bool(
                    scope
                    and not scope.routine
                    and (requested_names or requested_owners)
                )
                if scope and scope.recovery_relays:
                    # A present but unresolved relay keeps urgent recovery.
                    # A missing/ambiguous physical route cannot receive it:
                    # retain history and action evidence, then re-admit on return.
                    self._pending_relay_recovery.difference_update(recovery)
                    self._pending_relay_recovery.update(
                        uid
                        for uid in recovery - result.capabilities.keys()
                        if (cap := previous.known_relays.get(uid)) is not None
                        and result.group_status.get(cap.group.key)
                        != "not_registered_or_present"
                        and (
                            result.group_status.get(cap.group.key)
                            != "not_observed_or_ambiguous"
                            or cap.matches(self.telemetry.observed_inventory)
                        )
                    )
                    # A local uncertain action does not need a second full
                    # relay pass after exact, released readback. A previously
                    # lost channel still restores the missing known controls.
                    if (
                        was_current
                        and recovery <= result.capabilities.keys()
                        and result.known_relays.keys() <= result.capabilities.keys()
                        and not self._pending_relay_recovery
                        and not (self.api.parameter_transport_health() or {}).get(
                            "consecutive_transport_failures", 0
                        )
                    ):
                        self._control_recovery = False
                    if (self.api.parameter_transport_health() or {}).get(
                        "consecutive_transport_failures", 0
                    ):
                        self._prioritize_control_recovery()
                    self.update_interval = self._recovery_interval()
                if scoped_demand and (
                    not scope.recovery_relays or dependency_baseline is not None
                ):
                    # Compare exact property/reference demand against its
                    # own admitted baseline, not an earlier relay snapshot.
                    baseline = dependency_baseline or previous
                    self._pending_names.difference_update(requested_names)
                    self._pending_weekly_owners.difference_update(requested_owners)
                    pending_names, pending_owners = result.pending_scoped_demands(
                        baseline, requested_names, requested_owners
                    )
                    self._pending_names.update(pending_names)
                    self._pending_weekly_owners.update(pending_owners)
                if not (scope and scope.recovery_relays):
                    # A partial refresh may publish completed observations
                    # while a later grant fails. Recover controls before scans.
                    health = self.api.parameter_transport_health() or {}
                    restoring = recovering_controls and not scoped_demand
                    if transport_requires_control_recovery(health):
                        self._prioritize_control_recovery()
                        if not restoring:
                            return result
                    elif recovering_controls and not health.get(
                        "consecutive_transport_failures", 0
                    ):
                        # Known missing controls are now P1 restoration,
                        # not P0 commands.
                        self._control_recovery = False
                    self.update_interval = (
                        self._recovery_interval()
                        if restoring
                        or self.has_priority_control_work()
                        or (
                            getattr(result, "unverified_bindings", ())
                            and result.restoration_read_names(
                                first_attempt=True,
                                inventory=self.telemetry.observed_inventory,
                                catalog=self._configuration_catalog(),
                                priority="P1",
                            )
                        )
                        else self._next_refresh_interval(result)
                    )
                if getattr(self.runtime, "command_only", False) and not (
                    self.api.parameter_transport_health() or {}
                ).get("consecutive_transport_failures", 0):
                    self._command_only_bootstrapped = True
                if (
                    routine
                    and was_current
                    and grant_metrics["sessions"] == 1
                    and not grant_metrics["faulted"]
                    and result.controller == previous.controller
                    and result.profile is previous.profile
                    and result.changeset == previous.changeset
                ):
                    # Reuse the exact-control filter for HA's final one-grant
                    # publication; listener dispatch consumes this context.
                    self._progress_control_context = (previous, result)
                return result
        except asyncio.CancelledError:
            async with self._lock:
                observed = find_profile(self.telemetry.observed_inventory)[1]
                if not self.runtime.closing and (
                    observed == identity
                    or observed is None
                    or not self.telemetry.last_update_success
                ):
                    self._pending_names.update(requested_names)
                    self._pending_weekly_owners.update(requested_owners)
                    self._pending_relay_recovery.update(recovery)
            raise
        except VBusError as caught:
            async with self._lock:
                error = caught
                observed = find_profile(self.telemetry.observed_inventory)[1]
                same_identity = observed == identity
                identity_missing = identity is not None and (
                    not self.telemetry.last_update_success or observed is None
                )
                # A newer semantic snapshot can supersede an observation,
                # never a failed physical release on the same live channel.
                if same_identity and isinstance(caught, RefreshSuperseded):
                    error = grant_metrics.get("release_error", caught)
                if (
                    isinstance(error, RefreshSuperseded)
                    and same_identity
                    and not identity_missing
                    and not (
                        isinstance(error, VBusTransientError)
                        and error.phase == "release"
                    )
                    and (
                        self.data is not expected_snapshot
                        or (was_current and not self.last_update_success)
                    )
                ):
                    error = RefreshSuperseded("Parameter refresh superseded by action")
                # Keep the requested dependency scope until a successful refresh.
                # Never carry pending object identities into a different controller.
                if same_identity or identity_missing:
                    self._pending_names.update(names)
                    self._pending_weekly_owners.update(owners)
                    if scope and scope.recovery_relays:
                        if identity_missing or isinstance(
                            error, (VBusTransientError, RefreshSuperseded)
                        ):
                            self._pending_relay_recovery.update(recovery)
                        elif self.data is expected_snapshot:
                            # A rejected old layout must allow live rediscovery.
                            self._pending_relay_recovery.difference_update(recovery)
                elif observed is not None and observed != identity:
                    # Drop only this old owner's exact debt; preserve demands
                    # queued for the positively observed replacement owner.
                    self._pending_names.difference_update(requested_names)
                    self._pending_weekly_owners.difference_update(requested_owners)
                    self._pending_relay_recovery.difference_update(recovery)
                if isinstance(error, RefreshSuperseded):
                    if self.last_update_success and self.data is not expected_snapshot:
                        # A successful newer action is not a transport failure.
                        self.update_interval = self._next_refresh_interval(self.data)
                        return self.data
                    if not self.last_update_success and self.last_exception is not None:
                        # A newer failed action already withdrew live authority.
                        # Never replace its actual transport error with the
                        # internal supersession marker from an older read plan.
                        error = self.last_exception
                if (
                    routine
                    and same_identity
                    and not identity_missing
                    and self.last_update_success
                    and self.data is expected_snapshot
                    and _parameter_grant_failed(error)
                    and grant_metrics["sessions"] > 0
                    and (
                        failure_health := self.api.parameter_transport_health() or {}
                    ).get("consecutive_transport_failures", 0)
                    and not transport_requires_control_recovery(failure_health)
                ):
                    _LOGGER.warning("Ordinary VBus grant did not enter: %s", error)
                    self.update_interval = self._next_refresh_interval(self.data)
                    return self.data
                self.telemetry.withdraw_parameter_fallbacks()
                if (
                    previous
                    and identity
                    and previous.controller == identity
                    and (same_identity or identity_missing)
                    and (
                        identity_missing
                        or _parameter_grant_failed(error)
                        or (
                            isinstance(error, VBusTransientError)
                            and error.phase == "telemetry"
                        )
                    )
                ):
                    self._prioritize_control_recovery()
                elif not isinstance(error, (RefreshSuperseded, VBusTransientError)):
                    self._control_recovery = False
                self.update_interval = (
                    timedelta(seconds=MIN_SCAN_INTERVAL)
                    if identity_missing
                    else self._recovery_interval()
                    if self._control_recovery
                    else timedelta(seconds=30)
                )
                # A failed exact relay recovery must not invalidate unrelated
                # verified observations when the same owner is still current.
                if (
                    was_current
                    and same_identity
                    and not identity_missing
                    and self.last_update_success
                    and self.data is expected_snapshot
                    and scope
                    and scope.recovery_relays
                    and isinstance(error, VBusTransientError)
                    and error.phase not in ("telemetry", "release")
                ):
                    snapshot = self.data
                    for uid in scope.recovery_relays:
                        cap = snapshot.known_relays.get(uid)
                        if cap is not None:
                            affected, _, linked = snapshot.affected_configuration(
                                cap.name
                            )
                            self._pending_names.update(affected)
                            self._pending_weekly_owners.update(linked)
                            snapshot = snapshot.invalidate_relay(uid, affected)
                    return snapshot
                # Retry read-only recovery, never replay the command.
                raise UpdateFailed(str(error)) from error
        finally:
            self.initial_refresh = False
            if self._capture_waiting:
                self._capture_turn.set()

    async def async_read_configuration_batch(self, capture, names):
        """Admit one bounded capture grant through the same owner."""
        if getattr(self.runtime, "command_only", False):
            raise VBusError("Discovery paused in Active VBus command-only test")
        self._capture_waiting += 1
        try:
            if self._capture_waiting == 1:
                self.hass.async_create_task(self.async_refresh())
            return await self._async_capture_grant(capture, names)
        finally:
            self._capture_waiting -= 1
            if not self._capture_waiting:
                self._capture_turn.clear()
                capture.grant_wait_reason = None

    async def _async_capture_grant(self, capture, names):
        while not self.runtime.stop_capture:
            if not self.telemetry.last_update_success:
                # An actual HTTP outage is not merely waiting for a grant.
                # Report it through the capture's existing recovery cadence.
                raise VBusTransientError(
                    "Controller telemetry is unavailable", "telemetry"
                )

            reusable = {}
            if self.last_update_success and self.data is not None:
                reusable = self.data.current_capture_observations(
                    capture.catalog,
                    capture.controller,
                    capture.changeset,
                    capture.started_at,
                    names,
                    capture.packed_days,
                )
                if len(reusable) == len(names):
                    capture.grant_wait_reason = None
                    return reusable

            reusable_names = frozenset(reusable)
            kind = "foreground" if self.runtime.capture_foreground else "capture"

            def admission_reason(wait=0, kind=kind):
                if self.has_priority_control_work():
                    return "control_work_pending"
                if not self.last_update_success:
                    return None
                selected = self._ordinary_kind(self.data)
                return None if selected == kind else "ordinary_grant_owed"

            # Fair selection is re-derived under the existing owner slot by
            # admit_capture. Do not repeatedly plan while another grant holds it.
            reason = (
                "control_work_pending" if self.has_priority_control_work() else None
            )
            if reason:
                if capture is not None:
                    capture.grant_wait_reason = reason
                # A control turn wakes the waiting capture at its boundary.
                # The bounded recheck also covers recovery without a turn.
                self._capture_turn.clear()
                try:
                    await asyncio.wait_for(
                        self._capture_turn.wait(),
                        timeout=DISCOVERY_BATCH_GAP_SECONDS,
                    )
                except TimeoutError:
                    pass
                continue
            if not self.last_update_success:
                await self.async_refresh()
                if self.runtime.stop_capture:
                    return None
                if not self.last_update_success:
                    cause = getattr(self.last_exception, "__cause__", None)
                    if isinstance(cause, VBusError):
                        raise cause
                    raise VBusTransientError(
                        "Controller parameter access is unavailable", "availability"
                    )

            grant_snapshot = None

            def prepare(reusable_names=reusable_names):
                nonlocal grant_snapshot, reusable
                self._check_open()
                if (self.data.controller, self.data.changeset) != (
                    capture.controller,
                    capture.changeset,
                ):
                    raise VBusError("Configuration capture context changed")
                grant_snapshot = self.data
                reusable = grant_snapshot.current_capture_observations(
                    capture.catalog,
                    capture.controller,
                    capture.changeset,
                    capture.started_at,
                    {
                        name: index
                        for name, index in names.items()
                        if name in reusable_names
                    },
                    capture.packed_days,
                )
                read_names = {
                    name: index for name, index in names.items() if name not in reusable
                }
                physical, packed = capture_read_plan(capture, read_names)
                expected = frozenset(read_names) | frozenset(
                    dependency
                    for dependencies in packed.values()
                    for dependency in dependencies
                )
                expected_indices = dict(read_names)
                expected_indices.update(
                    (dependency, index)
                    for dependencies in packed.values()
                    for dependency, index in dependencies.items()
                )

                def confirm_capture(observations):
                    expected_members = set(expected)
                    completed = {
                        name
                        for name in expected
                        if (
                            (row := observations.get(name)) is not None
                            and row.status == "read"
                            and row.index == expected_indices[name]
                        )
                    }
                    for name, dependencies in packed.items():
                        if len(dependencies) != 2 or not all(
                            (row := observations.get(dependency)) is not None
                            and row.status == "read"
                            and row.index == expected_indices[dependency]
                            and row.value == 1
                            for dependency in dependencies
                        ):
                            continue
                        row = observations.get(name)
                        for subindex in (1, 2):
                            member = plan_identity(
                                "capture_packed_word", name, subindex
                            )
                            expected_members.add(member)
                            if (
                                row is not None
                                and len(row.packed_words) == 3
                                and row.packed_words[subindex] is not None
                            ):
                                completed.add(member)
                    return GrantCompletion(
                        physical, frozenset(expected_members), frozenset(completed)
                    )

                return (
                    physical,
                    partial(
                        self.api.read_configuration_batch,
                        catalog=capture.catalog,
                        completion=confirm_capture,
                    ),
                    (
                        self.telemetry.data,
                        capture.controller,
                        read_names,
                        capture.changeset,
                        packed,
                    ),
                )

            def admit_capture(wait, continuation):
                if (
                    self.runtime.stop_capture
                    or not self.telemetry.last_update_success
                    or not self.last_update_success
                ):
                    return False
                if continuation is not None:
                    return not self.has_priority_control_work()
                return not admission_reason(wait)

            def remember_wait(physical, kind=kind):
                if (
                    self.runtime.capture is not capture
                    or self.runtime.capture_task is not asyncio.current_task()
                ):
                    return
                current = self._capture_wait_identity(self.data, kind)
                if current is not None and current[0] == physical:
                    self._grant_cycle.defer_shared(kind, current[1])

            try:
                result = await self._async_read_ordinary(
                    kind,
                    prepare,
                    admit_capture,
                    gap=self._background_read_gap,
                    wakeup=self.runtime.capture_wakeup,
                    shared_wait=remember_wait,
                )
                if result is not None:
                    result = {**reusable, **result}
                    capture.grant_wait_reason = None
                    if (
                        self.data is grant_snapshot
                        and self.runtime.capture is capture
                        and not self.runtime.capture_needs_confirmation
                        and not self.runtime.stop_capture
                        and not self.runtime.closing
                        and not self.closing
                        and self.last_update_success
                        and self.telemetry.last_update_success
                    ):
                        previous = self.data
                        updated = reconcile_capture_selectors(
                            previous,
                            capture.catalog,
                            self.telemetry.observed_inventory,
                            names,
                            result,
                            datetime.now(UTC),
                        )
                        if updated is not previous:
                            self.data = updated
                            self._notify_progress(previous)
                    return result
                if self.runtime.stop_capture:
                    return None
                capture.grant_wait_reason = admission_reason() or "transport_wait"
                self._capture_turn.clear()
            except VBusError as error:
                if _parameter_grant_failed(error):
                    self._request_control_recovery()
                elif ERROR_CODES.get(str(error)) == "authentication":
                    self.async_set_update_error(error)
                raise
            try:
                await asyncio.wait_for(
                    self._capture_turn.wait(),
                    timeout=DISCOVERY_BATCH_GAP_SECONDS,
                )
            except TimeoutError:
                pass
        return None

    async def _async_action_failed(self, error):
        """Refresh capabilities, not the failed command; preserve real errors."""
        if self.closing:
            return
        if isinstance(error, ConfigurationConstraintRejected):
            # The rejected action already reconciles its affected scope under
            # the owner lock. Do not follow it with a redundant broad refresh.
            return
        if (
            str(error).startswith("VBus write outcome uncertain")
            or isinstance(error, VBusTransientError)
            or str(error)
            in (
                "VBus write outcome uncertain",
                "VBus write acknowledgement differs",
                "VBus write readback differs",
                "Configuration reconnect readback differs",
                "Configuration parameter is no longer supported",
                "Configuration conditional constraint rejected",
            )
        ):
            await self.async_refresh()

    async def async_set_configuration(
        self, unique_id, value, *, review=None, change_action=None, change_token=None
    ):
        """Native entities and reviewed actions use one validated owner."""
        try:
            self._local_refusal_scope = None
            self._queued_actions += 1
            try:
                self.api.wake_parameter_offer()
                await self._async_set_configuration(
                    unique_id,
                    value,
                    review=review,
                    change_action=change_action,
                    change_token=change_token,
                )
            finally:
                self._queued_actions -= 1
        except VBusError as error:
            await self._async_action_failed(error)
            raise HomeAssistantError(str(error)) from error

    async def _async_save_change(self, unique_id, record):
        changes = dict(self.runtime.configuration_changes)
        if record is None:
            changes.pop(unique_id, None)
        else:
            changes[unique_id] = record
        try:
            await _async_merge_checkpoint(
                self.runtime, {"configuration_changes": changes}
            )
        except (OSError, ValueError, HomeAssistantError) as error:
            raise VBusError(
                "Configuration change baseline could not be saved"
            ) from error
        self.runtime.configuration_changes = changes

    async def _async_set_configuration(
        self, unique_id, value, *, review=None, change_action=None, change_token=None
    ):
        if self.closing:
            raise HomeAssistantError("Configuration capability is unavailable")
        if getattr(self, "_protocol_test_stop", None) is not None:
            raise HomeAssistantError("Protocol test running; retry after completion")
        async with self._lock:
            if self.closing or not self.last_update_success or not self.data:
                raise HomeAssistantError("Configuration capability is unavailable")
            capability = self.data.command_binding(unique_id)
            if (
                capability is None
                or unique_id not in self.data.known_settings
                or self._command_recovery_pending(unique_id, capability)
            ):
                raise HomeAssistantError("Configuration capability is unavailable")
            if review is not None:
                try:
                    review.validate(capability)
                except ValueError as error:
                    raise HomeAssistantError(str(error)) from error
            record = self.runtime.configuration_changes.get(unique_id)
            expected = None
            if change_action is not None:
                view = configuration_change_view(record, capability)
                if (
                    not capability.setting.save
                    or view is None
                    or view["token"] != change_token
                    or change_action not in ("undo", "restore", "accept")
                    or (change_action != "accept" and not view[change_action])
                ):
                    raise HomeAssistantError("Configuration changed; review again")
                expected = change_observation(capability)
                target = (
                    expected
                    if change_action == "accept"
                    else record[
                        "original" if change_action == "restore" else "previous"
                    ]
                )
                value = target["value"]
                raw = target["raw"]
                if encode_action(capability.setting, value) != (
                    tuple(raw) if isinstance(raw, list) else raw
                ):
                    raise HomeAssistantError("Configuration changed; review again")
            try:
                encode_action(capability.setting, value)
            except VBusError as error:
                raise HomeAssistantError(str(error)) from error

            loop = asyncio.get_running_loop()
            prepared = None

            def prepare(current, wanted):
                nonlocal prepared
                observed = change_observation(current)
                if expected is not None and observed != expected:
                    # Reuse the rejected-constraint path: no mutation was
                    # attempted, and only the affected inputs need revalidation.
                    raise ConfigurationConstraintRejected(
                        "Configuration changed; review again"
                    )
                if not current.setting.save or current.raw == wanted:
                    return
                # Preserve the first original across edits, and the actual
                # preceding value even when an external change was observed.
                prepared = {
                    "original": (
                        record["original"]
                        if isinstance(record, dict)
                        and isinstance(record.get("original"), dict)
                        else observed
                    ),
                    "previous": observed,
                    "confirmed": observed,
                    "pending": True,
                }
                # The worker already owns the live verified grant. Persist via
                # HA's existing Store lock before any physical mutation.
                asyncio.run_coroutine_threadsafe(
                    self._async_save_change(unique_id, prepared), loop
                ).result()

            try:
                live = await self.telemetry.async_action_telemetry(capability)
            except HomeAssistantError:
                if not self.closing and not self.runtime.closing:
                    self._pending_names.add(capability.setting.name)
                    self._pending_weekly_owners.update(capability.owners)
                    self._request_control_recovery(scoped=True)
                raise
            if self.closing:
                raise HomeAssistantError("Configuration capability is unavailable")
            uncertain = None
            try:
                verified = await self._async_mutation_job(
                    capability,
                    self.api.set_configuration,
                    live,
                    capability,
                    value,
                    self._configuration_catalog(),
                    prepare,
                    grant_steps=True,
                )
            except asyncio.CancelledError:
                # The existing executor drains before releasing ownership.
                # A non-relay mutation can also have completed after its
                # caller was cancelled. Recover read-only, never replay.
                if not self.closing and not self.runtime.closing:
                    self._invalidate_uncertain_control(
                        unique_id,
                        capability,
                        VBusError("Configuration outcome uncertain"),
                    )
                raise
            except ConfigurationConstraintRejected as error:
                # No command was sent and the bus was released. Revalidate
                # the rejected property's inputs and its dependent controls,
                # rather than declaring the whole controller unavailable.
                snapshot, names, owners = self.data.after_rejected_configuration(
                    capability, inactive=error.inactive
                )
                self._publish_action(snapshot)
                await self._async_confirm_action_dependencies(
                    names, owners, mutation_verified=False
                )
                raise
            except VBusError as error:
                verified = (
                    error.observed
                    if isinstance(error, ConfigurationWriteUncertain)
                    else None
                )
                if verified is None or verified.value is None:
                    code = ERROR_CODES.get(str(error))
                    cause_code = ERROR_CODES.get(str(error.__cause__))
                    if cause_code not in (
                        "authentication",
                        "invalid_credentials",
                        "changeset_changed",
                        "unsupported_layout",
                        "unknown_changeset",
                    ) and (
                        isinstance(
                            error, (ConfigurationWriteUncertain, VBusTransientError)
                        )
                        or code
                        in (
                            "unsupported_parameter",
                            "read_refused",
                            "identity_changed",
                            "readback_mismatch",
                            "acknowledgement_mismatch",
                            "write_outcome_uncertain",
                        )
                    ):
                        self._invalidate_uncertain_control(unique_id, capability, error)
                        # Recovery was queued for the exact affected scope.
                        # Do not synchronously start a second broad refresh.
                        raise HomeAssistantError(str(error)) from error
                    health = self.api.parameter_transport_health() or {}
                    if (
                        isinstance(error, ConfigurationWriteUncertain)
                        or health.get("consecutive_transport_failures")
                        or _parameter_grant_failed(error)
                    ):
                        self._pending_names.add(capability.setting.name)
                        self._pending_weekly_owners.update(capability.owners)
                        self._prioritize_control_recovery()
                    self.async_set_update_error(error)
                    raise
                # The actual outcome has been read in a fresh released grant.
                # Complete the same observation path without replay or a
                # broad refresh; preserve uncertainty in the caller/journal.
                uncertain = error
            # A changed selector invalidates dependent controls before the
            # read-only refresh. Never retain a capability derived from an old
            # condition, even if the next refresh fails.
            changed = verified.raw != capability.raw
            timer = verified.setting.timer_reference if changed else None
            dependents, _, owners = (
                self.data.affected_configuration(
                    verified.setting.name,
                    timer_owner=timer.name if timer else None,
                )
                if changed
                else (set(), set(), set())
            )
            # The pre-write journal remains pending on any uncertain outcome.
            # Only independently verified readback can complete it.
            try:
                if uncertain is None and change_action == "accept":
                    await self._async_save_change(unique_id, None)
                elif uncertain is None and prepared is not None:
                    observed = change_observation(verified)
                    await self._async_save_change(
                        unique_id,
                        None
                        if observed == prepared["original"]
                        else {**prepared, "confirmed": observed, "pending": False},
                    )
            except VBusError as error:
                # A confirmed physical write must not be reported as rejected
                # merely because updating its historical record failed.
                raise HomeAssistantError(
                    "Configuration readback confirmed; change record pending"
                ) from error
            finally:
                self._publish_verified_action(
                    unique_id, verified, dependents, uncertain, owners=owners
                )
                try:
                    self._pending_names.update(dependents)
                    self._pending_weekly_owners.update(owners)
                    await self._async_confirm_action_dependencies(dependents, owners)
                except HomeAssistantError as error:
                    if uncertain is not None:
                        raise HomeAssistantError(f"{uncertain}; {error}") from uncertain
                    raise
            if uncertain is not None:
                raise HomeAssistantError(str(uncertain)) from uncertain

    async def async_set_mode(self, unique_id, option):
        """Do not accept calls that bypass entity availability."""
        started = monotonic()
        timing = {}
        capability = self.data.known_relays.get(unique_id) if self.data else None
        admitted_capability = self.command_binding(unique_id)

        def same_action_target(current):
            return bool(
                current is not None
                and admitted_capability is not None
                and (
                    current.unique_id,
                    current.controller,
                    current.changeset,
                    current.group,
                    current.index,
                    current.registration_source,
                )
                == (
                    admitted_capability.unique_id,
                    admitted_capability.controller,
                    admitted_capability.changeset,
                    admitted_capability.group,
                    admitted_capability.index,
                    admitted_capability.registration_source,
                )
            )

        completed = False
        cancelled = False
        failure_reason = None
        try:
            self._local_refusal_scope = None
            self._queued_actions += 1
            try:
                self.api.wake_parameter_offer()
                try:
                    await self._async_set_mode(unique_id, option, timing=timing)
                except HomeAssistantError as error:
                    current = (
                        self.data.command_binding(unique_id) if self.data else None
                    )
                    if (
                        str(error) != "Relay capability is unavailable"
                        or not same_action_target(current)
                        or not self._command_recovery_pending(unique_id, current)
                    ):
                        raise
                    # The request was admitted before an in-flight grant made
                    # its exact relay recovery pending. Join that existing
                    # coordinator recovery, then revalidate the same target
                    # before dispatch; never replay a possibly sent mutation.
                    await self.async_refresh()
                    if not same_action_target(self.command_binding(unique_id)):
                        raise
                    await self._async_set_mode(unique_id, option, timing=timing)
            finally:
                self._queued_actions -= 1
            completed = True
        except asyncio.CancelledError:
            cancelled = True
            raise
        except VBusError as error:
            # The serialized relay path has already recorded read recovery.
            failure_reason = ERROR_CODES.get(str(error), "protocol_failure")
            raise HomeAssistantError(str(error)) from error
        except HomeAssistantError as error:
            failure_reason = {
                "Controller telemetry is unavailable": "target_identity_unavailable",
                "Relay capability is unavailable": "relay_unavailable",
                "Protocol test running; retry after completion": "protocol_test_running",
            }.get(str(error), "native_action_rejected")
            raise
        finally:
            # One bounded, privacy-safe diagnostic record, not another
            # command owner or persisted action journal.
            self.last_relay_action = {
                "_target": (unique_id, capability.changeset) if capability else None,
                "relay": capability.key if capability else None,
                "requested_mode": (
                    option if option in ("Auto", "Off", "On", "Min", "Max") else None
                ),
                "outcome": (
                    "confirmed"
                    if completed
                    else "readback_confirmed_dependencies_incomplete"
                    if "published" in timing
                    else "readback_confirmed_publication_failed"
                    if "readback" in timing
                    else "dispatched_outcome_unconfirmed"
                    if "dispatched" in timing
                    else "not_dispatched"
                ),
                "cancelled": cancelled,
                "failure_reason": failure_reason,
                "elapsed_seconds": monotonic() - started,
                "phase_offsets_seconds": {
                    phase: stamp - started for phase, stamp in timing.items()
                },
                "completed_at": datetime.now(UTC).isoformat(),
            }
            self.recent_relay_actions = (
                *self.recent_relay_actions[-15:],
                self.last_relay_action,
            )
            if capability is not None and "dispatched" in timing:
                self._pending_relay_actions.pop(unique_id, None)
                if (
                    self.last_relay_action["outcome"]
                    == "dispatched_outcome_unconfirmed"
                    and unique_id in self._pending_relay_recovery
                ):
                    self._pending_relay_actions[unique_id] = (
                        capability,
                        self.last_relay_action,
                    )

    def relay_recovery_observation(self, unique_id):
        """Project the existing exact recovery evidence for a native relay."""
        if self.data is None or not self.recent_relay_actions:
            return None
        known = self.data.capabilities.get(unique_id)
        if known is None:
            retained = self.data.retained_relays.get(unique_id)
            known = retained[0] if retained else None
        if known is None:
            return None
        for action in reversed(self.recent_relay_actions):
            if action.get("_target") != (unique_id, known.changeset):
                continue
            if "recovery_observed_at" not in action:
                return None
            return {
                "outcome": action["outcome"],
                "mode": action["recovery_mode"],
                "observed_at": action["recovery_observed_at"],
            }
        return None

    def _reconcile_relay_actions(self, snapshot):
        """Record later exact read evidence without claiming causal certainty."""
        for uid, (prior, action) in tuple(self._pending_relay_actions.items()):
            if (
                snapshot.controller != prior.controller
                or snapshot.changeset != prior.changeset
                or snapshot.group_status.get(prior.group.key)
                == "not_registered_or_present"
            ):
                self._pending_relay_actions.pop(uid)
                continue
            current = snapshot.capabilities.get(uid)
            if current is None:
                continue
            if replace(current, value=prior.value) != prior:
                self._pending_relay_actions.pop(uid)
                continue
            stamp = snapshot.observation_times.get(uid)
            if not stamp or stamp <= datetime.fromisoformat(action["completed_at"]):
                continue
            recovered = {
                **action,
                "initial_outcome": action["outcome"],
                "outcome": (
                    "requested_mode_observed_after_recovery"
                    if current.current_option == action["requested_mode"]
                    else "different_mode_observed_after_recovery"
                ),
                "recovery_mode": current.current_option,
                "recovery_observed_at": stamp.isoformat(),
            }
            self.recent_relay_actions = tuple(
                recovered if row is action else row for row in self.recent_relay_actions
            )
            if self.last_relay_action is action:
                self.last_relay_action = recovered
            self._pending_relay_actions.pop(uid)

    def _invalidate_uncertain_control(self, unique_id, capability, error):
        """Withdraw only the affected control while the shared owner is live."""
        if (
            self.data is None
            or self.data.controller != capability.controller
            or self.data.changeset != capability.changeset
        ):
            self.async_set_update_error(error)
            return
        if hasattr(capability, "setting"):
            setting = capability.setting
            timer = setting.timer_reference
            changed = setting.name
            owners = set(capability.owners)
            if timer:
                owners.add(timer.name)
        else:
            changed = capability.name
            owners = set()
        names = {changed}
        while True:
            dependent, _, affected_owners = self.data.affected_configuration(
                *names, timer_owners=owners
            )
            updated_names = names | dependent
            updated_owners = owners | affected_owners
            if updated_names == names and updated_owners == owners:
                break
            names, owners = updated_names, updated_owners
        if hasattr(capability, "setting"):
            snapshot = self.data.invalidate_configuration(names)
        else:
            names.remove(changed)
            self._pending_relay_recovery.add(unique_id)
            snapshot = self.data.invalidate_relay(unique_id, names)
        blocked = {unique_id} | {
            uid
            for uid, cap in self.data.known_settings.items()
            if cap.setting.name in names
        }
        snapshot = replace(
            snapshot, unverified_bindings=snapshot.unverified_bindings | blocked
        )
        self._pending_names.update(names)
        self._pending_weekly_owners.update(owners)
        if (
            self.last_update_success
            and self.telemetry.last_update_success
            and find_profile(self.telemetry.observed_inventory)[1]
            == capability.controller
        ):
            # Module loss or a refused property does not invalidate another
            # device's independently verified observations. The command path
            # still verifies its own exact identity, layout and bus release.
            self._publish_action(snapshot)
            self._request_control_recovery(scoped=True)
        else:
            self.data = snapshot
            self.async_set_update_error(error)
            self.async_update_listeners()
            self._request_control_recovery()

    def start_protocol_test(self, user_id, guard, operation, *args):
        """Reserve one bounded run, owned by the backend rather than a browser."""
        self._check_open()
        guard()
        if self._protocol_test_stop is not None or self._protocol_test_task is not None:
            raise HomeAssistantError("Protocol test already running")
        stop = Event()
        self._protocol_test_stop = stop
        self._protocol_test_run_id = uuid4().hex
        self._protocol_test_user = user_id
        self._protocol_test_guard = guard
        self._protocol_test_result = {
            "status": "running",
            "started_at": datetime.now(UTC).isoformat(),
            "steps": [],
        }

        async def run():
            try:
                self._protocol_test_result = await operation(*args, guard, stop=stop)
            except asyncio.CancelledError:
                self._protocol_test_result["status"] = "stopped"
                raise
            except (ValueError, VBusError, HomeAssistantError, OSError) as error:
                self._protocol_test_result.update(
                    status="stopped" if stop.is_set() else "failed",
                    reason=str(error),
                    error_type=type(error).__name__,
                    phase=getattr(error, "phase", None),
                )
            finally:
                # Unexpected exceptions still propagate to HA's task handler;
                # the retained result must not remain running.
                if self._protocol_test_result["status"] == "running":
                    self._protocol_test_result.update(
                        status="failed", error="protocol_test_failed"
                    )
                self._protocol_test_result.setdefault(
                    "finished_at", datetime.now(UTC).isoformat()
                )
                if self._protocol_test_stop is stop:
                    self._protocol_test_stop = None
                self._protocol_test_task = None

        self._protocol_test_task = self.hass.async_create_task(run(), eager_start=False)
        return self.protocol_test_status(user_id)

    def protocol_test_status(self, user_id):
        """Return small status metadata; trace rows are retrieved separately."""
        running = self._protocol_test_task is not None
        if self._protocol_test_user != user_id:
            return {"status": "busy" if running else "idle"}
        result = self._protocol_test_result
        if result is None:
            return {"status": "idle"}
        self._protocol_test_guard()
        return {
            "run_id": self._protocol_test_run_id,
            "status": "running" if running else result["status"],
            "step_count": len(result.get("steps", ())),
            "has_passive_final": "passive_final" in result,
            "result": {
                key: value
                for key, value in result.items()
                if key not in ("steps", "passive_final")
            },
        }

    def protocol_test_evidence(self, user_id, run_id, step):
        """Read one immutable completed result row, without issuing a command."""
        status = self.protocol_test_status(user_id)
        if (
            not run_id
            or status.get("run_id") != run_id
            or self._protocol_test_task is not None
        ):
            raise HomeAssistantError("Protocol test result is unavailable")
        result = self._protocol_test_result
        if step == -1 and "passive_final" in result:
            return result["passive_final"]
        if 0 <= step < status["step_count"]:
            return result["steps"][step]
        raise HomeAssistantError("Protocol test evidence row is unavailable")

    def stop_protocol_test(self):
        """Stop after the in-flight wire command and controlled release."""
        if self._protocol_test_stop is not None:
            self._protocol_test_stop.set()
            return True
        return False

    async def async_raw_protocol_test(
        self,
        address,
        script,
        repeats,
        reuse,
        isolate_http,
        passive,
        confirmed,
        timeout,
        guard,
        *,
        stop=None,
    ):
        """Run explicit raw commands independently of live HA parameter authority."""
        if (
            not 0 < address <= 0x7F7F
            or address & 0x8080
            or not 1 <= repeats <= 10
            or not 0.1 <= timeout <= 5
        ):
            raise ValueError("Invalid controller address, repeat count or timeout")
        groups = parse_protocol_test(script, raw_address=address)
        mutation = any(
            kind == "grant" and any(raw_mutation(frame) for frame, _ in commands)
            for kind, commands in groups
        )
        if mutation and not confirmed:
            raise ValueError("Confirm safe installation before raw mutation")
        if (
            self._protocol_test_stop is not None
            and self._protocol_test_stop is not stop
        ):
            raise HomeAssistantError("Protocol test already running")
        stop = stop if stop is not None else Event()
        self._protocol_test_stop = stop
        result = {
            "status": "running",
            "mode": "raw",
            "address": address,
            "timeout": timeout,
            "script": script,
            "reuse": reuse,
            "isolate_http": isolate_http,
            "passive": passive,
            "started_at": datetime.now(UTC).isoformat(),
            "steps": [],
        }
        if self._protocol_test_task is not None:
            self._protocol_test_result = result
        started = monotonic()
        attempted_mutation = False
        try:
            async with self._lock:
                try:
                    guard()
                    self._check_open()
                    await run_parameter_job(self.hass, self.api.begin_protocol_test)
                    for cycle in range(repeats):
                        for kind, commands in groups:
                            guard()
                            self._check_open()
                            if stop.is_set() or monotonic() - started >= 180:
                                result["status"] = (
                                    "stopped" if stop.is_set() else "time_limit"
                                )
                                return result
                            row = {"cycle": cycle + 1, "kind": kind, "steps": []}
                            result["steps"].append(row)
                            if kind == "wait":
                                await run_parameter_job(self.hass, stop.wait, commands)
                                row["seconds"] = commands
                                continue
                            attempted_mutation |= kind == "grant" and any(
                                raw_mutation(frame) for frame, _ in commands
                            )
                            job = asyncio.create_task(
                                self._async_hard_grant(
                                    self.api.raw_protocol_step,
                                    address,
                                    kind,
                                    commands,
                                    reuse,
                                    isolate_http,
                                    passive,
                                    stop,
                                    row,
                                    timeout,
                                    guard=guard,
                                    hard_reason="protocol_test",
                                    scope=(address, kind),
                                )
                            )
                            try:
                                await asyncio.shield(job)
                            except asyncio.CancelledError:
                                stop.set()
                                drained = asyncio.gather(job, return_exceptions=True)
                                while not drained.done():
                                    try:
                                        await asyncio.shield(drained)
                                    except asyncio.CancelledError:
                                        continue
                                raise
                            if row.get("refused"):
                                result["status"] = "refused"
                                return result
                    result["status"] = "stopped" if stop.is_set() else "complete"
                finally:
                    evidence = await run_parameter_job(
                        self.hass, self.api.end_protocol_test
                    )
                    if evidence is not None:
                        result["passive_final"] = evidence
                    if attempted_mutation and self.data is not None:
                        # Raw values are evidence, not native control authority.
                        self._pending_relay_recovery.update(self.data.known_relays)
                        names = {
                            cap.setting.name
                            for cap in self.data.known_settings.values()
                        }
                        self._pending_names.update(names)
                        snapshot = self.data.invalidate_configuration(names)
                        for uid in tuple(snapshot.capabilities):
                            snapshot = snapshot.invalidate_relay(uid, set())
                        self.data = snapshot
                        self._command_only_bootstrapped = False
                        self.async_set_update_error(
                            VBusError("Raw mutation requires native recovery")
                        )
                        self._prioritize_control_recovery()
        except (VBusError, HomeAssistantError, ValueError, OSError) as error:
            result["status"] = "stopped" if stop.is_set() else "failed"
            result["error"] = ERROR_CODES.get(str(error), "protocol_test_failed")
            result["reason"] = str(error)
            result["error_type"] = type(error).__name__
            result["phase"] = getattr(error, "phase", None)
        finally:
            self._protocol_test_stop = None
            result["finished_at"] = datetime.now(UTC).isoformat()
            if not self.closing and not self.runtime.closing:
                self.telemetry.schedule_passive_connection()
                self.hass.async_create_task(self.async_request_refresh())
        return result

    async def async_protocol_test(
        self,
        unique_id,
        script,
        repeats,
        reuse,
        isolate_http,
        passive,
        guard,
        *,
        stop=None,
    ):
        """Exclusive bounded diagnostics using native relay authority and publication."""
        groups = parse_protocol_test(script)
        if type(repeats) is not int or not 1 <= repeats <= 10:
            raise ValueError("Repeat count must be between 1 and 10")
        if (
            self._protocol_test_stop is not None
            and self._protocol_test_stop is not stop
        ):
            raise HomeAssistantError("Protocol test already running")
        stop = stop if stop is not None else Event()
        self._protocol_test_stop = stop
        result = {
            "status": "running",
            "started_at": datetime.now(UTC).isoformat(),
            "reuse": reuse,
            "isolate_http": isolate_http,
            "passive": passive,
            "steps": [],
        }
        if self._protocol_test_task is not None:
            self._protocol_test_result = result
        started = monotonic()
        try:
            async with self._lock:
                try:
                    guard()
                    self._check_open()
                    if not self.last_update_success or not self.data:
                        raise HomeAssistantError("Relay capability is unavailable")
                    capability = self.data.capabilities.get(unique_id)
                    if capability is None:
                        raise HomeAssistantError("Relay capability is unavailable")
                    if any(
                        kind == "grant"
                        and any(
                            cmd in ("SET", "EXPECT") and value not in capability.options
                            for cmd, value in commands
                        )
                        for kind, commands in groups
                    ):
                        raise ValueError("Mode is not supported by this relay")
                    await run_parameter_job(self.hass, self.api.begin_protocol_test)
                    for cycle in range(repeats):
                        for kind, commands in groups:
                            guard()
                            self._check_open()
                            if stop.is_set() or monotonic() - started >= 180:
                                result["status"] = (
                                    "stopped" if stop.is_set() else "time_limit"
                                )
                                return result
                            row = {"cycle": cycle + 1, "kind": kind, "steps": []}
                            result["steps"].append(row)
                            if kind == "wait":
                                await run_parameter_job(self.hass, stop.wait, commands)
                                row["seconds"] = commands
                                continue
                            prior = capability
                            live = await self.telemetry.async_action_telemetry(
                                capability
                            )
                            guard()
                            self._check_open()
                            if stop.is_set():
                                result["status"] = "stopped"
                                return result
                            mutation = kind == "grant" and any(
                                cmd == "SET" for cmd, _ in commands
                            )
                            job = asyncio.create_task(
                                self._async_mutation_job(
                                    capability,
                                    self.api.protocol_test_step,
                                    live,
                                    capability,
                                    kind,
                                    commands,
                                    reuse,
                                    isolate_http,
                                    passive,
                                    stop,
                                    row,
                                )
                            )
                            try:
                                capability = await asyncio.shield(job)
                            except asyncio.CancelledError:
                                stop.set()
                                drained = asyncio.gather(job, return_exceptions=True)
                                while not drained.done():
                                    try:
                                        await asyncio.shield(drained)
                                    except asyncio.CancelledError:
                                        continue
                                if (
                                    mutation
                                    and not self.closing
                                    and not self.runtime.closing
                                ):
                                    self._invalidate_uncertain_control(
                                        unique_id,
                                        prior,
                                        VBusError("Relay outcome uncertain"),
                                    )
                                raise
                            except (VBusError, HomeAssistantError):
                                if (
                                    kind == "grant"
                                    and not self.closing
                                    and not self.runtime.closing
                                ):
                                    self._invalidate_uncertain_control(
                                        unique_id,
                                        prior,
                                        VBusError("Protocol test failed"),
                                    )
                                raise
                            if kind == "grant" and row["steps"]:
                                dependents, _, owners = (
                                    self.data.affected_configuration(capability.name)
                                    if mutation
                                    else (set(), set(), set())
                                )
                                self._publish_verified_action(
                                    unique_id, capability, dependents, owners=owners
                                )
                                self._pending_names.update(dependents)
                                self._pending_weekly_owners.update(owners)
                            if row.get("expectation_failed"):
                                result["status"] = "expectation_failed"
                                return result
                    result["status"] = "stopped" if stop.is_set() else "complete"
                finally:
                    # No test connection or paused admission survives any exit.
                    evidence = await run_parameter_job(
                        self.hass, self.api.end_protocol_test
                    )
                    if evidence is not None:
                        result["passive_final"] = evidence
        except (VBusError, HomeAssistantError, ValueError, OSError) as error:
            result["status"] = "stopped" if stop.is_set() else "failed"
            result["error"] = ERROR_CODES.get(str(error), "protocol_test_failed")
            result["phase"] = getattr(error, "phase", None)
            result["reason"] = str(error)
            result["error_type"] = type(error).__name__
        finally:
            self._protocol_test_stop = None
            result["finished_at"] = datetime.now(UTC).isoformat()
            if not self.closing and not self.runtime.closing:
                self.telemetry.schedule_passive_connection()
                self.hass.async_create_task(self.async_request_refresh())
        return result

    async def _async_set_mode(self, unique_id, option, *, timing=None):
        if self.closing:
            raise HomeAssistantError("Relay capability is unavailable")
        if getattr(self, "_protocol_test_stop", None) is not None:
            raise HomeAssistantError("Protocol test running; retry after completion")
        async with self._lock:
            if self.closing or not self.last_update_success or not self.data:
                raise HomeAssistantError("Relay capability is unavailable")
            if timing is not None:
                timing["admitted"] = monotonic()
            prior = capability = self.data.command_binding(unique_id)
            if (
                capability is None
                or unique_id not in self.data.known_relays
                or self._command_recovery_pending(unique_id, capability)
            ):
                raise HomeAssistantError("Relay capability is unavailable")
            # Recheck the target's own identity, never wait on a previous
            # mutation's unrelated HTTP renewal or bypass live authority.
            try:
                live = await self.telemetry.async_action_telemetry(capability)
            except HomeAssistantError as error:
                if not self.closing and not self.runtime.closing:
                    if (
                        capability.registration_source
                        == "activation_and_observed_module"
                    ):
                        self._invalidate_uncertain_control(unique_id, capability, error)
                    else:
                        self._pending_relay_recovery.add(unique_id)
                        self._request_control_recovery(scoped=True)
                raise
            if self.closing:
                raise HomeAssistantError("Relay capability is unavailable")
            if timing is not None:
                timing["dispatched"] = monotonic()
            try:
                capability = await self._async_mutation_job(
                    capability,
                    self.api.set_relay_mode,
                    live,
                    capability,
                    option,
                    grant_steps=True,
                )
            except asyncio.CancelledError:
                # The worker drains before releasing ownership. Its mutation
                # may have completed even though the caller lost the result.
                if not self.closing and not self.runtime.closing:
                    self._invalidate_uncertain_control(
                        unique_id, prior, VBusError("Relay outcome uncertain")
                    )
                raise
            except VBusError as error:
                code = ERROR_CODES.get(str(error))
                if isinstance(error, VBusTransientError) or code in (
                    "write_outcome_uncertain",
                    "acknowledgement_mismatch",
                    "readback_mismatch",
                    "unsupported_parameter",
                    "options_changed",
                    "read_refused",
                    "unsupported_mode",
                    "identity_changed",
                ):
                    self._invalidate_uncertain_control(unique_id, prior, error)
                else:
                    self.async_set_update_error(error)
                    if code == "authentication":
                        self.invalidate_inventory_refresh()
                    else:
                        self._pending_relay_recovery.add(unique_id)
                        self._request_control_recovery()
                raise
            if timing is not None:
                timing["readback"] = monotonic()
            # Manual mode is a prerequisite of pump settings. Invalidate
            # dependent controls immediately rather than leave writable stale
            # projections until the next scheduled parameter refresh.
            dependents, _, owners = (
                self.data.affected_configuration(capability.name)
                if capability != prior
                else (set(), set(), set())
            )
            self._publish_verified_action(
                unique_id, capability, dependents, owners=owners
            )
            if timing is not None:
                timing["published"] = monotonic()
            # The verified native snapshot already disproves fixed-speed or
            # manual-mode dependencies. Do not read an inapplicable setting.
            inactive = {
                name
                for name in dependents
                if self.data.property_reasons.get(name) == "inactive"
            }
            self._pending_names.difference_update(inactive)
            dependents.difference_update(inactive)
            self._pending_names.update(dependents)
            self._pending_weekly_owners.update(owners)
            if (dependents or owners) and option == "Auto":
                # Keep the existing exact dependent Apply contract; no
                # unrelated HTTP renewal prerequisite.
                await self._async_confirm_action_dependencies(dependents, owners)
