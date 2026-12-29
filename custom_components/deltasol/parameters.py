"""Positive, profile-driven VBus relay capabilities.

Reference: RESOL BX Plus 2.08 RPT package SHA256
1bcc59cac3d4176c68de255fced3b95840bada06db33b0bdae0cddb007a9f079.
Reference indices are a layout fingerprint, never blind write targets.
EM subaddresses use 0x6650 + SA (resol-vbus JSON live-data server).
The BX Plus manual specifies five local relays and two EM slots.
"""

import asyncio
import struct
from collections import Counter
from collections.abc import Callable
from contextlib import asynccontextmanager, contextmanager, nullcontext
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import cached_property, partial
from threading import RLock
from time import monotonic, sleep
from typing import Literal

from .bx_plus import (
    BX_PLUS_READ_SOLAR_SELECTIONS,
    SETTINGS,
    WEEKLY_OWNERS,
    AssignedOutputRole,
    bx_plus_additional_function_inventory,
    bx_plus_consumed_output_reference,
    bx_plus_function_alias,
    bx_plus_function_presentation,
    bx_plus_function_status_definition,
    bx_plus_hardware_layout,
    bx_plus_heating_reason_definition,
    bx_plus_heating_telemetry_plan,
    bx_plus_input_registry,
    bx_plus_installation_preference_conditions,
    bx_plus_message_definitions,
    bx_plus_output_measurement_definition,
    bx_plus_output_registry,
    bx_plus_reference_conditions,
    bx_plus_runtime_temperature,
    bx_plus_sd_status_definitions,
    bx_plus_selector_runtime_read,
    bx_plus_sensor_reference_slot,
    bx_plus_sensor_reference_sources,
    bx_plus_specialized_input_contract,
    bx_plus_telemetry_binding,
    bx_plus_telemetry_parameter_candidates,
    bx_plus_telemetry_route_role,
    bx_plus_temperature_parameter_binding,
    native_menu_review_reason,
    weekly_settings_for,
)
from .catalog import (
    SOLAR_DEDICATED,
    Catalog,
    CatalogError,
    bx_plus_conditional_status_kind,
    bx_plus_technical_read_kind,
    decoded_value,
    native_time_unit,
    ordinal_options,
)
from .configuration import (
    ActorReferences,
    AnyDependencies,
    ConfigurationCapability,
    Dependency,
    DeviceIdentity,
    FunctionSelection,
    PeerComparison,
    Setting,
    SolarSelection,
    WeeklyOwner,
    WeeklyProgram,
    bind_setting,
    encode_action,
    find_device,
    format_weekly_day,
    http_field_identity,
    is_operating_control,
    observed_function_assignments,
    project_assignments,
)
from .const import VBUS_LOAD_LIMITS
from .grant_protocol import (
    GrantCompletion,
    GrantNotReady,
    GrantPermitViolation,
    ReadResyncContinuation,
    active_permit,
    compatible_cost,
    permit_execution,
    rolling_wait,
)
from .grant_protocol import (
    plan_identity as physical_plan_identity,
)
from .vbus import (
    BUS_OFFER_SECONDS,
    CONTROLLER_INACTIVITY_SECONDS,
    ERROR_CODES,
    SELF_ADDRESS,
    Datagram,
    ParameterObservation,
    VBusError,
    VBusTransientError,
    open_passive_vbus,
    open_vbus,
    read_gateway_channel,
    read_gateway_channels,
)

# Initial conservative reconnect guard; tune against physical KM2 evidence.
SESSION_GAP_SECONDS = 1.5
SESSION_IDLE_SECONDS = 10
LOAD_WINDOW_SECONDS = 60
RELAY_READ_ATTEMPTS = 3
SESSION_FAILURE_GAPS = (2, 5, 10, 20, 30)
NO_REFRESH_LEAD = timedelta(0)
PROPERTY_RETRY_LIMIT = 3
STATIC_PROPERTY_REFRESH_INTERVAL = timedelta(seconds=60)

MODE_VALUES = {"Auto": 2, "Off": 0, "On": 4, "Min": 1, "Max": 3}
OBSERVED_MODES = {value: name for name, value in MODE_VALUES.items()}


@dataclass(frozen=True)
class RelayGroup:
    """One controller-owned relay group and its physical device."""

    key: str
    address: int
    prefix: str
    indices: tuple[int, ...]
    flags: tuple[tuple[str, int], ...] = ()

    def parameter(self, number, suffix):
        return f"{self.prefix}_R{number}_{suffix}"


@dataclass(frozen=True)
class ControllerProfile:
    """Verified parameter semantics for a controller family."""

    name: str
    address: int
    schema_index: int
    groups: tuple[RelayGroup, ...]
    module_presence_lookup_optional_changeset: int | None = None
    configuration_changeset: int | None = None
    settings: tuple[Setting, ...] = ()
    weekly_owners: tuple[WeeklyOwner, ...] = ()
    weekly_factory: Callable | None = None
    menu_review: Callable[[str], str] | None = None
    telemetry_binding: Callable | None = None
    temperature_parameter_binding: Callable | None = None
    telemetry_parameter_candidates: Callable | None = None
    telemetry_route_role: Callable | None = None
    hardware_layout: Callable | None = None
    additional_module_flags: tuple[tuple[str, tuple[tuple[str, int], ...]], ...] = ()
    native_output_registry: Callable | None = None
    native_input_registry: Callable | None = None
    native_sensor_reference: Callable | None = None
    native_sensor_sources: Callable | None = None
    native_input_definition_count: int | None = None
    native_input_read_count: int | None = None
    additional_function_inventory: Callable | None = None
    native_function_alias: Callable | None = None
    native_function_presentation: Callable | None = None
    native_reference_conditions: Callable | None = None
    native_consumed_output_reference: Callable | None = None
    native_installation_preference_conditions: Callable | None = None
    native_read_selections: tuple[
        tuple[str, SolarSelection | FunctionSelection], ...
    ] = ()

    @property
    def module_registry(self):
        """Native slots are not necessarily mapped physical module groups."""
        return {
            **{group.key: group.flags for group in self.groups if group.flags},
            **dict(self.additional_module_flags),
        }

    @cached_property
    def _dependency_index(self):
        """Static profile relationships, not current controller availability."""
        index = {}
        for setting in self.settings:
            for name in setting.expected:
                index.setdefault(name, []).append(setting)
        return {name: tuple(settings) for name, settings in index.items()}

    @cached_property
    def _actor_physical_contracts(self):
        """Index immutable profile contracts independently of live evidence."""
        contracts = {}
        for setting in self.settings:
            for reference in setting.actor_references():
                if reference.physical and reference.name in setting.expected:
                    contracts.setdefault((reference.name, reference.index), set()).add(
                        reference.physical
                    )
        return {key: frozenset(values) for key, values in contracts.items()}

    @cached_property
    def function_selection_contracts(self):
        """One exact native selection inventory, independent of write admission."""
        result = {}
        for root, selection in self.native_read_selections:
            result.setdefault(selection.name, []).append((root, None, selection))
        for setting in self.settings:
            if not setting.native_slot:
                continue
            for selection in setting.reference_dependencies():
                if isinstance(selection, SolarSelection):
                    # Read relations do not depend on editor target-unit variants.
                    row = (
                        setting.native_slot[0],
                        None,
                        replace(selection, target_unit=None),
                    )
                elif isinstance(selection, FunctionSelection):
                    row = (setting.native_slot[0], setting, selection)
                else:
                    continue
                variants = result.setdefault(selection.name, [])
                if row not in variants:
                    variants.append(row)
        return {name: tuple(variants) for name, variants in result.items()}

    @cached_property
    def function_selections_by_root(self):
        """Index the existing static selection contracts by native owner."""
        roots = {}
        for name, variants in self.function_selection_contracts.items():
            for root, setting, selection in variants:
                roots.setdefault(root, {}).setdefault(name, []).append(
                    (setting, selection)
                )
        return {
            root: {name: tuple(rows) for name, rows in fields.items()}
            for root, fields in roots.items()
        }

    @cached_property
    def _weekly_dependency_index(self):
        index = {}
        for owner in self.weekly_owners:
            for name in owner.expected:
                index.setdefault(name, set()).add(owner.name)
        return {name: frozenset(owners) for name, owners in index.items()}

    def dependent_settings(self, changeset, name):
        if changeset != self.configuration_changeset:
            return ()
        return self._dependency_index.get(name, ())

    def affected_weekly_owners(self, changeset, name):
        if changeset != self.configuration_changeset:
            return set()
        return set(self._weekly_dependency_index.get(name, ()))

    def settings_for(self, changeset, catalog=None):
        """Return the existing authorized capabilities, without global BX rules."""
        return self.binding_review(changeset, catalog)[0]

    def binding_review(self, changeset, catalog=None):
        """Return supported bindings and concrete rejected contract reasons.

        A rejection of one definition must not silently remove unrelated
        compatible controls. Reasons describe contract validation, not access.
        """
        if changeset != self.configuration_changeset:
            return (), {}
        if catalog is None:
            return self.settings, {}
        if not catalog.matches(self.address, changeset):
            return (), {}
        return catalog.profile_binding(self, self._bind_catalog)

    def reference_read_conditions(self, root, type_value, name, *, catalog):
        """Bind native read predicates once, never their live applicability."""
        if self.native_reference_conditions is None:
            return None
        if (
            isinstance(catalog, Catalog)
            and catalog.matches(self.address, self.configuration_changeset)
            and name in catalog.by_name
            and (type_value is None or type(type_value) is int)
        ):
            return catalog.bound_profile(self, self._bind_catalog).reference_predicate(
                catalog, root, type_value, name
            )
        return self.native_reference_conditions(root, type_value, name, catalog=catalog)

    def installation_read_conditions(self, catalog, definition):
        if self.native_installation_preference_conditions is None:
            return None
        if (
            isinstance(catalog, Catalog)
            and catalog.matches(self.address, self.configuration_changeset)
            and catalog.by_name.get(definition.name) is definition
        ):
            return catalog.bound_profile(
                self, self._bind_catalog
            ).installation_predicate(catalog, definition)
        return self.native_installation_preference_conditions(catalog, definition)

    def input_layout_for(self, catalog):
        """Reuse the exact static input registry; never live observations."""
        return catalog.bound_profile(self, self._bind_catalog).native_input_layout

    def _selector_layout(self, contracts, catalog):
        return tuple(_build_selector_layout(self, contracts, catalog))

    def _capture_hint_selectors(self, contracts):
        names = {
            setting.installed_by.name
            for setting in contracts
            if setting.installed_by and setting.weekly_slot is None
        }
        if any(setting.weekly_slot is not None for setting in contracts):
            names.update(owner.name for owner in self.weekly_owners)
        return frozenset(names)

    @cached_property
    def _unbound_capture_hint_selectors(self):
        return self._capture_hint_selectors(self.settings)

    def capture_hint_selectors(self, catalog):
        """Static hint names for this exact profile binding, never observations."""
        if catalog is None:
            return self._unbound_capture_hint_selectors
        if not catalog.matches(self.address, self.configuration_changeset):
            return frozenset()
        return catalog.bound_profile(self, self._bind_catalog).capture_hint_selectors

    def _hardware_preference_layout(self, catalog):
        return _native_hardware_preference_layout(self, catalog)

    def _controller_reference_contracts(self, catalog):
        """Compile static, controller-owned reference predicates."""
        result = {}
        for root, fields in catalog.controller_reference_fields.items():
            for name, (kind, definition) in fields.items():
                conditions = self.reference_read_conditions(
                    root, None, name, catalog=catalog
                )
                if conditions is not None:
                    result.setdefault(root, {})[name] = (kind, definition, conditions)
        return result

    def _bind_catalog(self, catalog):
        """Compile only the static, already provenance-checked metadata."""
        try:
            definitions = catalog.by_name
        except CatalogError:
            return (), {}
        bound = []
        rejected = {}
        sensitivity = {}
        for setting in self.settings:
            try:
                bound.append(
                    bind_setting(setting, definitions, _sensitivity=sensitivity)
                )
            except CatalogError as error:
                rejected.setdefault(setting.name, set()).add(str(error))
        if self.weekly_factory is not None:
            bound.extend(self.weekly_factory(definitions))
        return tuple(bound), {
            name: tuple(sorted(reasons)) for name, reasons in rejected.items()
        }


def telemetry_parameter_candidates(
    key, endpoint, controller, changeset, catalog, inventory
):
    """Resolve reviewed read candidates through the matching controller profile."""
    if (
        controller is None
        or catalog is None
        or not catalog.matches(controller.address, changeset)
    ):
        return ()
    profiles = [
        profile
        for profile in PROFILES
        if profile.address == controller.address
        and profile.configuration_changeset == changeset
        and profile.telemetry_parameter_candidates is not None
    ]
    if len(profiles) != 1:
        return ()
    return profiles[0].telemetry_parameter_candidates(
        key, endpoint, controller, catalog, inventory
    )


PROFILES = (
    ControllerProfile(
        "BX Plus 2.08",
        0x7112,
        86,
        (
            RelayGroup(
                "controller", 0x7112, "Relais_Regler", (1977, 1991, 2005, 2019, 2033)
            ),
            RelayGroup(
                "M1",
                0x6651,
                "Relais_Modul1",
                (2173, 2187, 2201, 2215, 2229),
                (("Modul1_Aktiviert", 191), ("Modul1_Vorhanden", 193)),
            ),
            RelayGroup(
                "M2",
                0x6652,
                "Relais_Modul2",
                (2243, 2257, 2271, 2285, 2299),
                (("Modul2_Aktiviert", 197), ("Modul2_Vorhanden", 199)),
            ),
        ),
        # Full physical scan on 2734DABC: all five activation flags read,
        # all volatile presence flags unresolved. Require positive observed
        # physical module identity + exact activation and relay mappings.
        module_presence_lookup_optional_changeset=0x2734DABC,
        configuration_changeset=0x2734DABC,
        weekly_owners=WEEKLY_OWNERS,
        weekly_factory=weekly_settings_for,
        menu_review=native_menu_review_reason,
        telemetry_binding=bx_plus_telemetry_binding,
        temperature_parameter_binding=bx_plus_temperature_parameter_binding,
        telemetry_parameter_candidates=bx_plus_telemetry_parameter_candidates,
        telemetry_route_role=bx_plus_telemetry_route_role,
        hardware_layout=bx_plus_hardware_layout,
        native_output_registry=bx_plus_output_registry,
        native_input_registry=bx_plus_input_registry,
        native_sensor_reference=bx_plus_sensor_reference_slot,
        native_sensor_sources=bx_plus_sensor_reference_sources,
        # Exact descriptor/menu verification, not physical port counts.
        native_input_definition_count=312,
        native_input_read_count=167,
        additional_function_inventory=bx_plus_additional_function_inventory,
        native_function_alias=bx_plus_function_alias,
        native_function_presentation=bx_plus_function_presentation,
        native_reference_conditions=bx_plus_reference_conditions,
        native_read_selections=(
            *BX_PLUS_READ_SOLAR_SELECTIONS,
            (
                "Heizung_Estrichtrocknung",
                FunctionSelection(
                    "Heizung_Estrichtrocknung_HeizkreisMaske", 17216, heating=True
                ),
            ),
        ),
        native_consumed_output_reference=bx_plus_consumed_output_reference,
        native_installation_preference_conditions=bx_plus_installation_preference_conditions,
        additional_module_flags=(
            ("M3", (("Modul3_Aktiviert", 203), ("Modul3_Vorhanden", 205))),
            ("M4", (("Modul4_Aktiviert", 209), ("Modul4_Vorhanden", 211))),
            ("M5", (("Modul5_Aktiviert", 215), ("Modul5_Vorhanden", 217))),
        ),
        settings=SETTINGS,
    ),
)


def http_route_alias(key, endpoint):
    """The documented alternative spelling of the same protocol-10 field."""
    identity = http_field_identity(key, endpoint)
    if identity is None or identity[1][1] != 0x10:
        return None
    header, _, field_id = key.partition("__")
    parts = header.split("_")
    if len(parts) == 4:
        parts.insert(3, "10")
    else:
        parts.pop(3)
    return "_".join(parts) + "__" + field_id


def http_property_identity(key, endpoint):
    """Expose an exact native field identity until a semantic binding is proven."""
    identity = http_field_identity(key, endpoint)
    if identity is None:
        return None
    device, (destination, protocol, command, field_id) = identity
    return (
        f"{device.native_key}/packet/{destination:04X}/{protocol:02X}/"
        f"{command:04X}/{field_id}"
    )


def telemetry_device_owner(key, endpoint, inventory, profile, controller):
    """Choose the observed logical physical owner, or retain the packet source."""
    identity = http_field_identity(key, endpoint)
    if identity is None:
        return None
    source = identity[0]
    if profile and profile.telemetry_binding:
        binding = profile.telemetry_binding(key, endpoint, controller)
        if binding:
            owner = find_device(inventory, binding[0])
            if (
                owner is not None
                and owner.serial == source.serial
                and owner.channel == source.channel
            ):
                return owner
    return source


def module_source_status(inventory, previous, controller, address):
    """Independent source evidence, never inferred from an addressed command."""

    def matches(devices):
        owner = find_device(devices, address)
        return bool(
            owner
            and owner.serial == controller.serial
            and owner.channel == controller.channel
        )

    if matches(inventory):
        return "source_observed"
    if matches(previous):
        return "previously_observed_unavailable"
    return "not_observed"


def module_route_presence(current, historical):
    """Classify exact module-dependent routes, including retained registrations.

    Only a positively identified current controller permits absence classification.
    Aggregate temperatures and outgoing commands do not establish module presence.
    """
    inventory = device_inventory(current)
    profile, controller = find_profile(inventory)
    if not profile or not profile.telemetry_binding:
        return {}
    previous = device_inventory(historical)
    states = {}
    owners = {}
    for key, endpoint in {**historical, **current}.items():
        binding = profile.telemetry_binding(key, endpoint, controller)
        if binding is None:
            continue
        address, capability = binding
        route = http_field_identity(key, endpoint)
        aggregate = (
            route is not None
            and profile.telemetry_route_role is not None
            and profile.telemetry_route_role(binding, route[0].address)
            == "module_aggregate_temperature"
        )
        if not (capability.startswith("command/") or aggregate):
            continue
        if address not in owners:
            owners[address] = module_source_status(
                inventory, previous, controller, address
            )
        states[key] = owners[address]
    return states


def unobserved_module_routes(current):
    """Exclude current fields without independent module source evidence."""
    return {
        key
        for key, status in module_route_presence(current, {}).items()
        if status != "source_observed"
    }


def telemetry_structure_signature(endpoints):
    """Only fields that can change the native physical/semantic structure."""
    return frozenset(
        (
            key,
            (endpoint.product_details or {}).get("serial"),
            endpoint.bus_src,
            endpoint.bus_dest,
            endpoint.name,
            endpoint.unit,
        )
        for key, endpoint in endpoints.items()
    )


def telemetry_capability_identities(current, historical):
    """Describe verified packet semantics independently of HA entity identity.

    Historical packet evidence can explain a binding, but cannot establish
    current installation, availability, or write authority.
    """
    known = {**historical, **current}
    profile, controller = find_profile(device_inventory(known))
    if not profile or not profile.telemetry_binding:
        return {}
    identities = {}
    for key, endpoint in known.items():
        binding = profile.telemetry_binding(key, endpoint, controller)
        if binding:
            address, capability = binding
            identities[key] = f"{controller.key_for_address(address)}/{capability}"
    return identities


def temperature_binding(key, endpoint, controller, changeset, catalog, inventory=None):
    """Dispatch an exact read-only typed binding to the observed profile.

    Module bindings require current physical inventory. Without it, only the
    existing positively re-identified controller route can be considered.
    The caller must additionally prove live lookup and read success.
    """
    if (
        controller is None
        or controller.channel != 0
        or catalog is None
        or endpoint.unit not in ("°C", "°F")
        or not catalog.matches(controller.address, changeset)
    ):
        return None
    matches = [
        profile
        for profile in PROFILES
        if profile.address == controller.address
        and profile.configuration_changeset == changeset
        and profile.temperature_parameter_binding is not None
    ]
    if len(matches) != 1:
        return None
    return matches[0].temperature_parameter_binding(
        key, endpoint, controller, catalog, inventory
    )


def valid_temperature_raw(value):
    """Reject reserved extremes observed on the native input contract."""
    return type(value) is int and -9999 < value < 9999 and abs(value) != 8888


def exact_read_value(observations, component):
    """Use only the positively correlated exact parameter observation."""
    name, index = component
    row = observations.get(name)
    if row and row.status == "read" and row.index == index and type(row.value) is int:
        return row.value
    return None


def temperature_proxy_codec_proven(catalog, observations, components):
    """Corroborate the exact input's selected proxy codec from capture evidence.

    The native input value and its min/max properties share the exact
    TemperatureProxy and Sensor_TemperatureSensor type chain. The same
    physical object's readable min/max parent and selected child must match;
    raw capture values never become current measurements.
    """
    selector, parent = components
    selected = exact_read_value(observations, selector)
    if selected not in (0, 1) or exact_read_value(observations, parent) is None:
        return False
    name, index = parent
    definition = catalog.by_name[name]
    suffix = "C" if selected == 0 else "F"
    child = catalog.by_name[f"{name}_{suffix}"]
    for property_name, offset in (("MinimumWert", 7), ("MaximumWert", 10)):
        related = f"{name.removesuffix('_Wert')}_{property_name}"
        proxy = catalog.by_name.get(related)
        typed = catalog.by_name.get(f"{related}_{suffix}")
        if (
            proxy is None
            or typed is None
            or proxy.index != index + offset
            or typed.index != proxy.index + 1 + selected
            or proxy.metadata.get("compound_parent_read_candidate") is not True
            or proxy.metadata.get("selector_ref") != selector[0]
            or proxy.metadata.get("struct_ref") != definition.metadata.get("struct_ref")
            or typed.metadata.get("compound_ref") != related
            or typed.metadata.get("storeFactor") != "0.1"
            or typed.metadata.get("rpt_storage") != "persistent"
            or tuple(proxy.metadata.get("type_chain", ()))[2:]
            != tuple(definition.metadata.get("type_chain", ()))[2:]
            or tuple(typed.metadata.get("type_chain", ()))[2:]
            != tuple(child.metadata.get("type_chain", ()))[2:]
        ):
            continue
        value = exact_read_value(observations, (related, proxy.index))
        if (
            valid_temperature_raw(value)
            and value != 0
            and value
            == exact_read_value(observations, (f"{related}_{suffix}", typed.index))
        ):
            return True
    return False


def temperature_read_plan(
    key, endpoint, controller, changeset, catalog, inventory=None, capture=None
):
    """Prefer the corroborated parent when the exact direct child is unresolved."""
    direct = temperature_binding(
        key, endpoint, controller, changeset, catalog, inventory
    )
    if direct is None:
        return None
    scalar = ("temperature_scalar", (direct,))
    if (
        capture is None
        or capture.status != "complete"
        or capture.controller != controller
        or capture.changeset != changeset
        or capture.catalog.digest != catalog.digest
    ):
        return scalar
    prior = capture.results.get(direct[0])
    if prior is None or prior.status not in ("not_resolved", "read_refused"):
        return scalar
    for kind, components in telemetry_parameter_candidates(
        key, endpoint, controller, changeset, catalog, inventory or {controller: []}
    ):
        if kind == "temperature_proxy" and temperature_proxy_codec_proven(
            catalog, capture.results, components
        ):
            return kind, components
    return scalar


def temperature_read_observation(plan, observations, native_unit):
    """Decode a fresh exact scalar or guarded proxy into its source unit."""
    kind, components = plan
    name, index = components[-1]
    raw = exact_read_value(observations, (name, index))
    if not valid_temperature_raw(raw):
        return None
    unit = native_unit
    if kind == "temperature_proxy":
        selected = exact_read_value(observations, components[0])
        if selected not in (0, 1):
            return None
        unit = "°C" if selected == 0 else "°F"
    return name, index, raw / 10, unit


def telemetry_read_plan(
    key, endpoint, controller, changeset, catalog, inventory=None, capture=None
):
    """Reuse the exact profile contract for read-only alternative measurements."""
    if endpoint.unit in ("°C", "°F"):
        plan = temperature_read_plan(
            key, endpoint, controller, changeset, catalog, inventory, capture
        )
        if plan is not None:
            return plan
    candidates = telemetry_parameter_candidates(
        key, endpoint, controller, changeset, catalog, inventory
    )
    if len(candidates) == 1 and candidates[0][0] in (
        "energy_counter",
        "volume_counter",
        "power_scalar",
        "output_percent",
        "heating_target",
        "heating_reason",
        "specialized_input",
    ):
        return candidates[0]
    return None


def telemetry_read_guards(plans):
    """Check selectors and counter rollover within the existing serialized grant."""
    stable = {}
    for kind, components in plans:
        if kind in ("temperature_scalar", "output_percent"):
            continue
        if kind in ("heating_target", "heating_reason", "specialized_input"):
            for name, _ in components[:-1]:
                stable.setdefault(name, set()).add(components[-1][0])
            continue
        selector = components[0][0]
        stable.setdefault(selector, set()).update(name for name, _ in components[1:])
        if kind == "energy_counter":
            # The high word is read before the low word and rechecked after it.
            high, low = components[2][0], components[1][0]
            stable.setdefault(high, set()).add(low)
    return stable


def telemetry_read_observation(plan, observations, native_unit, catalog):
    """Normalize an exact guarded measurement; incomplete evidence is unavailable."""
    kind, components = plan
    if kind in ("temperature_scalar", "temperature_proxy"):
        return temperature_read_observation(plan, observations, native_unit)
    if kind == "specialized_input":
        if not components:
            return None
        name, index = components[-1]
        contract = bx_plus_specialized_input_contract(catalog, name)
        if contract is None:
            return None
        row, units, guards = contract
        if (
            row.index != index
            or native_unit not in units
            or components != (*((n, i) for n, i, _ in guards), (name, index))
            or any(
                exact_read_value(observations, (n, i)) not in allowed
                for n, i, allowed in guards
            )
        ):
            return None
        raw = exact_read_value(observations, (name, index))
        if native_unit in ("°C", "°F") and not valid_temperature_raw(raw):
            return None
        value = decoded_value(row, raw)
        if type(value) not in (int, float) or not float(
            row.metadata["minimum"]
        ) <= value <= float(row.metadata["maximum"]):
            return None
        return name, index, value, native_unit
    if kind in ("heating_target", "heating_reason"):
        if len(components) != (4 if kind == "heating_target" else 3):
            return None
        name, index = components[-1]
        slot = (components[0][1] - 13684) // 495 + 1
        expected = bx_plus_heating_telemetry_plan(
            catalog,
            slot,
            "flow/target_temperature"
            if kind == "heating_target"
            else "operating/status",
            native_unit,
        )
        if (
            plan != expected
            or exact_read_value(observations, components[0]) != 1
            or exact_read_value(observations, components[1]) != slot
        ):
            return None
        raw = exact_read_value(observations, components[-1])
        if kind == "heating_reason":
            row = catalog.by_name[name]
            if raw not in ordinal_options(row):
                return None
            return name, index, raw, native_unit
        if exact_read_value(observations, components[2]) != (
            native_unit == "°F"
        ) or not valid_temperature_raw(raw):
            return None
        return name, index, raw / 10, native_unit
    if kind == "output_percent":
        if len(components) != 1 or native_unit != "%":
            return None
        name, index = components[0]
        row = bx_plus_output_measurement_definition(catalog, name)
        raw = exact_read_value(observations, (name, index))
        if row is None or row.index != index or raw is None or not 0 <= raw <= 100:
            return None
        return name, index, raw, "%"
    if kind not in ("energy_counter", "volume_counter", "power_scalar"):
        return None
    if exact_read_value(observations, components[0]) not in (1, 2):
        return None
    quantities = []
    for name, index in components[1:]:
        definition = catalog.by_name.get(name)
        raw = exact_read_value(observations, (name, index))
        if definition is None or definition.index != index or raw is None:
            return None
        value = decoded_value(definition, raw)
        if type(value) not in (int, float):
            return None
        quantities.append(value)
    if kind == "energy_counter":
        low, high = quantities
        if not (0 <= low < 10**9 and high >= 0):
            return None
        value, unit = high * 10**9 + low, "Wh"
    elif kind == "volume_counter":
        (value,) = quantities
        if value < 0:
            return None
        unit = native_unit  # Both supported spellings represent litres.
    else:
        (value,) = quantities
        unit = "W"
    name, index = components[-1]
    return name, index, value, unit


def module_temperature_groups(current, historical, *, historical_bindings=False):
    """Project exact equivalent HTTP temperature routes for observed modules.

    The native controller and physical module must actually be observed.
    Aggregate values alone do not establish an installed device.
    """
    inventory = device_inventory(current)
    profile, controller = find_profile(inventory)
    if not profile or not profile.telemetry_binding or not profile.telemetry_route_role:
        return {}
    groups = {}
    roles = {}
    # A fallback plan must also consider a historically bound route whose
    # current metadata conflicts. Live selection must use current metadata.
    routes = (
        {**current, **historical} if historical_bindings else {**historical, **current}
    )
    for key, endpoint in routes.items():
        binding = profile.telemetry_binding(key, endpoint, controller)
        route = http_field_identity(key, endpoint)
        if binding is None or route is None:
            continue
        role = profile.telemetry_route_role(binding, route[0].address)
        if role not in ("module_aggregate_temperature", "module_local_temperature"):
            continue
        address, _ = binding
        device = find_device(inventory, address)
        if device is None or device.serial != controller.serial:
            continue
        groups.setdefault(binding, []).append(key)
        roles[key] = role
    aliases = {}
    for keys in groups.values():
        # Keep a deterministic order, preferring the module-local broadcast.
        ordered = tuple(
            sorted(
                keys,
                key=lambda key: (
                    roles[key] == "module_aggregate_temperature",
                    key,
                ),
            )
        )
        for key in ordered:
            aliases[key] = ordered
    return aliases


def same_http_route_metadata(old, new):
    """Require the same reported native metadata for a spelling-only alias."""
    return (
        old.name == new.name
        and old.unit == new.unit
        and old.bus_src == new.bus_src
        and old.bus_dest == new.bus_dest
    )


def equivalent_packet_groups(known):
    """Exact protocol-10 spellings, not similar display names or values."""
    groups = {}
    for key, endpoint in known.items():
        if key in groups:
            continue
        alternate = http_route_alias(key, endpoint)
        if (
            alternate is None
            or alternate not in known
            or http_field_identity(key, endpoint)
            != http_field_identity(alternate, known[alternate])
            or not same_http_route_metadata(endpoint, known[alternate])
        ):
            continue
        group = tuple(sorted((key, alternate)))
        groups.update(dict.fromkeys(group, group))
    return groups


def telemetry_equivalence_groups(current, historical):
    """Separate retained identity bindings from current physical authority."""
    known = {**historical, **current}
    exact = equivalent_packet_groups(known)
    module_identity = module_temperature_groups(known, {})
    # A retained module's aggregate packet must not establish live presence.
    # Exact spellings of its routes use the same physical-presence requirement.
    live = {key: group for key, group in exact.items() if key not in module_identity}
    live.update(module_temperature_groups(current, historical))
    return {**exact, **module_identity}, live


def reconcile_http_routes(previous, current):
    """Keep registered data keys when the gateway changes only packet-ID spelling.

    Ambiguous or conflicting routes remain separate. No value similarity,
    sensor label or inferred unit conversion establishes a route binding.
    """
    prior_routes = {}
    current_routes = {}
    for rows, routes in ((previous, prior_routes), (current, current_routes)):
        for key, endpoint in rows.items():
            if identity := http_property_identity(key, endpoint):
                routes.setdefault(identity, []).append(key)
    normalized = dict(current)
    bindings = {key: key for key in current}
    for identity, keys in current_routes.items():
        old_keys = prior_routes.get(identity, ())
        if len(keys) != 1 or len(old_keys) != 1:
            continue
        new_key, old_key = keys[0], old_keys[0]
        if new_key == old_key or old_key in current:
            continue
        old, new = previous[old_key], current[new_key]
        if not same_http_route_metadata(old, new):
            continue
        normalized[old_key] = normalized.pop(new_key)
        bindings[old_key] = bindings.pop(new_key)
    return normalized, bindings


def device_inventory(telemetry):
    """Group the existing telemetry by observed packet source and device identity."""
    inventory = {}
    for key, endpoint in (telemetry or {}).items():
        if identity := http_field_identity(key, endpoint):
            device, _ = identity
            inventory.setdefault(device, []).append(key)
    return inventory


def find_profile(inventory):
    """Do not write if the observed controller identity is ambiguous."""
    matches = [
        (profile, device)
        for profile in PROFILES
        if (device := find_device(inventory, profile.address))
    ]
    return matches[0] if len(matches) == 1 else (None, None)


def profile_group_for_device(profile, controller, inventory, device):
    """Match only the same unique observed controller-owned physical group."""
    if (
        profile is None
        or controller is None
        or device.serial != controller.serial
        or device.channel != controller.channel
        or find_device(inventory, device.address) != device
    ):
        return None
    groups = [group for group in profile.groups if group.address == device.address]
    return groups[0] if len(groups) == 1 else None


def identity_telemetry(current, observations, capability, *, inventory=None):
    """Reuse established target binding, not its historical measurement values.

    A current exact controller is required. A missing module packet alone does
    not invalidate its established identity. Any conflicting identity wins over
    history. The caller must still check the live VBus changeset, registration,
    parameter contract and value before writing.
    """
    current = current or {}
    if inventory is None:
        inventory = device_inventory(current)
    if find_profile(inventory)[1] != capability.controller:
        return None
    target = capability.device
    candidates = {device for device in inventory if device.address == target.address}
    if candidates:
        return current if find_device(inventory, target.address) == target else None
    # The activation-only registration exception requires actual module
    # observation. Historical identity alone cannot satisfy that exception.
    if (
        getattr(capability, "registration_source", None)
        == "activation_and_observed_module"
    ):
        return None
    retained = {key: endpoint for key, (endpoint, _) in observations.items()}
    historical = device_inventory(retained)
    if (
        target.serial != capability.controller.serial
        or target.channel != capability.controller.channel
        or find_device(historical, target.address) != target
    ):
        return None
    return {
        **current,
        **{key: retained[key] for key in historical[target] if key not in current},
    }


@dataclass(frozen=True)
class RelayCapability:
    """One positively discovered output with its current permitted modes."""

    group: RelayGroup
    number: int
    index: int
    changeset: int
    controller: DeviceIdentity
    device: DeviceIdentity
    speed_control: bool
    value: int
    registration_source: str = "controller"

    @property
    def name(self):
        return self.group.parameter(self.number, "Handbetrieb")

    @property
    def key(self):
        prefix = "" if self.group.key == "controller" else f"{self.group.key}_"
        return f"{prefix}R{self.number}"

    @property
    def unique_id(self):
        return f"{self.controller.serial}_{self.controller.address:04X}_{self.key}_mode"

    @property
    def options(self):
        return (
            ("Auto", "Off", "Min", "Max")
            if self.speed_control
            else ("Auto", "Off", "On")
        )

    @property
    def current_option(self):
        mode = OBSERVED_MODES.get(self.value)
        return mode if mode in self.options else None

    def matches(self, inventory):
        return (
            find_device(inventory, self.controller.address) == self.controller
            and find_device(inventory, self.device.address) == self.device
        )


class ConfigurationConstraintRejected(VBusError):
    """The observed current contract rejects the requested value."""

    def __init__(self, message, *, inactive=False):
        super().__init__(message)
        self.inactive = inactive


class ConfigurationWriteUncertain(VBusError):
    """A failed write may carry positively verified, independently read evidence."""

    def __init__(self, outcome, observed=None):
        super().__init__(f"VBus write outcome uncertain: {outcome}")
        self.observed = observed


class ReadDeferred(Exception):
    """Ordinary work is not admitted; no transport operation failed."""


@dataclass(frozen=True)
class OperatingTarget:
    """One member's observation-anchored, ephemeral renewal obligation."""

    observation_at: datetime
    due_at: datetime
    eligible_at: datetime
    contract: tuple
    observed_monotonic: float | None
    due_monotonic: float
    eligible_monotonic: float
    latched: bool = False


@dataclass(frozen=True)
class RefreshScope:
    """Read exact dependent properties or recover an entire failed object."""

    objects: frozenset[tuple[str, str | int]] = frozenset()
    owners: frozenset[str] = frozenset()
    names: frozenset[str] = frozenset()
    relays: bool = False
    recovery_relays: frozenset[str] = frozenset()
    rotate_inventory: bool = False
    # Continue unfinished hardware evidence without restarting configuration.
    hardware_only: bool = False
    monitoring_disabled: frozenset[str] = frozenset()
    routine: bool = False
    control_recovery: bool = False
    # Subset of due names selected by static age, not operational urgency.
    static_names: frozenset[str] = frozenset()
    hardware_refresh_after: datetime | None = None
    selector_renew_after: datetime | None = None
    relay_members: frozenset[str] = frozenset()
    intent: (
        Literal["control_recovery", "action_dependency", "uncertain_write"] | None
    ) = None


def hardware_roles_due(names, observations, cached, kind, refresh_after=None):
    """Select missing, retained or earlier-cycle hardware observations."""
    return {
        name
        for name in names
        if name not in observations
        or (kind, name) in cached
        or (
            refresh_after is not None
            and (observations[name][1] is None or observations[name][1] < refresh_after)
        )
    }


@dataclass(frozen=True)
class RelayDiscovery:
    """One coordinator snapshot: capabilities and group discovery results."""

    profile: ControllerProfile | None
    capabilities: dict[str, RelayCapability]
    group_status: dict[str, str]
    module_flags: dict[str, dict[str, ParameterObservation]] = field(
        default_factory=dict
    )
    controller: DeviceIdentity | None = None
    changeset: int | None = None
    observed_at: datetime | None = None
    configuration: dict[str, ConfigurationCapability] = field(default_factory=dict)
    # Latest bounded selector observations are scheduling hints, not write
    # authorization and not changes to the historical Discovery capture.
    selector_hints: dict[str, ParameterObservation] = field(default_factory=dict)
    selector_cursor: int = 0
    selector_total: int = 0
    # Historical-only entries are disjoint from the live capability maps.
    # Neither a missing observation nor a changed condition deletes evidence.
    retained_relays: dict[str, tuple[RelayCapability, datetime | None]] = field(
        default_factory=dict
    )
    retained_settings: dict[str, tuple[ConfigurationCapability, datetime | None]] = (
        field(default_factory=dict)
    )
    observation_times: dict[str, datetime | None] = field(default_factory=dict)
    # Restored or explicitly withdrawn bindings need positive revalidation.
    unverified_bindings: frozenset[str] = frozenset()
    incomplete: bool = False
    failed_objects: tuple[tuple[str, str | int], ...] = ()
    property_reasons: dict[str, str] = field(default_factory=dict)
    # A compatible checkpoint resumes this rotation after live verification.
    inventory_cursor: str | None = None
    # Unexecuted property names and the proposed next cursor of a paused turn.
    # This is scheduling evidence, never authority or persisted controller state.
    inventory_pending: tuple[frozenset[str], str | None] | None = None
    # Actual property attempts in the current hardware/reconciliation cohort.
    # This is transient scheduling evidence, never authority or a checkpoint.
    inventory_attempted: frozenset[str] = frozenset()
    # Runtime-only consecutive unresolved property observations. Transport
    # failures and unattempted/deferred work have their own existing evidence.
    retry_counts: dict[str, int] = field(default_factory=dict)
    # Provenance only: restored hints share the existing scheduling map,
    # but must not be reported or consumed as live observations.
    cached_selectors: frozenset[str] = frozenset()
    # Optional raw 1301 capability word and original observation timestamp.
    # None word = no correlated reply; no tuple = not attempted.
    # Runtime-only evidence, never authority for commands or cached writes.
    protocol_capability: tuple[int | None, datetime] | None = None
    # Slot evidence can outlive a physical route or scoped relay read.
    module_flag_times: dict[str, datetime] = field(default_factory=dict)
    # Runtime-only observations; never a source of command admission.
    output_roles: dict[str, tuple[ParameterObservation, datetime]] = field(
        default_factory=dict
    )
    output_cursor: int = 0
    input_layout: dict = field(default_factory=dict)
    input_roles: dict[str, tuple[ParameterObservation, datetime]] = field(
        default_factory=dict
    )
    input_cursor: int = 0
    input_catalog_status: str = "not_confirmed"
    # Restored role observations are scheduling/history evidence only.
    cached_hardware: frozenset[tuple[str, str]] = frozenset()
    input_catalog_digest: str | None = None
    inventory_reconciled_at: datetime | None = None
    # Current full-scan boundary; restored only with compatible rotation evidence.
    hardware_refresh_after: datetime | None = None
    # Actual completed selector-read timestamps; old checkpoints and capture
    # hints can lack a timestamp. This is provenance, not live authority.
    selector_observation_times: dict[str, datetime] = field(default_factory=dict)
    # Historical module flags are deliberately separate from the live map
    # consumed by relay registration, native assignment and write checks.
    retained_module_flags: dict[
        str, tuple[dict[str, ParameterObservation], datetime]
    ] = field(default_factory=dict)
    # Derived read demand only; never serialized or used for command admission.
    selector_plan: "SelectorReadPlan | None" = field(
        default=None, repr=False, compare=False
    )
    # Exact live observations of settings used as dependencies by other
    # configuration bindings. These are evidence, not independent authority.
    dependency_observations: dict[str, ParameterObservation] = field(
        default_factory=dict
    )
    dependency_observation_times: dict[str, datetime] = field(default_factory=dict)

    def module_observations(self):
        """Retain exact positive flag reads, never previous failed attempts."""
        history = {
            slot: row
            for slot, row in self.retained_module_flags.items()
            if slot not in self.module_flags
        }
        registry = self.profile.module_registry if self.profile else {}
        for slot, expected in registry.items():
            stamp = self.module_flag_times.get(slot)
            if stamp is None:
                continue
            rows = self.module_flags.get(slot, {})
            positive = {
                name: row
                for name, index in expected
                if (row := rows.get(name)) is not None
                and row.status == "read"
                and row.index == index
                and type(row.value) is int
                and row.value in (0, 1)
            }
            if positive:
                history[slot] = (positive, stamp)
        return history

    @property
    def pending_module_registry(self):
        return self.module_registry_due(self.hardware_refresh_after)

    def module_registry_due(self, refresh_after=None):
        """Exact module pairs requiring a dated observation this cycle."""
        if (
            self.profile is None
            or self.controller is None
            or self.changeset != self.profile.configuration_changeset
        ):
            return {}
        return {
            slot: flags
            for slot, flags in self.profile.module_registry.items()
            if (stamp := self.module_flag_times.get(slot)) is None
            or (refresh_after is not None and stamp < refresh_after)
            or any(name not in self.module_flags.get(slot, {}) for name, _ in flags)
        }

    @property
    def hardware_pending(self):
        """Unattempted compatible hardware evidence, not command authority."""
        profile = self.profile
        if (
            profile is None
            or self.controller is None
            or self.changeset != profile.configuration_changeset
        ):
            return False
        if self.pending_module_registry or any(
            kind == "output" or self.input_catalog_status == "catalog_verified"
            for kind, _ in self.cached_hardware
        ):
            return True
        outputs = (
            profile.native_output_registry() if profile.native_output_registry else {}
        )
        if hardware_roles_due(
            outputs,
            self.output_roles,
            self.cached_hardware,
            "output",
            self.hardware_refresh_after,
        ):
            return True
        return self.input_catalog_status == "catalog_verified" and bool(
            hardware_roles_due(
                (name for name, row in self.input_layout.items() if row[4] is not None),
                self.input_roles,
                self.cached_hardware,
                "input",
                self.hardware_refresh_after,
            )
        )

    def discovery_suspended(self, name):
        return self.retry_counts.get(name, 0) >= PROPERTY_RETRY_LIMIT

    @property
    def selector_coverage(self):
        """Separate attempted selectors from positively read observations."""
        counts = Counter(
            item.status
            for name, item in self.selector_hints.items()
            if name not in self.cached_selectors
        )
        attempted = len(self.selector_hints)
        return {
            "total": self.selector_total,
            "attempted": attempted,
            "observed": counts["read"],
            "cached": len(self.cached_selectors & self.selector_hints.keys()),
            "refused": counts["read_refused"],
            "unresolved": counts["not_resolved"],
            "layout_mismatch": counts["layout_mismatch"],
            "pending": self.selector_total - attempted,
        }

    def structural_renewal_pending(self, since):
        """Require an exact selector attempt after this inventory boundary."""
        if since is None or self.selector_plan is None:
            return False
        return any(
            name not in self.selector_hints
            or name in self.cached_selectors
            or (stamp := self.selector_observation_times.get(name)) is None
            or stamp < since
            for name, _ in self.selector_plan.structural_selector_layout
        )

    def inventory_rotation_pending(self, since=None):
        """Keep unfinished rotation eligible, including a superseded checkpoint."""
        coverage = self.selector_coverage
        return bool(
            coverage["pending"]
            or coverage.get("cached", 0)
            or self.inventory_cursor is not None
            or self.inventory_pending is not None
            or self.structural_renewal_pending(since)
            # A progressive snapshot can outlive its generator after an
            # action supersedes it. Without a failed-object owner, the
            # existing bounded rotation must finish its incomplete boundary.
            or (self.incomplete and not self.failed_objects)
        )

    def native_functions(self, catalog, *, require_dated=False):
        """Project the same rotation, optionally requiring dated completion evidence."""
        if (
            not isinstance(catalog, Catalog)
            or self.controller is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return {}

        reusable = (
            self.selector_plan is not None and self.selector_plan.catalog is catalog
        )
        key = ("functions", require_dated)
        if reusable and key in self._native_read_projection:
            return deepcopy(self._native_read_projection[key])

        def observed(definition, *, retained=False):
            if (
                definition is None
                or (definition.name in self.cached_selectors) != retained
                or (
                    require_dated
                    and self.selector_observation_times.get(definition.name) is None
                )
            ):
                return None
            row = self.selector_hints.get(definition.name)
            if (
                row is not None
                and row.status == "read"
                and row.index == definition.index
                and type(row.value) is int
            ):
                return row.value
            return None

        def current_role(definition):
            # A native control read can be newer than the selector rotation.
            # Reuse the same exact scalar conflict resolver as predicates;
            # an invalidated/restored role must still be renewed first.
            if definition is None or definition.name in self.cached_selectors:
                return None
            return self.native_condition_values(
                catalog,
                {definition.name: definition.index},
                after=datetime.min.replace(tzinfo=UTC) if require_dated else None,
            ).get(definition.name)

        functions = native_function_identities(catalog, self.profile, observed)
        for name, function in functions.items():
            fields = catalog.function_inventory_fields[name]
            status = function["status"]
            mode = None
            if status == "configured" and not function.get("identity_conflict"):
                alias = function.get("native_alias")
                dedicated = (
                    self.profile
                    and self.profile.native_function_alias
                    and self.profile.native_function_alias(
                        function["family"], function["type"], 1
                    )
                    is not None
                )
                if alias is not None:
                    mode = current_role(catalog.function_activity_field(alias))
                elif not dedicated:
                    mode = current_role(fields.get("activity"))
            function["activity_mode"] = {
                0: "disabled",
                1: "enabled",
                2: "switch_controlled",
            }.get(mode)
            # Retained identity is a display fact, never a current relationship.
            if status == "unknown":
                retained_type = ordinal_options(
                    catalog.function_selectors[name][2]
                ).get(observed(fields.get("type"), retained=True))
                retained_number = observed(fields.get("number"), retained=True)
                if (
                    retained_type not in (None, "Frei")
                    and retained_number is not None
                    and 1 <= retained_number <= 127
                ):
                    function["retained_identity"] = {
                        "type": retained_type,
                        "number": retained_number,
                    }
        if self.profile and self.profile.additional_function_inventory:

            def additional_observation(definition):
                if definition is not None and definition.name.endswith(
                    ("_Aktiviert_Modus", "_Sensor1_Nr")
                ):
                    return current_role(definition)
                return observed(definition)

            functions.update(
                self.profile.additional_function_inventory(
                    catalog, additional_observation
                )
            )
        if reusable:
            self._native_read_projection[key] = deepcopy(functions)
        return functions

    def current_read_binding(self, uid, cap):
        """One current native read identity, independent of write authority."""
        return (
            self.controller is not None
            and uid not in self.unverified_bindings
            and cap.controller == self.controller
            and cap.changeset == self.changeset
            and not self._binding_disproved(cap)
            and not self._dependency_binding_disproved(uid, cap)
        )

    def _dependency_binding_disproved(self, uid, cap):
        """A newer dependency observation can withdraw, but never create, a binding."""
        if not isinstance(cap, ConfigurationCapability):
            return False
        observed_at = self.observation_times.get(uid)
        if observed_at is None:
            return False
        for name, observed_value in cap.dependency_context:
            row = self.dependency_observations.get(name)
            dependency_at = self.dependency_observation_times.get(name)
            expected_index = cap.setting.expected.get(name)
            if (
                row is None
                or expected_index is None
                or dependency_at is None
                or dependency_at <= observed_at
            ):
                continue
            if (
                row.status == "read"
                and row.index == expected_index
                and row.value != observed_value
            ):
                return True
        return False

    def current_capture_observations(
        self, catalog, controller, changeset, started_at, names, packed_names=()
    ):
        """Reuse exact live scalar reads made during this capture's context."""
        if (
            controller is None
            or self.controller != controller
            or self.changeset != changeset
            or not isinstance(catalog, Catalog)
            or not catalog.matches(controller.address, changeset)
        ):
            return {}
        started = datetime.fromisoformat(started_at)
        if started.tzinfo is None:
            return {}
        now = datetime.now(UTC)
        packed = set(packed_names)
        matches = {}
        for uid, capability in self.configuration.items():
            name = capability.setting.name
            if (
                name not in names
                or name in packed
                or capability.setting.index != names[name]
                or type(capability.raw) is not int
                or uid not in self.observation_times
                or not self.current_read_binding(uid, capability)
            ):
                continue
            definition = catalog.by_name.get(name)
            observed_at = self.observation_times[uid]
            if (
                definition is None
                or definition.index != names[name]
                or definition.excluded is not None
                or definition.index in catalog.sensitive_indices
                or observed_at is None
                or observed_at.tzinfo is None
                or not started < observed_at <= now
            ):
                continue
            matches.setdefault(name, []).append(
                ParameterObservation(definition.index, capability.raw, "read")
            )
        return {name: rows[0] for name, rows in matches.items() if len(rows) == 1}

    @cached_property
    def native_scalar_observations(self):
        """Index current exact observations from existing owners for read projection."""
        rows = {}

        def add(name, index, value, stamp):
            rows.setdefault(name, []).append(
                (index, value if type(value) is int else None, stamp)
            )

        for name, row in self.selector_hints.items():
            if name not in self.cached_selectors:
                add(
                    name,
                    row.index,
                    row.value if row.status == "read" else None,
                    self.selector_observation_times.get(name),
                )
        for uid, cap in self.configuration.items():
            if self.current_read_binding(uid, cap) and type(cap.raw) is int:
                add(
                    cap.setting.name,
                    cap.setting.index,
                    cap.raw,
                    self.observation_times.get(uid),
                )
        for uid, cap in self.capabilities.items():
            if self.current_read_binding(uid, cap):
                stamp = self.observation_times.get(uid)
                add(cap.name, cap.index, cap.value, stamp)
                add(
                    cap.group.parameter(cap.number, "ODrehzahl"),
                    cap.index - 4,
                    int(cap.speed_control),
                    stamp,
                )
        # The analog role registry already owns these read-only words.
        # Reuse its exact current evidence rather than a second selector read.
        if self.profile and self.profile.native_output_registry:
            registry = self.profile.native_output_registry()
            for slot, (name, index, _, _) in registry.items():
                if (
                    not slot.startswith("analog/")
                    or ("output", slot) in self.cached_hardware
                    or slot not in self.output_roles
                ):
                    continue
                row, stamp = self.output_roles[slot]
                if stamp is not None:
                    add(
                        name,
                        row.index,
                        row.value
                        if row.status == "read" and row.index == index
                        else None,
                        stamp,
                    )
        return rows

    def native_condition_values(self, catalog, expected, *, after=None):
        """Resolve exact current read evidence; never authorize a command.

        For withdrawal of an earlier binding, require a newer dated positive
        observation, not merely the absence of the old one.
        """
        if (
            not isinstance(catalog, Catalog)
            or self.controller is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return {}
        result = {}
        resolved = (
            self._native_read_projection.setdefault(("condition_values",), {})
            if self.selector_plan is not None and self.selector_plan.catalog is catalog
            else None
        )
        for name, index in expected.items():
            definition = catalog.by_name.get(name)
            if (
                definition is None
                or definition.index != index
                or name not in catalog.exact_index_names
                or index in catalog.sensitive_indices
            ):
                continue
            # Reuse only the derived scalar and its actual newest confirming
            # timestamp. The caller's newer-than cutoff is evaluated afresh.
            key = (name, index)
            if resolved is not None and key in resolved:
                value, newest = resolved[key]
                if value is not None and (
                    after is None or (newest is not None and newest > after)
                ):
                    result[name] = value
                continue
            candidates = [
                (value if observed_index == index else None, stamp)
                for observed_index, value, stamp in self.native_scalar_observations.get(
                    name, ()
                )
            ]
            if (
                self.input_catalog_status == "catalog_verified"
                and self.input_catalog_digest == catalog.digest
                and ("input", name) not in self.cached_hardware
                and name in self.input_layout
                and self.input_layout[name][1] == index
                and (hardware := self.input_roles.get(name)) is not None
            ):
                row, stamp = hardware
                candidates.append(
                    (
                        row.value
                        if row.index == index
                        and row.status == "read"
                        and type(row.value) is int
                        else None,
                        stamp,
                    )
                )
            values = {value for value, _ in candidates}
            if len(values) > 1 and all(stamp is not None for _, stamp in candidates):
                latest = max(stamp for _, stamp in candidates)
                values = {value for value, stamp in candidates if stamp == latest}
            value = next(iter(values)) if len(values) == 1 else None
            newest = (
                max(
                    (
                        stamp
                        for observed, stamp in candidates
                        if observed == value and stamp is not None
                    ),
                    default=None,
                )
                if value is not None
                else None
            )
            if resolved is not None:
                resolved[key] = (value, newest)
            if value is not None and (
                after is None or (newest is not None and newest > after)
            ):
                result[name] = value
        return result

    @staticmethod
    def native_predicate_value(catalog, name, value):
        """An out-of-domain enum/Boolean is unknown, not a disabled option."""
        if type(value) is not int:
            return None
        definition = catalog.by_name.get(name)
        options = ordinal_options(definition) if definition else {}
        if (options and value not in options) or (
            definition is not None
            and "Boolean" in definition.metadata.get("type_chain", ())
            and value not in (0, 1)
        ):
            return None
        return value

    def native_setting_condition_values(self, catalog, setting, *, requested=False):
        """Reuse the existing scalar and actor owners for read-only predicates."""
        raw = None
        if requested:
            raw = self.native_condition_values(
                catalog, {setting.name: setting.index}
            ).get(setting.name)
        values = self.native_condition_values(
            catalog, setting.reference_observation_layout(raw)
        )
        for actor in setting.actor_references():
            if actor.name not in values:
                continue
            values.update(
                self.native_condition_values(
                    catalog, actor.actor_layout(values[actor.name])
                )
            )
            outputs = set(actor.owner_outputs(values))
            outputs.update(
                output
                for name, _ in actor.references
                if (output := actor.decode_reference(values.get(name))) is not None
            )
            for output in outputs:
                values.update(self.native_output_role_values(output))
        # Preserve raw reference observations separately; only the existing
        # predicate evaluator receives validated values.
        return {
            name: value
            for name, value in values.items()
            if self.native_predicate_value(catalog, name, value) is not None
        }

    def native_preference_applicability(self, catalog, definition, contracts):
        """Reuse profile read conditions; RPT menu masks are not predicates.

        A positive observation of an inactive option is still readable.
        A refused or missing condition is not evidence that it is inactive.
        """
        if (
            not isinstance(catalog, Catalog)
            or self.controller is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return "not_confirmed"
        if self.profile and self.profile.native_installation_preference_conditions:
            conditions = self.profile.installation_read_conditions(catalog, definition)
            if conditions is not None:
                applicable = self.native_conditions_applicable(catalog, conditions)
                return (
                    "applicable"
                    if applicable is True
                    else "inactive"
                    if applicable is False
                    else "not_confirmed"
                )
        # Static reviewed predicates can still be established when a setting
        # fails writer binding (for example an unsupported editor codec).
        # The actual property codec remains separately bound below.
        predicates = list(contracts)
        if self.profile:
            for setting in self.profile.dependent_settings(
                self.changeset, definition.name
            ):
                if (
                    setting.name == definition.name
                    and setting.index == definition.index
                    and setting not in predicates
                ):
                    predicates.append(setting)
        results = []
        for setting in predicates:
            if setting.name != definition.name or setting.index != definition.index:
                continue
            values = self.native_setting_condition_values(catalog, setting)
            if setting.inactive(values):
                results.append(False)
            elif (
                setting.installed_by is None or setting.installed_by.matches(values)
            ) and all(dep.matches(values) for dep in setting.dependencies):
                return "applicable"
            else:
                results.append(None)
        if results and all(result is False for result in results):
            return "inactive"
        return "not_confirmed"

    def native_preference_contracts(self, catalog):
        """Index existing exact profile codecs and predicates by property name."""
        contracts = {}
        if self.profile:
            if (
                isinstance(catalog, Catalog)
                and self.changeset == self.profile.configuration_changeset
                and catalog.matches(self.profile.address, self.changeset)
            ):
                return catalog.bound_profile(
                    self.profile, self.profile._bind_catalog
                ).settings_by_name
            for setting in self.profile.settings_for(self.changeset, catalog):
                contracts.setdefault(setting.name, []).append(setting)
        return contracts

    def native_observed_setting_names(self, catalog):
        """Use the same exact native setting owner for read planning and projection."""
        reusable = (
            self.selector_plan is not None and self.selector_plan.catalog is catalog
        )
        key = ("observed_setting_names",)
        if reusable and key in self._native_read_projection:
            return set(self._native_read_projection[key])
        names = {
            cap.setting.name
            for uid, cap in self.configuration.items()
            if self.current_read_binding(uid, cap)
            and (
                catalog is None
                or (
                    (definition := catalog.by_name.get(cap.setting.name)) is not None
                    and definition.index == cap.setting.index
                    and definition.index not in catalog.sensitive_indices
                    and (
                        definition.name in catalog.exact_index_names
                        or (
                            catalog.menu_preference_fields.get(definition.name)
                            is definition
                            and definition.metadata.get(
                                "compound_parent_read_candidate"
                            )
                            is True
                            and (selector := catalog.preference_variant(definition)[0])
                            is not None
                            and selector.name not in self.cached_selectors
                            and (
                                child := catalog.preference_variant(
                                    definition,
                                    selector_observed_value(
                                        self.selector_hints, selector
                                    ),
                                )[1]
                            )
                            is not None
                            and cap.setting.value_definition is not None
                            and (
                                cap.setting.value_definition.name,
                                cap.setting.value_definition.index,
                            )
                            == (child.name, child.index)
                            and (
                                definition.name,
                                definition.index,
                                child.name,
                                child.index,
                            )
                            in cap.setting.compound_mirrors
                        )
                    )
                )
            )
        }
        if reusable:
            self._native_read_projection[key] = frozenset(names)
        return names

    def native_control_review(self, name, variants, rejected):
        """Explain a missing typed control without creating a writer."""
        if variants:
            reason = self.property_reasons.get(name)
            if (
                reason is None
                and self.controller is not None
                and all(
                    setting.object_key(self.controller.address) in self.failed_objects
                    for setting in variants
                )
            ):
                reason = "parameter_unavailable"
            return {
                "contract": "bound",
                "reason": reason or "requirements_not_confirmed",
            }
        if name in rejected:
            return {
                "contract": "rejected",
                "reason": "layout_mismatch",
                "binding_reasons": list(rejected[name]),
            }
        return {
            "contract": "not_bound",
            "reason": (
                self.profile.menu_review(name)
                if self.profile and self.profile.menu_review
                else "not_confirmed"
            ),
        }

    def native_readable_preferences(
        self,
        catalog,
        fields,
        contracts,
        *,
        input_fields=(),
        writable=None,
        defer_applicability=False,
    ):
        """One property projection for controller, hardware and functional values."""
        if writable is None:
            writable = self.native_observed_setting_names(catalog)
        rows = {}
        rejected = (
            self.profile.binding_review(self.changeset, catalog)[1]
            if self.profile
            else {}
        )
        for name, definition in sorted(fields.items()):
            if name in writable:
                continue
            variants = tuple(
                setting
                for setting in contracts.get(name, ())
                if setting.index == definition.index
            )
            if name in input_fields:
                # The existing hardware registry owns these observations;
                # do not schedule or publish a competing parameter read.
                layout = self.input_layout.get(name)
                exact_layout = (
                    self.input_catalog_status == "catalog_verified"
                    and self.input_catalog_digest == catalog.digest
                    and layout is not None
                    and layout[1] == definition.index
                )
                observation, stamp = (
                    self.input_roles.get(name, (None, None))
                    if exact_layout
                    else (None, None)
                )
                raw = selector_observed_value({name: observation}, definition)
                historical = ("input", name) in self.cached_hardware
            else:
                observation = self.selector_hints.get(name)
                raw = selector_observed_value(self.selector_hints, definition)
                historical = name in self.cached_selectors
                stamp = self.selector_observation_times.get(name)
            codec = definition
            value = raw
            source = name
            conflict = False
            runtime_temperature = bx_plus_runtime_temperature(catalog, name)
            child_only = (
                definition.metadata.get("compound_child_read_candidate") is True
                or runtime_temperature is not None
            )
            proxy = (
                definition.metadata.get("compound_parent_read_candidate") is True
                or child_only
            )
            if child_only:
                # The abstract parent is a presentation identity, not a wire
                # value. Ignore any retained speculative parent observation.
                observation = raw = value = stamp = None
                historical = False
            selector, _ = catalog.preference_variant(definition)
            if selector is not None:
                selected = selector_observed_value(self.selector_hints, selector)
                _, child = catalog.preference_variant(definition, selected)
                if child is not None:
                    child_raw = selector_observed_value(self.selector_hints, child)
                    if child_only:
                        observation = self.selector_hints.get(child.name)
                        source = child.name
                        codec = child
                        stamp = self.selector_observation_times.get(source)
                    if child_raw is not None:
                        codec, value, source = child, child_raw, child.name
                        stamp = self.selector_observation_times.get(source)
                        variant_cached = bool(
                            {selector.name, child.name} & self.cached_selectors
                        )
                        conflict = (
                            raw is not None
                            and not historical
                            and not variant_cached
                            and raw != child_raw
                        )
                        historical = variant_cached
            # The abstract parent's word has no independent unit codec.
            # Only the selected, exact child establishes an engineering value.
            unresolved_proxy = proxy and source == name
            decoded = (
                None if conflict or unresolved_proxy else decoded_value(codec, value)
            )
            unit = None if unresolved_proxy else codec.metadata.get("unit")
            if decoded is not None:
                unit = unit or native_time_unit(codec)
            # Existing normalized Time/DayTime and other profile codecs may
            # establish a readable engineering value even without a writer.
            if (
                decoded is None
                and not conflict
                and not unresolved_proxy
                and value is not None
            ):
                decoded_variants = {}
                for setting in variants:
                    target = setting.value_definition
                    if setting.kind == "number":
                        if target is None or (target.name, target.index) != (
                            codec.name,
                            codec.index,
                        ):
                            continue
                    elif codec.name != setting.name or setting.kind == "text":
                        continue
                    converted = setting.decode(value)
                    if converted is not None:
                        decoded_variants[
                            (type(converted).__name__, converted, setting.unit)
                        ] = (converted, setting.unit)
                if len(decoded_variants) == 1:
                    decoded, unit = next(iter(decoded_variants.values()))
            if runtime_temperature and selector is not None and child is not None:
                # The checked native child, never the abstract parent, owns the sample.
                bounds = runtime_temperature[1][selected][1]
                if decoded is not None and not bounds[0] <= decoded <= bounds[1]:
                    decoded = None
                if selector.name in self.cached_selectors:
                    historical = True
            if conflict:
                quality = "value_conflict"
            elif value is not None:
                if historical:
                    quality = "cached"
                else:
                    quality = "read" if decoded is not None else "raw_only"
            elif observation is None:
                quality = "not_confirmed"
            elif observation.status == "read":
                quality = "layout_mismatch"
            else:
                quality = observation.status
            labels = {setting.label for setting in variants}
            menu_labels = definition.metadata.get("menu_labels", ())
            rows[name] = {
                "value": decoded,
                "raw": value if decoded is None else None,
                "unit": unit,
                "quality": quality,
                "observed_at": stamp.isoformat() if stamp else None,
                "source_parameter": source,
                "label": (
                    next(iter(labels))
                    if len(labels) == 1
                    else " / ".join(menu_labels) or name
                ),
                "write_access": "not_confirmed",
            }
            if runtime_temperature:
                rows[name].update(label=runtime_temperature[0], value_kind="status")
                if quality == "read" and (
                    stamp is None
                    or selector is None
                    or self.selector_observation_times.get(selector.name) is None
                ):
                    rows[name]["quality"] = "timestamp_unconfirmed"
            # Status menu values are observed measurements rather than
            # configuration. Keep the existing read-only owner and quality.
            menus = definition.metadata.get("menu_refs", ())
            if (
                (
                    name.endswith(("_Betriebssekunden", "_Brennerstarts"))
                    or name == "Solar_Funktionskontrolle_Neustarts_Neustarts"
                )
                and definition.metadata.get("rpt_storage") == "persistent"
            ) or (
                name in ("Sensor_Regler_S1_MinimumWert", "Sensor_Regler_S1_MaximumWert")
                and definition.metadata.get("rpt_storage") == "abstract"
                and any(ref.get("menu_type") == "SensorBilanzwerte" for ref in menus)
            ):
                rows[name]["value_kind"] = "history"
            elif (
                menus
                and all(ref.get("menu", "").startswith("Status_") for ref in menus)
                and (
                    definition.metadata.get("rpt_storage") in ("abstract", "persistent")
                )
            ):
                rows[name]["value_kind"] = "status"
            technical_kind = bx_plus_technical_read_kind(definition)
            if technical_kind:
                rows[name]["value_kind"] = technical_kind
                rows[name]["technical_only"] = True
                rows[name]["applicability"] = "not_confirmed"
            elif not defer_applicability:
                rows[name]["applicability"] = self.native_preference_applicability(
                    catalog, definition, variants
                )
            if (
                menus
                and not rows[name].get("technical_only")
                and rows[name].get("value_kind") not in ("status", "history")
                and (
                    definition.metadata.get("rpt_storage")
                    in ("preferences", "persistent")
                    or proxy
                )
            ):
                rows[name]["control_review"] = self.native_control_review(
                    name, variants, rejected
                )
            if conflict:
                rows[name]["raw_candidates"] = {name: raw, source: value}
        return rows

    def native_readable_controller_settings(
        self, catalog, *, contracts=None, writable=None
    ):
        """Read installation preferences under the existing physical controller."""
        if (
            not isinstance(catalog, Catalog)
            or self.controller is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return {}
        reusable = (
            contracts is None
            and writable is None
            and self.selector_plan is not None
            and self.selector_plan.catalog is catalog
        )
        key = ("controller_settings",)
        if reusable and key in self._native_read_projection:
            return deepcopy(self._native_read_projection[key])
        rows = self.native_readable_preferences(
            catalog,
            self.native_controller_preference_fields(catalog),
            self.native_preference_contracts(catalog)
            if contracts is None
            else contracts,
            writable=writable,
        )
        # Controller SD health uses the existing bounded turn and inventory owner,
        # not a second poller or a write/repair operation.
        sd = bx_plus_sd_status_definitions(catalog)
        if sd:
            storage_rows = self.native_readable_preferences(
                catalog,
                {name: definition for name, (definition, _) in sd.items()},
                {},
                writable=writable,
                defer_applicability=True,
            )
            absent = "SDKarte_Status_KeineKarte"
            present = "SDKarte_Status_KarteVorhanden"
            remaining = "SDKarte_Status_Restzeit"
            for name, row in storage_rows.items():
                row.update(
                    label=sd[name][1], value_kind="status", applicability="applicable"
                )
                if row["quality"] == "read" and row["observed_at"] is None:
                    row["quality"] = "timestamp_unconfirmed"
                if (
                    name == remaining
                    and row["quality"] == "read"
                    and not 0 <= row["value"] <= 9999
                ):
                    row.update(raw=row["value"], value=None, quality="raw_only")
            # A contradiction is explicit and never authorizes other status as current.
            a, p = storage_rows.get(absent, {}), storage_rows.get(present, {})
            presence = None
            if a.get("quality") == p.get("quality") == "read":
                if a["value"] == p["value"]:
                    for row in (a, p):
                        row["quality"] = "value_conflict"
                else:
                    presence = p["value"]
            for name, row in storage_rows.items():
                if name not in (absent, present):
                    row["applicability"] = (
                        "applicable"
                        if presence is True
                        else "inactive"
                        if presence is False
                        else "not_confirmed"
                    )
                    if presence is not True and row["quality"] == "read":
                        row["quality"] = "not_confirmed"
            rows.update(storage_rows)
        messages = bx_plus_message_definitions(catalog)
        if messages:
            message_rows = self.native_readable_preferences(
                catalog,
                {name: definition for name, (definition, _) in messages.items()},
                {},
                writable=writable,
                defer_applicability=True,
            )
            for name, row in message_rows.items():
                row.update(
                    label=messages[name][1],
                    value_kind="status",
                    applicability="applicable",
                )
                if row["quality"] == "read" and row["observed_at"] is None:
                    row["quality"] = "timestamp_unconfirmed"
            for name, new in message_rows.items():
                if (
                    not name.endswith("_Basis_NeueMeldungVorhanden")
                    or new["quality"] != "read"
                ):
                    continue
                present = message_rows.get(
                    name.removesuffix("NeueMeldungVorhanden") + "MeldungVorhanden", {}
                )
                if present.get("quality") != "read":
                    # Preserve the raw observation but don't assert the new
                    # message is current without independent presence proof.
                    new["quality"] = "not_confirmed"
                elif new["value"] is True and present["value"] is False:
                    # The flags may have changed between separate reads.
                    # Never present incompatible flags as current truth.
                    new["quality"] = present["quality"] = "value_conflict"
            rows.update(message_rows)
        if reusable:
            self._native_read_projection[key] = deepcopy(rows)
        return rows

    def native_controller_preference_fields(self, catalog):
        """Exact controller-wide candidates, independent of value projection."""
        return catalog.controller_preference_candidates(
            self.native_condition_values(catalog, {"Solar_SystemId": 3416}).get(
                "Solar_SystemId"
            )
        )

    def native_switch_observations(self, catalog, inventory):
        """One current logical switch projection from the existing input owner."""
        if (
            not isinstance(catalog, Catalog)
            or self.controller is None
            or self.profile is None
            or not catalog.matches(self.controller.address, self.changeset)
            or self.input_catalog_status != "catalog_verified"
            or self.input_catalog_digest != catalog.digest
        ):
            return {}

        def read(name, index):
            row, stamp = self.input_roles.get(name, (None, None))
            if ("input", name) in self.cached_hardware:
                return None, "historical", stamp
            if row is None:
                return None, "not_confirmed", stamp
            if row.index is not None and row.index != index:
                return None, "layout_mismatch", stamp
            if row.status != "read":
                return None, row.status, stamp
            if row.index != index or type(row.value) is not int:
                return None, "invalid_value", stamp
            if stamp is None:
                return None, "timestamp_unconfirmed", None
            return row.value, "read", stamp

        groups = {group.key: group.address for group in self.profile.groups}
        result = {}
        for name, (slot, index, physical, _, options) in self.input_layout.items():
            if not name.startswith("SensorSchalter_") or not name.endswith("_Wert"):
                continue
            definition = catalog.by_name.get(name)
            if (
                definition is None
                or definition.index != index
                or name not in catalog.exact_index_names
                or index in catalog.sensitive_indices
                or definition.metadata.get("rpt_storage") != "volatile"
                or "State" not in definition.metadata.get("type_chain", ())
            ):
                continue
            enum_verified = (
                "SensorSchalterWert" in definition.metadata.get("type_chain", ())
                and options == {0: "Aus", 1: "Ein"}
                and ordinal_options(definition) == options
            )
            selector = (
                name.replace("SensorSchalter_", "Sensor_", 1).removesuffix("_Wert")
                + "_Type"
            )
            selector_layout = self.input_layout.get(selector)
            mode = None
            if (
                selector_layout is not None
                and selector_layout[0] == slot
                and selector_layout[2] == physical
                and (selector_layout[4] or {}).get(6) == "Schalter"
                and (mode_definition := catalog.by_name.get(selector)) is not None
                and mode_definition.index == selector_layout[1]
                and selector in catalog.exact_index_names
                and mode_definition.index not in catalog.sensitive_indices
                and ordinal_options(mode_definition).get(6) == "Schalter"
            ):
                mode, _, _ = read(selector, selector_layout[1])
            configured = mode == 6 if type(mode) is int and 0 <= mode <= 8 else None
            raw, status, stamp = read(name, index)
            group, port = physical or (None, None)
            address = groups.get(group)
            device = find_device(inventory, address) if address is not None else None
            observed = bool(
                device is not None
                and device.serial == self.controller.serial
                and device.channel == self.controller.channel
            )
            if status != "historical":
                if configured is None or not observed or not port:
                    status = "not_confirmed"
                elif configured is False:
                    status = "inactive"
                elif status == "read" and enum_verified and raw not in (0, 1):
                    status = "invalid_value"
            result[name] = {
                "parameter": name,
                "slot": slot,
                "group": group,
                "port": port,
                "address": address,
                "configured": configured,
                "source_observed": observed,
                "enum_verified": enum_verified,
                "status": status,
                "raw": raw if status == "read" else None,
                "value": bool(raw) if status == "read" and enum_verified else None,
                "observed_at": stamp.isoformat() if stamp else None,
            }
        # A physical port must have one exact native switch owner. Never
        # choose between simultaneous native claims or publish duplicates.
        owners = Counter(
            (row["group"], row["port"])
            for row in result.values()
            if row["configured"] is True and row["port"]
        )
        for row in result.values():
            if owners[(row["group"], row["port"])] > 1:
                row.update(status="ownership_unconfirmed", value=None, raw=None)
        return result

    def native_hardware_preference_sources(self, catalog, inventory):
        """Shared exact physical admission for membership and projection."""
        if (
            not isinstance(catalog, Catalog)
            or self.controller is None
            or self.profile is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return {}
        groups = {
            group.key
            for group in self.profile.groups
            if (device := find_device(inventory, group.address)) is not None
            and device.serial == self.controller.serial
            and device.channel == self.controller.channel
        }
        return groups, native_hardware_preference_layout(self.profile, catalog, groups)

    def native_readable_hardware_groups(self, catalog, inventory):
        """Registry membership needs field names, not decoded property rows."""
        sources = self.native_hardware_preference_sources(catalog, inventory)
        if not sources:
            return set()
        groups, layout = sources
        writable = self.native_observed_setting_names(catalog)
        result = {group for group, fields in layout.items() if fields.keys() - writable}
        if "controller" in groups and (
            self.native_controller_preference_fields(catalog).keys() - writable
        ):
            result.add("controller")
        return result

    def native_readable_hardware_settings(
        self, catalog, inventory, *, controller_settings=None
    ):
        """Attach preferences to the observed physical owner, not the gateway."""
        sources = self.native_hardware_preference_sources(catalog, inventory)
        if not sources:
            return {}
        groups, layout = sources
        reusable = (
            self.selector_plan is not None
            and self.selector_plan.catalog is catalog
            and (
                controller_settings is None
                # A caller already projected these rows. Compare against
                # existing snapshot evidence, not another decoded/deepcopied
                # projection. Uncached or alternate rows stay invocation-local.
                or controller_settings
                == self._native_read_projection.get(("controller_settings",))
            )
        )
        key = ("hardware_settings", frozenset(groups))
        if reusable and key in self._native_read_projection:
            return deepcopy(self._native_read_projection[key])
        contracts = self.native_preference_contracts(catalog)
        writable = self.native_observed_setting_names(catalog)
        # The controller's global preferences and local I/O share one native
        # physical owner. Keep global settings even when there are no I/O
        # preference structures; never publish them on the gateway or a module.
        result = {}
        if "controller" in groups:
            rows = (
                self.native_readable_controller_settings(catalog)
                if controller_settings is None
                else controller_settings
            )
            if rows:
                result["controller"] = dict(rows)
        for group, fields in layout.items():
            rows = self.native_readable_preferences(
                catalog,
                {name: definition for name, (definition, _, _) in fields.items()},
                contracts,
                input_fields={
                    name
                    for name, (_, _, registry_read) in fields.items()
                    if registry_read
                },
                writable=writable,
            )
            for name, row in rows.items():
                row["native_port"] = fields[name][1]
                if row["native_port"] is None:
                    # Native mode eligibility is not physical applicability.
                    # Keep the existing technical/unconfirmed presentation.
                    row["native_applicability"] = row["applicability"]
                    if row["applicability"] == "applicable":
                        row["applicability"] = "not_confirmed"
            if rows:
                result.setdefault(group, {}).update(rows)
        if reusable:
            self._native_read_projection[key] = deepcopy(result)
        return result

    @cached_property
    def _native_read_projection(self):
        """Shared snapshot-local presentation, never a second observation store."""
        return {}

    def native_function_preference_fields(self, catalog, slot, function):
        """One selected-type property scope for read projection and evidence."""
        fields = {
            **catalog.function_preference_candidates(slot, function["type"]),
            **catalog.function_preference_candidates(
                function.get("native_alias"), None
            ),
        }
        references = self.native_function_reference_fields(catalog, slot, function)
        identity = {
            definition.name
            for definition in catalog.function_inventory_fields.get(slot, {}).values()
        }
        if (alias := function.get("native_alias")) and (
            activity := catalog.function_activity_field(alias)
        ):
            identity.add(activity.name)
        # Dedicated inventory owns its confirmed activity, not a duplicate
        # read-only property. Unknown activity still needs evidence.
        if function.get("activity_mode") is not None and (
            activity := catalog.function_activity_field(slot)
        ):
            identity.add(activity.name)
        return {
            name: definition
            for name, definition in fields.items()
            if name not in references and name not in identity
        }

    def native_readable_function_settings(self, catalog, functions):
        """Native read-only menu values; historical evidence is never current."""
        if (
            not isinstance(catalog, Catalog)
            or self.controller is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return {}
        reusable = (
            self.selector_plan is not None and self.selector_plan.catalog is catalog
        )
        contracts = None
        writable = None
        dated_functions = None
        result = {}
        for slot, function in functions.items():
            if function["status"] != "configured" or function.get("identity_conflict"):
                continue
            if reusable:
                cached = self._native_read_projection.get(("function_settings", slot))
                if cached is not None and cached[0] == function:
                    if cached[1]:
                        result[slot] = deepcopy(cached[1])
                    continue
            if contracts is None:
                contracts = self.native_preference_contracts(catalog)
                writable = self.native_observed_setting_names(catalog)
            fields = self.native_function_preference_fields(catalog, slot, function)
            rows = self.native_readable_preferences(
                catalog,
                fields,
                contracts,
                writable=writable,
                defer_applicability=True,
            )
            if function["family"] == "weekly":
                rows.update(
                    self.native_readable_weekly_days(
                        catalog, function, writable=writable
                    )
                )
            for name, row in rows.items():
                row.update(
                    self.native_function_property_presentation(
                        None, slot, function, name
                    )
                )
                # The native read predicate takes precedence. Do not evaluate
                # the generic editor-based fallback only to overwrite it.
                conditions = self.native_role_conditions(catalog, slot, function, name)
                definition = fields.get(name)
                conditional_kind = (
                    bx_plus_conditional_status_kind(definition) if definition else None
                )
                if conditional_kind and conditions is None:
                    # Stored read evidence does not establish a computed mask.
                    row["technical_only"] = True
                    row["value_kind"] = conditional_kind
                    row["applicability"] = "not_confirmed"
                runtime_temperature = bx_plus_runtime_temperature(catalog, name)
                if runtime_temperature:
                    row.update(label=runtime_temperature[0], value_kind="status")
                if conditions is not None:
                    applicable = (
                        self.native_conditions_applicable(
                            catalog, conditions, require_dated=True
                        )
                        if runtime_temperature
                        else self.native_conditions_applicable(catalog, conditions)
                    )
                    if applicable is not None:
                        row["function_applicable"] = applicable
                    else:
                        row.pop("function_applicable", None)
                    row["applicability"] = (
                        "applicable"
                        if applicable is True
                        else "inactive"
                        if applicable is False
                        else "not_confirmed"
                    )
                elif "applicability" not in row:
                    row["applicability"] = self.native_preference_applicability(
                        catalog,
                        definition,
                        tuple(
                            setting
                            for setting in contracts.get(name, ())
                            if setting.index == definition.index
                        ),
                    )
            runtime_definitions = {
                definition.name: (definition, label)
                for definition, label in (
                    (
                        bx_plus_function_status_definition(catalog, slot),
                        "runtime_status",
                    ),
                    (
                        bx_plus_heating_reason_definition(catalog, slot),
                        "runtime_reason",
                    ),
                )
                if definition is not None
            }
            if runtime_definitions or any(
                bx_plus_runtime_temperature(catalog, name) for name in rows
            ):
                if dated_functions is None:
                    dated_functions = self.native_functions(catalog, require_dated=True)
                dated = dated_functions.get(slot, {})
                identity_confirmed = (
                    dated.get("status") == "configured"
                    and dated.get("number") is not None
                    and not dated.get("identity_conflict")
                    and dated.get("number") == function.get("number")
                    and dated.get("type_value") == function.get("type_value")
                )
                status_rows = self.native_readable_preferences(
                    catalog,
                    {
                        name: definition
                        for name, (definition, _) in runtime_definitions.items()
                    },
                    {},
                    writable=writable,
                    defer_applicability=True,
                )
                for name, row in status_rows.items():
                    row.update(
                        label=runtime_definitions[name][1],
                        value_kind="status",
                        applicability="applicable"
                        if identity_confirmed
                        else "not_confirmed",
                    )
                    if row["quality"] == "read" and row["observed_at"] is None:
                        row["quality"] = "timestamp_unconfirmed"
                    rows[name] = row
                for name, row in rows.items():
                    if (
                        name not in runtime_definitions
                        and not bx_plus_runtime_temperature(catalog, name)
                    ):
                        continue
                    if not identity_confirmed:
                        row["applicability"] = "not_confirmed"
                    if (
                        row["quality"] == "read"
                        and row["applicability"] != "applicable"
                    ):
                        row["quality"] = "not_confirmed"
            if reusable:
                self._native_read_projection[("function_settings", slot)] = (
                    deepcopy(function),
                    deepcopy(rows),
                )
            if rows:
                result[slot] = rows
        return result

    def native_readable_weekly_days(self, catalog, function, *, writable=None):
        """An allocated day can be read without admitting any shared editor."""
        if function.get("initialized") is not True:
            return {}
        slot = function["slot"]
        days = native_weekly_read_layout(catalog, slot)
        if writable is None:
            writable = self.native_observed_setting_names(catalog)
        labels = (
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
            "Sunday",
        )
        result = {}
        for (name, index), label in zip(
            WeeklyProgram.layout(slot)[1].items(), labels, strict=True
        ):
            if name not in days or name in writable:
                continue
            observation = self.selector_hints.get(name)
            exact = (
                observation is not None
                and observation.status == "read"
                and observation.index == index
            )
            words = observation.packed_words if exact else ()
            value = format_weekly_day(words) if words else None
            quality = (
                "cached"
                if exact and name in self.cached_selectors
                else "read"
                if value is not None
                else "raw_only"
                if exact
                else observation.status
                if observation is not None and observation.status != "read"
                else "not_confirmed"
            )
            stamp = self.selector_observation_times.get(name)
            result[name] = {
                "value": value,
                "raw": observation.value if exact and value is None else None,
                "raw_words": list(words) if value is None else [],
                "quality": quality,
                "unit": None,
                "label": label,
                "source_parameter": name,
                "observed_at": stamp.isoformat() if stamp else None,
                "applicability": "applicable",
                "write_access": "not_confirmed",
            }
        return result

    def native_function_property_presentation(self, catalog, slot, function, name):
        """One native classification for function properties and relationships."""
        if not self.profile or not self.profile.native_function_presentation:
            return {}
        result = self.profile.native_function_presentation(slot, function, name)
        if (
            isinstance(catalog, Catalog)
            and name
            and self.controller is not None
            and catalog.matches(self.controller.address, self.changeset)
        ):
            conditions = self.native_role_conditions(catalog, slot, function, name)
            if conditions is not None:
                # A reviewed predicate with missing evidence is distinct from
                # a reference without an applicability predicate.
                result["function_applicable"] = self.native_conditions_applicable(
                    catalog, conditions
                )
        return result

    def native_controller_relationships(self, catalog, *, functions=None):
        """Current global references on the existing physical controller."""
        admitted, stored = set(), set()
        if (
            not isinstance(catalog, Catalog)
            or self.controller is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return admitted, stored
        contracts = controller_reference_contracts(self.profile, catalog)
        for fields in contracts.values():
            values = self.native_condition_values(
                catalog,
                {name: definition.index for name, (_, definition, _) in fields.items()},
            )
            for name, (kind, _, conditions) in fields.items():
                number = values.get(name)
                stored.add((kind, name, number))
                if (
                    type(number) is not int
                    or number <= 0
                    or self.native_conditions_applicable(catalog, conditions)
                    is not True
                ):
                    continue
                if kind == "sensor_reference":
                    if (
                        self.profile.native_sensor_reference
                        and self.profile.native_sensor_reference(number)
                    ):
                        admitted.add((kind, name, number))
                elif kind == "actor_reference":
                    admitted.update(
                        (output_kind + "_assignment", name, output)
                        for output_kind, output in self.native_actor_outputs(
                            catalog, name, number
                        )
                    )
                elif kind == "function_reference":
                    if functions is None:
                        functions = self.native_functions(catalog)
                    if self.native_function_targets(
                        catalog, name, number, functions=functions
                    ):
                        admitted.add((kind, name, number))
        return admitted, stored

    def native_controller_reference_presentation(self, catalog, name):
        """Apply the same reviewed role conditions to the controller relation view."""
        for root, fields in controller_reference_contracts(
            self.profile, catalog
        ).items():
            if name not in fields:
                continue
            result = (
                self.profile.native_function_presentation(root, None, name)
                if self.profile.native_function_presentation
                else {}
            )
            result["function_applicable"] = self.native_conditions_applicable(
                catalog, fields[name][2]
            )
            return result
        return {}

    def native_controller_relationship_report(self, catalog, *, functions=None):
        """Native physical-controller evidence without permission-specific links."""
        if functions is None:
            functions = self.native_functions(catalog)
        admitted, stored = self.native_controller_relationships(
            catalog, functions=functions
        )
        if not stored:
            return []
        return project_assignments(
            admitted,
            {},
            True,
            reference_sources=native_reference_sources(
                admitted | stored, self, catalog, {}, functions=functions
            ),
            stored=stored,
            reference_quality=self.native_reference_quality(catalog, stored),
            presentation=lambda name: self.native_controller_reference_presentation(
                catalog, name
            ),
        )

    def native_function_relationship_report(self, catalog, functions):
        """Shared native relation evidence, without HA permission-dependent links."""
        if not functions:
            return {}
        reusable = (
            self.selector_plan is not None and self.selector_plan.catalog is catalog
        )
        key = ("function_relationships",)
        cached = self._native_read_projection.get(key) if reusable else None
        if cached is not None and cached[0] == functions:
            return deepcopy(cached[1])
        admitted, stored = self.native_function_relationships(catalog, functions)
        sources = native_reference_sources(
            {
                relation
                for rows in (*admitted.values(), *stored.values())
                for relation in rows
            },
            self,
            catalog,
            {},
            functions=functions,
        )
        result = {
            slot: project_assignments(
                admitted.get(slot, ()),
                {},
                True,
                reference_sources=sources,
                stored=stored.get(slot, ()),
                reference_quality=self.native_reference_quality(
                    catalog, stored.get(slot, ())
                ),
                presentation=lambda name, slot=slot: (
                    self.native_function_property_presentation(
                        catalog, slot, functions[slot], name
                    )
                ),
            )
            for slot in sorted(admitted.keys() | stored.keys())
            if not functions[slot].get("identity_conflict")
        }
        if reusable:
            self._native_read_projection[key] = (deepcopy(functions), deepcopy(result))
        return result

    def native_function_reference_fields(self, catalog, slot, function):
        """One exact field inventory for native references and property projection."""
        alias = function.get("native_alias")
        fields = {
            **catalog.applicable_function_references(slot, function["type"]),
            **catalog.applicable_function_references(alias, None),
        }
        if self.profile:
            selections = self.profile.function_selections_by_root
            for root in dict.fromkeys((slot, alias)):
                for name, variants in selections.get(root, {}).items():
                    definition = catalog.by_name.get(name)
                    if (
                        definition is not None
                        and name in catalog.exact_index_names
                        and definition.index not in catalog.sensitive_indices
                        and any(
                            selection.index == definition.index
                            and (
                                self.native_role_conditions(
                                    catalog, slot, function, name
                                )
                                is not None
                                if isinstance(selection, SolarSelection)
                                else function_selection_type_matches(
                                    catalog, root, setting, function.get("type_value")
                                )
                            )
                            for setting, selection in variants
                        )
                    ):
                        fields[name] = ("function_reference", definition)
        return fields

    def native_reference_observations(self, catalog, functions):
        """Project independent stored references from the same live rotation."""
        if (
            not functions
            or not isinstance(catalog, Catalog)
            or self.controller is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return {}
        result = {}
        for slot, function in functions.items():
            if function["status"] != "configured":
                continue
            fields = self.native_function_reference_fields(catalog, slot, function)
            primary = slot + "_Sensor1_Nr"
            if "primary_reference" in function and primary not in fields:
                result.setdefault(slot, set()).add(
                    ("sensor_reference", primary, function["primary_reference"])
                )
            values = self.native_condition_values(
                catalog,
                {name: definition.index for name, (_, definition) in fields.items()},
            )
            for name, (kind, _) in fields.items():
                # Pending, refused, historical and conflicting reads are not zero.
                result.setdefault(slot, set()).add((kind, name, values.get(name)))
        return result

    def native_reference_quality(self, catalog, observations):
        """Independent dated read provenance, not admission or source authority."""
        observations = tuple(observations)
        definitions = {
            name: definition
            for _, name, _ in observations
            if (definition := catalog.by_name.get(name)) is not None
        }
        values = (
            self.native_condition_values(
                catalog,
                {name: definition.index for name, definition in definitions.items()},
                after=datetime.min.replace(tzinfo=UTC),
            )
            if definitions
            else {}
        )
        result = {}
        for kind, name, _ in observations:
            definition = definitions.get(name)
            if definition is None:
                continue
            row = self.selector_hints.get(name)
            current = values.get(name)
            result[name] = (
                "read"
                if current is not None
                else "cached"
                if name in self.cached_selectors
                else "not_confirmed"
                if row is None
                else "layout_mismatch"
                if (row.index is not None or row.status == "read")
                and row.index != definition.index
                else "invalid_value"
                if row.status == "read" and type(row.value) is not int
                else row.status
            )
            if current is None:
                if result[name] == "read":
                    result[name] = "not_confirmed"
                continue
            if current == 0:
                continue
            raw = current
            valid = (
                bool(
                    self.profile
                    and self.profile.native_sensor_reference
                    and self.profile.native_sensor_reference(raw)
                )
                if kind == "sensor_reference"
                else bool(ActorReferences.actor_layout(raw))
                if kind == "actor_reference"
                else ActorReferences.decode_reference(raw, definition=definition)
                is not None
                if kind == "output_reference"
                else 1 <= raw <= 50
                if kind == "weekly_reference"
                else any(
                    0
                    < raw
                    < (
                        1
                        << len(
                            selection.assignments
                            if isinstance(selection, SolarSelection)
                            else selection.slots
                        )
                    )
                    for _, _, selection in (
                        self.profile.function_selection_contracts.get(name, ())
                        if self.profile
                        else ()
                    )
                )
                if kind == "function_reference"
                else True
            )
            if not valid:
                result[name] = "invalid_value"
        return result

    def native_function_targets(self, catalog, name, mask, *, functions=None):
        """Resolve existing reviewed function-selection predicates read-only."""
        if (
            not self.profile
            or not isinstance(catalog, Catalog)
            or self.controller is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return ()
        matches = set()
        controller_refs = controller_reference_contracts(self.profile, catalog)
        for root, setting, selection in self.profile.function_selection_contracts.get(
            name, ()
        ):
            global_reference = controller_refs.get(root, {}).get(name)
            if global_reference is not None or isinstance(selection, SolarSelection):
                if functions is None:
                    functions = self.native_functions(catalog)
                if global_reference is not None:
                    _, definition, conditions = global_reference
                    if (
                        definition.index != selection.index
                        or self.native_conditions_applicable(catalog, conditions)
                        is not True
                    ):
                        continue
                else:
                    owners = [
                        (slot, function)
                        for slot, function in functions.items()
                        if function.get("status") == "configured"
                        and not function.get("identity_conflict")
                        and root in (slot, function.get("native_alias"))
                    ]
                    if len(owners) != 1:
                        continue
                    slot, function = owners[0]
                    if (
                        self.native_sensor_role_applicability(
                            catalog, slot, function, name
                        )
                        is not True
                    ):
                        continue
                values = self.native_condition_values(
                    catalog, selection.selection_layout(require_assignments=False)
                )
                if values.get(name) != mask:
                    continue
                targets = selection.selected_slots(values, require_assignments=False)
                if targets and all(
                    functions.get(target, {}).get("status") == "configured"
                    and not functions[target].get("identity_conflict")
                    for target in targets
                ):
                    matches.add(targets)
                continue
            if setting is None:
                # A profile declaration without the exact global catalogue
                # reference does not authorize even a logical assignment.
                continue
            if isinstance(selection, FunctionSelection):
                if functions is None:
                    functions = self.native_functions(catalog)
                slot = setting.native_slot[0]
                function = functions.get(slot, {})
                if (
                    function.get("status") != "configured"
                    or function.get("identity_conflict")
                    or not function_selection_type_matches(
                        catalog, slot, setting, function.get("type_value")
                    )
                ):
                    continue
                conditions = self.native_role_conditions(catalog, slot, function, name)
                if conditions is not None:
                    if self.native_conditions_applicable(catalog, conditions) is True:
                        values = self.native_condition_values(
                            catalog,
                            selection.selection_layout(require_assignments=False),
                        )
                        if values.get(name) == mask and (
                            targets := selection.selected_slots(
                                values, require_assignments=False
                            )
                        ):
                            matches.add(targets)
                    continue
            values = self.native_setting_condition_values(
                catalog, setting, requested=True
            )
            if (
                values.get(name) == mask
                and (
                    setting.installed_by is None or setting.installed_by.matches(values)
                )
                and all(dep.matches(values) for dep in setting.dependencies)
                and selection in setting.reference_dependencies(values)
                and (targets := selection.selected_slots(values))
            ):
                matches.add(targets)
        return next(iter(matches)) if len(matches) == 1 else ()

    def native_role_conditions(self, catalog, slot, function, name):
        """Use the same exact native instance as the reference read planner."""
        if (
            not self.profile
            or not self.profile.native_reference_conditions
            or not isinstance(slot, str)
            or not isinstance(name, str)
            or function.get("status") != "configured"
            or function.get("identity_conflict")
        ):
            return None
        alias = function.get("native_alias")
        root = alias if alias and name.startswith(alias + "_") else slot
        return self.profile.reference_read_conditions(
            root, function.get("type_value"), name, catalog=catalog
        )

    def native_sensor_role_applicability(self, catalog, slot, function, name):
        """True, false or unknown from exact current profile predicates."""
        if (
            not isinstance(catalog, Catalog)
            or self.controller is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return None
        return self.native_conditions_applicable(
            catalog, self.native_role_conditions(catalog, slot, function, name)
        )

    def native_conditions_applicable(self, catalog, conditions, *, require_dated=False):
        """One current, three-valued evaluation for native read predicates."""
        if conditions is None:
            return None

        # Exact observation validity is independent of the consuming predicate.
        # Share enum/Boolean validation within the same bound immutable snapshot;
        # alternate/unbound catalogues retain invocation-local evaluation.
        plan = getattr(self, "selector_plan", None)
        observed = (
            self._native_read_projection.setdefault(
                ("predicate_values", require_dated), {}
            )
            if plan is not None and plan.catalog is catalog
            else {}
        )

        def evaluate(group):
            unknown = False
            for dep in group:
                if isinstance(dep, AnyDependencies):
                    result = False
                    for option in dep.groups:
                        alternative = evaluate(option)
                        if alternative is True:
                            result = True
                            break
                        if alternative is None:
                            result = None
                else:
                    expected = (
                        dep.expected
                        if isinstance(dep, PeerComparison)
                        else {dep.name: dep.index}
                    )
                    missing = {
                        name: index
                        for name, index in expected.items()
                        if (name, index) not in observed
                    }
                    if missing:
                        values = (
                            self.native_condition_values(
                                catalog, missing, after=datetime.min.replace(tzinfo=UTC)
                            )
                            if require_dated
                            else self.native_condition_values(catalog, missing)
                        )
                        for name, index in missing.items():
                            observed[name, index] = self.native_predicate_value(
                                catalog, name, values.get(name)
                            )
                    values = {
                        name: observed[name, index] for name, index in expected.items()
                    }
                    valid = all(value is not None for value in values.values())
                    if (
                        valid
                        and isinstance(dep, Dependency)
                        and dep.known_values is not None
                        and values[dep.name] not in dep.known_values
                    ):
                        valid = False
                    result = dep.matches(values) if valid else None
                if result is False:
                    return False
                if result is not True:
                    unknown = True
            return None if unknown else True

        return evaluate(conditions)

    def native_sensor_role_applicable(self, catalog, slot, function, name, number):
        """Admit only a valid native reference with current role evidence."""
        return bool(
            self.profile
            and self.profile.native_sensor_reference
            and self.profile.native_sensor_reference(number)
            and self.native_sensor_role_applicability(catalog, slot, function, name)
            is True
        )

    def _weekly_selector_values(self, catalog, expected, *, after=None):
        """Exact current weekly evidence, optionally newer than a readback."""
        if (
            not isinstance(catalog, Catalog)
            or self.controller is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return {}
        return self.native_condition_values(catalog, expected, after=after)

    def _weekly_relationship_disproved(self, capability, catalog, owner):
        """Withdraw only on positive contradictory native owner evidence."""
        timer = capability.setting.timer_reference
        _, stamp = self.last_observation(capability.unique_id)
        if timer is None or stamp is None:
            return False
        allocation, _ = WeeklyProgram.layout(capability.program_reference)
        expected = {timer.name: timer.index, **allocation}
        if owner is not None and owner.index == timer.index:
            expected.update(owner.expected)
        values = self._weekly_selector_values(catalog, expected, after=stamp)
        number = values.get(timer.name)
        return (
            (number is not None and number != capability.program_reference)
            or any(values.get(field) == 0 for field in allocation)
            or (
                owner is not None
                and owner.index == timer.index
                and owner.inactive(values)
            )
        )

    def native_verified_references(self, catalog, functions, stored):
        """Independent read-only applicability from exact profile predicates."""
        if (
            not self.profile
            or not isinstance(catalog, Catalog)
            or self.controller is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return {}
        owners = {owner.name: owner for owner in self.profile.weekly_owners}
        result = {}
        for slot, function in functions.items():
            if function["status"] != "configured" or function.get("identity_conflict"):
                continue
            observations = stored.get(slot, ())
            sensor_values = self.native_condition_values(
                catalog,
                {
                    name: definition.index
                    for kind, name, _ in observations
                    if kind == "sensor_reference"
                    and (definition := catalog.by_name.get(name)) is not None
                },
            )
            for kind, name, number in observations:
                if type(number) is not int or number <= 0:
                    continue
                if (
                    kind == "sensor_reference"
                    and sensor_values.get(name) == number
                    and (
                        (
                            name == slot + "_Sensor1_Nr"
                            and function.get("primary_reference") == number
                        )
                        or self.native_sensor_role_applicable(
                            catalog, slot, function, name, number
                        )
                    )
                ):
                    result.setdefault(slot, set()).add((kind, name, number))
                elif kind == "function_reference":
                    if self.native_function_targets(
                        catalog, name, number, functions=functions
                    ):
                        result.setdefault(slot, set()).add((kind, name, number))
                elif kind == "output_reference":
                    if self.native_output_reference_verified(
                        catalog, slot, function, name, number
                    ):
                        result.setdefault(slot, set()).add((kind, name, number))
                elif kind == "actor_reference":
                    conditions = self.native_role_conditions(
                        catalog, slot, function, name
                    )
                    if (
                        conditions is not None
                        and self.native_conditions_applicable(catalog, conditions)
                        is not True
                    ):
                        continue
                    for output_kind, output in self.native_actor_outputs(
                        catalog, name, number
                    ):
                        result.setdefault(slot, set()).add(
                            (output_kind + "_assignment", name, output)
                        )
                elif kind == "weekly_reference" and name in owners:
                    program = functions.get(f"Wsu{number}", {})
                    if (
                        program.get("status") != "configured"
                        or program.get("initialized") is not True
                    ):
                        continue
                    owner = owners[name]
                    values = self._weekly_selector_values(catalog, owner.expected)
                    conditions = self.native_role_conditions(
                        catalog, slot, function, name
                    )
                    applicable = (
                        self.native_conditions_applicable(catalog, conditions) is True
                        if conditions is not None
                        else owner.active(values)
                    )
                    if values.get(name) == number and applicable:
                        result.setdefault(slot, set()).add((kind, name, number))
        return result

    def assignment_evidence(self, capability, catalog):
        """Keep readback relationships unless newer exact actor evidence disproves them."""
        active = set(capability.assignment_observations)
        withdrawn = set()
        _, observed_at = self.last_observation(capability.unique_id)
        if (
            not active
            or observed_at is None
            or not isinstance(catalog, Catalog)
            or not catalog.matches(capability.controller.address, capability.changeset)
        ):
            return active, withdrawn
        # A sensor relationship established by a control readback is not
        # permanent. Exact, newer reassignment or detachment replaces only
        # that relationship, independently of any actor dependencies.
        expected = capability.setting.expected
        sensor_values = self.native_condition_values(
            catalog,
            {
                name: expected[name]
                for kind, name, _ in active
                if kind == "sensor_reference" and name in expected
            },
            after=observed_at,
        )
        for kind, name, number in active:
            if kind != "sensor_reference":
                continue
            raw = sensor_values.get(name)
            if raw != number and (
                raw == 0
                or (
                    self.profile
                    and self.profile.native_sensor_reference
                    and self.profile.native_sensor_reference(raw)
                )
            ):
                withdrawn.add((kind, name, number))
        references = tuple(capability.setting.actor_references())
        if not references:
            return active - withdrawn, withdrawn
        context = dict(capability.reference_context)
        outputs = (
            self.profile.native_output_registry()
            if self.profile and self.profile.native_output_registry
            else {}
        )
        for reference in references:
            # Compare the same exact owner, reference and registry context as
            # the original readback. Missing, refused, cached or older reads
            # cannot withdraw a verified binding.
            layout = {
                **reference.expected,
                **reference.actor_layout(context.get(reference.name)),
            }
            changed = any(
                type(context.get(name)) is int
                and name not in self.cached_selectors
                and (stamp := self.selector_observation_times.get(name)) is not None
                and stamp > observed_at
                and (definition := catalog.by_name.get(name)) is not None
                and definition.index == index
                and name in catalog.exact_index_names
                and index not in catalog.sensitive_indices
                and (raw := selector_observed_value(self.selector_hints, definition))
                is not None
                and raw != context[name]
                for name, index in layout.items()
            )
            if not changed:
                required = reference.output_dependencies(context)
                changed = any(
                    required.get(name) == index
                    and type(context.get(name)) is int
                    and ("output", slot) not in self.cached_hardware
                    and (evidence := self.output_roles.get(slot)) is not None
                    and evidence[1] is not None
                    and evidence[1] > observed_at
                    and evidence[0].status == "read"
                    and evidence[0].index == index
                    and type(evidence[0].value) is int
                    and evidence[0].value != context[name]
                    for slot, (name, index, _, _) in outputs.items()
                )
            if not changed and self.profile:
                # The native module registry also contributes to the same
                # actor contract, independently of physical output reads.
                required = reference.output_dependencies(context)
                changed = any(
                    required.get(name) == index
                    and (context.get(name) == 1 or context.get(name + "#verified") == 1)
                    and (stamp := self.module_flag_times.get(slot)) is not None
                    and stamp > observed_at
                    and (row := self.module_flags.get(slot, {}).get(name)) is not None
                    and row.index == index
                    and row.status == "read"
                    and type(row.value) is int
                    and row.value == 0
                    for slot, flags in self.profile.module_registry.items()
                    for name, index in flags
                )
            if changed:
                affected = {reference.name, *(name for name, _ in reference.references)}
                withdrawn.update(row for row in active if row[1] in affected)
        return active - withdrawn, withdrawn

    def capability_relationships(self, capability, catalog):
        """One current/withdrawn relationship set for every verified property."""
        active, withdrawn = self.assignment_evidence(capability, catalog)
        timer = capability.setting.timer_reference
        if timer and capability.program_reference:
            owner = next(
                (
                    row
                    for row in (self.profile.weekly_owners if self.profile else ())
                    if row.name == timer.name
                ),
                None,
            )
            relation = ("weekly_reference", timer.name, capability.program_reference)
            if self._weekly_relationship_disproved(capability, catalog, owner):
                withdrawn.add(relation)
                active.discard(relation)
            else:
                active.add(relation)
        return active, withdrawn

    def native_function_relationships(self, catalog, functions):
        """One controller-scoped evidence source for native HA and dashboard."""
        reusable = (
            isinstance(catalog, Catalog)
            and self.selector_plan is not None
            and self.selector_plan.catalog is catalog
        )
        key = ("function_relationship_evidence",)
        cached = self._native_read_projection.get(key) if reusable else None
        if cached is not None and cached[0] == functions:
            return deepcopy(cached[1])
        stored = self.native_reference_observations(catalog, functions)
        verified = self.native_verified_references(catalog, functions, stored)
        by_slot = {}
        for uid, cap in self.configuration.items():
            setting = cap.setting
            if not self.current_read_binding(uid, cap) or not setting.native_slot:
                continue
            root = setting.native_slot[0]
            function = functions.get(root)
            if function and (
                function["status"] != "configured"
                or function.get("identity_conflict")
                or (
                    setting.installed_by is not None
                    and setting.installed_by.name == root + "_Type"
                    and (
                        setting.installed_by.index != function.get("type_index")
                        or not setting.installed_by.matches(
                            {setting.installed_by.name: function.get("type_value")}
                        )
                    )
                )
            ):
                continue
            admitted = by_slot.setdefault(root, set())
            active, _ = self.capability_relationships(cap, catalog)
            admitted.update(active)
        result = {}
        for slot, function in functions.items():
            if function["status"] != "configured" or function.get("identity_conflict"):
                continue
            admitted = (
                by_slot.get(slot, set())
                | verified.get(slot, set())
                | by_slot.get(function.get("native_alias"), set())
            )
            # Weekly owners already use either exact current independent
            # verification or newer contradictory evidence against readback.
            # An undated/older predicate must not withdraw that readback.
            # Other role evidence must still respect positive inapplicability.
            admitted = {
                row
                for row in admitted
                if row[0] == "weekly_reference"
                or self.native_sensor_role_applicability(
                    catalog, slot, function, row[1]
                )
                is not False
            }
            if admitted:
                result[slot] = admitted
        if reusable:
            # Permission-free evidence belongs to this exact published
            # snapshot. Each consumer still resolves its own native/HA links.
            self._native_read_projection[key] = (
                deepcopy(functions),
                deepcopy((result, stored)),
            )
        return result, stored

    def native_output_reference_verified(self, catalog, slot, function, name, number):
        """Read-only reference proof using the existing exact actor contract."""
        definition = catalog.by_name.get(name)
        if definition is None:
            return False
        output = ActorReferences.decode_reference(number, definition=definition)
        if (
            output is None
            or self.native_sensor_role_applicability(catalog, slot, function, name)
            is not True
        ):
            return False
        # A profile can identify a consumer-only output reference (e.g. a
        # meter or flow monitor). It must not be assigned a fictitious actor.
        if (
            self.profile.native_consumed_output_reference
            and self.profile.native_consumed_output_reference(
                slot, function, name, definition
            )
        ):
            row = catalog.function_reference_fields.get(slot, {}).get(name)
            return bool(
                row is not None
                and row[0] == "output_reference"
                and row[1] == definition
                and self.native_condition_values(catalog, {name: definition.index}).get(
                    name
                )
                == number
                and self.native_output_role_values(output)
            )
        contracts = {
            reference
            for setting in self.profile.dependent_settings(self.changeset, name)
            if setting.native_slot
            and setting.native_slot[0] == slot
            and setting.installed_by.matches(
                {slot + "_Type": function.get("type_value")}
            )
            for reference in setting.actor_references()
            if name in dict(reference.references)
        }
        if len(contracts) != 1:
            return False
        reference = next(iter(contracts))
        definition = catalog.by_name.get(name)
        actor = catalog.by_name.get(reference.name)
        if (
            definition is None
            or definition.index != dict(reference.references)[name]
            or actor is None
            or actor.index != reference.index
        ):
            return False
        # A reference relay is a distinct read-only role. Require the
        # complete current ordinal list (including zero entries) to reject
        # duplicates and self references, but prove physical role evidence
        # only for this target. The full actor contract still owns writes.
        values = self.native_condition_values(
            catalog, {reference.name: reference.index, **dict(reference.references)}
        )
        if values.get(name) != number:
            return False
        targets = set()
        for reference_name, _ in reference.references:
            row = catalog.by_name.get(reference_name)
            raw = values.get(reference_name)
            if raw == 0:
                continue
            target = ActorReferences.decode_reference(raw, definition=row)
            if target is None or target in targets:
                return False
            targets.add(target)
        outputs = self.native_actor_outputs(
            catalog,
            reference.name,
            values.get(reference.name),
            references=((name, definition.index),),
        )
        return bool(outputs) and targets.isdisjoint(outputs)

    def native_output_role_values(self, output):
        """Current assigned output role and exact module registration evidence."""
        if not self.profile or not self.profile.native_output_registry:
            return {}
        layout = ActorReferences.output_layout(output)
        if not layout:
            return {}
        role_name, index = next(iter(layout.items()))
        matches = [
            slot
            for slot, entry in self.profile.native_output_registry().items()
            if entry[:2] == (role_name, index)
        ]
        if len(matches) != 1:
            return {}
        slot = matches[0]
        evidence = self.output_roles.get(slot)
        if (
            ("output", slot) in self.cached_hardware
            or evidence is None
            or evidence[0].status != "read"
            or evidence[0].index != index
        ):
            return {}
        values = {role_name: evidence[0].value}
        flags = self.module_flags.get(slot.split("/")[0], {})
        for flag, flag_index in tuple(layout.items())[1:]:
            row = flags.get(flag)
            if (
                row is not None
                and row.status == "read"
                and row.index == flag_index
                and type(row.value) is int
            ):
                values[flag] = row.value
        if ActorReferences.output_role(output, values) is not None:
            return values
        # The exact-profile registration exception already used by relay
        # discovery also applies to independent read-only assignment proof.
        # Never substitute retained capabilities or a failed presence read.
        if len(layout) > 1:
            for cap in self.capabilities.values():
                group = cap.group
                if (
                    group not in self.profile.groups
                    or group.key != slot.split("/")[0]
                    or len(group.flags) != 2
                    or cap.controller != self.controller
                    or cap.changeset != self.changeset
                    or cap.unique_id in self.unverified_bindings
                    or self.group_status.get(group.key) != "supported"
                    or not 1 <= cap.number <= len(group.indices)
                    or cap.index != group.indices[cap.number - 1]
                    or group.parameter(cap.number, "AktorFunktion") != role_name
                    or cap.registration_source != "activation_and_observed_module"
                    or any(name not in flags for name, _ in group.flags)
                ):
                    continue
                _, registration, _ = _group_registration(
                    self.profile,
                    self.changeset,
                    group,
                    self.controller,
                    cap.device,
                    flags,
                )
                if registration == "activation_and_observed_module":
                    presence = group.flags[1][0]
                    values[presence + "#verified"] = 1
                    break
        return values if ActorReferences.output_role(output, values) is not None else {}

    def native_actor_outputs(self, catalog, name, number, *, references=()):
        """Resolve canonical output numbers using the same native role contract."""
        if (
            not self.profile
            or not self.profile.native_output_registry
            or not isinstance(catalog, Catalog)
            or self.controller is None
            or not catalog.matches(self.controller.address, self.changeset)
        ):
            return ()
        definition = catalog.by_name.get(name)
        if (
            definition is None
            or name not in catalog.exact_index_names
            or definition.index in catalog.sensitive_indices
        ):
            return ()
        physical = native_actor_physical_contracts(self.profile, name, definition.index)
        if len(physical) > 1:
            return ()
        reference = ActorReferences(
            name, definition.index, references, next(iter(physical), None)
        )
        layout = {**reference.expected, **reference.actor_layout(number)}
        values = self.native_condition_values(catalog, layout)
        actor_layout = reference.actor_layout(number)
        if not actor_layout or values.get(name) != number:
            return ()
        outputs = reference.owner_outputs(values)
        targets = set(outputs)
        targets.update(
            output
            for field, _ in references
            if (output := reference.decode_reference(values.get(field))) is not None
        )
        for output in sorted(targets):
            evidence = self.native_output_role_values(output)
            if not evidence:
                return ()
            values.update(evidence)
        if not reference.matches(values):
            return ()
        if reference.physical:
            kind, field, _ = reference.physical
            return ((kind, values[field]),)
        return outputs

    @property
    def known_relays(self):
        """Previously positive inventory, including unavailable entities."""
        return {
            **{uid: cap for uid, (cap, _) in self.retained_relays.items()},
            **self.capabilities,
        }

    @property
    def known_settings(self):
        return {
            **{uid: cap for uid, (cap, _) in self.retained_settings.items()},
            **self.configuration,
        }

    def command_binding(self, uid):
        """Known mapping for live verification; never a cached value authority."""
        cap = (
            self.capabilities.get(uid)
            or self.configuration.get(uid)
            or self.retained_relays.get(uid, (None, None))[0]
            or self.retained_settings.get(uid, (None, None))[0]
        )
        if (
            cap is None
            or cap.controller != self.controller
            or cap.changeset != self.changeset
        ):
            return None
        if uid in self.unverified_bindings:
            return None
        return (
            None
            if self._binding_disproved(cap)
            or self._dependency_binding_disproved(uid, cap)
            else cap
        )

    def _binding_disproved(self, cap):
        """Explicit admission withdrawal is distinct from a missing value."""
        if isinstance(cap, RelayCapability):
            return self.group_status.get(
                cap.group.key
            ) == "not_registered_or_present" or _negative_module_registration(
                self.module_flags.get(cap.group.key, {})
            )
        return self.property_reasons.get(cap.setting.name) in (
            "inactive",
            "layout_mismatch",
            "not_resolved",
            "read_refused",
            "monitoring_disabled",
        )

    def returning_relay_recovery(self, inventory):
        """Re-admit a previously absent exact physical owner, read-only."""
        return {
            uid
            for uid, (cap, _) in self.retained_relays.items()
            if uid not in self.capabilities
            and cap.controller == self.controller
            and cap.changeset == self.changeset
            and self.group_status.get(cap.group.key) == "not_observed_or_ambiguous"
            and cap.matches(inventory)
        }

    def recovery_relay_batch(self, requested, inventory):
        """Keep exact manual priority; bound other recovery to one live device."""
        known = self.known_relays
        observed = {
            uid: cap
            for uid in requested
            if (cap := known.get(uid)) is not None and cap.matches(inventory)
        }
        if not observed:
            # Keep the existing missing-owner/registration recovery path.
            return set(requested)
        manual = {
            uid
            for uid, cap in observed.items()
            if cap.current_option not in (None, "Auto")
        }
        if manual:
            return manual
        # Older unverified observations precede recently recovered siblings.
        # Prefer the controller on a tie; never invent a numeric batch limit.
        first = min(
            observed,
            key=lambda uid: (
                self.last_observation(uid)[1] or datetime.min.replace(tzinfo=UTC),
                observed[uid].device != self.controller,
                uid,
            ),
        )
        return {
            uid for uid, cap in observed.items() if cap.group == observed[first].group
        }

    def recovery_setting_names(self):
        """Revalidate operating controls and their exact known dependencies."""
        settings = tuple(cap.setting for cap in self.known_settings.values())
        return {
            name
            for setting in settings
            if is_operating_control(setting)
            for name in setting.expected
        } & {setting.name for setting in settings}

    def startup_recovery_setting_names(self):
        """Add positively retained independent base controls to startup recovery."""
        names = self.recovery_setting_names()
        if self.profile is None or self.controller is None:
            return names
        profile_names = {setting.name for setting in self.profile.settings}
        independent = {
            cap.setting.name
            for cap, stamp in self.retained_settings.values()
            if stamp is not None
            and cap.controller == self.controller
            and cap.changeset == self.changeset
            and cap.setting.name in profile_names
            and cap.setting.owner_address is None
            and not cap.setting.dependencies
            and cap.setting.installed_by is None
            and cap.setting.owner_relay is None
            and cap.setting.weekly_slot is None
            and not cap.setting.relative_constraints
            and not cap.setting.compound_mirrors
            and cap.setting.optional_role is None
            and not cap.setting.requested_conditions
        }
        return names | independent

    def recovery_inventory_names(self, resumed_names=()):
        """Schedule missing known settings after operational recovery, not a rescan."""
        return {
            cap.setting.name
            for uid, (cap, _) in self.retained_settings.items()
            if uid not in self.configuration
            and not self.discovery_suspended(cap.setting.name)
            and self.property_reasons.get(cap.setting.name)
            not in ("inactive", "layout_mismatch")
            and (
                self.property_reasons.get(cap.setting.name) != "monitoring_disabled"
                or cap.setting.name in resumed_names
            )
        }

    def _restoration_candidates(self, names, inventory, catalog):
        """Use current grant contracts for both known-control recovery turns."""
        if (
            not names
            or self.profile is None
            or self.controller is None
            or find_device(inventory, self.controller.address) != self.controller
        ):
            return ()
        physical_owners = {
            device.address
            for device in inventory
            if device.serial == self.controller.serial
            and find_device(inventory, device.address) == device
        }
        retained_names = {
            cap.setting.name
            for uid, (cap, _) in self.retained_settings.items()
            if uid not in self.configuration and cap.setting.name in names
        }
        return tuple(
            setting
            for setting in self.profile.settings_for(self.changeset, catalog)
            if setting.name in retained_names
            and (setting.owner_address or self.controller.address) in physical_owners
        )

    def restoration_read_names(
        self,
        *,
        first_attempt=False,
        inventory=None,
        catalog=None,
        resumed_names=(),
        priority=None,
    ):
        """Report eligible retained demand, optionally by fixed request intent."""
        names = self.recovery_inventory_names(resumed_names)
        if names and priority is not None:
            necessary = self.recovery_setting_names() | set(resumed_names)
            names = names & necessary if priority == "P1" else names - necessary
        if inventory is None:
            return names - self.property_reasons.keys() if first_attempt else names
        # A retained name can have a different current contract/owner. Do not
        # occupy a turn if none of its current candidates can receive a grant.
        # Let an unfinished cohort own its exact P3 members; once it closes,
        # a failed object must not hide independent retained-member demand.
        pending = (
            self.inventory_pending[0] if self.inventory_pending is not None else ()
        )

        def unattempted_pending_p3(setting):
            reason = self.property_reasons.get(setting.name)
            return (
                setting.name in pending
                and not self.retry_counts.get(setting.name, 0)
                and (
                    reason is None
                    or (
                        reason == "monitoring_disabled"
                        and setting.name in resumed_names
                    )
                )
            )

        return {
            setting.name
            for setting in self._restoration_candidates(names, inventory, catalog)
            if (
                not first_attempt
                or setting.object_key(self.controller.address)
                not in self.failed_objects
                or (
                    priority == "P3"
                    and (
                        self.inventory_pending is None
                        or unattempted_pending_p3(setting)
                    )
                )
            )
        }

    def first_refused_read_retry(
        self,
        excluded_names=(),
        *,
        inventory,
        catalog=None,
        resumed_names=(),
        operating_names=(),
    ):
        """Offer one exact, still-applicable P3 refusal at P2, never its siblings."""
        if not self.failed_objects or not self.retry_counts:
            return frozenset(), frozenset()
        names = {
            name
            for name in self.restoration_read_names(
                resumed_names=resumed_names, priority="P3"
            )
            - set(excluded_names)
            if self.retry_counts.get(name) == 1
            and self.property_reasons.get(name) == "read_refused"
        }
        operating_objects = {
            setting.object_key(self.controller.address)
            for setting in self._restoration_candidates(
                operating_names, inventory, catalog
            )
        }
        retained = {
            cap.setting.name: (cap.setting, stamp)
            for cap, stamp in self.retained_settings.values()
            if cap.setting.name in names and stamp is not None
        }
        candidates = [
            (setting, key)
            for setting in self._restoration_candidates(names, inventory, catalog)
            if (key := setting.object_key(self.controller.address))
            in self.failed_objects
            and key not in operating_objects
            and setting.name in retained
            and setting == retained[setting.name][0]
        ]
        if not candidates:
            return frozenset(), frozenset()
        setting, key = min(
            candidates, key=lambda item: (retained[item[0].name][1], item[0].name)
        )
        return frozenset({setting.name}), frozenset({key})

    def failed_recovery_scope(
        self, excluded_names=(), *, inventory=None, catalog=None, resumed_names=()
    ):
        """Separate optional failed objects from exact necessary retry names."""
        if not self.failed_objects:
            return frozenset(), frozenset()
        missing = self.restoration_read_names(
            resumed_names=resumed_names, priority="P1"
        ) - set(excluded_names)
        # Without live inventory this is a historical recovery query only.
        candidates = (
            self._restoration_candidates(missing, inventory, catalog)
            if inventory is not None
            else (
                cap.setting
                for uid, (cap, _) in self.retained_settings.items()
                if uid not in self.configuration and cap.setting.name in missing
            )
        )
        by_object = {}
        for setting in candidates:
            key = setting.object_key(self.controller.address)
            by_object.setdefault(key, set()).add(setting.name)
        necessary_objects = tuple(
            key for key in self.failed_objects if key in by_object
        )[:FAILED_OBJECTS_PER_REFRESH]
        # An entire failed object is optional inventory, even if it contains
        # an essential property. Read only the necessary names in P1. Do not
        # immediately repeat the same failed object in the same routine turn.
        objects = tuple(
            key for key in self.failed_objects if key not in necessary_objects
        )[:FAILED_OBJECTS_PER_REFRESH]
        return frozenset(objects), frozenset(
            name for key in necessary_objects for name in by_object[key]
        )

    def unresolved_selector_reads(self, previous, names):
        """Retain selector debt until its exact current observation is renewed."""
        if (
            self.controller != previous.controller
            or self.changeset != previous.changeset
        ):
            return set()
        current = dict(self.selector_plan.selectors) if self.selector_plan else {}
        prior = dict(previous.selector_plan.selectors) if previous.selector_plan else {}
        requested = set(names) & (current.keys() | prior.keys())
        return {
            name
            for name in requested
            if name in current
            and (
                (row := self.selector_hints.get(name)) is None
                or row.status != "read"
                or row.index != current[name]
                or type(row.value) is not int
                or name in self.cached_selectors
                or (stamp := self.selector_observation_times.get(name)) is None
                or (
                    (old_stamp := previous.selector_observation_times.get(name))
                    is not None
                    and stamp <= old_stamp
                )
            )
        }

    def pending_selector_reads(self, previous, names):
        """Return unresolved selectors still eligible for this scoped attempt."""
        pending = set()
        for name in self.unresolved_selector_reads(previous, names):
            row = self.selector_hints.get(name)
            stamp = self.selector_observation_times.get(name)
            prior_stamp = previous.selector_observation_times.get(name)
            if (
                row is None
                or name in self.cached_selectors
                or stamp is None
                or (prior_stamp is not None and stamp <= prior_stamp)
            ):
                pending.add(name)
        return pending

    def selector_dependency_scope(self, previous, *names):
        """Return controls and owners gated by the named selectors."""
        dependents = set()
        owners = set()
        for name in names:
            controls, _, linked_owners = previous.affected_configuration(name)
            dependents.update(controls)
            owners.update(linked_owners)
        return dependents, owners

    def pending_scoped_demands(self, previous, names, owners=()):
        """Keep dependent work gated until its selector evidence is current."""
        names = set(names)
        owners = set(owners)
        unresolved_selectors = self.unresolved_selector_reads(previous, names)
        blocked_controls, blocked_owners = self.selector_dependency_scope(
            previous, *unresolved_selectors
        )
        controls = names - unresolved_selectors - blocked_controls
        pending_names = self.unresolved_control_reads(previous, controls)
        pending_names.update(
            self.pending_selector_reads(previous, unresolved_selectors)
        )
        pending_owners = self.unresolved_weekly_owners(
            previous, owners - blocked_owners
        )
        return pending_names, pending_owners

    def unresolved_control_reads(self, previous, names, *, include_deferred=False):
        """Retain urgent read debt only while the exact owner can receive a grant.

        A fresh exact dependency match retains its existing live binding. Action
        completion also reports debt deferred by owner loss or retry limits.
        """

        if (
            self.controller != previous.controller
            or self.changeset != previous.changeset
        ):
            return set()
        observed = {
            cap.setting.name
            for uid, cap in self.configuration.items()
            if self.current_read_binding(uid, cap)
            and (stamp := self.last_observation(uid)[1]) is not None
            and ((prior := previous.last_observation(uid)[1]) is None or stamp > prior)
        }
        dependency_confirmed = set()
        for uid, cap in self.configuration.items():
            observation_at = self.last_observation(uid)[1]
            if not self.current_read_binding(uid, cap) or observation_at is None:
                continue
            context = dict(getattr(cap, "dependency_context", ()))
            for dependency, expected_index in getattr(
                getattr(cap, "setting", None), "expected", {}
            ).items():
                if dependency == cap.setting.name or dependency not in context:
                    continue
                row = self.dependency_observations.get(dependency)
                dependency_at = self.dependency_observation_times.get(dependency)
                prior_dependency_at = previous.dependency_observation_times.get(
                    dependency
                )
                if (
                    row is not None
                    and row.status == "read"
                    and row.index == expected_index
                    and type(row.value) is int
                    and row.value == context[dependency]
                    and dependency_at is not None
                    and dependency_at > observation_at
                    and (
                        prior_dependency_at is None
                        or dependency_at > prior_dependency_at
                    )
                ):
                    dependency_confirmed.add(cap.setting.name)
                    break
        known = {cap.setting.name for cap in previous.known_settings.values()}
        # An explicit refusal of a never-observed optional property settles
        # this attempt, not its applicability. Leave it unavailable and in
        # normal inventory rotation. Only known controls require urgent
        # refusal recovery (with the existing bounded suspension).
        return {
            name
            for name in set(names) - observed - dependency_confirmed
            if self.property_reasons.get(name) not in ("inactive", "layout_mismatch")
            and (
                include_deferred
                or (
                    not self.discovery_suspended(name)
                    and self.property_reasons.get(name) != "module_not_observed"
                )
            )
            and (
                name in known
                or self.property_reasons.get(name)
                in ("parameter_unavailable", "requirements_not_confirmed")
            )
        }

    def unresolved_weekly_owners(self, previous, owners):
        """Settle only exact freshly observed program reference demand."""
        if (
            self.controller != previous.controller
            or self.changeset != previous.changeset
        ):
            return set()
        expected = {
            owner.name: owner.index
            for owner in (self.profile.weekly_owners if self.profile else ())
        }
        unresolved = set(owners)
        for name in unresolved.copy():
            if name not in expected or name in self.cached_selectors:
                continue
            stamp = self.selector_observation_times.get(name)
            prior = previous.selector_observation_times.get(name)
            if stamp is None or (prior is not None and stamp <= prior):
                continue
            row = self.selector_hints.get(name)
            if row is not None and (
                row.status == "layout_mismatch"
                or weekly_reference(self.selector_hints, name, expected[name])
                is not None
            ):
                unresolved.remove(name)
        return unresolved

    def affected_configuration(self, *names, timer_owner=None, timer_owners=()):
        """Find the transitive affected properties for changed native names."""
        changed = set(names)
        if not changed and not timer_owner and not timer_owners:
            return set(), set(), set()
        owners = set()
        if timer_owner:
            owners.add(timer_owner)
        owners.update(timer_owners)
        dependents = set()
        objects = set()
        frontier = changed
        visited = changed.copy()
        matched_owners = set()
        while frontier or owners - matched_owners:
            contracts = (
                tuple(
                    setting
                    for name in frontier
                    for setting in self.profile.dependent_settings(self.changeset, name)
                )
                if self.profile
                else ()
            )
            next_names = set()
            for setting in contracts:
                if setting.name not in visited:
                    next_names.add(setting.name)
                    objects.add(setting.object_key(self.controller.address))
            if self.profile:
                for name in frontier:
                    owners.update(
                        self.profile.affected_weekly_owners(self.changeset, name)
                    )
            for cap in self.known_settings.values():
                if cap.setting.name in visited:
                    continue
                if (
                    cap.setting.name in next_names
                    or frontier.intersection(cap.setting.expected)
                    or frontier.intersection(dict(cap.reference_context))
                    or (owners - matched_owners).intersection(cap.owners)
                ):
                    next_names.add(cap.setting.name)
                    objects.add(cap.setting.object_key(self.controller.address))
            matched_owners.update(owners)
            frontier = next_names - visited
            visited.update(frontier)
            dependents.update(frontier)
        return dependents, objects, owners

    def unresolved_dependency_demands(self, previous, *names):
        """Return only dependent controls and owners with exact read debt."""
        dependents, _, owners = previous.affected_configuration(*names)
        return (
            self.unresolved_control_reads(previous, dependents),
            self.unresolved_weekly_owners(previous, owners),
        )

    def property_quality(self, uid):
        """Describe retained evidence without granting live authority."""
        live = self.configuration.get(uid) or self.capabilities.get(uid)
        if live is not None and self.current_read_binding(uid, live):
            return "available"
        known, _ = self.last_observation(uid)
        setting = getattr(known, "setting", None)
        if setting is None:
            return "requirements_not_confirmed"
        if setting.name in self.property_reasons:
            return self.property_reasons[setting.name]
        if (
            self.controller is not None
            and setting.object_key(self.controller.address) in self.failed_objects
        ):
            return "parameter_unavailable"
        return "requirements_not_confirmed"

    def inventory_checkpoint(self, *, reconciled_at=None):
        """Persist observations, not authorization or serialized contracts."""

        def observation(cap):
            _, stamp = self.last_observation(cap.unique_id)
            return {
                "device": [cap.device.address, cap.device.source],
                "observed_at": stamp.isoformat() if stamp else None,
            }

        def role_rows(roles):
            return {
                name: [row.index, row.value, row.status, stamp.isoformat()]
                for name, (row, stamp) in roles.items()
                if stamp is not None
            }

        selectors = {
            name: [row.index, row.value, row.status]
            for name, row in self.selector_hints.items()
            if row.status in ("read", "read_refused", "not_resolved")
        }
        return {
            "rotation": {
                "catalog_digest": self.input_catalog_digest,
                "cursor": self.inventory_cursor,
                "pending": (
                    [sorted(self.inventory_pending[0]), self.inventory_pending[1]]
                    if self.inventory_pending is not None
                    else None
                ),
                "reconciled_at": reconciled_at.isoformat() if reconciled_at else None,
                "hardware_refresh_after": (
                    self.hardware_refresh_after.isoformat()
                    if self.hardware_refresh_after
                    else None
                ),
            },
            "hardware": {
                "modules": {
                    slot: role_rows({name: (row, stamp) for name, row in rows.items()})
                    for slot, (rows, stamp) in self.module_observations().items()
                },
                "outputs": role_rows(self.output_roles),
                "inputs": role_rows(self.input_roles),
                "output_cursor": self.output_cursor,
                "input_cursor": self.input_cursor,
                "catalog_digest": self.input_catalog_digest,
            },
            # Preserve the three-field checkpoint rows for older readers.
            "selectors": selectors,
            "selector_packed_words": {
                name: list(row.packed_words)
                for name, row in self.selector_hints.items()
                if name in selectors and row.packed_words
            },
            "selector_observed_at": {
                name: stamp.isoformat()
                for name, stamp in self.selector_observation_times.items()
                if name in selectors
            },
            "selector_cursor": self.selector_cursor,
            "selector_total": self.selector_total,
            "relays": [
                {
                    **observation(cap),
                    "group": cap.group.key,
                    "number": cap.number,
                    "index": cap.index,
                    "speed_control": cap.speed_control,
                    "value": cap.value,
                    "registration_source": cap.registration_source,
                }
                for cap in self.known_relays.values()
            ],
            "settings": [
                {
                    **observation(cap),
                    "name": cap.setting.name,
                    "index": cap.setting.index,
                    "kind": cap.setting.kind,
                    "contract": cap.setting.observation_contract,
                    "raw": cap.raw,
                }
                for cap in self.known_settings.values()
            ],
        }

    @classmethod
    def restore_inventory(cls, stored, profile, controller, changeset, catalog):
        """Rebind historical observations to exact existing profile contracts."""
        snapshot = cls(profile, {}, {}, controller=controller, changeset=changeset)
        if not isinstance(stored, dict):
            return snapshot

        def observation(row, address):
            device_address, source = row["device"]
            if (
                type(device_address) is not int
                or device_address != address
                or not isinstance(source, str)
                or not source
                or (address == controller.address and source != controller.source)
            ):
                raise ValueError("Invalid historical device")
            stamp = row["observed_at"]
            if stamp is not None:
                stamp = datetime.fromisoformat(stamp)
                if stamp.tzinfo is None:
                    raise ValueError("Invalid historical timestamp")
            return DeviceIdentity(0, address, source, controller.serial), stamp

        groups = {group.key: group for group in profile.groups}
        relays = stored.get("relays", [])
        for row in relays if isinstance(relays, list) else ():
            try:
                group = groups[row["group"]]
                device, stamp = observation(row, group.address)
                number = row["number"]
                if (
                    type(number) is not int
                    or not 1 <= number <= len(group.indices)
                    or row["index"] != group.indices[number - 1]
                    or type(row["speed_control"]) is not bool
                    or type(row["value"]) is not int
                    or row["registration_source"]
                    not in (
                        "controller",
                        "controller_flags",
                        "activation_and_observed_module",
                    )
                ):
                    continue
                cap = RelayCapability(
                    group,
                    number,
                    row["index"],
                    changeset,
                    controller,
                    device,
                    row["speed_control"],
                    row["value"],
                    row["registration_source"],
                )
                if cap.current_option is not None:
                    snapshot.retained_relays[cap.unique_id] = (cap, stamp)
            except (KeyError, TypeError, ValueError):
                continue

        contracts = {}
        settings_contracts = tuple(profile.settings_for(changeset, catalog))
        if catalog is not None and changeset == profile.configuration_changeset:
            base = selector_layout(profile, settings_contracts, catalog)
            layout = dict(base)
            cached = stored.get("selectors")
            packed_words = stored.get("selector_packed_words")
            if not isinstance(packed_words, dict):
                packed_words = {}
            stamps = stored.get("selector_observed_at")
            if not isinstance(stamps, dict):
                stamps = {}
            if isinstance(cached, dict):
                # Restore typed roots first, then the exact reference and
                # registry fields permitted by those historical roots. They
                # remain cached, never current or command-authorizing.
                while True:
                    for name, expected_index in layout.items():
                        if name in snapshot.selector_hints:
                            continue
                        row = cached.get(name)
                        if not isinstance(row, list) or len(row) != 3:
                            continue
                        index, value, status = row
                        stamp = None
                        if (raw_stamp := stamps.get(name)) is not None:
                            try:
                                stamp = datetime.fromisoformat(raw_stamp)
                                if stamp.tzinfo is None or stamp > datetime.now(UTC):
                                    continue
                            except (TypeError, ValueError):
                                continue
                        if status == "read":
                            if (
                                type(index) is not int
                                or index != expected_index
                                or type(value) is not int
                                or not -(2**31) <= value < 2**31
                            ):
                                continue
                        elif status == "read_refused":
                            if (
                                type(index) is not int
                                or index != expected_index
                                or value is not None
                            ):
                                continue
                        elif (
                            status != "not_resolved"
                            or index is not None
                            or value is not None
                        ):
                            continue
                        words = ()
                        if name in catalog.packed_weekly_fields and status == "read":
                            packed = packed_words.get(name)
                            if (
                                not isinstance(packed, list)
                                or len(packed) != 3
                                or packed[0] != value
                                or any(
                                    type(word) is not int
                                    or not -(2**31) <= word < 2**31
                                    for word in packed
                                )
                            ):
                                # An old scalar-only checkpoint is not a day.
                                continue
                            words = tuple(packed)
                        snapshot.selector_hints[name] = ParameterObservation(
                            index, value, status, words
                        )
                        if stamp is not None:
                            snapshot.selector_observation_times[name] = stamp
                    expanded = dict(
                        reference_selector_layout(
                            base, catalog, snapshot.selector_hints, profile=profile
                        )
                    )
                    if expanded == layout:
                        break
                    layout = expanded
                cursor = stored.get("selector_cursor")
                valid_cursor = (
                    type(cursor) is int
                    and 0 <= cursor < len(layout)
                    and stored.get("selector_total") == len(layout)
                    and len(snapshot.selector_hints) == len(cached)
                )
                snapshot = replace(
                    snapshot,
                    cached_selectors=frozenset(snapshot.selector_hints),
                    selector_total=len(layout),
                    selector_cursor=cursor if valid_cursor else 0,
                )
        hardware = stored.get("hardware")
        if isinstance(hardware, dict) and changeset == profile.configuration_changeset:
            # Keep only exact positive evidence as a resumable historical cohort.
            # Refused, unresolved and invalid rows need another live attempt.
            def restore_roles(rows, expected):
                result = {}
                if not isinstance(rows, dict):
                    return result
                for name, (index, lower, upper) in expected.items():
                    try:
                        observed_index, raw, status, stamp = rows[name]
                        if (
                            type(observed_index) is not int
                            or observed_index != index
                            or status != "read"
                            or type(raw) is not int
                            or not lower <= raw <= upper
                        ):
                            continue
                        observed_at = datetime.fromisoformat(stamp)
                        if observed_at.tzinfo is None or observed_at > datetime.now(
                            UTC
                        ):
                            continue
                        result[name] = (
                            ParameterObservation(index, raw, status),
                            observed_at,
                        )
                    except (KeyError, TypeError, ValueError):
                        continue
                return result

            def cursor(name, size):
                value = hardware.get(name)
                return value if type(value) is int and 0 <= value < size else 0

            outputs = (
                profile.native_output_registry()
                if profile.native_output_registry
                else {}
            )
            module_history = {}
            modules = hardware.get("modules")
            if isinstance(modules, dict):
                for slot, flags in profile.module_registry.items():
                    rows = restore_roles(
                        modules.get(slot),
                        {name: (index, 0, 1) for name, index in flags},
                    )
                    stamps = {stamp for _, stamp in rows.values()}
                    if len(stamps) == 1:
                        module_history[slot] = (
                            {name: row for name, (row, _) in rows.items()},
                            next(iter(stamps)),
                        )
            output_roles = restore_roles(
                hardware.get("outputs"),
                {slot: (row[1], 0, 0xFFFF) for slot, row in outputs.items()},
            )
            input_layout = {}
            input_roles = {}
            input_digest = None
            if (
                profile.native_input_registry
                and isinstance(catalog, Catalog)
                and catalog.matches(profile.address, changeset)
                and hardware.get("catalog_digest") == catalog.digest
            ):
                input_layout = dict(profile.input_layout_for(catalog))
                input_digest = catalog.digest
                input_roles = restore_roles(
                    hardware.get("inputs"),
                    {
                        name: (
                            row[1],
                            0 if name.endswith("_Moeglich") else -(2**31),
                            1 if name.endswith("_Moeglich") else 2**31 - 1,
                        )
                        for name, row in input_layout.items()
                        if row[4] is not None
                    },
                )
            snapshot = replace(
                snapshot,
                retained_module_flags=module_history,
                output_roles=output_roles,
                output_cursor=cursor("output_cursor", len(outputs)),
                input_layout=input_layout,
                input_roles=input_roles,
                input_cursor=cursor(
                    "input_cursor",
                    sum(row[4] is not None for row in input_layout.values()),
                ),
                input_catalog_digest=input_digest,
                input_catalog_status=(
                    "catalog_verified" if input_digest else "not_confirmed"
                ),
                cached_hardware=frozenset(
                    [("output", name) for name in output_roles]
                    + [("input", name) for name in input_roles]
                ),
            )
        rotation = stored.get("rotation")
        if (
            isinstance(rotation, dict)
            and snapshot.input_catalog_digest is not None
            and rotation.get("catalog_digest") == snapshot.input_catalog_digest
        ):
            names = {setting.name for setting in settings_contracts}
            cursor = rotation.get("cursor")
            pending = rotation.get("pending")
            try:
                if cursor is not None and cursor not in names:
                    raise ValueError("Invalid rotation cursor")
                if pending is not None:
                    cohort, next_cursor = pending
                    if (
                        not isinstance(cohort, list)
                        or not cohort
                        or not set(cohort) <= names
                        or (next_cursor is not None and next_cursor not in names)
                    ):
                        raise ValueError("Invalid rotation cohort")
                    pending = (frozenset(cohort), next_cursor)
                stamp = rotation.get("reconciled_at")
                reconciled_at = datetime.fromisoformat(stamp) if stamp else None
                if reconciled_at is not None and (
                    reconciled_at.tzinfo is None or reconciled_at > datetime.now(UTC)
                ):
                    raise ValueError("Invalid rotation timestamp")
                boundary_stamp = rotation.get("hardware_refresh_after")
                hardware_refresh_after = (
                    datetime.fromisoformat(boundary_stamp) if boundary_stamp else None
                )
                if hardware_refresh_after is not None and (
                    hardware_refresh_after.tzinfo is None
                    or hardware_refresh_after > datetime.now(UTC)
                ):
                    raise ValueError("Invalid rotation boundary")
                snapshot = replace(
                    snapshot,
                    inventory_cursor=cursor,
                    inventory_pending=pending,
                    inventory_reconciled_at=reconciled_at,
                    hardware_refresh_after=hardware_refresh_after,
                )
            except (TypeError, ValueError):
                # Older/incompatible/corrupt progress never suppresses a scan.
                pass
        for setting in settings_contracts:
            key = (setting.name, setting.index, setting.kind)
            contracts.setdefault(key, []).append(setting)
        settings = stored.get("settings", [])
        for row in settings if isinstance(settings, list) else ():
            try:
                candidates = contracts.get((row["name"], row["index"], row["kind"]), ())
                if "contract" in row:
                    candidates = tuple(
                        setting
                        for setting in candidates
                        if setting.observation_contract == row["contract"]
                    )
                # Legacy rows are only usable if the binding is unambiguous.
                if len(candidates) != 1:
                    continue
                setting = candidates[0]
                device, stamp = observation(
                    row, setting.owner_address or profile.address
                )
                raw = row["raw"]
                if isinstance(raw, list):
                    if len(raw) != 3 or any(
                        type(word) is not int or not -(2**31) <= word < 2**31
                        for word in raw
                    ):
                        continue
                    raw = tuple(raw)
                elif type(raw) is not int or not -(2**31) <= raw < 2**31:
                    continue
                if setting.decode(raw) is None:
                    continue
                cap = ConfigurationCapability(
                    setting, controller, device, changeset, raw
                )
                snapshot.retained_settings[cap.unique_id] = (cap, stamp)
            except (KeyError, TypeError, ValueError):
                continue
        return replace(
            snapshot,
            unverified_bindings=frozenset(
                snapshot.retained_relays.keys() | snapshot.retained_settings.keys()
            ),
        )

    def merge_restored_inventory(self, restored):
        """Rebind missing history after catalogue recovery, never live authority."""
        if (
            self.controller != restored.controller
            or self.changeset != restored.changeset
        ):
            return self
        relays = {
            uid: row
            for uid, row in restored.retained_relays.items()
            if uid not in self.known_relays
        }
        settings = {
            uid: row
            for uid, row in restored.retained_settings.items()
            if uid not in self.known_settings
        }
        # A late checkpoint may describe a different historical function or
        # module scope. Once the live plan exists, restore only its evidence.
        plan = self.selector_plan
        if (
            plan is not None
            and plan.catalog is not None
            and not plan.matches(self.selector_hints)
        ):
            plan = selector_read_plan(
                plan.base,
                plan.catalog,
                self.selector_hints,
                profile=plan.profile,
                include_preferences=plan.include_preferences,
                observed_settings=plan.observed_settings,
                hardware_groups=plan.hardware_groups,
            )
        live_layout = (
            dict(plan.selectors)
            if plan is not None and plan.catalog is not None
            else None
        )
        selectors = {
            name: row
            for name, row in restored.selector_hints.items()
            if name not in self.selector_hints
            and (
                live_layout is None
                or name in live_layout
                and (
                    row.index == live_layout[name]
                    or row.index is None
                    and row.status == "not_resolved"
                )
            )
        }
        modules = {
            slot: row
            for slot, row in restored.retained_module_flags.items()
            if slot not in self.module_flags and slot not in self.retained_module_flags
        }
        outputs = {
            name: row
            for name, row in restored.output_roles.items()
            if name not in self.output_roles
        }
        compatible_inputs = (
            not self.input_layout
            or self.input_catalog_digest == restored.input_catalog_digest
        )
        inputs = {
            name: row
            for name, row in restored.input_roles.items()
            if compatible_inputs and name not in self.input_roles
        }
        use_restored_layout = compatible_inputs and not self.input_layout
        # A late catalogue can recover interrupted structural progress even
        # when there are no new property rows. Never replace a live rotation.
        resume_rotation = (
            self.input_catalog_digest is None
            and restored.input_catalog_digest is not None
            and self.inventory_cursor is None
            and self.inventory_pending is None
            and self.inventory_reconciled_at is None
            and (
                restored.inventory_cursor is not None
                or restored.inventory_pending is not None
            )
        )
        if not any(
            (
                relays,
                settings,
                selectors,
                modules,
                outputs,
                inputs,
                resume_rotation,
                use_restored_layout and restored.input_layout,
            )
        ):
            return self
        return replace(
            self,
            retained_module_flags={**self.retained_module_flags, **modules},
            output_roles={**self.output_roles, **outputs},
            output_cursor=(
                self.output_cursor if self.output_roles else restored.output_cursor
            ),
            input_roles={**self.input_roles, **inputs},
            input_layout=(
                restored.input_layout if use_restored_layout else self.input_layout
            ),
            input_catalog_status=(
                restored.input_catalog_status
                if use_restored_layout
                else self.input_catalog_status
            ),
            input_catalog_digest=(
                restored.input_catalog_digest
                if use_restored_layout
                else self.input_catalog_digest
            ),
            input_cursor=(
                self.input_cursor if self.input_roles else restored.input_cursor
            ),
            cached_hardware=self.cached_hardware.union(
                [("output", name) for name in outputs],
                [("input", name) for name in inputs],
            ),
            inventory_cursor=(
                restored.inventory_cursor if resume_rotation else self.inventory_cursor
            ),
            inventory_pending=(
                restored.inventory_pending
                if resume_rotation
                else self.inventory_pending
            ),
            inventory_reconciled_at=(
                restored.inventory_reconciled_at
                if resume_rotation
                else self.inventory_reconciled_at
            ),
            selector_hints={**self.selector_hints, **selectors},
            selector_observation_times={
                **self.selector_observation_times,
                **{
                    name: stamp
                    for name, stamp in restored.selector_observation_times.items()
                    if name in selectors
                },
            },
            cached_selectors=self.cached_selectors.union(selectors),
            selector_plan=plan,
            selector_total=(
                len(live_layout.keys() | self.selector_hints.keys())
                if live_layout is not None
                else max(self.selector_total, restored.selector_total)
            ),
            selector_cursor=(
                self.selector_cursor
                if self.selector_hints or live_layout is not None
                else restored.selector_cursor
            ),
            retained_relays={**self.retained_relays, **relays},
            retained_settings={**self.retained_settings, **settings},
            unverified_bindings=self.unverified_bindings.union(relays, settings),
        )

    def operational_deadline(
        self, now, interval, *, lead=NO_REFRESH_LEAD, planned=None, clock=None
    ):
        """Seconds until the oldest live operational read should start."""
        uids = (
            *self.capabilities,
            *(
                uid
                for uid, cap in self.configuration.items()
                if is_operating_control(cap.setting)
                and self.property_reasons.get(cap.setting.name) != "monitoring_disabled"
            ),
        )
        remaining = interval.total_seconds()
        for uid in uids:
            stamp = self.observation_times.get(uid)
            if stamp is None:
                return 0
            anchor = (planned or {}).get(uid)
            if anchor and anchor.observation_at == stamp:
                if anchor.latched:
                    return 0
                if clock is not None:
                    remaining = min(remaining, anchor.eligible_monotonic - clock)
                    continue
            eligible = (
                anchor.eligible_at
                if anchor and anchor.observation_at == stamp
                else stamp + interval - lead
            )
            remaining = min(remaining, (eligible - now).total_seconds())
        return max(0, remaining)

    def static_deadline(self, now, interval):
        """Seconds until the oldest eligible static observation needs renewal."""
        remaining = interval.total_seconds()
        for uid, cap in self.configuration.items():
            setting = cap.setting
            if (
                is_operating_control(setting)
                or self.property_reasons.get(setting.name) == "monitoring_disabled"
            ):
                continue
            stamp = self.observation_times.get(uid)
            if stamp is None:
                return 0
            remaining = min(remaining, (stamp + interval - now).total_seconds())
        return max(0, remaining)

    def due_scope(
        self,
        now,
        interval,
        static_interval,
        *,
        lead=NO_REFRESH_LEAD,
        excluded_names=(),
        restored_static=(),
        planned=None,
        clock=None,
    ):
        """Schedule observed properties by age, reserving capacity for static reads."""

        def due(stamp, anchor, eligible):
            if stamp is None:
                return True
            if anchor and anchor.observation_at == stamp:
                return anchor.latched or (
                    clock >= anchor.eligible_monotonic
                    if clock is not None
                    else now >= anchor.eligible_at
                )
            return now >= eligible

        operational = {}
        static = {}
        for uid, capability in self.configuration.items():
            setting = capability.setting
            if setting.name in excluded_names:
                continue
            stamp = self.observation_times.get(uid)
            urgent = is_operating_control(setting)
            deadline = interval - lead if urgent else static_interval
            anchor = (planned or {}).get(uid) if urgent else None
            eligible = (
                anchor.eligible_at
                if anchor and anchor.observation_at == stamp
                else (stamp + deadline if stamp else None)
            )
            if due(stamp, anchor, eligible):
                if stamp is None:
                    age_key = float("-inf")
                elif urgent and clock is not None:
                    if anchor and anchor.observation_at == stamp:
                        age_key = (
                            anchor.observed_monotonic
                            if anchor.observed_monotonic is not None
                            else float("-inf")
                        )
                    else:
                        age = (now - stamp).total_seconds()
                        age_key = clock - age if age >= 0 else float("-inf")
                else:
                    age_key = stamp.timestamp()
                candidates = operational if urgent else static
                candidates[setting.name] = min(
                    age_key, candidates.get(setting.name, float("inf"))
                )
        # Retained static reads need renewed authority irrespective of age.
        restored = set(restored_static) - set(excluded_names)
        for uid, (capability, stamp) in (
            self.retained_settings.items() if restored else ()
        ):
            name = capability.setting.name
            if name in restored:
                age_key = stamp.timestamp() if stamp else float("-inf")
                static[name] = min(age_key, static.get(name, float("inf")))
        # Select the oldest distinct operating names first. An overdue
        # backlog must not grow the routine refresh without bound.
        names = set(
            sorted(operational, key=lambda name: (operational[name], name))[
                :OPERATING_NAMES_PER_REFRESH
            ]
        )
        # Serve exact recovery debt within P3 before routine static rotation.
        # Both remain in the same bounded cohort and use the same physical grant.
        static_names = frozenset(
            sorted(static, key=lambda name: (name not in restored, static[name], name))[
                :ROUTINE_NAMES_PER_GRANT
            ]
        )
        relay_members = frozenset(
            uid
            for uid in self.capabilities
            if due(
                (stamp := self.observation_times.get(uid)),
                (planned or {}).get(uid),
                stamp + interval - lead if stamp is not None else None,
            )
        )
        return RefreshScope(
            names=frozenset(names) | static_names,
            relays=bool(relay_members),
            relay_members=relay_members,
            static_names=static_names,
        )

    def invalidate_configuration(self, names, *, inactive=()):
        """Withdraw affected observations; positive disproof also revokes binding."""
        return replace(
            self,
            configuration={
                uid: cap
                for uid, cap in self.configuration.items()
                if cap.setting.name not in names
            },
            property_reasons={
                **self.property_reasons,
                **dict.fromkeys(inactive, "inactive"),
            },
        ).reconcile(self)

    def after_rejected_configuration(self, capability, *, inactive):
        """Reconcile a released, non-mutating rejection at the semantic owner."""
        setting = capability.setting
        dependents, _, owners = self.affected_configuration(setting.name)
        names = dependents | set(setting.expected)
        disproved = set()
        if inactive:
            disproved.add(setting.name)
            if setting.weekly_slot is not None:
                # A packed program's allocation and active ownership are
                # shared by all its known days.
                disproved.update(
                    cap.setting.name
                    for cap in self.known_settings.values()
                    if cap.setting.weekly_slot == setting.weekly_slot
                )
                owners.update(capability.owners)
        names.update(disproved)
        return self.invalidate_configuration(names, inactive=disproved), names, owners

    def invalidate_relay(self, unique_id, dependents):
        """Withdraw only the uncertain relay and its dependent settings."""
        return replace(
            self,
            configuration={
                uid: cap
                for uid, cap in self.configuration.items()
                if cap.setting.name not in dependents
            },
            capabilities={
                uid: cap for uid, cap in self.capabilities.items() if uid != unique_id
            },
            incomplete=True,
        ).reconcile(self)

    def _inactive_relay_dependents(self, capability, dependents):
        """Disprove only typed dependencies covered by the exact live readback."""
        if not dependents or not self.profile:
            return set()
        observed = {
            capability.name: (capability.index, capability.value),
            capability.group.parameter(capability.number, "ODrehzahl"): (
                capability.index - 4,
                int(capability.speed_control),
            ),
        }
        variants = {}
        for setting in (
            *self.profile.settings_for(self.changeset),
            *(cap.setting for cap in self.known_settings.values()),
        ):
            if setting.name in dependents:
                variants.setdefault(setting.name, []).append(setting)
        return {
            name
            for name, candidates in variants.items()
            if all(
                setting.inactive(
                    {
                        key: value
                        for key, (index, value) in observed.items()
                        if setting.expected.get(key) == index
                    }
                )
                for setting in candidates
            )
        }

    def after_action(self, capability, dependents):
        """Publish verified readback and retain invalidated observations."""
        uid = capability.unique_id
        configuration = {
            key: cap
            for key, cap in self.configuration.items()
            if cap.setting.name not in dependents
        }
        capabilities = self.capabilities
        selector_hints = self.selector_hints
        selector_times = self.selector_observation_times
        cached_selectors = self.cached_selectors
        inactive = set()
        if isinstance(capability, ConfigurationCapability):
            configuration[uid] = capability
            name = capability.setting.name
            if name in selector_hints and type(capability.raw) is int:
                selector_hints = {
                    **selector_hints,
                    name: ParameterObservation(
                        capability.setting.index, capability.raw, "read"
                    ),
                }
                selector_times = {**selector_times, name: datetime.now(UTC)}
                cached_selectors = cached_selectors - {name}
        else:
            capabilities = {**capabilities, uid: capability}
            inactive = self._inactive_relay_dependents(capability, dependents)
        return replace(
            self,
            capabilities=capabilities,
            configuration=configuration,
            selector_hints=selector_hints,
            selector_observation_times=selector_times,
            cached_selectors=cached_selectors,
            retry_counts={
                name: count
                for name, count in self.retry_counts.items()
                if name not in dependents
                and (
                    not isinstance(capability, ConfigurationCapability)
                    or name != capability.setting.name
                )
            },
            property_reasons={
                **{
                    name: reason
                    for name, reason in self.property_reasons.items()
                    if name not in dependents
                },
                **dict.fromkeys(inactive, "inactive"),
            },
        ).reconcile(self, verified_uid=uid)

    def last_observation(self, uid):
        """Return historical evidence; this is never a live capability gate."""
        for live, retained in (
            (self.capabilities, self.retained_relays),
            (self.configuration, self.retained_settings),
        ):
            if uid in live:
                return live[uid], self.observation_times.get(uid)
            if uid in retained:
                return retained[uid]
        return None, None

    def source_attributes(self, uid, *, available):
        """Project existing observations without renewing timestamps or authority."""
        known, stamp = self.last_observation(uid)
        mapping = None
        property_identity = None
        if known is not None:
            setting = getattr(known, "setting", known)
            if isinstance(known, RelayCapability):
                property_identity = (
                    f"{known.device.native_key}/relay/{known.number}/manual_mode"
                )
            else:
                kind, native_id = setting.object_key(known.controller.address)
                owner = known.device if kind == "device" else known.controller
                property_identity = (
                    f"{owner.native_key}/{kind}/{native_id}/{setting.name}"
                )
            mapping = (
                f"{known.controller.address:04X}/{known.changeset & 0xFFFFFFFF:08X}/"
                f"{setting.name}/{setting.index}"
            )
        retry = {}
        if isinstance(known, ConfigurationCapability):
            name = known.setting.name
            count = self.retry_counts.get(name, 0)
            retry = {
                "retry_count": count,
                "discovery_status": (
                    "suspended"
                    if self.discovery_suspended(name)
                    or self.property_reasons.get(name) == "inactive"
                    else "retry"
                    if count
                    else "active"
                ),
            }
        return {
            **retry,
            "source": "vbus",
            "source_mapping": mapping,
            "property_identity": property_identity,
            "observed_at": stamp.isoformat() if stamp else None,
            "captured_at": None,
            "freshness": (
                "unknown"
                if available
                else "stale_last_known"
                if stamp
                else "unavailable"
            ),
        }

    def reconcile(self, previous, *, verified_uid=None):
        """Retain missing observations separately from live write capabilities."""
        if (
            previous is None
            or self.controller != previous.controller
            or self.changeset != previous.changeset
        ):
            return self

        def retain(old, historical, current):
            return {
                **{uid: item for uid, item in historical.items() if uid not in current},
                **{
                    uid: (
                        cap,
                        previous.observation_times.get(uid),
                    )
                    for uid, cap in old.items()
                    if uid not in current
                },
            }

        live = self.capabilities.keys() | self.configuration.keys()
        # A later inconclusive read cannot reinstate a positively withdrawn
        # binding. Only the exact property's next live verification can.
        missing = (
            previous.capabilities.keys()
            | previous.configuration.keys()
            | previous.retained_relays.keys()
            | previous.retained_settings.keys()
        ) - live
        withdrawn = set()
        # A progressive grant usually keeps most capabilities live. Resolve
        # only missing IDs, instead of merging every live and retained
        # capability into temporary dictionaries on every publication.
        for uid in missing:
            cap = (
                previous.configuration.get(uid)
                or previous.retained_settings.get(uid, (None, None))[0]
                or previous.capabilities.get(uid)
                or previous.retained_relays[uid][0]
            )
            if self._binding_disproved(cap) or previous._binding_disproved(cap):
                withdrawn.add(uid)
        if verified_uid is None:
            times = {uid: self.observation_times.get(uid) for uid in live}
        else:
            times = {uid: previous.observation_times.get(uid) for uid in live}
            if verified_uid in times:
                times[verified_uid] = datetime.now(UTC)
        unverified = self.unverified_bindings | previous.unverified_bindings | withdrawn
        verified = {
            uid
            for uid in live & unverified
            if uid == verified_uid
            or (
                (stamp := times.get(uid)) is not None
                and (
                    (prior := previous.last_observation(uid)[1]) is None
                    or stamp > prior
                )
            )
        }
        return replace(
            self,
            retained_module_flags={
                slot: row
                for slot, row in {
                    **{
                        slot: row
                        for slot, row in self.retained_module_flags.items()
                        if slot not in previous.module_flags
                    },
                    **previous.module_observations(),
                }.items()
                if slot not in self.module_flags
            },
            retained_relays=retain(
                previous.capabilities, previous.retained_relays, self.capabilities
            ),
            retained_settings=retain(
                previous.configuration, previous.retained_settings, self.configuration
            ),
            observation_times=times,
            unverified_bindings=unverified.difference(verified),
        )


SELECTORS_PER_REFRESH = 4
INITIAL_SELECTORS_PER_REFRESH = 16
SETTINGS_PER_GRANT = 32
OPERATING_NAMES_PER_REFRESH = 8
ROUTINE_NAMES_PER_GRANT = 12
FAILED_OBJECTS_PER_REFRESH = 1


HARDWARE_ROLES_PER_REFRESH = 6


def read_hardware_registry(
    session,
    profile,
    changeset,
    catalog,
    previous=None,
    *,
    pending_only=False,
    refresh_after=None,
):
    """One bounded read-only hardware turn in the existing discovery grant."""
    if refresh_after is None and previous is not None:
        refresh_after = previous.hardware_refresh_after
    result = {
        "hardware_refresh_after": refresh_after,
        "output_roles": {},
        "output_cursor": 0,
        "input_layout": {},
        "input_roles": {},
        "input_cursor": 0,
        "input_catalog_status": "not_confirmed",
        "cached_hardware": frozenset(),
        "input_catalog_digest": None,
    }
    if changeset != profile.configuration_changeset:
        return result
    if previous is not None:
        result.update(
            output_roles=dict(previous.output_roles),
            output_cursor=previous.output_cursor,
            input_layout=previous.input_layout,
            input_roles=dict(previous.input_roles),
            input_cursor=previous.input_cursor,
            input_catalog_status=previous.input_catalog_status,
            cached_hardware=previous.cached_hardware,
            input_catalog_digest=previous.input_catalog_digest,
        )
    if session is None or session.post_write_recovery:
        return result
    if profile.native_input_registry is not None:
        if catalog is None:
            result["input_catalog_status"] = "catalog_unavailable"
        elif not isinstance(catalog, Catalog) or not catalog.matches(
            profile.address, changeset
        ):
            result["input_catalog_status"] = "catalog_incompatible"
        else:
            if (
                result["input_catalog_status"] != "catalog_verified"
                or result["input_catalog_digest"] != catalog.digest
            ):
                layout = dict(profile.input_layout_for(catalog))
                result["input_roles"] = {
                    name: evidence
                    for name, evidence in result["input_roles"].items()
                    if result["input_catalog_digest"] in (None, catalog.digest)
                    and name in layout
                    and layout[name] == result["input_layout"].get(name)
                }
                result["cached_hardware"] = frozenset(
                    (kind, name)
                    for kind, name in result["cached_hardware"]
                    if kind != "input" or name in result["input_roles"]
                )
                result["input_layout"] = layout
                result["input_cursor"] = 0
            result["input_catalog_status"] = "catalog_verified"
            result["input_catalog_digest"] = catalog.digest
    if result["input_catalog_status"] != "catalog_verified":
        # Without the exact catalogue these are historical values, not
        # current input role evidence. Keep their timestamps for recovery.
        result["cached_hardware"] = result["cached_hardware"].union(
            ("input", name) for name in result["input_roles"]
        )
    inputs = (
        {
            name: row[1]
            for name, row in result["input_layout"].items()
            if row[4] is not None
        }
        if result["input_catalog_status"] == "catalog_verified"
        else {}
    )
    outputs = profile.native_output_registry() if profile.native_output_registry else {}

    pending_inputs = inputs.keys() - result["input_roles"].keys()
    pending_outputs = outputs.keys() - result["output_roles"].keys()
    if not pending_inputs and not pending_outputs:
        # Renew retained evidence before revisiting already-current rows.
        # Ordinary periodic reconciliation continues after that cohort.
        pending_inputs = {
            name for name in inputs if ("input", name) in result["cached_hardware"]
        }
        pending_outputs = {
            name for name in outputs if ("output", name) in result["cached_hardware"]
        }
        if not pending_inputs and not pending_outputs:
            if refresh_after is not None:
                pending_inputs = hardware_roles_due(
                    inputs, result["input_roles"], (), "input", refresh_after
                )
                pending_outputs = hardware_roles_due(
                    outputs, result["output_roles"], (), "output", refresh_after
                )
            elif not pending_only:
                pending_inputs, pending_outputs = inputs.keys(), outputs.keys()
            if not pending_inputs and not pending_outputs:
                return result

    def turn(keys, cursor, count, pending):
        keys = tuple(keys)
        if not keys:
            return (), 0
        cursor %= len(keys)
        ordered = keys[cursor:] + keys[:cursor]
        selected = tuple(key for key in ordered if key in pending)[:count]
        if selected:
            cursor = (keys.index(selected[-1]) + 1) % len(keys)
        return selected, cursor

    # Finish the first observation of each registry before renewing evidence.
    # Share the existing total budget when either registry has less work.
    input_count = max(
        HARDWARE_ROLES_PER_REFRESH // 2,
        HARDWARE_ROLES_PER_REFRESH - len(pending_outputs),
    )
    selected_inputs, result["input_cursor"] = turn(
        inputs, result["input_cursor"], input_count, pending_inputs
    )
    selected_outputs, result["output_cursor"] = turn(
        outputs,
        result["output_cursor"],
        HARDWARE_ROLES_PER_REFRESH - len(selected_inputs),
        pending_outputs,
    )
    expected = {
        **{outputs[slot][0]: outputs[slot][1] for slot in selected_outputs},
        **{name: inputs[name] for name in selected_inputs},
    }
    if not expected:
        return result
    observations = _read_operational_observations(
        session, profile, changeset, expected, catalog, runtime_names=expected
    )
    stamp = datetime.now(UTC)

    def checked(name, index, lower, upper):
        row = observations.get(name, ParameterObservation(None, None, "not_resolved"))
        if row.status == "read":
            if row.index != index:
                row = ParameterObservation(row.index, None, "layout_mismatch")
            elif type(row.value) is not int or not lower <= row.value <= upper:
                row = ParameterObservation(index, None, "invalid_value")
        return row, stamp

    for slot in selected_outputs:
        name, index, _, _ = outputs[slot]
        result["output_roles"][slot] = checked(name, index, 0, 0xFFFF)
    previous_input_roles = dict(result["input_roles"])
    previously_cached = result["cached_hardware"]
    for name in selected_inputs:
        lower, upper = (0, 1) if name.endswith("_Moeglich") else (-(2**31), 2**31 - 1)
        result["input_roles"][name] = checked(name, inputs[name], lower, upper)
    result["cached_hardware"] = result["cached_hardware"].difference(
        [("input", name) for name in selected_inputs],
        [("output", slot) for slot in selected_outputs],
    )
    # A new or changed type observation cannot make an earlier State word
    # current. Renew it through the same bounded hardware turn.
    for name in selected_inputs:
        if not name.startswith("Sensor_") or not name.endswith("_Type"):
            continue
        state = (
            name.replace("Sensor_", "SensorSchalter_", 1).removesuffix("_Type")
            + "_Wert"
        )
        if (
            state not in inputs
            or state in selected_inputs
            or state not in result["input_roles"]
        ):
            continue
        old, _ = previous_input_roles.get(name, (None, None))
        current, _ = result["input_roles"][name]
        if old != current or ("input", name) in previously_cached:
            result["cached_hardware"] = result["cached_hardware"].union(
                {("input", state)}
            )
    return result


def native_reference_sources(
    observations, snapshot, catalog, semantic_sources, *, functions=None
):
    """Link only exact admitted native references to unique readable sources."""
    profile = snapshot.profile if snapshot else None
    controller = snapshot.controller if snapshot else None
    if (
        profile is None
        or controller is None
        or catalog is None
        or not catalog.matches(controller.address, snapshot.changeset)
    ):
        return {}
    # A profile owns native input types, namespaces and physical route
    # semantics. Only the exact compatible input layout is eligible.
    observations = tuple(observations)
    input_layout_verified = (
        snapshot.input_catalog_status == "catalog_verified"
        and snapshot.input_catalog_digest == catalog.digest
    )
    sensor_sources = (
        profile.native_sensor_sources(
            (
                (name, number)
                for kind, name, number in observations
                if kind == "sensor_reference" and type(number) is int
            ),
            catalog,
            snapshot.input_layout if input_layout_verified else {},
            lambda expected: snapshot.native_condition_values(catalog, expected),
        )
        if profile.native_sensor_sources
        else {}
    )
    addresses = {group.key: group.address for group in profile.groups}
    outputs = profile.native_output_registry() if profile.native_output_registry else {}
    outputs_by_parameter = None
    result = {}
    for kind, name, number in observations:
        if type(number) is not int:
            continue
        record = {}
        if kind == "sensor_reference":
            if not profile.native_sensor_reference:
                continue
            slot = profile.native_sensor_reference(number)
            if slot is None:
                continue
            slot, physical, measurement = sensor_sources.get(
                (name, number), (slot, None, None)
            )
            record["source_slot"] = slot
            identity = None
            if input_layout_verified and physical is not None:
                group, port = physical
                if group in addresses:
                    record["source_port"] = port
                    if measurement is not None:
                        identity = (
                            f"{controller.key_for_address(addresses[group])}/"
                            f"{port}/{measurement}"
                        )
        elif kind == "function_reference":
            if functions is None:
                functions = snapshot.native_functions(catalog)
            slots = snapshot.native_function_targets(
                catalog, name, number, functions=functions
            )
            if not slots:
                continue
            record["source_slots"] = list(slots)
            identity = None
        elif kind.startswith(("relay_", "analog_")) or kind == "output_reference":
            native = (
                ActorReferences.decode_reference(
                    number, definition=catalog.by_name.get(name)
                )
                if kind == "output_reference"
                else (kind.split("_", 1)[0], number)
            )
            if native is None:
                continue
            expected = ActorReferences.output_layout(native)
            if outputs_by_parameter is None:
                outputs_by_parameter = {}
                for slot, output in outputs.items():
                    key = (output[0], output[1])
                    outputs_by_parameter.setdefault(key, []).append((slot, output))
            matches = [
                match
                for name_index in expected.items()
                for match in outputs_by_parameter.get(name_index, ())
            ]
            if len(matches) != 1:
                continue
            slot, output = matches[0]
            record["source_slot"] = slot
            identity = None
            if output[2] in addresses and output[3]:
                record["source_port"] = output[3]
                measurement = "signal" if native[0] == "analog" else "actual_speed"
                identity = (
                    f"{controller.key_for_address(addresses[output[2]])}/"
                    f"{output[3]}/{measurement}"
                )
        else:
            continue
        sources = semantic_sources.get(identity, set()) if identity else set()
        if len(sources) == 1:
            record["source_object"], record["source_entity"] = next(iter(sources))
        result[(kind, name, number)] = record
    return result


def selector_layout(profile, contracts, catalog=None):
    """Reuse the static base of the exact bound profile; return a fresh layout."""
    if isinstance(catalog, Catalog) and catalog.matches(
        profile.address, profile.configuration_changeset
    ):
        layout = catalog.bound_selector_layout(profile, contracts)
        if layout is not None:
            return list(layout)
    return _build_selector_layout(profile, contracts, catalog)


def _build_selector_layout(profile, contracts, catalog):
    """Build the existing exact order, including explicitly supplied subsets."""
    selectors = sorted(
        {
            (setting.installed_by.name, setting.installed_by.index)
            for setting in contracts
            if setting.installed_by and setting.weekly_slot is None
        },
        key=lambda item: item[1],
    )
    if any(setting.weekly_slot is not None for setting in contracts):
        selectors.extend(
            sorted(
                {(owner.name, owner.index) for owner in profile.weekly_owners}
                - set(selectors),
                key=lambda item: item[1],
            )
        )
    if isinstance(catalog, Catalog) and catalog.matches(
        profile.address, profile.configuration_changeset
    ):
        # Keep the existing bootstrap order and bounded rotation. Extend it
        # only with exact catalogue metadata; never require a writable entity.
        known = set(selectors)
        for role in ("type", "number", "activity"):
            for fields in catalog.function_inventory_fields.values():
                definition = fields.get(role)
                if definition is not None:
                    pair = (definition.name, definition.index)
                    if pair not in known:
                        selectors.append(pair)
                        known.add(pair)
        if profile.additional_function_inventory:

            def collect(definition):
                pair = (definition.name, definition.index)
                if pair not in known:
                    selectors.append(pair)
                    known.add(pair)

            profile.additional_function_inventory(catalog, collect)
    return selectors


def selector_observed_value(hints, definition):
    """An exact positive scalar observation, not an admission or write check."""
    if definition is None:
        return None
    row = hints.get(definition.name)
    if (
        row is not None
        and row.status == "read"
        and row.index == definition.index
        and type(row.value) is int
    ):
        return row.value
    return None


def function_selection_type_matches(catalog, root, setting, type_value):
    """Match profile-derived masks to the exact selected native Type contract."""
    selector = catalog.function_inventory_fields.get(root, {}).get("type")
    dependency = setting.installed_by if setting else None
    return bool(
        selector is not None
        and dependency is not None
        and dependency.name == selector.name
        and dependency.index == selector.index
        and dependency.matches({selector.name: type_value})
    )


def native_function_identities(catalog, profile, observed):
    """Resolve native identity and alias once, from caller-qualified evidence.

    Live projection excludes cached observations; bounded read planning may
    use historical hints to decide what to verify. Neither grants write access.
    """
    functions = {}
    identities = {}
    aliases = {}
    for name, (slot, family, selector) in catalog.function_selectors.items():
        fields = catalog.function_inventory_fields[name]
        raw_type = observed(fields.get("type"))
        kind = ordinal_options(selector).get(raw_type)
        status = (
            "unknown" if kind is None else "unused" if kind == "Frei" else "configured"
        )
        number = observed(fields.get("number")) if status == "configured" else None
        if number is not None and not 1 <= number <= 127:
            number = None
        function = {
            "slot": slot,
            "family": family,
            "type": kind,
            "type_index": selector.index,
            "type_value": raw_type if kind is not None else None,
            "status": status,
            "number": number,
        }
        functions[name] = function
        if status != "configured":
            continue
        if family == "arrangement" and number is not None:
            identities.setdefault((kind, number), []).append(function)
        if profile and profile.native_function_alias:
            alias = profile.native_function_alias(family, kind, number)
            if alias is not None:
                aliases.setdefault(alias, []).append(function)
    # Native arrangement numbers are unique within a function type, and
    # dedicated aliases cannot be claimed by two registration slots.
    for matches in identities.values():
        if len(matches) > 1:
            for function in matches:
                function["identity_conflict"] = True
    for alias, matches in aliases.items():
        if len(matches) == 1:
            matches[0]["native_alias"] = alias
        else:
            for function in matches:
                function["identity_conflict"] = True
    return functions


def native_actor_physical_contracts(profile, name, index):
    """Reuse existing exact actor/physical ordinal dependencies for discovery."""
    return set(profile._actor_physical_contracts.get((name, index), ()))


def native_hardware_preference_layout(profile, catalog, groups=None):
    """Reuse exact native I/O registry ports for physical preference ownership."""
    if (
        profile is None
        or not isinstance(catalog, Catalog)
        or not catalog.matches(profile.address, profile.configuration_changeset)
    ):
        return {}
    layout = catalog.bound_profile(profile, profile._bind_catalog).hardware_preferences
    if groups is None:
        return layout
    groups = set(groups)
    return {group: fields for group, fields in layout.items() if group in groups}


def _native_hardware_preference_layout(profile, catalog):
    """Compile the physical preference layout once for the exact profile."""
    groups = {group.key for group in profile.groups}
    inputs = (
        profile.input_layout_for(catalog)
        if profile.native_input_registry and catalog.input_preference_fields
        else {}
    )
    targets = {}
    for slot, _, physical, _, _ in inputs.values():
        if physical is None:
            continue
        group, port = physical
        native = slot.rsplit("/", 1)[-1]
        owner = "Regler" if group == "controller" else "Modul" + group[1:]
        targets.setdefault((owner, native), set()).add((group, port))
    result = {}
    for root, fields in catalog.input_preference_fields.items():
        matches = targets.get(root, ())
        if len(matches) == 1:
            group, port = next(iter(matches))
            if group not in groups:
                continue
        elif not matches and "controller" in groups:
            # Keep unmapped native configuration under the controller's
            # technical RPT evidence, not an invented physical input.
            # A mapped but currently absent module never falls back here.
            type_role = inputs.get(f"Sensor_{root[0]}_{root[1]}_Type")
            if type_role is None or type_role[2] is not None or type_role[4] is None:
                continue
            group, port = "controller", None
        else:
            continue
        for name, definition in fields.items():
            role = inputs.get(name)
            registry_read = (
                role is not None
                and role[1] == definition.index
                and role[2] == (None if port is None else (group, port))
                and role[4] is not None
            )
            if (
                port is None
                and not registry_read
                and (
                    not profile.native_installation_preference_conditions
                    or profile.installation_read_conditions(catalog, definition) is None
                )
            ):
                continue
            result.setdefault(group, {})[name] = (definition, port, registry_read)

    if not profile.native_output_registry:
        return result

    # The existing output registry distinguishes physical ports from native
    # virtual/unmapped slots. Anchor each preference structure to its exact
    # role word; menu membership alone cannot establish a physical owner.
    roots = {}
    for name, index, group, port in profile.native_output_registry().values():
        if group not in groups or port is None or not name.endswith("_AktorFunktion"):
            continue
        role = catalog.by_name.get(name)
        if role is None or role.index != index or name not in catalog.exact_index_names:
            continue
        root = name.removesuffix("_AktorFunktion")
        roots.setdefault(root, set()).add((group, port, name))

    # Relay modes and speed-control flags are already read by the native
    # relay owner; the hardware registry already owns AktorFunktion.
    relay_fields = {
        name
        for group in profile.groups
        if group.key in groups
        for name in _relay_parameters(group, range(1, len(group.indices) + 1))
    }
    for root, matches in roots.items():
        if len(matches) != 1:
            continue
        group, port, role_name = next(iter(matches))
        for name, definition in catalog.structured_preference_fields.get(
            root, {}
        ).items():
            if name == role_name or name in relay_fields:
                continue
            if name not in catalog.menu_preference_fields and (
                not profile.native_installation_preference_conditions
                or profile.installation_read_conditions(catalog, definition) is None
            ):
                continue
            result.setdefault(group, {})[name] = (definition, port, False)
    return result


def native_weekly_read_layout(catalog, slot):
    """Reuse the profile's allocated day indices, not just a Blob name."""
    if not isinstance(catalog, Catalog) or type(slot) is not int or not 1 <= slot <= 50:
        return {}
    flags, days = WeeklyProgram.layout(slot)
    return {
        name: index
        for name, index in days.items()
        if catalog.packed_weekly_fields.get(name) == flags
        and catalog.by_name[name].index == index
        and all(
            catalog.by_name[field].metadata.get("rpt_storage") == "preferences"
            for field in (name, *flags)
        )
    }


def controller_reference_contracts(profile, catalog):
    """Reuse exact profile predicates for controller-owned RPT relationships."""
    if not profile or not profile.native_reference_conditions:
        return {}
    if isinstance(catalog, Catalog) and catalog.matches(
        profile.address, profile.configuration_changeset
    ):
        return catalog.bound_profile(
            profile, profile._bind_catalog
        ).controller_references
    return profile._controller_reference_contracts(catalog)


@dataclass(frozen=True)
class SelectorReadPlan:
    """Derived read demand for the exact unchanged structure; no live authority."""

    structural: tuple
    selectors: tuple
    references: tuple
    inputs: tuple
    catalog: Catalog | None
    profile: ControllerProfile | None
    base: tuple
    observed_settings: frozenset
    hardware_groups: frozenset | None
    include_preferences: bool
    structural_inputs: tuple = ()

    def same_inventory_structure(self, other, current, previous):
        """Defer only unchanged structure and timestamp-only read-only renewal."""

        def same_roles(left, right):
            # A new or withdrawn observation, different value/status/index,
            # or first dated confirmation changes actual structural evidence.
            # An equal row with a newer timestamp is still published at the
            # final boundary; operational listeners are not deferred here.
            if left is right or left == right:
                return True
            return left.keys() == right.keys() and all(
                row == right[name][0] and (stamp is None) == (right[name][1] is None)
                for name, (row, stamp) in left.items()
            )

        if (
            not isinstance(other, SelectorReadPlan)
            or self.catalog is None
            or self.catalog is not other.catalog
            or self.profile is not other.profile
            or self.structural != other.structural
            or self.structural_inputs != other.structural_inputs
            or not same_roles(current.input_roles, previous.input_roles)
            or not same_roles(current.output_roles, previous.output_roles)
        ):
            return False
        current_times = current.selector_observation_times
        previous_times = previous.selector_observation_times
        if (
            current.selector_hints is previous.selector_hints
            and current.cached_selectors == previous.cached_selectors
            and current_times is previous_times
        ):
            return True
        return all(
            current.selector_hints.get(name) == previous.selector_hints.get(name)
            and (name in current.cached_selectors)
            == (name in previous.cached_selectors)
            # A first dated confirmation is new relationship evidence even
            # when the actual selector word did not change.
            and (current_times.get(name) is None) == (previous_times.get(name) is None)
            for name in self.structural_observation_names
        )

    @cached_property
    def structural_observation_names(self):
        return frozenset(name for name, _ in self.structural + self.structural_inputs)

    @property
    def structural_selector_layout(self):
        """Exact selector-owned inputs that determine the current read plan."""
        names = self.structural_observation_names
        return tuple((name, index) for name, index in self.selectors if name in names)

    def matches(self, hints):
        return all(hints.get(name) == row for name, row in self.inputs)

    def reusable_for(
        self, base, catalog, profile, hints, observed_settings, hardware_groups
    ):
        return (
            self.include_preferences
            and self.catalog is catalog
            and self.profile is profile
            and self.base == tuple(base)
            and self.observed_settings == frozenset(observed_settings)
            and self.hardware_groups
            == (None if hardware_groups is None else frozenset(hardware_groups))
            and self.matches(hints)
        )


def reference_selector_layout(
    selectors,
    catalog,
    hints,
    *,
    profile=None,
    include_preferences=True,
    observed_settings=(),
    hardware_groups=None,
):
    """Expose the existing ordered layout to checkpoint and read consumers."""
    return list(
        selector_read_plan(
            selectors,
            catalog,
            hints,
            profile=profile,
            include_preferences=include_preferences,
            observed_settings=observed_settings,
            hardware_groups=hardware_groups,
        ).selectors
    )


def selector_read_plan(
    selectors,
    catalog,
    hints,
    *,
    profile=None,
    include_preferences=True,
    observed_settings=(),
    hardware_groups=None,
):
    """Extend the existing bounded turn only for positively typed slots."""
    base = dict(selectors)
    context = (
        catalog,
        profile,
        tuple(base.items()),
        frozenset(observed_settings),
        None if hardware_groups is None else frozenset(hardware_groups),
        include_preferences,
    )
    observed_settings, hardware_groups = context[3:5]
    if not isinstance(catalog, Catalog):
        layout = tuple(base.items())
        return SelectorReadPlan(layout, layout, (), (), *context)
    result = {}
    inputs = {}
    # The exact analog actor role words are owned by the bounded native
    # hardware registry. Typed guards consume its dated observations for
    # planning and verify the actual role again inside their property grant.
    registry = (
        profile.native_output_registry()
        if profile and profile.native_output_registry
        else {}
    )
    owned_analog = {
        name
        for slot, (name, index, _, _) in registry.items()
        if slot.startswith("analog/")
        and name in catalog.zero_hash_names
        and name in catalog.exact_index_names
        and catalog.by_name[name].index == index
    }

    def observed(definition):
        if definition is not None:
            inputs[definition.name] = hints.get(definition.name)
        return selector_observed_value(hints, definition)

    def with_base():
        layout = {
            name: index for name, index in base.items() if name not in owned_analog
        }
        for name, index in result.items():
            if name not in owned_analog:
                layout.setdefault(name, index)
        return tuple(layout.items())

    roots = {}
    native_types = {}
    additional = {}
    identities = native_function_identities(catalog, profile, observed)
    for slot, function in identities.items():
        if function["status"] != "configured":
            continue
        roots[slot] = function["type"]
        native_types[slot] = function["type_value"]
        if (alias := function.get("native_alias")) is not None:
            roots[alias] = None
            if activity := catalog.function_activity_field(alias):
                result.setdefault(activity.name, activity.index)
    if profile and profile.additional_function_inventory:
        additional = profile.additional_function_inventory(catalog, observed)
        roots.update(
            {
                slot: None
                for slot, function in additional.items()
                if function["status"] == "configured"
            }
        )
        native_types.update(
            {
                slot: function.get("type_value")
                for slot, function in additional.items()
                if function["status"] == "configured"
            }
        )

    def include_exact(expected):
        for name, index in expected.items():
            definition = catalog.by_name.get(name)
            if (
                definition is not None
                and definition.index == index
                and name in catalog.exact_index_names
                and index not in catalog.sensitive_indices
            ):
                result.setdefault(name, index)

    solar = catalog.by_name.get("Solar_SystemId")
    solar_system = (
        observed(solar)
        if solar is not None
        and solar.index == 3416
        and solar.name in catalog.exact_index_names
        else None
    )
    if solar is not None and solar.index == 3416:
        include_exact({solar.name: solar.index})
    controller_refs = {
        root: fields
        for root, fields in controller_reference_contracts(profile, catalog).items()
        if not root.startswith("Solar_")
        or type(solar_system) is int
        and solar_system != 0
    }
    owners = {owner.name: owner for owner in profile.weekly_owners} if profile else {}
    if profile:
        for variants in profile.function_selection_contracts.values():
            for root, setting, selection in variants:
                if root not in roots and root not in controller_refs:
                    continue
                conditions = (
                    profile.reference_read_conditions(
                        root, native_types.get(root), selection.name, catalog=catalog
                    )
                    if profile.native_reference_conditions
                    and isinstance(selection, (FunctionSelection, SolarSelection))
                    else None
                )
                if setting is None or isinstance(selection, SolarSelection):
                    if conditions is not None:
                        include_exact(
                            selection.selection_layout(require_assignments=False)
                        )
                        for dep in conditions:
                            include_exact(
                                dep.expected
                                if isinstance(dep, (AnyDependencies, PeerComparison))
                                else {dep.name: dep.index}
                            )
                    # No duplicate editor or other-type read mandate.
                    continue
                if not function_selection_type_matches(
                    catalog, root, setting, native_types.get(root)
                ):
                    continue
                include_exact(
                    {setting.name: setting.index, selection.name: selection.index}
                )
                if conditions is not None:
                    include_exact(selection.selection_layout(require_assignments=False))
                    for dep in conditions:
                        include_exact(
                            dep.expected
                            if isinstance(dep, (AnyDependencies, PeerComparison))
                            else {dep.name: dep.index}
                        )
                    continue
                raw = observed(catalog.by_name.get(setting.name))
                layout = setting.reference_observation_layout(raw)
                if selection.name in layout:
                    include_exact(layout)
    for root in sorted(roots.keys() | controller_refs.keys()):
        fields = {
            **catalog.applicable_function_references(root, roots.get(root)),
            **{
                name: (kind, definition)
                for name, (kind, definition, _) in controller_refs.get(root, {}).items()
            },
        }
        for name, (kind, definition) in fields.items():
            result.setdefault(name, definition.index)
            if (
                kind
                in (
                    "sensor_reference",
                    "output_reference",
                    "actor_reference",
                    "weekly_reference",
                )
                and profile
                and profile.native_reference_conditions
            ):
                conditions = profile.reference_read_conditions(
                    root, native_types.get(root), name, catalog=catalog
                )
                if conditions is not None:
                    for dep in conditions:
                        include_exact(
                            dep.expected
                            if isinstance(dep, (AnyDependencies, PeerComparison))
                            else {dep.name: dep.index}
                        )
            number = observed(definition)
            if kind == "actor_reference" and ActorReferences.actor_layout(number):
                reference = ActorReferences(name, definition.index, ())
                include_exact({**reference.expected, **reference.actor_layout(number)})
                if profile:
                    for _, field, index in sorted(
                        native_actor_physical_contracts(profile, name, definition.index)
                    ):
                        include_exact({field: index})
            elif kind == "weekly_reference" and name in owners and number:
                include_exact(owners[name].expected)
    references = tuple(
        (name, index) for name, index in result.items() if name not in owned_analog
    )
    structural = with_base()
    structural_inputs = tuple(inputs.items())
    if include_preferences:
        for slot, function in {**identities, **additional}.items():
            if (
                function["status"] == "configured"
                and function.get("number") is not None
                and not function.get("identity_conflict")
            ):
                for definition in (
                    bx_plus_function_status_definition(catalog, slot),
                    bx_plus_heating_reason_definition(catalog, slot),
                ):
                    if definition is not None:
                        include_exact({definition.name: definition.index})
        include_exact(
            {
                name: row.index
                for name, (row, _) in {
                    **bx_plus_sd_status_definitions(catalog),
                    **bx_plus_message_definitions(catalog),
                }.items()
            }
        )
        # Use the same verified bounded read turn, after structural references.
        # Typed properties have their own existing live configuration read path.
        observed_settings = set(observed_settings)
        solar = catalog.by_name.get("Solar_SystemId")
        candidates = dict(
            catalog.controller_preference_candidates(
                observed(solar)
                if solar is not None
                and solar.index == 3416
                and solar.name in catalog.exact_index_names
                else None
            )
        )
        # Native input-registry and typed-control owners already renew these
        # exact scalar words. They are still available to read predicates.
        # Do not suppress structural references or proxy selector reads.
        owned_preferences = set(observed_settings)
        if profile:
            owned_preferences.update(
                name
                for group in profile.groups
                if hardware_groups is None or group.key in hardware_groups
                for name in _relay_parameters(group, range(1, len(group.indices) + 1))
            )
        for fields in native_hardware_preference_layout(
            profile, catalog, hardware_groups
        ).values():
            for name, (definition, _, registry_read) in fields.items():
                if registry_read:
                    owned_preferences.add(name)
                else:
                    candidates[name] = definition
        read_conditions = {}
        if profile and profile.native_installation_preference_conditions:
            for name, definition in candidates.items():
                conditions = profile.installation_read_conditions(catalog, definition)
                if conditions is not None:
                    read_conditions[name] = conditions
        for root, kind in sorted(roots.items()):
            fields = catalog.function_preference_candidates(root, kind)
            candidates.update(fields)
            if profile and profile.native_reference_conditions:
                for name in fields:
                    conditions = profile.reference_read_conditions(
                        root, native_types.get(root), name, catalog=catalog
                    )
                    if conditions is not None:
                        read_conditions[name] = conditions
        for name, definition in candidates.items():
            if name in owned_preferences:
                continue
            child_only = (
                definition.metadata.get("compound_child_read_candidate") is True
                or bx_plus_runtime_temperature(catalog, name) is not None
            )
            if not child_only:
                result.setdefault(name, definition.index)
            selector, _ = catalog.preference_variant(definition)
            if selector is not None:
                include_exact({selector.name: selector.index})
                selected = observed(selector)
                _, child = catalog.preference_variant(definition, selected)
                if child is not None:
                    include_exact({child.name: child.index})
            if name in read_conditions:
                for dep in read_conditions[name]:
                    expected = (
                        dep.expected
                        if isinstance(dep, (AnyDependencies, PeerComparison))
                        else {dep.name: dep.index}
                    )
                    include_exact(
                        {
                            field: index
                            for field, index in expected.items()
                            if field not in owned_preferences
                        }
                    )
            elif profile:
                for setting in profile.dependent_settings(
                    profile.configuration_changeset, name
                ):
                    if setting.name != name or setting.index != definition.index:
                        continue
                    # Use the same reviewed predicate layout as projection.
                    # Shared actor/selection/weekly dependencies remain within
                    # the existing bounded turn, even without an editor.
                    include_exact(
                        {
                            field: index
                            for field, index in setting.reference_observation_layout().items()
                            if field not in owned_preferences
                        }
                    )
        for function in additional.values():
            if (
                function["family"] == "weekly"
                and function["status"] == "configured"
                and function.get("initialized") is True
            ):
                for name, index in native_weekly_read_layout(
                    catalog, function["slot"]
                ).items():
                    if name not in observed_settings:
                        result.setdefault(name, index)
    return SelectorReadPlan(
        structural,
        with_base(),
        references,
        tuple(inputs.items()),
        *context,
        structural_inputs=structural_inputs,
    )


def pending_selector_batch(
    selectors, catalog, hints, cached, profile, *, references=None
):
    """Recover installed role evidence within the existing selector budget."""
    missing = {name: index for name, index in selectors if name not in hints}
    retained = {name: index for name, index in selectors if name in cached}
    eligible = {**missing, **retained}
    # A restored cohort is unfinished discovery, not ordinary renewal.
    # Use the same bounded budget as first-pass reads.
    limit = INITIAL_SELECTORS_PER_REFRESH
    preferred = {}
    if eligible and isinstance(catalog, Catalog):
        # A newly read installed type also deserves its companion reads when
        # there is no retained archive. Use the same bounded first-pass turn.
        identities = []
        free_types = set()
        for fields in catalog.function_inventory_fields.values():
            selector = fields.get("type")
            kind = (
                ordinal_options(selector).get(selector_observed_value(hints, selector))
                if selector is not None
                else None
            )
            if selector is None or kind is None:
                continue
            if kind == "Frei":
                free_types.add(selector.name)
                continue
            identities.extend(
                definition.name
                for role in ("type", "number", "activity")
                if (definition := fields.get(role)) is not None
            )
        if references is None:
            references = reference_selector_layout(
                (), catalog, hints, profile=profile, include_preferences=False
            )
        preferred.update(
            (name, eligible[name])
            for name in (*identities, *(name for name, _ in references))
            if name in eligible
        )
    if missing:
        # A partial checkpoint may have hundreds of unattempted selectors.
        # Recover positively identified functions without starving first-pass
        # discovery. Refused/unknown historical rows get the ordinary turn.
        recover = [
            (name, index)
            for name, index in preferred.items()
            if name in retained
            and name not in free_types
            and selector_observed_value(hints, catalog.by_name.get(name)) is not None
        ]
        warm_count = min(len(recover), max(limit // 2, limit - len(missing)))
        first = {name: index for name, index in preferred.items() if name in missing}
        first.update(missing)
        selected = dict(
            [*recover[:warm_count], *list(first.items())[: limit - warm_count]]
        )
        # Only after first-pass coverage and preferred history have used
        # their share may ordinary retained evidence fill unused capacity.
        # This is not additional recovery priority or a larger grant.
        for name, index in retained.items():
            if len(selected) >= limit:
                break
            selected.setdefault(name, index)
        return selected
    preferred.update(retained)
    return dict(list(preferred.items())[:limit])


def selector_read_turn(
    structural,
    selectors,
    catalog,
    hints,
    cached,
    times,
    profile,
    cursor,
    *,
    references=None,
    renew_after=None,
):
    """One bounded turn: current structure first, then static read-only values."""
    batch = pending_selector_batch(
        structural, catalog, hints, cached, profile, references=references
    )
    structural_pending = bool(batch)
    if len(batch) >= INITIAL_SELECTORS_PER_REFRESH:
        return batch, cursor
    structural_names = {name for name, _ in structural}
    preferences = [
        (name, index) for name, index in selectors if name not in structural_names
    ]
    # The structural graph is already separated above. Its preferred
    # identity/reference cohort cannot occur in this preference-only list.
    # Preserve missing-before-retained order without expanding it again.
    pending = {name: index for name, index in preferences if name not in hints}
    pending.update((name, index) for name, index in preferences if name in cached)
    if not structural_pending:
        if structural:
            cursor %= len(structural)
            # A finite renewal cohort has no first-pass preference debt once
            # pending is empty. Spend the existing word budget on unfinished
            # structure, not repeated preferences. The packed-word guard below
            # remains the physical limit for every actual grant.
            count = min(
                INITIAL_SELECTORS_PER_REFRESH
                if renew_after is not None and not pending
                else SELECTORS_PER_REFRESH,
                len(structural),
            )
            if renew_after is not None:
                # Do not repeat positively verified structure in this cycle.
                # A current refusal completes this bounded attempt, not the
                # obligation's positive evidence. Do not spend another turn
                # on it before pending independent selectors can run.
                batch = {}
                start = cursor
                for offset in range(len(structural)):
                    position = (start + offset) % len(structural)
                    name, index = structural[position]
                    stamp = times.get(name)
                    if stamp is not None and stamp >= renew_after:
                        continue
                    batch[name] = index
                    cursor = (position + 1) % len(structural)
                    if len(batch) == count:
                        break
            else:
                batch = dict(
                    structural[(cursor + index) % len(structural)]
                    for index in range(count)
                )
                cursor = (cursor + count) % len(structural)
        else:
            cursor = 0
    if pending:
        # Use spare capacity after structural first-pass or ordinary renewal.
        # Packed words and guard rechecks still fit the same physical budget.
        remaining = max(0, INITIAL_SELECTORS_PER_REFRESH - len(batch))
        batch.update(list(pending.items())[:remaining])
    elif preferences and not structural_pending:
        # Renew the oldest static values from the same observation timestamps;
        # no second cursor, scheduler or competing parameter owner.
        oldest = sorted(
            (
                item
                for item in preferences
                if renew_after is None
                or item[0] not in times
                or times[item[0]] < renew_after
            ),
            key=lambda item: (
                times[item[0]].timestamp() if item[0] in times else float("-inf"),
                item[1],
            ),
        )
        remaining = min(
            SELECTORS_PER_REFRESH, INITIAL_SELECTORS_PER_REFRESH - len(batch)
        )
        batch.update(oldest[:remaining])
    return batch, cursor


def prepare_selector_read_batch(
    batch, catalog, *, structural=(), hints=None, cached=frozenset()
):
    """Fit exact identity pairs and packed days in the same word budget."""
    if not isinstance(catalog, Catalog):
        return batch, {}, {}
    identity_pairs = {}
    if hints is not None:
        layout = dict(structural)
        missing = layout.keys() - hints.keys()
        retained = layout.keys() & cached
        for fields in catalog.function_inventory_fields.values():
            pair = {
                definition.name: definition.index
                for role in ("type", "number")
                if (definition := fields.get(role)) is not None
            }
            if len(pair) != 2 or any(
                layout.get(name) != index for name, index in pair.items()
            ):
                continue
            # Preserve the selected mixed warm/cold cohort. Otherwise an
            # entirely pending pair can consume two words in this grant,
            # even if the second word was just outside the original batch.
            if pair.keys() <= batch.keys() or (
                not (missing and retained) and pair.keys() <= (missing | retained)
            ):
                identity_pairs.update((name, pair) for name in pair)
    selected, packed, stable = {}, {}, {}
    cost = 0
    for name, index in batch.items():
        if name in selected:
            continue
        flags = catalog.packed_weekly_fields.get(name)
        identity = identity_pairs.get(name)
        if identity is not None:
            extra = len(identity.keys() - selected.keys())
        elif flags is None:
            extra = 1
        else:
            slot = int(name.split("_", 1)[0].removeprefix("Wsu"))
            if native_weekly_read_layout(catalog, slot).get(name) != index:
                continue
            # One scalar and two subindices, missing flag reads, and one
            # same-grant stability check for each flag not already guarded.
            extra = (
                3
                + len(flags.keys() - selected.keys())
                + len(flags.keys() - stable.keys())
            )
        if cost + extra > INITIAL_SELECTORS_PER_REFRESH:
            if cost == INITIAL_SELECTORS_PER_REFRESH:
                break
            # Keep the group intact, but do not waste a remaining word when
            # a later independent selector fits. Pending rows stay eligible.
            continue
        if identity is not None:
            selected.update(identity)
        if flags is not None:
            selected.update(flags)
            packed[name] = flags
            for flag in flags:
                stable.setdefault(flag, []).append(name)
        selected[name] = index
        cost += extra
    return selected, packed, stable


def invalidate_native_function_context(catalog, hints, fresh, cached, *, profile=None):
    """Retain old companions only as historical after a native identity change."""
    if not isinstance(catalog, Catalog):
        return cached.difference(fresh)
    changed_names = {name for name, row in fresh.items() if hints.get(name) != row}
    if not changed_names:
        # A same-value live read renews its evidence, not the native graph.
        return cached.difference(fresh)
    merged = {**hints, **fresh}
    invalidated = set()
    for slot, fields in catalog.function_inventory_fields.items():
        selector = fields.get("type")
        if selector is None:
            continue
        number = fields.get("number")
        changed = any(
            definition is not None and definition.name in changed_names
            for definition in (selector, number)
        )
        if not changed:
            continue
        for role in ("number", "activity"):
            definition = fields.get(role)
            if definition is not None and definition.name in hints:
                invalidated.add(definition.name)
        roots = {slot}
        if profile and profile.native_function_alias:
            _, family, _ = catalog.function_selectors[slot]
            for observations in (hints, merged):
                kind = ordinal_options(selector).get(
                    selector_observed_value(observations, selector)
                )
                alias = profile.native_function_alias(
                    family, kind, selector_observed_value(observations, number)
                )
                if alias is not None:
                    roots.add(alias)
        for name in hints:
            if name == selector.name:
                continue
            dedicated = SOLAR_DEDICATED.match(name)
            if dedicated:
                # A dedicated instance number is not its registration slot.
                if dedicated[1] in roots:
                    invalidated.add(name)
            elif any(name.startswith(root + "_") for root in roots):
                invalidated.add(name)
    # Additional profile objects have native presence selectors rather than
    # a Type/Nr pair. An allocation change invalidates their old companions
    # just as a typed slot change does; same-turn reads remain current.
    if profile and profile.additional_function_inventory and fresh:
        previous = profile.additional_function_inventory(
            catalog, partial(selector_observed_value, hints)
        )
        current = profile.additional_function_inventory(
            catalog, partial(selector_observed_value, merged)
        )
        for slot, function in current.items():
            old = previous.get(slot, {})
            if (
                old.get("status") != function["status"]
                or function["family"] == "weekly"
                and old.get("initialized") != function.get("initialized")
            ):
                prefix = slot + "_"
                invalidated.update(name for name in hints if name.startswith(prefix))
    # A different solar topology can reassign even surviving collectors,
    # stores and global solar roles. The unchanged status is not a renewed
    # native binding. Keep the old observations as history until read again.
    solar = catalog.by_name.get("Solar_SystemId")
    if (
        solar is not None
        and solar.index == 3416
        and solar.name in catalog.exact_index_names
        and solar.index not in catalog.sensitive_indices
        and solar.name in changed_names
    ):
        invalidated.update(name for name in hints if name.startswith("Solar_"))
    # A changed actor ID or role also withdraws its previously read companion
    # registry words, including controller-wide references. Shared records
    # remain in the same bounded rotation.
    for fields in (
        *catalog.function_reference_fields.values(),
        *catalog.controller_reference_fields.values(),
    ):
        for name, (kind, definition) in fields.items():
            if kind != "actor_reference":
                continue
            role = name.removesuffix("_Nr") + "_Funktion"
            if name in invalidated or name in changed_names or role in changed_names:
                invalidated.add(role)
                for observations in (hints, merged):
                    number = selector_observed_value(observations, definition)
                    invalidated.update(ActorReferences.actor_layout(number))
    # A changed unit selector invalidates the previously selected variant
    # even when its native raw word happens to be numerically identical.
    changed_units = changed_names.intersection(
        ("TemperatureHysteresisSelector", "FlowSelector", "PressureSelector")
    )
    if changed_units:
        for name in hints:
            definition = catalog.by_name.get(name)
            if definition is None:
                continue
            parent = catalog.by_name.get(definition.metadata.get("compound_ref"))
            if (
                definition.metadata.get("selector_ref") in changed_units
                or parent is not None
                and parent.metadata.get("selector_ref") in changed_units
            ):
                invalidated.add(name)
    return cached.union(invalidated & hints.keys()).difference(fresh)


def reconcile_capture_selectors(snapshot, catalog, inventory, names, observations, now):
    """Apply exact independent live capture reads to the existing selector owner."""
    plan = snapshot.selector_plan
    profile, controller = find_profile(inventory)
    if (
        not isinstance(plan, SelectorReadPlan)
        or not isinstance(catalog, Catalog)
        or profile is None
        or controller is None
        or plan.catalog is not catalog
        or profile is not snapshot.profile
        or controller != snapshot.controller
        or not catalog.matches(controller.address, snapshot.changeset)
    ):
        return snapshot
    physical_owners = {
        device.address: device
        for device in inventory
        if device.serial == controller.serial
        and find_device(inventory, device.address) == device
    }
    hardware_groups = {
        group.key
        for group in profile.groups
        if (device := physical_owners.get(group.address)) is not None
        and device.channel == controller.channel
    }
    if not plan.reusable_for(
        plan.base,
        catalog,
        profile,
        snapshot.selector_hints,
        snapshot.native_observed_setting_names(catalog),
        hardware_groups,
    ):
        return snapshot
    paired = {
        definition.name
        for fields in catalog.function_inventory_fields.values()
        if fields.get("type") is not None and fields.get("number") is not None
        for role in ("type", "number")
        if (definition := fields[role]) is not None
    }
    structural = dict(plan.structural)
    fresh = {
        name: row
        for name, index in names.items()
        if name in structural
        and structural[name] == index
        and (definition := catalog.by_name.get(name)) is not None
        and definition.index == index
        and index not in catalog.sensitive_indices
        and name not in paired
        and name not in catalog.packed_weekly_fields
        and (name not in snapshot.selector_hints or name in snapshot.cached_selectors)
        and (row := observations.get(name)) is not None
        and row.status == "read"
        and row.index == index
        and type(row.value) is int
        and -(2**31) <= row.value < 2**31
    }
    if not fresh:
        return snapshot
    hints = dict(snapshot.selector_hints)
    cached = invalidate_native_function_context(
        catalog, hints, fresh, snapshot.cached_selectors, profile=profile
    )
    hints.update(fresh)
    times = {**snapshot.selector_observation_times, **dict.fromkeys(fresh, now)}
    if not plan.matches(hints):
        plan = selector_read_plan(
            plan.base,
            catalog,
            hints,
            profile=profile,
            include_preferences=plan.include_preferences,
            observed_settings=plan.observed_settings,
            hardware_groups=plan.hardware_groups,
        )
    layout = dict(plan.selectors)
    hints = {name: row for name, row in hints.items() if name in layout}
    return replace(
        snapshot,
        selector_hints=hints,
        selector_observation_times={
            name: stamp for name, stamp in times.items() if name in hints
        },
        cached_selectors=cached.intersection(hints),
        selector_plan=plan,
        selector_total=len(plan.selectors),
        selector_cursor=snapshot.selector_cursor % len(plan.selectors)
        if plan.selectors
        else 0,
    )


def scheduled_setting_names(contracts, hints):
    """Select installed candidates; a hint never grants live write authority."""
    eligible = set()
    selectors = {}
    for setting in contracts:
        selector = setting.installed_by
        if setting.weekly_slot is not None or selector is None:
            eligible.add(setting.name)
            continue
        if selector not in selectors:
            row = hints.get(selector.name)
            selectors[selector] = (
                row is not None
                and row.status == "read"
                and row.index == selector.index
                and selector.matches({selector.name: row.value})
            )
        if selectors[selector]:
            eligible.add(setting.name)
    return eligible


def inactive_rotation_names(contracts, hints, reasons, *, catalog=None):
    """Exclude only exact, positively disproved ordinary property variants.

    Positive hint evidence only guides scheduling; each admitted grant still
    verifies its complete live contract. Unknown or refused dependencies remain
    eligible.
    """
    expected = {}
    ambiguous = set()
    for setting in contracts:
        for name, index in setting.expected.items():
            if name in expected and expected[name] != index:
                ambiguous.add(name)
            else:
                expected[name] = index
    for name in ambiguous:
        expected.pop(name, None)
    values = {
        name: row.value
        for name, index in expected.items()
        if (row := hints.get(name)) is not None
        and row.status == "read"
        and row.index == index
        and type(row.value) is int
    }
    selector_eligibility = {}
    eligible_contracts = []
    for setting in contracts:
        selector = setting.installed_by
        row = hints.get(selector.name) if selector is not None else None
        eligible = selector is None or (
            row is not None
            and row.status == "read"
            and row.index == selector.index
            and type(row.value) is int
            and selector.matches({selector.name: row.value})
            and (
                not isinstance(selector, Dependency)
                or selector.known_values is None
                or row.value in selector.known_values
            )
        )
        if (
            eligible
            and isinstance(selector, Dependency)
            and isinstance(catalog, Catalog)
        ):
            definition = catalog.by_name.get(selector.name)
            if (
                definition is not None
                and definition.index == selector.index
                and RelayDiscovery.native_predicate_value(
                    catalog, selector.name, row.value
                )
                is None
            ):
                eligible = False
        selector_eligibility.setdefault(setting.name, []).append(eligible)
        if eligible:
            eligible_contracts.append(setting)
    disproved_contracts = {
        name
        for name in inactive_contracts(eligible_contracts, values, catalog=catalog)
        if all(selector_eligibility[name])
    }
    variants = {}
    for setting in contracts:
        if reasons.get(setting.name) == "inactive":
            variants.setdefault(setting.name, []).append(setting)

    def disproved(setting):
        selector = setting.installed_by
        if setting.weekly_slot is not None or selector is None:
            return False
        row = hints.get(selector.name)
        if (
            row is None
            or row.status != "read"
            or row.index != selector.index
            or type(row.value) is not int
        ):
            return False
        if isinstance(selector, Dependency):
            if (
                selector.known_values is not None
                and row.value not in selector.known_values
            ):
                return False
            if catalog is not None:
                definition = catalog.by_name.get(selector.name)
                if (
                    definition is not None
                    and definition.index == selector.index
                    and RelayDiscovery.native_predicate_value(
                        catalog, selector.name, row.value
                    )
                    is None
                ):
                    return False
        return not selector.matches({selector.name: row.value})

    return disproved_contracts | {
        name
        for name, candidates in variants.items()
        if all(disproved(setting) for setting in candidates)
    }


def weekly_reference(hints, name, index):
    """Return an exact observed weekly reference, including unlinked zero."""
    row = hints.get(name)
    if (
        row is not None
        and row.status == "read"
        and row.index == index
        and type(row.value) is int
        and 0 <= row.value <= 50
    ):
        return row.value
    return None


def weekly_rotation_slots(previous, owners, hints):
    """Rotate linked or uncertain programs, not positively detached history."""
    references = {
        owner.name: weekly_reference(hints, owner.name, owner.index) for owner in owners
    }
    linked = {value for value in references.values() if value}
    historical = {}
    for cap in previous.known_settings.values():
        if cap.setting.weekly_slot is not None:
            historical.setdefault(cap.setting.weekly_slot, []).append(cap)
    for slot, capabilities in historical.items():
        known_owners = {name for cap in capabilities for name in cap.owners}
        if (
            slot not in linked
            and known_owners
            and all(
                previous.property_reasons.get(cap.setting.name) == "inactive"
                for cap in capabilities
            )
            and all(references.get(name) is not None for name in known_owners)
        ):
            continue
        linked.add(slot)
    return linked


def _native_setting_batches(settings, controller_address, isolated_objects=()):
    """Pack complete property contracts into bounded transport grants."""
    variants = {}
    for setting in settings:
        variants.setdefault(setting.name, []).append(setting)
    objects = {}
    for group in variants.values():
        keys = {setting.object_key(controller_address) for setting in group}
        # Competing variants must be evaluated together, even if they disagree
        # about ownership. Do not infer a new object from an ambiguous binding.
        key = next(iter(keys)) if len(keys) == 1 else ("device", controller_address)
        objects.setdefault(key, []).append(group)
    # Native ownership and the wire boundary are independent. Pack small
    # objects together, but isolate failed objects on recovery so a repeated
    # fault cannot prevent unrelated objects from being observed.
    batch = []
    expected = {}
    batch_keys = set()

    def fits(key, group, indices):
        shared = expected.keys() & indices.keys()
        if any(expected[name] != indices[name] for name in shared):
            return False
        size = len(expected.keys() | indices.keys())
        if size <= SETTINGS_PER_GRANT:
            return True
        # An indivisible contract can already exceed the normal bound.
        # Reuse its exact layout without increasing that maximum or adding
        # dynamic relay, actor or weekly dependency expansion.
        return (
            batch_keys == {key}
            and bool(shared)
            and size <= max(len(expected), len(indices))
            and all(
                setting.owner_relay is None
                and setting.weekly_slot is None
                and next(setting.weekly_references(), None) is None
                and next(setting.actor_references(), None) is None
                for setting in (*batch, *group)
            )
        )

    for key, groups in objects.items():
        isolated = key in isolated_objects or any(
            setting.object_key(controller_address) in isolated_objects
            for group in groups
            for setting in group
        )
        if isolated and batch:
            yield tuple(batch)
            batch = []
            expected = {}
            batch_keys.clear()
        pending = [
            (
                group,
                {
                    name: index
                    for setting in group
                    for name, index in setting.expected.items()
                },
            )
            for group in groups
        ]
        while pending:
            position = 0
            if batch and not fits(key, *pending[0]):
                # Prefer a later group with already selected dependencies
                # before spending another grant. Do not mix recovery owners.
                position = next(
                    (
                        index
                        for index, (group, indices) in enumerate(pending[1:], 1)
                        if expected.keys() & indices.keys()
                        and fits(key, group, indices)
                    ),
                    None,
                )
                if position is None:
                    yield tuple(batch)
                    batch = []
                    expected = {}
                    batch_keys.clear()
                    position = 0
            group, indices = pending.pop(position)
            batch.extend(group)
            expected.update(indices)
            batch_keys.add(key)
        if isolated and batch:
            yield tuple(batch)
            batch = []
            expected = {}
            batch_keys.clear()
    if batch:
        yield tuple(batch)


def setting_batches(settings, controller_address, isolated_objects=()):
    """Combine whole compatible healthy grants without adding repeated reads."""

    def layout(batch):
        expected = {}
        for setting in batch:
            for name, index in setting.expected.items():
                if name in expected and expected[name] != index:
                    return None
                expected[name] = index
        return expected

    def pack(healthy):
        while healthy:
            batch, expected = healthy.pop(0)
            for position in range(len(healthy) - 1, -1, -1):
                candidate, indices = healthy[position]
                shared = expected.keys() & indices.keys()
                if (
                    shared
                    and len(expected.keys() | indices.keys()) <= SETTINGS_PER_GRANT
                    and all(expected[name] == indices[name] for name in shared)
                ):
                    batch += candidate
                    expected.update(indices)
                    healthy.pop(position)
            yield batch

    healthy = []
    for batch in _native_setting_batches(
        settings, controller_address, isolated_objects
    ):
        owners = {}
        for setting in batch:
            owners.setdefault(setting.name, set()).add(
                setting.object_key(controller_address)
            )
        recovery = any(
            keys.intersection(isolated_objects)
            or (len(keys) > 1 and ("device", controller_address) in isolated_objects)
            for keys in owners.values()
        )
        expected = layout(batch)
        if recovery or expected is None:
            yield from pack(healthy)
            yield batch
        else:
            healthy.append((batch, expected))
    yield from pack(healthy)


def inventory_rotation(
    profile,
    contracts,
    candidates,
    previous,
    scope,
    hints,
    new_names,
    *,
    selector_backlog=False,
    attempted=None,
    catalog=None,
):
    """Select one background batch, without I/O or advancing live state."""
    inactive = inactive_rotation_names(
        contracts, hints, previous.property_reasons, catalog=catalog
    )
    # A full reconciliation may span many read-only selector turns. Once a
    # property has been attempted, do not restart its broad rotation merely
    # because the remaining preference cohort is still being read.
    done = set() if attempted is None else attempted - new_names
    ordinary = []
    weekly = {}
    linked = weekly_rotation_slots(previous, profile.weekly_owners, hints)
    for setting in contracts:
        if setting.name in done:
            continue
        if setting.weekly_slot is not None:
            if setting.weekly_slot in linked:
                weekly.setdefault(setting.weekly_slot, set()).add(setting.name)
        elif (
            setting.name in candidates
            and setting.name not in inactive
            and setting.name not in scope.monitoring_disabled
        ):
            ordinary.append(setting)
    rotation = {}
    for batch in setting_batches(ordinary, profile.address):
        names = {setting.name for setting in batch}
        rotation[min(names)] = names
    for names in weekly.values():
        rotation[min(names)] = names
    cursor = previous.inventory_cursor
    # Newly installed properties take one turn without consuming the cursor.
    first = (
        min((key for key, names in rotation.items() if names & new_names), default=None)
        if new_names
        else None
    )
    if first is not None:
        if attempted is not None:
            cursor = (cursor or first) if len(rotation) > 1 else None
        return rotation[first], cursor
    if cursor is None and selector_backlog:
        # Wait for the structural cohort; newly discovered dependencies and
        # already-started work still run independently of preferences.
        return set(), None
    remaining = [key for key in rotation if cursor is None or key > cursor]
    if not remaining:
        if attempted is None or not rotation:
            return set(), None
        # Newly admitted names can sort before the saved cursor. Visit them
        # before closing the cohort instead of skipping them or restarting it.
        remaining = list(rotation)
    first = min(remaining)
    pending = len(rotation) if attempted is not None else len(remaining)
    return rotation[first], first if pending > 1 else None


def routine_settings_batch(
    scope, settings, previous, controller_address, *, rotation_stable=False
):
    """Reuse the planning grant for bounded, dependency-complete due reads."""
    if (
        not scope.routine
        or (scope.rotate_inventory and not rotation_stable)
        or scope.objects
        or scope.owners
        or scope.recovery_relays
        or any(
            setting.object_key(controller_address) in previous.failed_objects
            for setting in settings
        )
        or not settings
    ):
        return None

    def bounded_batch(candidates, limit):
        if (
            not candidates
            or any(
                setting.weekly_slot is not None
                or setting.owner_relay is not None
                or next(setting.weekly_references(), None) is not None
                or next(setting.actor_references(), None) is not None
                or next(setting.function_selections(), None) is not None
                for setting in candidates
            )
            or len({name for setting in candidates for name in setting.expected})
            > limit
        ):
            return None
        batches = tuple(setting_batches(candidates, controller_address))
        return batches[0] if len(batches) == 1 else None

    if scope.rotate_inventory and scope.relays:
        # Only original due adaptable properties may share a relay grant.
        # A selector-only turn can instead finish its own bounded batch.
        live_names = {cap.setting.name for cap in previous.configuration.values()}
        settings = tuple(
            setting for setting in settings if setting.name in scope.names & live_names
        )
    # A stable selector turn with named static demand can use the same
    # bounded dependency-complete grant as its selected rotation properties.

    limit = (
        SETTINGS_PER_GRANT if scope.relays and scope.names else ROUTINE_NAMES_PER_GRANT
    )
    combined = bounded_batch(settings, limit)
    if combined is not None:
        return combined
    if scope.names:
        # Coalesce the oldest bounded prefix of due properties, irrespective
        # of their everyday or static refresh frequency. Keep variants together.
        stamps = {}
        for uid, cap in previous.configuration.items():
            stamp = previous.last_observation(uid)[1]
            age = stamp.timestamp() if stamp is not None else float("-inf")
            stamps[cap.setting.name] = min(
                age, stamps.get(cap.setting.name, float("inf"))
            )
        due_names = {setting.name for setting in settings} & scope.names
        chosen = None
        selected = set()
        for name in sorted(
            due_names, key=lambda item: (stamps.get(item, float("inf")), item)
        ):
            selected.add(name)
            trial = bounded_batch(
                tuple(setting for setting in settings if setting.name in selected),
                limit,
            )
            if trial is None:
                break
            chosen = trial
        return chosen
    return None


def planned_setting_grants(
    profile,
    settings,
    previous,
    controller,
    changeset,
    physical_owners,
    hints,
    known_weekly_owners,
    completed,
    scoped,
    scope,
):
    """Pack and order the existing property grants; never perform a read."""
    completed_names = {setting.name for setting in completed[0]} if completed else set()
    ordinary = []
    weekly = {}
    for setting in settings:
        if setting.weekly_slot is not None:
            weekly.setdefault(setting.weekly_slot, []).append(setting)
        elif setting.name not in completed_names:
            ordinary.append(setting)
    prior_failures = (
        previous.failed_objects
        if previous
        and previous.controller == controller
        and previous.changeset == changeset
        else ()
    )
    prior_failures = tuple(
        key for key in prior_failures if key[0] != "device" or key[1] in physical_owners
    )
    grants = [
        (batch, False)
        for batch in setting_batches(ordinary, profile.address, prior_failures)
    ]
    linked_slots = {
        weekly_reference(hints, owner.name, owner.index)
        for owner in profile.weekly_owners
    }
    grants.extend(
        (tuple(batch), True)
        for slot, batch in weekly.items()
        if known_weekly_owners.get(slot) or slot in linked_slots
    )
    priority = {key: index for index, key in enumerate(prior_failures)}
    due_stamps = {}
    if (
        previous is not None
        and previous.controller == controller
        and previous.changeset == changeset
    ):
        for uid, cap in previous.known_settings.items():
            stamp = previous.last_observation(uid)[1]
            age = stamp.timestamp() if stamp is not None else float("-inf")
            due_stamps[cap.setting.name] = min(
                age, due_stamps.get(cap.setting.name, float("inf"))
            )

    def rank(grant):
        batch, _ = grant
        return (
            not (scoped and any(setting.name in scope.names for setting in batch)),
            not any(
                setting.name in due_stamps
                and (not scoped or setting.object_key(profile.address) in scope.objects)
                for setting in batch
            ),
            min(
                priority.get(setting.object_key(profile.address), len(priority))
                for setting in batch
            ),
            min(
                (due_stamps.get(setting.name, float("inf")) for setting in batch),
                default=float("inf"),
            ),
        )

    grants.sort(key=rank)
    if completed is not None:
        grants.insert(0, (completed[0], False))
    return grants, prior_failures


def _observed_values(observed, expected):
    """Project only positively read values with their exact semantic index."""
    return {
        name: row.value
        for name, row in observed.items()
        if row.status == "read" and row.index == expected[name]
    }


def _checked_parameters(
    session, profile, changeset, expected, *, schema=None, catalog=None
):
    """Verify strict live values; reuse only proven stored relay layout."""
    if schema is not None:
        expected = {"Schema": schema, **expected}
    found = _read_operational_observations(
        session,
        profile,
        changeset,
        expected,
        catalog,
        exclude=tuple(name for name in expected if not name.endswith("_ODrehzahl")),
        strict=True,
        **({"schema": schema} if schema is not None else {}),
    )
    if any(
        result.status == "layout_mismatch"
        or (result.index is not None and result.index != expected[name])
        for name, result in found.items()
    ):
        raise VBusError("Unrecognized controller parameter layout")
    values = {
        name: result.value for name, result in found.items() if result.status == "read"
    }
    if schema is not None and "Schema" not in values:
        raise VBusError("Unrecognized controller parameter layout")
    return values


def _read_operational_observations(
    session,
    profile,
    changeset,
    expected,
    catalog,
    *,
    exclude=(),
    runtime_names=(),
    **kwargs,
):
    """Reuse the capture's exact stored layout for authorized read-only plans."""
    direct = ()
    if isinstance(catalog, Catalog) and catalog.matches(profile.address, changeset):
        try:
            direct = catalog.verified_index_names(
                profile.address,
                changeset,
                expected,
                allow_unknown=True,
                runtime_names=runtime_names,
            ) - set(exclude)
        except CatalogError as error:
            raise VBusError(str(error)) from error
    if direct:
        if kwargs.get("schema") is None:
            # VBus proves same-grant reuse or performs a fresh anchor check.
            kwargs.update(schema=profile.schema_index, reuse_schema=True)
        kwargs["direct"] = direct
    return session.read_parameter_observations(
        profile.address, expected, changeset, expected=expected, **kwargs
    )


def _read_actor_dependencies(
    session,
    profile,
    changeset,
    settings,
    values,
    controller,
    inventory,
    *,
    schema,
    catalog=None,
):
    """Resolve only referenced registry records and physical output evidence."""
    dependencies = {
        reference
        for setting in settings
        if setting.installed_by is None or setting.installed_by.matches(values)
        for reference in setting.actor_references()
    }
    if not dependencies:
        return

    def read(expected):
        if not expected:
            return {}
        # Read-only discovery can reuse the exact stored index proof, but
        # volatile registration names and independent actions still resolve.
        return _read_operational_observations(
            session,
            profile,
            changeset,
            expected,
            catalog,
            exclude={
                name for flags in profile.module_registry.values() for name, _ in flags
            },
            schema=schema,
        )

    def merge(observed, expected):
        for name in expected:
            values.pop(name, None)
            values.pop(name + "#verified", None)
        values.update(_observed_values(observed, expected))

    registry = {
        name: index
        for ref in dependencies
        for name, index in ActorReferences.actor_layout(values.get(ref.name)).items()
    }
    merge(read(registry), registry)
    outputs = {
        name: index
        for ref in dependencies
        for name, index in ref.output_dependencies(values).items()
    }
    observed = read(outputs)
    merge(observed, outputs)
    # Reuse the exact-profile presence exception only for known observed
    # modules, never for an explicit negative or invalid presence result.
    for group in profile.groups:
        if not group.flags:
            continue
        activation, presence = (name for name, _ in group.flags)
        row = observed.get(presence)
        if (
            row is None
            or row.status != "not_resolved"
            or row.index is not None
            or values.get(activation) != 1
        ):
            continue
        device = find_device(inventory, group.address)
        if device is None or device.serial != controller.serial:
            continue
        numbers = tuple(
            number
            for number in range(1, len(group.indices) + 1)
            if group.parameter(number, "AktorFunktion") in outputs
        )
        if not numbers:
            continue
        _, relays = _read_group(
            session,
            profile,
            changeset,
            group,
            controller,
            device,
            numbers,
            catalog=catalog,
        )
        if any(
            cap.group == group
            and cap.device == device
            and group.parameter(cap.number, "AktorFunktion") in outputs
            for cap in relays.values()
        ):
            values[presence + "#verified"] = 1
    # The native assignment may be replaced during the extra reads. Never
    # keep a previously resolved actor or physical reference in that case.
    links = {
        **{name: index for ref in dependencies for name, index in ref.expected.items()},
        **registry,
    }
    reread = read(links)
    for name, index in links.items():
        row = reread.get(name)
        if (
            row is None
            or row.status != "read"
            or row.index != index
            or row.value != values.get(name)
        ):
            values.pop(name, None)


def inactive_contracts(settings, values, *, inactive_relays=(), catalog=None):
    """Only classify inactive when every variant has a disproved live contract."""
    variants = {}
    for setting in settings:
        variants.setdefault(setting.name, []).append(setting)
    if isinstance(catalog, Catalog):
        # The operational grant already verified exact parameter indices.
        # Apply the same domain check as the native read-only predicates:
        # invalid enum and Boolean words do not prove negative applicability.
        expected = {
            name: index
            for candidates in variants.values()
            for setting in candidates
            for name, index in setting.expected.items()
        }
        values = {
            name: value
            for name, value in values.items()
            if type(value) is not int
            or (definition := catalog.by_name.get(name)) is None
            or definition.index != expected.get(name)
            or name not in catalog.exact_index_names
            or RelayDiscovery.native_predicate_value(catalog, name, value) is not None
        }
    return {
        name
        for name, candidates in variants.items()
        if all(
            setting in inactive_relays or setting.inactive(values)
            for setting in candidates
        )
    }


def _read_settings(
    session,
    profile,
    changeset,
    settings,
    controller,
    inventory,
    requested=None,
    reasons=None,
    *,
    schema_verified=False,
    catalog=None,
    selector_renewals=None,
    dependency_observations=None,
):
    """Re-read exact layout and conditional dependencies, never probe writes."""
    # Reuse only same-grant relay registration evidence. Both polling and
    # actions independently verify the relay and the exact EM exception.
    contracts = tuple(settings)
    eligible = []
    inactive_relays = []
    relay_reads = {}
    # The existing grant already owns all these reads. Group multiple
    # physical outputs on the same module so its registration flags and
    # changeset anchors are not requested once per relay.
    group_numbers = {}
    if reasons is not None:
        for setting in contracts:
            if setting.owner_relay is not None:
                group_numbers.setdefault(setting.owner_address, set()).add(
                    setting.owner_relay
                )
    for setting in contracts:
        if setting.owner_relay is not None:
            group = next(
                (g for g in profile.groups if g.address == setting.owner_address),
                None,
            )
            device = find_device(inventory, setting.owner_address)
            if group is None or device is None or device.serial != controller.serial:
                continue
            numbers = tuple(
                sorted(group_numbers.get(group.address, {setting.owner_relay}))
            )
            key = (group.address, numbers)
            if key not in relay_reads:
                _, relay_reads[key] = _read_group(
                    session,
                    profile,
                    changeset,
                    group,
                    controller,
                    device,
                    numbers,
                    catalog=(
                        catalog if reasons is not None and requested is None else None
                    ),
                )
            relays = relay_reads[key]
            relay = next(
                (
                    cap
                    for cap in relays.values()
                    if cap.group == group
                    and cap.number == setting.owner_relay
                    and cap.device == device
                ),
                None,
            )
            if relay is None:
                continue
            if not relay.speed_control:
                # A positively verified fixed output has no pump-speed
                # controls. Unlike a missing observation or manual override,
                # this disproves the speed contract for this live layout.
                inactive_relays.append(setting)
                continue
            if relay.current_option != "Auto":
                continue
        eligible.append(setting)
    settings = eligible
    # Some optional-role contracts deliberately distinguish an unresolved
    # name from a refused index. Keep their native hash semantics unchanged.
    optional_roles = {
        setting.optional_role.name for setting in settings if setting.optional_role
    }
    expected = {}
    for setting in settings:
        for name, index in setting.expected.items():
            if name in expected and expected[name] != index:
                raise VBusError("Conflicting configuration parameter layout")
            expected[name] = index
    if not expected:
        if reasons is not None:
            reasons.update(
                dict.fromkeys(
                    inactive_contracts(contracts, {}, inactive_relays=inactive_relays),
                    "inactive",
                )
            )
        return {}
    # Resolve large competing type layouts before expanding their ordinary
    # properties. Only read-only discovery may discard a positively excluded
    # variant; independent actions still verify the complete original layout.
    variants = {}
    if reasons is not None:
        for setting in contracts:
            variants.setdefault(setting.name, []).append(setting)
    selectors = {}
    competing = {}
    if reasons is not None and requested is None:
        for name, candidates in variants.items():
            guards = {setting.installed_by for setting in candidates}
            if len(guards) < 2 or None in guards:
                continue
            layout = {(guard.name, guard.index) for guard in guards}
            if len(layout) != 1 or any(setting.owner_relay for setting in candidates):
                continue
            names = {key for setting in candidates for key in setting.expected}
            if len(names) <= SETTINGS_PER_GRANT:
                continue
            key, index = next(iter(layout))
            selectors[key] = index
            competing[name] = key
    selected_types = {}
    pruned = {}
    if selectors:
        observed_types = _read_operational_observations(
            session,
            profile,
            changeset,
            selectors,
            catalog,
            exclude=optional_roles,
            schema=None if schema_verified else profile.schema_index,
        )
        schema_verified = True
        selected_types = _observed_values(observed_types, selectors)
        for name, key in competing.items():
            if type(selected_types.get(key)) is not int:
                continue
            matching = [
                setting
                for setting in variants[name]
                if setting.installed_by.matches(selected_types)
            ]
            if matching and len(matching) < len(variants[name]):
                pruned[name] = matching
        if pruned:
            settings = [
                setting
                for setting in settings
                if setting.name not in pruned or setting in pruned[setting.name]
            ]
            expected = {
                name: index
                for setting in settings
                for name, index in setting.expected.items()
            }
    # Only a verified anchor in this same read-only grant may replace the
    # duplicate Schema check. Independent actions have no catalogue shortcut.
    observed = _read_operational_observations(
        session,
        profile,
        changeset,
        expected,
        catalog,
        exclude=optional_roles,
        schema=None if schema_verified else profile.schema_index,
    )
    values = _observed_values(observed, expected)
    if dependency_observations is not None:
        dependency_names = {
            name
            for setting in contracts
            for name in setting.expected
            if name != setting.name
        }
        dependency_observations.update(
            (name, row) for name, row in observed.items() if name in dependency_names
        )
    changed_types = {
        competing[name]
        for name in pruned
        if values.get(competing[name]) != selected_types[competing[name]]
    }
    for key in changed_types:
        values.pop(key, None)
    # The first phase verified the exact live Schema in this grant.
    # Later read-only phases retain their own live changeset and semantic
    # index checks. Independent actions continue to verify Schema each time.
    followup_schema = (
        profile.schema_index if reasons is None or requested is not None else None
    )
    _read_actor_dependencies(
        session,
        profile,
        changeset,
        settings,
        values,
        controller,
        inventory,
        schema=followup_schema,
        catalog=catalog if reasons is not None and requested is None else None,
    )
    # Resolve the native pool only after observing the owner's exact reference.
    # A read-only refresh needs allocation/initialization; actual enable or
    # predicate removal additionally verifies all seven packed days.
    references = {
        reference
        for setting in settings
        if setting.installed_by is None or setting.installed_by.matches(values)
        for reference in setting.weekly_references(requested)
        if reference.slot(values) is not None
    }
    program_expected = {}
    packed = {}
    for reference in references:
        allocation, days = WeeklyProgram.layout(reference.slot(values))
        program_expected.update(allocation)
        if reference.require_days:
            program_expected.update(days)
            packed.update({name: allocation for name in days})
    if program_expected:
        programs = _read_operational_observations(
            session,
            profile,
            changeset,
            program_expected,
            catalog,
            schema=followup_schema,
            packed=packed or None,
        )
        for name, row in programs.items():
            if row.status != "read" or row.index != program_expected[name]:
                continue
            if name not in packed:
                values[name] = row.value
            elif (
                len(row.packed_words) == 3
                and row.packed_words[0] == row.value
                and all(
                    type(word) is int and -(2**31) <= word < 2**31
                    for word in row.packed_words
                )
            ):
                values[name] = struct.pack("<iii", *row.packed_words)
        # Detect a reassignment during the additional program reads.
        links = {reference.name: reference.index for reference in references}
        observed_links = _read_operational_observations(
            session,
            profile,
            changeset,
            links,
            catalog,
            schema=followup_schema,
        )
        for name, index in links.items():
            row = observed_links.get(name)
            if (
                row is None
                or row.status != "read"
                or row.index != index
                or row.value != values.get(name)
            ):
                values.pop(name, None)
    if selector_renewals is not None:
        selectors = (
            {setting.installed_by.name for setting in settings if setting.installed_by}
            | {
                name
                for setting in settings
                for name in setting.expected
                if name != setting.name
            }
            | {"TemperatureHysteresisSelector", "FlowSelector", "PressureSelector"}
        )
        selector_renewals.update(
            (name, row)
            for name, row in observed.items()
            if name in selectors
            and row.status == "read"
            and row.index == expected[name]
            and type(values.get(name)) is int
            and values[name] == row.value
        )
    result = {}
    ambiguous = set()
    rejected = set()
    for setting in settings:
        if setting.optional_role:
            dependency = setting.optional_role
            role = observed.get(dependency.name)
            if role is None or not (
                (role.status == "not_resolved" and role.index is None)
                or (
                    role.status == "read"
                    and role.index == dependency.index
                    and dependency.matches({dependency.name: role.value})
                )
            ):
                continue
        device = find_device(inventory, setting.owner_address or profile.address)
        if (
            device is None
            or device.serial != controller.serial
            or not setting.accepts(values)
        ):
            continue
        capability = ConfigurationCapability(
            setting,
            controller,
            device,
            changeset,
            values[setting.name],
            program_reference=(
                setting.timer_reference.slot(values)
                if setting.timer_reference
                else None
            ),
            assignment_observations=observed_function_assignments(setting, values),
            reference_context=tuple(
                sorted(
                    {
                        item
                        for reference in (
                            *setting.actor_references(),
                            *setting.function_selections(),
                        )
                        for item in reference.context(values)
                    }
                )
            ),
            dependency_context=tuple(
                sorted(
                    (
                        name,
                        value if type(value := values.get(name)) is int else None,
                    )
                    for name in setting.expected
                    if name != setting.name
                )
            ),
        )
        uid = capability.unique_id
        if uid in result:
            ambiguous.add(uid)
        result[uid] = capability
        if requested is not None and not setting.accepts(values, requested):
            rejected.add(uid)
    if rejected.difference(ambiguous):
        raise ConfigurationConstraintRejected(
            "Configuration conditional constraint rejected"
        )
    if reasons is not None:
        inactive = inactive_contracts(
            contracts,
            values,
            inactive_relays=inactive_relays,
            catalog=catalog
            if isinstance(catalog, Catalog)
            and catalog.matches(profile.address, changeset)
            else None,
        )
        for name, candidates in variants.items():
            if competing.get(name) in changed_types:
                reasons[name] = "requirements_not_confirmed"
            elif name in inactive:
                reasons[name] = "inactive"
            elif (row := observed.get(name)) is not None and (
                row.status == "layout_mismatch"
                or (
                    row.status == "read_refused"
                    and all(row.index == setting.index for setting in candidates)
                )
            ):
                reasons[name] = row.status
        for uid, cap in result.items():
            if uid in ambiguous:
                reasons[cap.setting.name] = "requirements_not_confirmed"
            else:
                reasons.pop(cap.setting.name, None)
    result = {uid: cap for uid, cap in result.items() if uid not in ambiguous}
    if selector_renewals is not None and isinstance(catalog, Catalog):
        # The admitted activity control already supplied an exact positive
        # observation in this grant. Use the existing selector owner instead
        # of waiting for an independent inventory rotation.
        for cap in result.values():
            name = cap.setting.name
            if not name.endswith("_Aktiviert_Modus"):
                continue
            definition = catalog.function_activity_field(
                name.removesuffix("_Aktiviert_Modus")
            )
            row = observed.get(name)
            if (
                definition is not None
                and definition.index == cap.setting.index
                and row is not None
                and row.status == "read"
                and row.index == definition.index
                and type(cap.raw) is int
                and cap.raw in (0, 1, 2)
                and row.value == cap.raw
            ):
                selector_renewals[name] = row
    return result


def _read_weekly_settings(
    session,
    profile,
    changeset,
    settings,
    controller,
    hints=None,
    *,
    complete=False,
    reasons=None,
    known_owners=(),
    catalog=None,
    schema_verified=False,
    allocation_observations=None,
    full_reference_scan=False,
):
    """Read live program context through the same owner; full proof on mutation."""
    slots = {setting.weekly_slot for setting in settings}
    if not slots:
        return {}
    hints = hints or {}
    candidates = tuple(
        owner
        for owner in profile.weekly_owners
        if complete
        or full_reference_scan
        or owner.name in known_owners
        or weekly_reference(hints, owner.name, owner.index) in slots
    )
    if not candidates:
        return {}

    def read(expected, packed=None, *, first=False):
        # The first phase verifies the live layout; every phase still
        # validates the changeset and resolves its own exact semantic IDs.
        # Complete action/readback keeps its independent checks unchanged.
        return _read_operational_observations(
            session,
            profile,
            changeset,
            expected,
            None if complete else catalog,
            schema=(
                profile.schema_index
                if complete or (first and not schema_verified)
                else None
            ),
            packed=packed,
        )

    refs = read({owner.name: owner.index for owner in candidates}, first=True)
    links = {}
    unknown = []
    for owner in candidates:
        slot = weekly_reference(refs, owner.name, owner.index)
        if slot is None:
            row = refs.get(owner.name)
            if complete and row is not None and row.status == "layout_mismatch":
                raise VBusError("Configuration parameter is no longer supported")
            unknown.append(owner)
        elif slot in slots:
            links.setdefault(slot, []).append(owner)
    # Previously linked owners must be reobserved, even when their current
    # reference cannot be resolved. Do not silently drop a shared effect.
    # This history selects reads only; it never authorizes a live capability.
    if not complete and unknown:
        if reasons is not None:
            reasons.update(
                dict.fromkeys(
                    (setting.name for setting in settings), "parameter_unavailable"
                )
            )
        return {}
    if not links:
        if reasons is not None and not unknown:
            reasons.update(
                dict.fromkeys((setting.name for setting in settings), "inactive")
            )
        return {}
    conditions = {
        name: index
        for owner in (
            *(owner for owners in links.values() for owner in owners),
            *(unknown if complete else ()),
        )
        for name, index in owner.expected.items()
        if name != owner.name
    }
    observations = read(conditions)
    values = _observed_values(observations, conditions)
    if complete:
        # An unresolved reference is safe only when the function is known
        # inactive. A positive shared link likewise needs a definite active
        # or inactive state: missing conditions cannot establish inactivity.
        unresolved_links = (
            owner
            for owners in links.values()
            for owner in owners
            if not owner.active(values)
        )
        if any(not owner.inactive(values) for owner in (*unknown, *unresolved_links)):
            raise VBusError("Configuration parameter is no longer supported")
        if any(row.status == "layout_mismatch" for row in observations.values()):
            raise VBusError("Configuration parameter is no longer supported")
    active = {
        slot: tuple(sorted(owner.name for owner in owners if owner.active(values)))
        for slot, owners in links.items()
    }
    eligible = tuple(setting for setting in settings if active.get(setting.weekly_slot))
    if not eligible:
        if reasons is not None:
            for setting in settings:
                owners = links.get(setting.weekly_slot, ())
                reasons[setting.name] = (
                    "inactive"
                    if all(owner.inactive(values) for owner in owners)
                    else "parameter_unavailable"
                )
        return {}
    expected = {
        name: index for setting in eligible for name, index in setting.expected.items()
    }
    packed = {
        setting.name: {
            name: index
            for name, index in setting.expected.items()
            if name != setting.name
        }
        for setting in eligible
    }
    observations = read(expected, packed)
    if allocation_observations is not None:
        # The same grant already read these structural flags to admit packed
        # days. Preserve even negative/refused evidence; do not make native
        # inventory wait for a separate selector rotation.
        for slot in {setting.weekly_slot for setting in eligible}:
            allocation, _ = WeeklyProgram.layout(slot)
            for name, index in allocation.items():
                if expected.get(name) == index and name in observations:
                    allocation_observations[name] = observations[name]
    values = _observed_values(observations, expected)
    if reasons is not None:
        reasons.update(dict.fromkeys(inactive_contracts(eligible, values), "inactive"))
        for setting in eligible:
            row = observations.get(setting.name)
            if row and row.status == "read_refused" and row.index == setting.index:
                reasons.setdefault(setting.name, "read_refused")
            elif row and row.status == "layout_mismatch":
                reasons.setdefault(setting.name, "layout_mismatch")
    result = {}
    for setting in eligible:
        row = observations.get(setting.name)
        if row is None or row.status != "read" or row.index != setting.index:
            continue
        words = row.packed_words
        if (
            len(words) != 3
            or words[0] != row.value
            or any(
                type(word) is not int or not -(2**31) <= word < 2**31 for word in words
            )
        ):
            continue
        slot = setting.weekly_slot
        if complete:
            # Reconciliation must retain malformed but fully observed partial
            # words. Only the live display and initial edit require decoding.
            if not setting.installed_by.matches(values) or not all(
                dep.matches(values) for dep in setting.dependencies
            ):
                continue
        elif not setting.accepts({**values, setting.name: words}):
            continue
        cap = ConfigurationCapability(
            setting,
            controller,
            controller,
            changeset,
            words,
            tuple(sorted(owner.name for owner in links[slot])),
            active[slot],
        )
        result[cap.unique_id] = cap
        if reasons is not None:
            reasons.pop(setting.name, None)
    return result


def _negative_module_registration(rows):
    """Only a normalized exact read of zero withdraws module registration."""
    return any(
        row.status == "read" and type(row.value) is int and row.value == 0
        for row in rows.values()
    )


def _module_flag_evidence(expected, observed):
    """Validate native registration words independently of a physical route."""
    flags = {}
    evidence = {}
    for name, expected_index in expected:
        result = observed[name]
        if result.index is not None and result.index != expected_index:
            result = replace(result, value=None, status="layout_mismatch")
        elif result.status == "read":
            if (
                result.index == expected_index
                and type(result.value) is int
                and result.value in (0, 1)
            ):
                flags[name] = result.value
            else:
                result = replace(result, value=None, status="invalid_value")
        evidence[name] = result
    return flags, evidence


def _group_registration(profile, changeset, group, controller, device, observed):
    """Evaluate the same registration contract for one positively observed group."""
    registration_source = "controller"
    evidence = {}
    if group.flags:
        flags, evidence = _module_flag_evidence(group.flags, observed)
        if any(v == 0 for v in flags.values()):
            return "not_registered_or_present", None, evidence
        if len(flags) == len(group.flags):
            registration_source = "controller_flags"
        else:
            # This is an exact-profile exception to an unsupported lookup,
            # never to explicit negative, refused, invalid or mismatched data.
            activation, presence = (name for name, _ in group.flags)
            if (
                changeset != profile.module_presence_lookup_optional_changeset
                or flags.get(activation) != 1
                or evidence[presence].status != "not_resolved"
                or evidence[presence].index is not None
                or device.address != group.address
                or device.channel != controller.channel
                or device.serial != controller.serial
            ):
                return "registration_unknown", None, evidence
            registration_source = "activation_and_observed_module"
    return "supported", registration_source, evidence


def _relay_parameters(group, numbers):
    expected = {}
    for number in numbers:
        index = group.indices[number - 1]
        expected[group.parameter(number, "Handbetrieb")] = index
        expected[group.parameter(number, "ODrehzahl")] = index - 4
    return expected


def _group_capabilities(group, controller, device, numbers, changeset, values, source):
    expected = _relay_parameters(group, numbers)
    capabilities = {}
    for number in numbers:
        name = group.parameter(number, "Handbetrieb")
        value = values.get(name)
        speed = values.get(group.parameter(number, "ODrehzahl"))
        if value not in OBSERVED_MODES or speed not in (0, 1):
            continue
        cap = RelayCapability(
            group,
            number,
            expected[name],
            changeset,
            controller,
            device,
            bool(speed),
            value,
            source,
        )
        capabilities[cap.unique_id] = cap
    return ("supported" if capabilities else "no_supported_relays"), capabilities


def _read_group(
    session,
    profile,
    changeset,
    group,
    controller,
    device,
    numbers,
    module_flags=None,
    *,
    verify_schema=False,
    catalog=None,
):
    """Read presence and registration before any module relay parameters."""
    flags = dict(group.flags)
    schema = profile.schema_index if verify_schema else None
    expected = {"Schema": schema, **flags} if flags and schema is not None else flags
    observed = (
        session.read_parameter_observations(
            profile.address,
            expected,
            changeset,
            expected=expected,
            **({"schema": schema} if schema is not None else {}),
        )
        if flags
        else {}
    )
    if flags and schema is not None:
        anchor = observed.pop("Schema", None)
        if anchor is None or anchor.index != schema or anchor.status != "read":
            raise VBusError("Unrecognized controller parameter layout")
    status, source, evidence = _group_registration(
        profile, changeset, group, controller, device, observed
    )
    if module_flags is not None and flags:
        module_flags[group.key] = evidence
    if source is None:
        return status, {}
    values = _checked_parameters(
        session,
        profile,
        changeset,
        _relay_parameters(group, numbers),
        schema=schema if not flags else None,
        catalog=None if verify_schema else catalog,
    )
    return _group_capabilities(
        group, controller, device, numbers, changeset, values, source
    )


async def run_parameter_job(hass, function, *args):
    """Keep ownership until a cancelled executor operation has drained."""
    job = asyncio.ensure_future(hass.async_add_executor_job(function, *args))
    try:
        return await asyncio.shield(job)
    except asyncio.CancelledError:
        # Drain even after cancellation; the original cancellation remains
        # the caller's outcome, not any late worker response.
        drained = asyncio.gather(job, return_exceptions=True)
        while not drained.done():
            try:
                await asyncio.shield(drained)
            except asyncio.CancelledError:
                continue
        raise


@asynccontextmanager
async def parameter_read_slot(
    owner,
    api,
    minimum_gap=0,
    *,
    wakeup=None,
    probe_gap=None,
    budgeted=False,
    defer_budget=False,
    admission=None,
    plan_identity=None,
    shared_wait=None,
):
    """Wait outside the owner; recheck optional work before waiting or entry."""
    while True:
        if wakeup is not None and wakeup.is_set():
            yield False
            return
        async with owner:
            if wakeup is not None and wakeup.is_set():
                yield False
                return
            gap = minimum_gap() if callable(minimum_gap) else minimum_gap
            if probe_gap is not None:
                delay = api.parameter_cooldown_remaining(probe_gap=probe_gap)
            elif gap is None:
                # A prioritized read still waits for the transport's base
                # cooldown/backoff, without the optional background gap.
                delay = api.parameter_cooldown_remaining()
            else:
                delay = (
                    api.parameter_cooldown_remaining(gap)
                    if gap or callable(minimum_gap)
                    else 0
                )
            if admission is not None and not admission(delay):
                yield False
                return
            identity = None
            if budgeted or shared_wait is not None:
                identity = plan_identity() if callable(plan_identity) else plan_identity
            if budgeted:
                budget_delay = (
                    api.parameter_load_wait(
                        candidate_cost=api.parameter_candidate_cost(identity)
                    )
                    if plan_identity is not None
                    else api.parameter_load_wait()
                )
                if defer_budget and budget_delay > 0:
                    if shared_wait is not None:
                        shared_wait(identity)
                    yield False
                    return
                delay = max(delay, budget_delay)
            if delay <= 0:
                yield True
                return
            if shared_wait is not None:
                shared_wait(identity)
        if wakeup is None:
            await asyncio.sleep(delay)
        else:
            try:
                await asyncio.wait_for(wakeup.wait(), timeout=delay)
            except TimeoutError:
                pass


async def refresh_relay_modes(
    telemetry,
    lock=None,
    *,
    guard=None,
    initial=False,
    configuration_hints=None,
    catalog=None,
    previous=None,
    scope=None,
    progress=None,
    interrupt_on_failure=False,
    background_gap=None,
    grant_metrics=None,
    admission=None,
    dispatch=None,
    one_physical_grant=False,
    shared_wait=None,
):
    """Serialize each read and its observation commit, yielding between grants."""
    owner = lock if lock is not None else nullcontext()
    physical_attempted = False

    async def read(operation):
        nonlocal physical_attempted
        plan = getattr(operation, "grant_identity", None)
        if one_physical_grant and physical_attempted and plan is not None:
            raise ReadDeferred
        spacing = 0

        def current_gap():
            nonlocal spacing
            gap = background_gap() if callable(background_gap) else background_gap
            spacing = gap or 0
            return gap

        def check_admission(wait):
            if guard is not None:
                guard()
            return (
                admission(wait=wait, continuation=continuation)
                if one_physical_grant
                else admission(wait=wait)
            )

        attempts = 1 if initial or interrupt_on_failure else RELAY_READ_ATTEMPTS
        continuation = None
        attempt = 0
        while True:
            try:
                async with parameter_read_slot(
                    owner,
                    telemetry.api,
                    0
                    if dispatch is not None and plan is None
                    else (current_gap if callable(background_gap) else background_gap),
                    budgeted=background_gap is not None
                    and (dispatch is None or plan is not None),
                    defer_budget=bool(scope and scope.routine and progress),
                    admission=check_admission if admission is not None else None,
                    plan_identity=plan,
                    shared_wait=(
                        shared_wait
                        if continuation is None and plan is not None
                        else None
                    ),
                ) as admitted:
                    if not admitted:
                        raise ReadDeferred
                    if guard is not None and admission is None:
                        guard()
                    if not telemetry.last_update_success:
                        raise VBusTransientError(
                            "Controller telemetry is unavailable", "telemetry"
                        )
                    if grant_metrics is not None:
                        before = telemetry.api.parameter_transport_health() or {}
                        started = monotonic()
                    try:
                        if dispatch is not None and plan is None:
                            return await run_parameter_job(telemetry.hass, operation)
                        if dispatch is not None:
                            return await dispatch(
                                operation, continuation=continuation, plan_identity=plan
                            )
                        return await run_parameter_job(telemetry.hass, operation)
                    finally:
                        if grant_metrics is not None:
                            after = telemetry.api.parameter_transport_health() or {}
                            # The owner is still held: unrelated capture and
                            # foreground grants cannot enter these deltas.
                            sessions = after.get("sessions", 0) - before.get(
                                "sessions", 0
                            )
                            if sessions > 0:
                                physical_attempted = True
                                grant_metrics["sessions"] += sessions
                                if callable(background_gap):
                                    grant_metrics["spacing_seconds"] = (
                                        grant_metrics.get("spacing_seconds", 0)
                                        + sessions * spacing
                                    )
                                grant_metrics["elapsed_seconds"] += (
                                    monotonic() - started
                                )
                                grant_metrics["occupied_seconds"] += max(
                                    0,
                                    after.get("occupied_grant_seconds", 0)
                                    - before.get("occupied_grant_seconds", 0),
                                )
                            grant_metrics["faulted"] |= any(
                                after.get(key, 0) != before.get(key, 0)
                                for key in (
                                    "failed_sessions",
                                    "release_failures",
                                    "read_resync_attempts",
                                )
                            )
            except GrantNotReady:
                # The selected permit never entered. Recheck outside the lock.
                await asyncio.sleep(0)
                continue
            except VBusTransientError as error:
                attempt += 1
                if dispatch is not None:
                    if continuation is not None or error.read_resync is None:
                        if attempt >= attempts or continuation is not None:
                            raise
                    else:
                        # Independent exact fresh-socket continuation. Never
                        # replay a mutation or multiply the nested retry policy.
                        continuation = error.read_resync
                elif attempt >= attempts:
                    raise
                if guard is not None:
                    guard()
                await asyncio.sleep(0)

    arguments = (telemetry.data, configuration_hints, catalog, previous)
    if scope is not None:
        arguments += (scope,)
    bootstrap = initial and scope is None
    batches = telemetry.api.relay_discovery_batches(
        *arguments,
        **({"progressive": True} if progress else {}),
        **({"interrupt_on_failure": True} if interrupt_on_failure else {}),
        **({"bootstrap": True} if bootstrap else {}),
    )
    result = None
    try:
        while True:
            # A queued action may have taken ownership after the last grant.
            # Check its commit before advancing or publishing the old plan,
            # including the final result. No publication inside another action.
            async with owner:
                if guard is not None:
                    guard()
                try:
                    operation = (
                        batches.throw(result)
                        if isinstance(result, (VBusTransientError, ReadDeferred))
                        else batches.send(result)
                    )
                except StopIteration as finished:
                    return finished.value
                if isinstance(operation, RelayDiscovery):
                    if not telemetry.last_update_success:
                        raise VBusTransientError(
                            "Controller telemetry is unavailable", "telemetry"
                        )
                    progress(operation)
                    result = None
                    continue
            try:
                result = await read(operation)
            except ReadDeferred as deferred:
                if grant_metrics is not None:
                    grant_metrics["deferred"] = True
                result = deferred
            except VBusTransientError as error:
                # Preserve the physical fault if a concurrent publication
                # supersedes the generator before it can rethrow this error.
                if grant_metrics is not None and error.phase == "release":
                    grant_metrics["release_error"] = error
                # The existing generator owns partial-scope reconciliation.
                # An interrupted refresh retains its confirmed checkpoint
                # before propagating the original fault.
                result = error
            # No exclusive async or transport owner is held here. A queued
            # action or capture batch can take its normal scheduling turn.
            await asyncio.sleep(0)
    finally:
        batches.close()


def raw_mutation(frame):
    command = Datagram.decode(frame).command
    return command not in (0x1100, 0x1300) and command & 0xFF80 != 0x0300


def parse_raw_command(command, args, address):
    """Build exact datagrams from numeric input or validate supplied wire bytes."""

    def number(token):
        return int(token, 16) if token.lower().startswith("0x") else int(token)

    try:
        if command == "RAW" and len(args) in (1, 2):
            frame = bytes.fromhex(args[0])
            packet = Datagram.decode(frame)
            expected = number(args[1]) if len(args) == 2 else None
        else:
            index = 0
            value = 0
            if command in ("GET", "READBACK") and len(args) <= 1:
                if args and args[0].upper() != "CHANGESET":
                    index = number(args[0])
                code, expected = 0x0300, None
            elif command in ("SET", "SAVE") and len(args) == 2:
                index, value = map(number, args)
                if 0x80000000 <= value <= 0xFFFFFFFF:
                    value -= 0x100000000
                code, expected = (0x0200 if command == "SET" else 0x0400), None
            elif command == "LOOKUP" and len(args) == 1:
                value = number(args[0])
                if 0x80000000 <= value <= 0xFFFFFFFF:
                    value -= 0x100000000
                code, expected = 0x1100, None
            else:
                raise ValueError("Invalid raw command")
            packet = Datagram(address, SELF_ADDRESS, code, index, value)
            frame = packet.encode()
        if (
            packet.source != SELF_ADDRESS
            or packet.destination != address
            or packet.command in (0x0500, 0x0600)
            or (expected is not None and not 0 <= expected <= 0xFFFF)
        ):
            raise ValueError("Raw datagram must target the selected controller/client")
    except (ValueError, VBusError, struct.error) as error:
        raise ValueError(f"Invalid {command}: {error}") from None
    return frame, expected


def parse_protocol_test(script, *, raw_address=None):
    """Validate all commands before acquiring any physical bus grant."""
    if not isinstance(script, str) or len(script) > 4096:
        raise ValueError("Invalid protocol test sequence")
    groups = []
    active = None
    count = 0
    for line in script.splitlines():
        words = line.split("#", 1)[0].split()
        if not words:
            continue
        count += 1
        if count > 64:
            raise ValueError("At most 64 commands per sequence")
        command = words[0].upper()
        args = words[1:]
        if command == "ACQUIRE" and not args and active is None:
            active = []
        elif (
            command == "RELEASE"
            and not args
            and active is not None
            and (active or raw_address is not None)
        ):
            groups.append(("grant", tuple(active)))
            active = None
        elif command == "WAIT" and len(args) == 1 and active is None:
            try:
                delay = float(args[0])
            except ValueError:
                raise ValueError("WAIT requires seconds between 0 and 5") from None
            if not 0 <= delay <= 5:
                raise ValueError("WAIT requires seconds between 0 and 5")
            groups.append(("wait", delay))
        elif command == "LISTEN" and len(args) == 1 and active is None:
            try:
                delay = float(args[0])
            except ValueError:
                raise ValueError("LISTEN requires seconds between 0.1 and 5") from None
            if not 0.1 <= delay <= 5:
                raise ValueError("LISTEN requires seconds between 0.1 and 5")
            groups.append(("listen", delay))
        elif active is not None and len(active) < 12:
            if raw_address is not None:
                active.append(parse_raw_command(command, args, raw_address))
            elif command in ("GET", "READBACK") and not args:
                active.append(("GET", None))
            elif command == "GET" and [arg.upper() for arg in args] == ["CHANGESET"]:
                active.append(("CHANGESET", None))
            elif command in ("SET", "EXPECT") and len(args) == 1:
                option = args[0].capitalize()
                if option not in MODE_VALUES:
                    raise ValueError("Unknown relay mode")
                active.append((command, option))
            else:
                raise ValueError(f"Invalid command on line {count}")
        else:
            raise ValueError(f"Invalid command or grant boundary on line {count}")
    if active is not None or not groups or len(groups) > 12:
        raise ValueError("Use complete ACQUIRE/RELEASE groups (maximum 12 steps)")
    return tuple(groups)


class RelayParameters:
    """One serialized owner for all relay groups on the controller."""

    def __init__(self, host, password, *, keep_connected=False, maximum_load=0):
        self.host = host
        self.password = password
        self.keep_connected = keep_connected
        self._lock = RLock()
        self._native_grant_owner = None
        self._connection_context = None
        self._connection_session = None
        self._post_write_recovery = False
        self._test_observer = None
        # A separate receive-only connection is never part of a grant.
        self.fresh_grants = False
        self._passive_lock = RLock()
        self._passive_context = None
        self._passive_snapshot = None
        self._passive_suspended = False
        self._passive_closed = False
        self._next_session = 0.0
        self._last_session_end = None
        self._last_read_released = False
        self._timing_profile = None
        self.maximum_load = (
            maximum_load
            if type(maximum_load) is int and maximum_load in VBUS_LOAD_LIMITS
            else 0
        )
        self._load_started = monotonic()
        self._load_observation = ((), 0.0)
        self._load_censored = ()
        self._unresolved_grant = None
        self._rejected_timing = None
        self._failure_streak = 0
        self._health = {
            "sessions": 0,
            "physical_grants": 0,
            "healthy_physical_grants": 0,
            "lookup_requests": 0,
            "read_requests": 0,
            "lookup_cache_hits": 0,
            "tcp_connections": 0,
            "reused_connections": 0,
            "successful_sessions": 0,
            "failed_sessions": 0,
            "release_attempts": 0,
            "release_failures": 0,
            "release_deadline_misses": 0,
            "release_unconfirmed_sessions": 0,
            "release_recoveries": 0,
            "physical_recovery_pending": False,
            "recent_sessions": (),
            "occupied_grant_seconds": 0.0,
            "read_resync_attempts": 0,
            "read_resync_successes": 0,
            "other_live_packets": 0,
            "other_release_offers": 0,
            "last_release_confirmation": None,
            "failure_counts": {},
            "phase_timings": {},
            "last_failure": None,
            "last_acquisition": None,
            "last_failed_acquisition": None,
            "post_write_recovery": False,
            "last_write_evidence": None,
            "active_session_started_at": None,
            "last_session_started_at": None,
            "last_session_finished_at": None,
        }

    def gateway_channels(self):
        """Use the existing owner for the DL3 command-mode inventory."""
        with self._lock:
            return read_gateway_channels(self.host, self.password)

    def gateway_channel(self, channel):
        """Keep selected DL3 route discovery under the same transport owner."""
        with self._lock:
            return read_gateway_channel(self.host, self.password, channel)

    def transport_health(self):
        """Return an immutable snapshot without blocking the event loop."""
        return self._health

    def broadcast_snapshot(self, *, include_routes=False):
        """Observe one reader without waiting for the grant or connection lock."""
        if self.fresh_grants:
            receive = self._passive_snapshot
            if receive is None:
                return None
            snapshot = receive(include_routes=True) if include_routes else receive()
            return snapshot if receive is self._passive_snapshot else None
        session = self._connection_session
        if session is None:
            return None
        snapshot = session.broadcast_snapshot(include_routes=include_routes)
        return snapshot if session is self._connection_session else None

    def _close_passive(self):
        """Detach observation before closing, under the passive lifecycle lock."""
        context = self._passive_context
        self._passive_context = None
        self._passive_snapshot = None
        if context is not None:
            context.__exit__(None, None, None)

    def refresh_passive_connection(self, on_activity=None):
        """Maintain the single receive-only socket and its ingress notification."""
        with self._passive_lock:
            if not self.fresh_grants or self._passive_suspended or self._passive_closed:
                self._close_passive()
                return
            if (
                self._passive_snapshot is not None
                and self._passive_snapshot() is not None
            ):
                return
            self._close_passive()
            context = open_passive_vbus(
                self.host, self.password, broadcast=True, on_activity=on_activity
            )
            try:
                receive = context.__enter__()
            except (OSError, VBusError):
                # HTTP remains authoritative. Never borrow the active writer.
                return
            self._passive_context = context
            self._passive_snapshot = receive

    def suspend_passive(self):
        """An explicit engineering experiment owns the observer slot."""
        with self._passive_lock:
            self._passive_suspended = True
            self._close_passive()

    def resume_passive(self):
        """Permit the existing telemetry lifecycle to reconnect after the test."""
        with self._passive_lock:
            self._passive_suspended = False

    def close_passive(self):
        """Prevent late reconnect on shutdown, independently of active cleanup."""
        with self._passive_lock:
            self._passive_closed = True
            self._close_passive()

    def timing(self):
        """Effective timing, without acquiring a transport grant."""
        profile = self._timing_profile
        retain = self.keep_connected or self.fresh_grants
        return {
            "communication_load": self.communication_load(),
            "minimum_cooldown_seconds": 0,
            "default_idle_seconds": SESSION_IDLE_SECONDS,
            "cooldown_seconds": self._cooldown(),
            "healthy_cooldown_seconds": profile["gap"]
            if profile
            else SESSION_GAP_SECONDS,
            "background_gap_seconds": profile["gap"] if profile else None,
            "idle_seconds": None if retain else 0,
            "verified_reuse_window_seconds": (
                profile["idle"] if profile and retain else None
            ),
            "connection_retention": "until_fault_or_unload" if retain else "per_grant",
            "report": profile["report"] if profile else None,
            "rejected_report": self._rejected_timing,
        }

    def configure_timing(self, profile):
        """Apply verified timing only at the existing serialized grant boundary."""
        if profile and (
            profile["report"] == self._rejected_timing
            or not 0 <= profile["gap"] <= 5
            or not profile["gap"] < profile["idle"] <= SESSION_IDLE_SECONDS
        ):
            profile = None
        self._timing_profile = dict(profile) if profile else None

    @staticmethod
    def _occupied_seconds(intervals, now):
        """Own grant time including release verification, not total bus traffic."""
        return sum(
            max(0, min(end, now) - max(start, now - LOAD_WINDOW_SECONDS))
            for start, end in intervals
        )

    def _load_target(self):
        # A scalar benchmark's occupancy is not a capacity limit for other
        # workloads. Automatic pacing is the verified gap between grants.
        return self.maximum_load / 100 if self.maximum_load else None

    def communication_load(self):
        intervals, _ = self._load_observation
        now = monotonic()
        window = min(LOAD_WINDOW_SECONDS, max(0, now - self._load_started))
        occupied = self._occupied_seconds(intervals, now)
        target = self._load_target()
        benchmark = (
            self._timing_profile.get("load_fraction") if self._timing_profile else None
        )
        return {
            "maximum_percent": self.maximum_load or None,
            "target_percent": round(target * 100, 2) if target is not None else None,
            "benchmark_percent": (
                round(benchmark * 100, 2) if benchmark is not None else None
            ),
            "window_seconds": round(window, 3),
            "occupied_seconds": round(occupied, 3),
            "observed_percent": (
                round(100 * occupied / window, 2)
                if self._health["sessions"] and window > 0
                else None
            ),
            "basis": "own_grants_including_release_verification",
            "censored": bool(
                self._unresolved_grant
                or any(
                    end > now - LOAD_WINDOW_SECONDS for _, end in self._load_censored
                )
            ),
        }

    def bind_grant_owner(self, coordinator):
        """Install the single native owner before enabling active parameter access."""
        with self._lock:
            if self._native_grant_owner not in (None, coordinator):
                raise GrantPermitViolation(
                    "Parameter transport already has a native owner"
                )
            self._native_grant_owner = coordinator

    def wake_offer_wait(self):
        """Wake an existing offer wait without acquiring the transport owner."""
        session = self._connection_session
        if session is not None:
            session.wake_offer_wait()

    def execute_permitted(self, permit, operation, *args, **kwargs):
        """Dispatch one exact owner-authorized operation, not a second owner."""
        if permit.authority.transport is not self:
            raise GrantPermitViolation("Grant permit belongs to a different transport")
        with permit_execution(permit):
            completed = False
            try:
                result = operation(*args, **kwargs)
                completed = True
                return result
            finally:
                if permit.disposition is None:
                    if permit.attempted:
                        raise GrantPermitViolation(
                            "Physical attempt has no terminal disposition"
                        )
                    identity = permit.authority.plan_identity
                    context = (
                        (identity, self._cost_context())
                        if identity is not None
                        else None
                    )
                    self._record_no_entry(
                        permit,
                        context,
                        None,
                        "no_entry" if completed else "pre_entry_exception",
                    )

    def _cost_context(self):
        timing = self._timing_profile
        return (
            self.fresh_grants,
            self.keep_connected,
            timing["report"] if timing else None,
            self._cooldown(),
            self._post_write_recovery,
        )

    def qualified_cost(self, identity):
        """Return separate occupied and service costs only for compatible evidence."""
        return compatible_cost(
            self._health["recent_sessions"],
            (identity, self._cost_context()),
        )

    def candidate_cost(self, identity):
        """Conservative ordinary admission for the exact compatible plan.

        Unknown cost is not zero: the existing drained-budget exception
        permits a single bounded grant so it can establish real evidence.
        """
        estimate = self.qualified_cost(identity)
        return estimate[0] if estimate is not None else LOAD_WINDOW_SECONDS

    def load_wait(self, *, candidate_cost=None):
        """Admit ordinary work when a grant fits the explicit rolling budget.

        Necessary control and recovery bypass admission. An individual grant
        may exceed the target; allow it once the previous budget has drained.
        """
        intervals, last_cost = self._load_observation
        target = self._load_target()
        if target is None:
            return 0
        now = monotonic()
        intervals = (
            *intervals,
            *(
                (start, end)
                for start, end in self._load_censored
                if end > now - LOAD_WINDOW_SECONDS
            ),
        )
        if not intervals:
            return 0
        # Exact candidate estimate; unknown native cost is conservatively
        # represented by a full window from candidate_cost().
        cost = last_cost if candidate_cost is None else candidate_cost
        return rolling_wait(intervals, now, target, cost, LOAD_WINDOW_SECONDS)

    def load_history(self):
        if (
            self._health["active_session_started_at"] is not None
            or self._unresolved_grant is not None
            or any(
                end > monotonic() - LOAD_WINDOW_SECONDS
                for _, end in self._load_censored
            )
        ):
            return None
        return self._load_observation[0]

    def _confirm_physical_recovery(self, master):
        if self._unresolved_grant is None:
            return
        expected, since = self._unresolved_grant
        if expected is None or expected != master:
            raise VBusError("VBus recovery owner is not confirmed")
        now = monotonic()
        self._load_censored = (
            *(
                (start, end)
                for start, end in self._load_censored
                if end > now - LOAD_WINDOW_SECONDS
            ),
            (since, now),
        )
        self._unresolved_grant = None
        self._health = {**self._health, "physical_recovery_pending": False}
        permit = active_permit()
        if permit is not None and permit.authority.kind is not None:
            cost = self.candidate_cost(permit.authority.plan_identity)
            if self.load_wait(candidate_cost=cost) > 0:
                raise GrantNotReady("Communication budget changed after recovery")

    def cooldown_remaining(self, minimum_gap=0, *, probe_gap=None):
        # Only a successful, positively released read may bypass its
        # conservative healthy guard for a controlled read-only trial.
        # An outstanding failure or write guard remains authoritative.
        if probe_gap is not None and self._timing_probe_gap_eligible():
            gap = max(probe_gap, minimum_gap)
            return max(0, self._last_session_end + gap - monotonic())
        if not self._next_session:
            return 0
        if self._last_session_end is not None:
            deadline = max(
                self._next_session,
                self._last_session_end + max(minimum_gap, self._cooldown()),
            )
        else:
            deadline = self._next_session + max(0, minimum_gap - self._cooldown())
        return max(0, deadline - monotonic())

    def _timing_probe_gap_eligible(self):
        return bool(
            self._last_read_released
            and not self._failure_streak
            and self._last_session_end is not None
        )

    def _cooldown(self):
        if not self._failure_streak:
            profile = self._timing_profile
            return profile["gap"] if profile else SESSION_GAP_SECONDS
        return max(
            SESSION_GAP_SECONDS,
            SESSION_FAILURE_GAPS[
                min(self._failure_streak, len(SESSION_FAILURE_GAPS)) - 1
            ],
        )

    def _close_connection(self):
        """Close only under the existing owner lock."""
        context = self._connection_context
        self._connection_context = None
        self._connection_session = None
        if context is not None:
            context.__exit__(None, None, None)

    def close(self):
        """Drain both the normal socket and any explicitly started observer."""
        with self._lock:
            observer = self._test_observer
            self._test_observer = None
            try:
                self._close_connection()
            finally:
                if observer is not None:
                    context, snapshot = observer
                    try:
                        evidence = snapshot()
                    finally:
                        context.__exit__(None, None, None)
            return evidence if observer is not None else None

    def _record_session(
        self,
        session,
        error,
        elapsed,
        connect_seconds,
        cooldown_wait,
        *,
        reused=False,
        mutation=False,
        plan_identity=None,
    ):
        permit = active_permit()
        previous = self._health
        phases = {
            "session": elapsed,
            "connect_and_auth": connect_seconds,
            "cooldown_wait": cooldown_wait,
        }
        real_session = session is not None and isinstance(session.phase_seconds, dict)
        occupied = 0.0
        grants = ()
        if real_session:
            phases.update(session.phase_seconds)
            grants = tuple(getattr(session, "grant_intervals", ()))
            intervals, last_cost = self._load_observation
            now = monotonic()
            intervals = tuple(
                (start, end)
                for start, end in (*intervals, *grants)
                if end > now - LOAD_WINDOW_SECONDS
            )
            if grants:
                occupied = sum(end - start for start, end in grants)
                last_cost = occupied
            self._load_observation = intervals, last_cost
        timings = dict(previous["phase_timings"])
        for phase, seconds in phases.items():
            old = timings.get(phase, {})
            timings[phase] = {
                "count": old.get("count", 0) + 1,
                "last_seconds": round(seconds, 3),
                "max_seconds": max(old.get("max_seconds", 0), round(seconds, 3)),
                "total_seconds": round(old.get("total_seconds", 0) + seconds, 6),
            }
        counts = dict(previous["failure_counts"])
        failure = previous["last_failure"]
        deferred = isinstance(error, GrantNotReady)
        if error is not None and not deferred:
            code = ERROR_CODES.get(str(error), "parameter_error")
            counts[code] = counts.get(code, 0) + 1
            failure = {
                "error": code,
                "phase": getattr(error, "phase", None),
                "observed_at": datetime.now(UTC).isoformat(),
            }
        finished_at = datetime.now(UTC).isoformat()
        acquisition = (
            session.acquisition_stats
            if real_session and isinstance(session.acquisition_stats, dict)
            else None
        )
        physical_count = len(grants)
        occupied_censored = bool(
            physical_count and real_session and session.release_failed is True
        )
        entry_uncertain = bool(real_session and session.acquisition_uncertain)
        acquisition_censored = (
            session.acquisition_censored_interval if real_session else None
        )
        if acquisition_censored is not None:
            now = monotonic()
            self._load_censored = (
                *(
                    (start, end)
                    for start, end in self._load_censored
                    if end > now - LOAD_WINDOW_SECONDS
                ),
                acquisition_censored,
            )
        if occupied_censored or entry_uncertain:
            master = (
                session.acquisition_stats.get("master_address")
                if isinstance(session.acquisition_stats, dict)
                else None
            )
            since = (
                grants[-1][1]
                if occupied_censored
                else session.acquisition_dispatched_at
            )
            if since is None:
                raise GrantPermitViolation("Uncertain physical entry has no time bound")
            self._unresolved_grant = (master, since)
        # A successful connection or plan is not a grant. A safely released
        # refusal is a completed physical turn, but a response/transport
        # exception and late/unconfirmed release never earn that credit.
        healthy_grant = bool(
            physical_count == 1
            and occupied > 0
            and error is None
            and session.release_failed is False
            and session.release_deadline_misses == 0
            and session.release_confirmation
            in ("controller_offer", "controller_live_packet")
        )
        wire = session.wire_diagnostics() if real_session else None
        if isinstance(wire, dict):
            wire = {
                **wire,
                "connection_epoch": previous["tcp_connections"] + int(not reused),
                "session_finished_at": finished_at,
            }
        else:
            wire = None
        self._health = {
            **previous,
            "last_wire_trace": wire,
            "post_write_recovery": self._post_write_recovery,
            "last_write_evidence": (
                {
                    "finished_at": finished_at,
                    "acknowledgements": session.write_acknowledgements,
                    "same_grant_readbacks": session.verified_writes,
                    "release_confirmation": session.release_confirmation,
                    "error": failure if error is not None else None,
                }
                if real_session and session.mutation_requests > 0
                else previous.get("last_write_evidence")
            ),
            "last_failed_wire_trace": (
                wire
                if error is not None and not deferred and wire is not None
                else previous.get("last_failed_wire_trace")
            ),
            "last_successful_mutation_wire_trace": (
                wire
                if mutation
                and error is None
                and wire is not None
                and session.mutation_requests > 0
                else previous.get("last_successful_mutation_wire_trace")
            ),
            "active_session_started_at": None,
            "last_session_started_at": previous["active_session_started_at"],
            "last_session_finished_at": finished_at,
            "recent_outcomes": (
                previous.get("recent_outcomes", ())
                if deferred
                else (
                    *previous.get("recent_outcomes", ())[-99:],
                    (finished_at, error is not None),
                )
            ),
            "last_acquisition": acquisition or previous["last_acquisition"],
            "last_failed_acquisition": (
                acquisition
                if acquisition is not None
                and not deferred
                and not acquisition["confirmed_grants"]
                else previous["last_failed_acquisition"]
            ),
            "recent_sessions": (
                *previous["recent_sessions"][-31:],
                {
                    "finished_at": finished_at,
                    "attempt_id": previous["sessions"] + 1,
                    "permit_id": permit.authority.attempt_id if permit else None,
                    "base_priority": permit.authority.base_priority if permit else None,
                    "effective_priority": (
                        permit.authority.effective_priority if permit else None
                    ),
                    "request_kind": permit.authority.kind if permit else None,
                    "hard_reason": permit.authority.hard_reason if permit else None,
                    "acquisition_attempted": permit.attempted if permit else None,
                    "plan_identity": plan_identity,
                    "physical_grants": physical_count,
                    "healthy_grant": healthy_grant,
                    "semantic_completion": (
                        permit.completion.receipt()
                        if permit and permit.completion is not None
                        else None
                    ),
                    "occupied_seconds": occupied,
                    "timing_probe_gap": (
                        session.timing_probe_gap if healthy_grant else None
                    ),
                    "grant_intervals": () if occupied_censored else grants,
                    "observed_occupied_intervals": grants,
                    "occupied_censored": occupied_censored,
                    "entry_uncertain": entry_uncertain,
                    "acquisition_censored_interval": acquisition_censored,
                    "operation": "mutation" if mutation else "read",
                    "reused_connection": reused,
                    "success": error is None,
                    "deferred": deferred,
                    "failure": failure if error is not None and not deferred else None,
                    "acquisition": acquisition,
                    "read_requests": session.read_requests if real_session else 0,
                    "lookup_requests": session.lookup_requests if real_session else 0,
                    "mutation_requests": session.mutation_requests
                    if real_session
                    else 0,
                    "release_attempts": session.release_attempts if real_session else 0,
                    "release_confirmation": (
                        session.release_confirmation if real_session else None
                    ),
                    "release_deadline_misses": (
                        session.release_deadline_misses if real_session else None
                    ),
                    "release_unconfirmed": (
                        session.release_failed
                        if real_session and "release" in phases
                        else None
                    ),
                    "release_recovered": bool(
                        real_session and session.release_recoveries
                    ),
                    "release_offer": (session.release_offer if real_session else None),
                    "phase_seconds": {k: round(v, 3) for k, v in phases.items()},
                },
            ),
            "sessions": previous["sessions"] + 1,
            "physical_grants": previous["physical_grants"] + physical_count,
            "healthy_physical_grants": previous["healthy_physical_grants"]
            + int(healthy_grant),
            "lookup_requests": previous["lookup_requests"]
            + (session.lookup_requests if real_session else 0),
            "read_requests": previous["read_requests"]
            + (session.read_requests if real_session else 0),
            "lookup_cache_hits": previous["lookup_cache_hits"]
            + (session.lookup_cache_hits if real_session else 0),
            "tcp_connections": previous["tcp_connections"]
            + int(session is not None and not reused),
            "reused_connections": previous["reused_connections"] + int(reused),
            "occupied_grant_seconds": previous["occupied_grant_seconds"] + occupied,
            "successful_sessions": previous["successful_sessions"] + (error is None),
            "failed_sessions": previous["failed_sessions"]
            + (error is not None and not deferred),
            "release_attempts": previous["release_attempts"]
            + (session.release_attempts if real_session else 0),
            "release_failures": previous["release_failures"]
            + (
                int(session.release_failed or session.release_deadline_misses > 0)
                if real_session
                else 0
            ),
            "release_deadline_misses": previous["release_deadline_misses"]
            + (session.release_deadline_misses if real_session else 0),
            "release_unconfirmed_sessions": previous["release_unconfirmed_sessions"]
            + int(real_session and session.release_failed is True),
            "release_recoveries": previous["release_recoveries"]
            + (session.release_recoveries if real_session else 0),
            "physical_recovery_pending": self._unresolved_grant is not None,
            "read_resync_attempts": previous["read_resync_attempts"]
            + (session.read_resync_attempts if real_session else 0),
            "read_resync_successes": previous["read_resync_successes"]
            + (session.read_resync_successes if real_session else 0),
            "other_live_packets": previous["other_live_packets"]
            + (session.other_live_packets if real_session else 0),
            "other_release_offers": previous["other_release_offers"]
            + (session.other_release_offers if real_session else 0),
            "last_release_confirmation": (
                session.release_confirmation
                if real_session and "release" in phases
                else previous["last_release_confirmation"]
            ),
            "failure_counts": counts,
            "phase_timings": timings,
            "last_failure": failure,
            "consecutive_transport_failures": self._failure_streak,
            "cooldown_seconds": self._cooldown(),
        }
        if permit is not None:
            permit.finish(self._health["recent_sessions"][-1])

    @staticmethod
    def _record_no_entry(permit, plan_context, mutation, reason):
        permit.finish(
            {
                "permit_id": permit.authority.attempt_id,
                "base_priority": permit.authority.base_priority,
                "effective_priority": permit.authority.effective_priority,
                "request_kind": permit.authority.kind,
                "hard_reason": permit.authority.hard_reason,
                "plan_identity": plan_context,
                "acquisition_attempted": False,
                "physical_grants": 0,
                "healthy_grant": False,
                "occupied_seconds": 0.0,
                "occupied_censored": False,
                "entry_uncertain": False,
                "operation": (
                    None if mutation is None else "mutation" if mutation else "read"
                ),
                "success": False,
                "failure": reason,
            }
        )

    @contextmanager
    def _session(
        self,
        address,
        *,
        acquire=True,
        reuse=False,
        mutation=False,
        probe_gap=None,
        test_trace=None,
        test_index=None,
        test_stop=None,
        raw_test=False,
        plan_identity=None,
    ):
        """Serialize grants; retain only a positively released connection."""
        with self._lock:
            permit = active_permit()
            if self._native_grant_owner is not None and (
                permit is None
                or permit.authority.coordinator is not self._native_grant_owner
            ):
                raise GrantPermitViolation(
                    "Native parameter access requires its owner's permit"
                )
            if permit is not None and permit.authority.plan_identity is not None:
                if (
                    plan_identity is not None
                    and plan_identity != permit.authority.plan_identity
                ):
                    raise GrantPermitViolation(
                        "Grant permit does not match the physical plan"
                    )
                plan_identity = permit.authority.plan_identity
            plan_context = (
                (plan_identity, self._cost_context())
                if plan_identity is not None
                else None
            )
            waiting = monotonic()
            if probe_gap is not None and (
                not reuse or mutation or not 0 <= probe_gap <= 5
            ):
                raise ValueError("Invalid read-only timing trial")
            probe_gap_applied = (
                probe_gap is not None and self._timing_probe_gap_eligible()
            )
            delay = self.cooldown_remaining(probe_gap=probe_gap)
            if permit is not None:
                permit.claim_session(self, mutation=mutation)
                if delay > 0:
                    self._record_no_entry(
                        permit, plan_context, mutation, "grant_not_ready"
                    )
                    raise GrantNotReady("Grant opportunity changed before entry")

            if delay > 0:
                if test_stop is not None:
                    if test_stop.wait(delay):
                        raise VBusError("Protocol test stopped")
                else:
                    sleep(delay)
            if test_stop is not None and test_stop.is_set():
                if permit is not None:
                    self._record_no_entry(
                        permit, plan_context, mutation, "protocol_test_stopped"
                    )
                raise VBusError("Protocol test stopped")
            started = monotonic()
            inter_grant = (
                max(0, started - self._last_session_end)
                if self._last_session_end is not None
                else None
            )
            self._health = {
                **self._health,
                "active_session_started_at": datetime.now(UTC).isoformat(),
            }
            connect_seconds = None
            session = None
            failure = None
            reused = False
            retain = reuse and (
                test_trace is not None or self.keep_connected or self.fresh_grants
            )
            try:
                if not retain:
                    self._close_connection()
                if self._connection_session is not None:
                    try:
                        self._connection_session.prepare_for_grant()
                    except VBusTransientError:
                        # No grant or command has started; open a fresh socket.
                        self._close_connection()
                    else:
                        reused = True
                if self._connection_session is None:
                    options = {"post_data_crlf": True} if self.fresh_grants else {}
                    if test_trace is not None:
                        options["test_route"] = (address, test_index)
                    context = open_vbus(self.host, self.password, **options)
                    self._connection_session = context.__enter__()
                    self._connection_context = context
                session = self._connection_session
                session.single_release = self.fresh_grants
                session.post_write_recovery = (
                    self.fresh_grants or raw_test
                ) and self._post_write_recovery
                connect_seconds = 0.0 if reused else monotonic() - started
                if reused:
                    session.reset_operation_metrics()
                session.timing_probe_gap = probe_gap if probe_gap_applied else None
                session.grant_attempt_guard = permit.claim_attempt if permit else None
                session.grant_wait_guard = permit.check_entry if permit else None
                session.grant_entry_guard = permit.claim_entry if permit else None
                session.grant_recovery_guard = self._confirm_physical_recovery
                if test_trace is not None:
                    session.begin_test_trace(address, test_index)
                if test_stop is not None and test_stop.is_set():
                    raise VBusError("Protocol test stopped")
                if acquire:
                    grant = (
                        session.bus(address, raw_test=True)
                        if raw_test
                        else session.bus(address)
                    )
                    with grant:
                        yield session
                else:
                    yield session
            except BaseException as error:
                failure = error
                if (
                    isinstance(error, VBusTransientError)
                    or str(error).startswith("VBus write outcome uncertain")
                    or (session is not None and session.release_failed is True)
                ):
                    self._failure_streak += 1
                    if self._timing_profile:
                        self._rejected_timing = self._timing_profile["report"]
                        self._timing_profile = None
                raise
            else:
                if acquire or test_trace is None:
                    self._failure_streak = 0
            finally:
                if session is not None:
                    session.grant_attempt_guard = None
                    session.grant_wait_guard = None
                    session.grant_entry_guard = None
                    session.grant_recovery_guard = None
                if session is not None and (self.fresh_grants or raw_test):
                    # A dispatched mutation may slow the next grant even on a
                    # fresh socket. Never clear this evidence on transport error.
                    if mutation and session.mutation_requests:
                        self._post_write_recovery = True
                    elif (
                        self._post_write_recovery
                        and failure is None
                        and session.release_failed is False
                        and session.release_confirmation
                        in ("controller_offer", "controller_live_packet")
                        and isinstance(session.phase_seconds, dict)
                        and session.phase_seconds.get("acquire", float("inf"))
                        <= BUS_OFFER_SECONDS
                        and session.phase_seconds.get("release", float("inf"))
                        <= CONTROLLER_INACTIVITY_SECONDS
                    ):
                        # A slow but valid readback is not normal bus cadence.
                        self._post_write_recovery = False
                if test_trace is not None and session is not None:
                    test_trace["active"] = session.end_test_trace(
                        retain=retain and failure is None
                    )
                    test_trace["reused_tcp"] = reused
                    test_trace["acquisition"] = session.acquisition_stats
                    test_trace["release_confirmation"] = session.release_confirmation
                    test_trace["mutation_requests"] = session.mutation_requests
                    test_trace["post_write_recovery"] = session.post_write_recovery
                    test_trace["recovery_pending"] = self._post_write_recovery
                    test_trace["write_acknowledgements"] = (
                        session.write_acknowledgements
                    )
                    test_trace["same_grant_readbacks"] = session.verified_writes
                if not (
                    retain
                    and failure is None
                    and session is not None
                    and session.release_failed is False
                    and (
                        not acquire
                        and test_trace is not None
                        or session.release_confirmation
                        in ("controller_offer", "controller_live_packet")
                    )
                ):
                    self._close_connection()
                self._last_read_released = (
                    reuse
                    and not mutation
                    and failure is None
                    and session is not None
                    and session.release_failed is False
                    and session.release_confirmation
                    in ("controller_offer", "controller_live_packet")
                )
                self._last_session_end = monotonic()
                elapsed = self._last_session_end - started
                self._next_session = self._last_session_end + self._cooldown()
                self._record_session(
                    session,
                    failure,
                    elapsed,
                    elapsed if connect_seconds is None else connect_seconds,
                    started - waiting if delay > 0 else 0.0,
                    reused=reused,
                    mutation=mutation,
                    plan_identity=plan_context,
                )
                self._health = {**self._health, "last_inter_grant_seconds": inter_grant}

    def _read_only_session(self, address, operation, *, probe_gap=None):
        """One bounded read-only resync on a fresh TCP reply epoch."""
        resync = False
        permit = active_permit()
        continuation = permit.authority.continuation if permit else None
        retry = isinstance(continuation, ReadResyncContinuation)
        with self._lock:
            try:
                with self._session(
                    address, acquire=False, reuse=True, probe_gap=probe_gap
                ) as session:
                    try:
                        with (
                            session.bus(address),
                            session.read_only_lookup_cache(coalesce_checks=True),
                        ):
                            result = operation(session)
                        if retry:
                            session.read_resync_successes += 1
                    except VBusTransientError as error:
                        resync = (
                            error.phase == "response"
                            and session.release_failed is False
                            and session.release_confirmation
                            in ("controller_offer", "controller_live_packet")
                        )
                        if resync and not retry:
                            if permit is None:
                                session.read_resync_attempts += 1
                            elif session.release_deadline_misses == 0:
                                session.read_resync_attempts += 1
                                error.read_resync = ReadResyncContinuation(
                                    permit.authority
                                )
                        # The failed session closes before another grant.
                        raise
                if completion := getattr(operation, "semantic_completion", None):
                    self._confirm_semantic_completion(permit, completion(result))
                return result
            except VBusTransientError:
                if not resync or permit is not None:
                    # An admitted native operation returns the exact retry
                    # authority; only isolated legacy callers may loop here.
                    raise
            # A release alone cannot disambiguate a delayed same-key reply.
            # Restart the entire read-only operation on a new socket, never
            # replay any mutation or transfer an uncertain grant.
            with self._session(
                address, acquire=False, reuse=True, probe_gap=probe_gap
            ) as session:
                with (
                    session.bus(address),
                    session.read_only_lookup_cache(coalesce_checks=True),
                ):
                    result = operation(session)
                session.read_resync_successes += 1
            if completion := getattr(operation, "semantic_completion", None):
                self._confirm_semantic_completion(permit, completion(result))
            return result

    def _confirm_semantic_completion(self, permit, completion):
        """Attach functional-owner evidence to its already recorded receipt."""
        if permit is None:
            return
        if not isinstance(completion, GrantCompletion):
            raise GrantPermitViolation("Invalid semantic completion evidence")
        permit.confirm_completion(completion)
        disposition = permit.disposition
        if (
            disposition is None
            or disposition.get("physical_grants") != 1
            or disposition.get("permit_id") != permit.authority.attempt_id
        ):
            raise GrantPermitViolation(
                "Semantic completion has no correlated physical receipt"
            )
        attempt_id = disposition["attempt_id"]
        recent = list(self._health["recent_sessions"])
        for index, row in enumerate(recent):
            if row.get("attempt_id") == attempt_id:
                context = row.get("plan_identity")
                if (
                    row.get("permit_id") != permit.authority.attempt_id
                    or not isinstance(context, tuple)
                    or context[0] != completion.plan_identity
                ):
                    raise GrantPermitViolation(
                        "Semantic completion does not match its physical receipt"
                    )
                recent[index] = {**row, "semantic_completion": completion.receipt()}
                permit.disposition = recent[index]
                self._health = {**self._health, "recent_sessions": tuple(recent)}
                return
        raise GrantPermitViolation(
            "Physical receipt expired before semantic completion"
        )

    def discover(
        self,
        telemetry,
        configuration_hints=None,
        catalog=None,
        previous=None,
        scope=None,
        *,
        bootstrap=False,
    ):
        """Run the same grant sequence synchronously for direct API callers."""
        batches = self.discovery_batches(
            telemetry,
            configuration_hints,
            catalog,
            previous,
            scope,
            bootstrap=bootstrap,
        )
        result = None
        try:
            while True:
                try:
                    operation = (
                        batches.throw(result)
                        if isinstance(result, VBusTransientError)
                        else batches.send(result)
                    )
                except StopIteration as finished:
                    return finished.value
                try:
                    result = operation()
                except VBusTransientError as error:
                    result = error
        finally:
            batches.close()

    def planned_discovery_grants(
        self, telemetry, *, configuration_hints=None, catalog=None, previous, scope
    ):
        """Describe decidable grants, or only the first physical header identity."""
        batches = self.discovery_batches(
            telemetry,
            configuration_hints=configuration_hints,
            catalog=catalog,
            previous=previous,
            scope=scope,
            describe_plan=True,
        )
        try:
            try:
                operation = next(batches)
            except StopIteration as finished:
                return () if finished.value and finished.value.controller else None
            identity = getattr(operation, "grant_identity", None)
            if identity is not None:
                return ((identity, ()),)
            try:
                operation = batches.send(operation())
            except StopIteration:
                return ()
            sequence = getattr(operation, "grant_sequence", None)
            if sequence is not None:
                return sequence
            identity = getattr(operation, "grant_identity", None)
            return ((identity, ()),) if identity is not None else None
        finally:
            batches.close()

    def discovery_batches(
        self,
        telemetry,
        configuration_hints=None,
        catalog=None,
        previous=None,
        scope=None,
        *,
        progressive=False,
        interrupt_on_failure=False,
        bootstrap=False,
        describe_plan=False,
    ):
        """Plan successive dependency-complete grants for the existing owner."""
        inventory = device_inventory(telemetry)
        profile, controller = find_profile(inventory)
        if profile is None:
            return RelayDiscovery(None, {}, {})
        # Physical ownership is structural evidence, not a live parameter
        # value. Only a unique same-controller owner can project a setting.
        physical_owners = {
            device.address: device
            for device in inventory
            if device.serial == controller.serial
            and find_device(inventory, device.address) == device
        }
        owner_context = tuple(sorted(physical_owners.items()))

        def observed_contracts(contracts):
            return tuple(
                setting
                for setting in contracts
                if (setting.owner_address or profile.address) in physical_owners
            )

        def read_registration(session, changeset, registry, physical_flags=()):
            flags = dict(
                pair for slot_flags in registry.values() for pair in slot_flags
            )
            flags.update(physical_flags)
            observations = (
                session.read_parameter_observations(
                    profile.address, flags, changeset, expected=flags
                )
                if flags
                else {}
            )
            return observations, {
                slot: _module_flag_evidence(expected, observations)[1]
                for slot, expected in registry.items()
            }

        def read_relays(session, changeset, *, registry=None):
            capabilities = {}
            status = {}
            observed_groups = []
            for group in profile.groups:
                device = find_device(inventory, group.address)
                if device is None or device.serial != controller.serial:
                    status[group.key] = "not_observed_or_ambiguous"
                    continue
                observed_groups.append((group, device))
            observations, module_flags = read_registration(
                session,
                changeset,
                registry or {},
                (flag for group, _ in observed_groups for flag in group.flags),
            )
            for key, rows in module_flags.items():
                if key in status and _negative_module_registration(rows):
                    status[key] = "not_registered_or_present"
            confirmed = []
            expected = {}
            for group, device in observed_groups:
                status[group.key], source, evidence = _group_registration(
                    profile, changeset, group, controller, device, observations
                )
                if group.flags:
                    module_flags[group.key] = evidence
                if source is None:
                    continue
                numbers = range(1, len(group.indices) + 1)
                confirmed.append((group, device, numbers, source))
                expected.update(_relay_parameters(group, numbers))
            # All groups share this same read-only grant and controller layout.
            # Group registration and every exact mode/role still read live.
            values = (
                _checked_parameters(
                    session,
                    profile,
                    changeset,
                    expected,
                    catalog=(
                        catalog
                        if not session.post_write_recovery
                        and not (scope and scope.control_recovery)
                        else None
                    ),
                )
                if expected
                else {}
            )
            for group, device, numbers, source in confirmed:
                status[group.key], relays = _group_capabilities(
                    group, controller, device, numbers, changeset, values, source
                )
                capabilities.update(relays)
            return capabilities, status, module_flags

        def read_selectors(session, changeset, contracts, *, requested_names=None):
            selector_hints = {}
            selector_times = {}
            fresh_selectors = {}
            batch = {}
            cursor = 0
            selectors = []
            selector_backlog = False
            plan = None
            # A completed capture is historical. Rotate a small number of
            # exact, authorized selectors through normal polling so a native
            # installer change is discovered without a new 12,812-item scan.
            cached_selectors = frozenset()
            if catalog is not None or requested_names is not None:
                exact_catalog = (
                    catalog
                    if isinstance(catalog, Catalog)
                    and changeset == profile.configuration_changeset
                    and catalog.matches(profile.address, changeset)
                    else None
                )
                base_selectors = selector_layout(profile, contracts, exact_catalog)
                hardware_groups = {
                    group.key
                    for group in profile.groups
                    if (device := physical_owners.get(group.address)) is not None
                    and device.channel == controller.channel
                }
                selectors = base_selectors
                observed_settings = (
                    previous.native_observed_setting_names(exact_catalog)
                    if previous is not None
                    and previous.controller == controller
                    and previous.changeset == changeset
                    else set()
                )
                if (
                    previous is not None
                    and previous.controller == controller
                    and previous.changeset == changeset
                ):
                    plan = previous.selector_plan
                    if plan is None or not plan.reusable_for(
                        base_selectors,
                        exact_catalog,
                        profile,
                        previous.selector_hints,
                        observed_settings,
                        hardware_groups,
                    ):
                        plan = selector_read_plan(
                            base_selectors,
                            exact_catalog,
                            previous.selector_hints,
                            profile=profile,
                            observed_settings=observed_settings,
                            hardware_groups=hardware_groups,
                        )
                    selectors = plan.selectors
                    layout = dict(selectors)
                    selector_hints.update(
                        (name, row)
                        for name, row in previous.selector_hints.items()
                        if name in layout
                        and (
                            row.index is None
                            or row.index == layout[name]
                            or row.status == "layout_mismatch"
                        )
                    )
                    selector_times = {
                        name: stamp
                        for name, stamp in previous.selector_observation_times.items()
                        if name in selector_hints
                    }
                    cached_selectors = previous.cached_selectors.intersection(
                        selector_hints
                    )
                    cursor = previous.selector_cursor
                # A compatible capture can seed exact successful historical
                # selector hints, not live coverage or command permission.
                # Unknown or mismatched capture rows still need a live turn.
                historical = {
                    name: row
                    for name, index in selectors
                    if name not in selector_hints
                    and (row := (configuration_hints or {}).get(name)) is not None
                    and row.status == "read"
                    and type(row.index) is int
                    and row.index == index
                    and type(row.value) is int
                    and -(2**31) <= row.value < 2**31
                    and (
                        exact_catalog is None
                        or name not in exact_catalog.packed_weekly_fields
                        or len(row.packed_words) == 3
                        and row.packed_words[0] == row.value
                        and all(type(word) is int for word in row.packed_words)
                    )
                }
                selector_hints.update(historical)
                cached_selectors = cached_selectors.union(historical)
                if plan is None or not plan.matches(selector_hints):
                    plan = selector_read_plan(
                        base_selectors,
                        exact_catalog,
                        selector_hints,
                        profile=profile,
                        observed_settings=observed_settings,
                        hardware_groups=hardware_groups,
                    )
                selectors = plan.selectors
                if selectors:
                    structural_selectors = plan.structural_selector_layout
                    if requested_names is None:
                        batch, cursor = selector_read_turn(
                            structural_selectors,
                            selectors,
                            exact_catalog,
                            selector_hints,
                            cached_selectors,
                            selector_times,
                            profile,
                            cursor,
                            references=plan.references,
                            renew_after=scope.selector_renew_after if scope else None,
                        )
                    else:
                        batch = {
                            name: index
                            for name, index in selectors
                            if name in requested_names
                        }
                    # Both planning paths have already positively checked
                    # Schema in this same grant. Retain the live changeset
                    # and exact selector index checks in the read primitive.
                    batch, packed, stable = prepare_selector_read_batch(
                        batch,
                        exact_catalog,
                        structural=structural_selectors,
                        hints=selector_hints,
                        cached=cached_selectors,
                    )
                    if batch:
                        fresh_selectors = _read_operational_observations(
                            session,
                            profile,
                            changeset,
                            batch,
                            catalog,
                            runtime_names={
                                name
                                for name, index in batch.items()
                                if exact_catalog is not None
                                and bx_plus_selector_runtime_read(
                                    exact_catalog, name, index
                                )
                            },
                            **({"packed": packed, "stable": stable} if packed else {}),
                        )
                    cached_selectors = invalidate_native_function_context(
                        catalog,
                        selector_hints,
                        fresh_selectors,
                        cached_selectors,
                        profile=profile,
                    )
                    selector_hints.update(fresh_selectors)
                    selector_times.update(
                        dict.fromkeys(fresh_selectors, datetime.now(UTC))
                    )
                    # A newly read type may expand the exact stored reference
                    # scope; a free/unknown slot withdraws its reference plan.
                    if not plan.matches(selector_hints):
                        plan = selector_read_plan(
                            base_selectors,
                            exact_catalog,
                            selector_hints,
                            profile=profile,
                            observed_settings=observed_settings,
                            hardware_groups=hardware_groups,
                        )
                    selectors = plan.selectors
                    layout = dict(selectors)
                    selector_hints = {
                        name: row
                        for name, row in selector_hints.items()
                        if name in layout
                    }
                    cached_selectors = cached_selectors.intersection(
                        selector_hints
                    ).difference(fresh_selectors)
                    # Optional read-only preferences must not starve typed
                    # control discovery. Only structural evidence blocks it.
                    structural_names = {
                        name for name, _ in plan.structural_selector_layout
                    }
                    selector_backlog = bool(
                        structural_names - selector_hints.keys()
                        or structural_names & cached_selectors
                    )
                    cursor = cursor % len(selectors) if selectors else 0
            return (
                selector_hints,
                fresh_selectors,
                batch,
                cursor,
                len(selectors),
                cached_selectors,
                {
                    name: stamp
                    for name, stamp in selector_times.items()
                    if name in selector_hints
                },
                selector_backlog,
                plan,
            )

        def verify_scoped_layout(session):
            changeset = previous.changeset
            if session.read(profile.address, 0) != changeset:
                raise VBusError("Controller changeset changed during discovery")
            if "Schema" not in _checked_parameters(
                session, profile, changeset, {"Schema": profile.schema_index}
            ):
                raise VBusError("Unrecognized controller parameter layout")

        def read_scoped(session):
            # Named property selection uses existing structural evidence.
            # The actual grant, not its scheduling intent, owns live verification.
            changeset = previous.changeset
            if session is not None:
                verify_scoped_layout(session)
            if scope.recovery_relays:
                # Read only requested relays; unverified relay options stay
                # historical while independent configuration may remain live.
                capabilities = {}
                status = {}
                module_flags = {}
                missing_registry = {}
                for group in profile.groups:
                    numbers = sorted(
                        {
                            cap.number
                            for uid, cap in previous.known_relays.items()
                            if uid in scope.recovery_relays and cap.group == group
                        }
                    )
                    if not numbers:
                        continue
                    device = find_device(inventory, group.address)
                    if device is None or device.serial != controller.serial:
                        status[group.key] = "not_observed_or_ambiguous"
                        if (
                            changeset == profile.configuration_changeset
                            and group.key in profile.module_registry
                        ):
                            missing_registry[group.key] = profile.module_registry[
                                group.key
                            ]
                        continue
                    status[group.key], relays = _read_group(
                        session,
                        profile,
                        changeset,
                        group,
                        controller,
                        device,
                        numbers,
                        module_flags,
                    )
                    capabilities.update(relays)
                if missing_registry and session is not None:
                    _, observed = read_registration(
                        session, changeset, missing_registry
                    )
                    module_flags.update(observed)
                    for key, rows in observed.items():
                        if _negative_module_registration(rows):
                            status[key] = "not_registered_or_present"
                stamp = datetime.now(UTC)
                times = dict.fromkeys(capabilities, stamp)
                flag_times = dict.fromkeys(module_flags, stamp)
                configuration = {}
                fresh_module_flags = dict(module_flags)
                if not scope.control_recovery:
                    # An interrupted preflight need not invalidate unrelated
                    # confirmed relay capabilities.
                    for uid, cap in previous.capabilities.items():
                        group = cap.group.key
                        if (
                            uid not in scope.recovery_relays
                            and cap.matches(inventory)
                            and (
                                group not in status
                                or (
                                    status[group]
                                    in ("supported", "no_supported_relays")
                                    and module_flags.get(group)
                                    == previous.module_flags.get(group)
                                )
                            )
                        ):
                            capabilities[uid] = cap
                            if status.get(group) == "no_supported_relays":
                                status[group] = "supported"
                    module_flags = {
                        **{
                            group: flags
                            for group, flags in previous.module_flags.items()
                            if group not in status
                        },
                        **module_flags,
                    }
                    status = {**previous.group_status, **status}
                else:
                    status = {**previous.group_status, **status}

                old_relays = (
                    previous.known_relays
                    if scope.control_recovery
                    else previous.capabilities
                )
                changed = set()
                if scope.control_recovery:
                    for uid in scope.recovery_relays:
                        old = old_relays.get(uid)
                        current = capabilities.get(uid)
                        if old != current:
                            changed.add((current or old).name)
                else:
                    changed.update(
                        cap.name
                        for uid, cap in old_relays.items()
                        if capabilities.get(uid) != cap
                    )
                for group, rows in fresh_module_flags.items():
                    previous_rows = previous.module_flags.get(group, {})
                    changed.update(
                        name
                        for name in rows.keys() | previous_rows.keys()
                        if rows.get(name) != previous_rows.get(name)
                    )
                dependents, _, _ = previous.affected_configuration(*changed)
                invalidated = changed | dependents
                same_context = (
                    session is not None
                    and previous.profile == profile
                    and previous.controller == controller
                    and previous.changeset == changeset
                )
                if scope.control_recovery:
                    if same_context:
                        configuration = {
                            uid: cap
                            for uid, cap in previous.configuration.items()
                            if cap.setting.name not in invalidated
                            and find_device(inventory, cap.device.address) == cap.device
                            and previous.current_read_binding(uid, cap)
                        }
                    else:
                        invalidated.update(
                            cap.setting.name for cap in previous.known_settings.values()
                        )
                else:
                    configuration = {
                        uid: cap
                        for uid, cap in previous.configuration.items()
                        if cap.setting.name not in invalidated
                        and find_device(inventory, cap.device.address) == cap.device
                    }
                for uid in capabilities.keys() | configuration.keys():
                    times.setdefault(uid, previous.observation_times.get(uid))

                unverified = set(previous.unverified_bindings)
                unverified.update(previous.known_relays.keys() - capabilities.keys())
                unverified.update(
                    uid
                    for uid, cap in previous.known_settings.items()
                    if cap.setting.name in invalidated
                    or find_device(inventory, cap.device.address) != cap.device
                )
                # Keep native registry evidence separate from live relay authority.
                module_flags = {**previous.module_flags, **module_flags}
                flag_times = {**previous.module_flag_times, **flag_times}
                return (
                    replace(
                        previous,
                        capabilities=capabilities,
                        configuration=configuration,
                        group_status=status,
                        module_flags=module_flags,
                        module_flag_times=flag_times,
                        observation_times=times,
                        unverified_bindings=frozenset(unverified),
                    ),
                    (),
                    {},
                    None,
                )
            objects = set(scope.objects)
            names = set(scope.names)
            owner_names = set(scope.owners)
            known_settings = previous.known_settings
            known_names = {cap.setting.name for cap in known_settings.values()}
            capabilities = previous.capabilities
            status = previous.group_status
            module_flags = previous.module_flags
            flag_times = previous.module_flag_times
            relay_stamp = None
            registry = {}
            if (
                (scope.rotate_inventory or scope.hardware_only)
                and not scope.control_recovery
                and session is not None
                and not session.post_write_recovery
                and changeset == profile.configuration_changeset
                and previous.profile == profile
            ):
                registry = previous.module_registry_due(
                    scope.hardware_refresh_after or previous.hardware_refresh_after
                )
                if (
                    not registry
                    and scope.hardware_refresh_after is None
                    and previous.hardware_refresh_after is None
                    and scope.rotate_inventory
                    and previous.inventory_pending is None
                    and (
                        scope.relays
                        or (
                            previous.inventory_cursor is None
                            and not previous.selector_coverage["pending"]
                        )
                    )
                ):
                    registry = profile.module_registry
            observed_flags = {}
            if scope.relays:
                capabilities, status, observed_flags = read_relays(
                    session, changeset, registry=registry
                )
                relay_stamp = datetime.now(UTC)
            elif registry:
                # A split P3 inventory turn must discover native registration
                # even if no corresponding physical module or due relay exists.
                _, observed_flags = read_registration(session, changeset, registry)
                # Independent negative registration is the same evidence as
                # in a relay turn. It can withdraw, but never restore, a mode.
                withdrawn_groups = {
                    cap.group.key
                    for cap in previous.known_relays.values()
                    if _negative_module_registration(
                        observed_flags.get(cap.group.key, {})
                    )
                }
                if withdrawn_groups:
                    capabilities = {
                        uid: cap
                        for uid, cap in capabilities.items()
                        if cap.group.key not in withdrawn_groups
                    }
                    status = {
                        **status,
                        **dict.fromkeys(withdrawn_groups, "not_registered_or_present"),
                    }
                # Fresh registration can settle a former negative without
                # verifying a single relay mode. Re-admit read-only recovery
                # when the exact physical owner is present (now or later).
                for group in profile.groups:
                    if (
                        status.get(group.key) != "not_registered_or_present"
                        or group.key not in observed_flags
                    ):
                        continue
                    rows = observed_flags[group.key]
                    flags, _ = _module_flag_evidence(group.flags, rows)
                    registered = len(flags) == len(group.flags) and all(flags.values())
                    device = find_device(inventory, group.address)
                    if not registered and (
                        device is not None
                        and device.serial == controller.serial
                        and device.channel == controller.channel
                    ):
                        _, source, _ = _group_registration(
                            profile, changeset, group, controller, device, rows
                        )
                        registered = source is not None
                    if registered:
                        status = {**status, group.key: "not_observed_or_ambiguous"}
            relay_inactive = set()
            if scope.relays or capabilities != previous.capabilities:
                # A local controller action or withdrawn registration can
                # invalidate pump properties. Revalidate known dependencies.
                old_relays = (
                    previous.known_relays
                    if scope.control_recovery
                    else previous.capabilities
                )
                for uid in old_relays.keys() | capabilities.keys():
                    old = old_relays.get(uid)
                    current = capabilities.get(uid)
                    if old == current:
                        continue
                    capability = current or old
                    dependents, _, affected_owners = previous.affected_configuration(
                        capability.name
                    )
                    if current is not None and relay_stamp is not None:
                        relay_inactive.update(
                            previous._inactive_relay_dependents(current, dependents)
                        )
                    names.update(dependents)
                    owner_names.update(affected_owners)
            if observed_flags:
                module_flags = {**module_flags, **observed_flags}
                flag_times = {
                    **flag_times,
                    **dict.fromkeys(observed_flags, relay_stamp or datetime.now(UTC)),
                }
            contracts = profile.settings_for(changeset, catalog)
            hints = {**(configuration_hints or {}), **previous.selector_hints}
            selector_hints = dict(previous.selector_hints)
            selector_times = dict(previous.selector_observation_times)
            cached_selectors = previous.cached_selectors
            selector_cursor = previous.selector_cursor
            selector_total = previous.selector_total
            selector_plan = previous.selector_plan
            inventory_cursor = previous.inventory_cursor
            inventory_attempted = (
                set(previous.inventory_attempted)
                if scope.hardware_refresh_after is None
                or scope.hardware_refresh_after == previous.hardware_refresh_after
                else set()
            )
            invalidated = set()
            new_names = set()
            fresh = {}
            selectors_unchanged = False
            selector_backlog = False
            resume = previous.inventory_pending if scope.rotate_inventory else None
            if scope.rotate_inventory and resume is None and session is not None:
                (
                    selector_hints,
                    fresh,
                    _,
                    selector_cursor,
                    selector_total,
                    cached_selectors,
                    selector_times,
                    selector_backlog,
                    selector_plan,
                ) = read_selectors(session, changeset, contracts)
            elif scoped_selector_names and session is not None:
                (
                    selector_hints,
                    fresh,
                    _,
                    selector_cursor,
                    selector_total,
                    cached_selectors,
                    selector_times,
                    selector_backlog,
                    selector_plan,
                ) = read_selectors(
                    session,
                    changeset,
                    profile.settings_for(changeset, catalog),
                    requested_names=scoped_selector_names,
                )
            if fresh:
                live_names = {
                    cap.setting.name for cap in previous.configuration.values()
                }
                for name, row in fresh.items():
                    prior = hints.get(name)
                    if row == prior or (prior is None and row.status != "read"):
                        continue
                    dependents, _, affected_owners = previous.affected_configuration(
                        name
                    )
                    if prior is None:
                        # First observations are discovery, not changes.
                        new_names.update(dependents - live_names)
                        continue
                    invalidated.update(dependents)
                    invalidated.add(name)
                    names.update(dependents)
                    owner_names.update(affected_owners)
                selectors_unchanged = all(
                    name not in hints or hints[name] == row
                    for name, row in fresh.items()
                )
                hints.update(selector_hints)
            owners = {
                owner.name: owner.index
                for owner in profile.weekly_owners
                if owner.name in owner_names
            }
            # Include previously linked programs before replacing references.
            for name, index in owners.items():
                slot = weekly_reference(previous.selector_hints, name, index)
                if slot:
                    objects.add(("weekly", slot))
            if owner_names:
                for cap in known_settings.values():
                    if cap.setting.weekly_slot and owner_names.intersection(cap.owners):
                        objects.add(("weekly", cap.setting.weekly_slot))
            # A restored day records its value, not live timer ownership.
            # Resolve the current reference pool once for explicitly selected
            # historical programs, before planning their normal verified reads.
            reference_candidates = (
                {owner.name: owner.index for owner in profile.weekly_owners}
                if recover_weekly_owners and not weekly_references_current
                else owners
            )
            observed = {
                name: fresh[name] for name in reference_candidates if name in fresh
            }
            remaining_owners = {
                name: index
                for name, index in reference_candidates.items()
                if name not in observed
            }
            if remaining_owners:
                renewed = session.read_parameter_observations(
                    profile.address,
                    remaining_owners,
                    changeset,
                    expected=remaining_owners,
                )
                observed.update(renewed)
                selector_times.update(dict.fromkeys(renewed, datetime.now(UTC)))
            hints.update(observed)
            for name, index in owners.items():
                slot = weekly_reference(observed, name, index)
                if slot:
                    objects.add(("weekly", slot))
            # An affected object is not necessarily installed. A global unit
            # change can touch every theoretical function slot in the profile.
            # Reuse the normal discovery selection, plus previously observed
            # properties invalidated by the action, so each is revalidated live.
            available_contracts = observed_contracts(contracts)
            unobserved_names = {setting.name for setting in contracts} - {
                setting.name for setting in available_contracts
            }
            contracts = available_contracts
            # A resumed property-only turn may be the first turn after
            # explicit invalidation. Retain the new cycle's hardware demand
            # even when this particular turn performs no hardware read.
            hardware = (
                {"hardware_refresh_after": scope.hardware_refresh_after}
                if scope.hardware_refresh_after is not None
                else {}
            )
            if (
                (scope.rotate_inventory or scope.hardware_only)
                and resume is None
                and not scope.control_recovery
                and session is not None
            ):
                hardware = read_hardware_registry(
                    session,
                    profile,
                    changeset,
                    catalog,
                    previous,
                    pending_only=scope.hardware_only,
                    refresh_after=scope.hardware_refresh_after,
                )
            # Reuse the registry's exact analog guard as scheduling evidence.
            # Its own observation and date remain exclusively in output_roles;
            # do not insert a duplicate into selector_hints or read it again
            # as a structural selector. Any property grant verifies its own
            # live role before it publishes a value or admits a command.
            explicit_analog = set()
            if profile.native_output_registry:
                output_names = {
                    name: (slot, index)
                    for slot, (
                        name,
                        index,
                        _,
                        _,
                    ) in profile.native_output_registry().items()
                }
                roles = hardware.get("output_roles", previous.output_roles)
                cached = hardware.get("cached_hardware", previous.cached_hardware)
                for setting in contracts:
                    guard = setting.installed_by
                    if not isinstance(guard, AssignedOutputRole):
                        continue
                    if setting.name in scope.names and not scope.routine:
                        explicit_analog.add(setting.name)
                    if guard.name not in output_names:
                        continue
                    slot, index = output_names[guard.name]
                    observation = roles.get(slot)
                    if observation is None or ("output", slot) in cached:
                        continue
                    row, stamp = observation
                    if stamp is None or index != guard.index:
                        continue
                    positive = row.status == "read" and row.index == index
                    if positive:
                        hints[guard.name] = row
                    else:
                        hints.pop(guard.name, None)
                    old = previous.output_roles.get(slot)
                    if (
                        old is not None
                        and old[0] == row
                        and ("output", slot) not in previous.cached_hardware
                    ):
                        continue
                    if positive and guard.matches({guard.name: row.value}):
                        new_names.add(setting.name)
                        names.add(setting.name)
                    elif old is not None and old[0].status == "read":
                        # A changed or refused live role withdraws an earlier
                        # typed observation and schedules its exact guard check.
                        invalidated.add(setting.name)
                        names.add(setting.name)
                        explicit_analog.add(setting.name)
            candidates = scheduled_setting_names(contracts, hints)
            candidates.update(known_names | explicit_analog)
            rotation_stable = (
                scope.rotate_inventory
                and (scope.relays or bool(fresh))
                and selectors_unchanged
                and not invalidated
                and not (new_names & scope.names)
                and not owner_names
                and not objects
                and names == set(scope.names)
                and capabilities == previous.capabilities
                and status == previous.group_status
                and module_flags == previous.module_flags
            )
            inventory_attempted.difference_update(invalidated | new_names)
            if resume is not None:
                rotating, inventory_cursor = resume
                admitted = rotating - scope.monitoring_disabled
                names.update(admitted)
                # A deferred grant already selected these exact contracts.
                # Intervening P1 reads can replace their scheduling hints;
                # do not drop the grant before its own live guard is read.
                # Physical ownership and monitoring still constrain selection,
                # and the read itself independently verifies each predicate.
                candidates.update(admitted)
            elif scope.rotate_inventory:
                rotating, inventory_cursor = inventory_rotation(
                    profile,
                    contracts,
                    candidates,
                    previous,
                    scope,
                    hints,
                    new_names,
                    selector_backlog=selector_backlog,
                    catalog=(
                        catalog
                        if isinstance(catalog, Catalog)
                        and catalog.matches(profile.address, changeset)
                        else None
                    ),
                    attempted=(
                        inventory_attempted
                        if scope.hardware_refresh_after is not None
                        else None
                    ),
                )
                names.update(rotating)
            selected_names = {
                setting.name
                for setting in contracts
                if (
                    setting.name in names
                    or (
                        setting.object_key(profile.address) in objects
                        and not previous.discovery_suspended(setting.name)
                        and (
                            not scope.rotate_inventory
                            or scope.hardware_refresh_after is None
                            or setting.name not in inventory_attempted
                        )
                    )
                )
                and setting.name in candidates
            }
            # Keep competing contracts together even if ownership differs.
            settings = tuple(
                setting for setting in contracts if setting.name in selected_names
            )
            detached = set()
            if (
                recover_weekly_owners
                and not weekly_references_current
                and reference_candidates
            ):
                references = {
                    weekly_reference(observed, name, index)
                    for name, index in reference_candidates.items()
                }
                if None not in references:
                    known_links = {
                        cap.setting.weekly_slot
                        for cap in known_settings.values()
                        if cap.owners
                    }
                    detached = {
                        setting.name
                        for setting in settings
                        if setting.weekly_slot is not None
                        and setting.weekly_slot not in references
                        and setting.weekly_slot not in known_links
                    }
            # Explicit dependency/recovery demand always wins over optional
            # monitoring. Suspended leaves retain history, not live authority.
            suspended = scope.monitoring_disabled - selected_names
            # Do not restamp or invalidate unrelated live observations.
            configuration = {
                uid: cap
                for uid, cap in previous.configuration.items()
                if physical_owners.get(cap.device.address) == cap.device
                and (
                    cap.setting.object_key(profile.address) not in objects
                    or previous.discovery_suspended(cap.setting.name)
                    or (
                        scope.rotate_inventory
                        and scope.hardware_refresh_after is not None
                        and cap.setting.name in inventory_attempted
                    )
                )
                and cap.setting.name not in selected_names
                and cap.setting.name not in invalidated
                and cap.setting.name not in suspended
            }
            times = {
                uid: previous.last_observation(uid)[1]
                for uid in capabilities.keys() | configuration.keys()
            }
            if relay_stamp is not None:
                times.update(dict.fromkeys(capabilities, relay_stamp))
            if observed:
                # These references were independently read at their exact
                # profile indices, including when the catalogue is absent.
                cached_selectors = invalidate_native_function_context(
                    catalog,
                    selector_hints,
                    observed,
                    cached_selectors,
                    profile=profile,
                )
                selector_hints.update(observed)
                exact_catalog = (
                    catalog
                    if isinstance(catalog, Catalog)
                    and changeset == profile.configuration_changeset
                    and catalog.matches(profile.address, changeset)
                    else None
                )
                base_selectors = selector_layout(
                    profile, profile.settings_for(changeset, catalog), exact_catalog
                )
                observed_settings = previous.native_observed_setting_names(
                    exact_catalog
                )
                hardware_groups = {
                    group.key
                    for group in profile.groups
                    if (device := physical_owners.get(group.address)) is not None
                    and device.channel == controller.channel
                }
                if selector_plan is None or not selector_plan.reusable_for(
                    base_selectors,
                    exact_catalog,
                    profile,
                    selector_hints,
                    observed_settings,
                    hardware_groups,
                ):
                    selector_plan = selector_read_plan(
                        base_selectors,
                        exact_catalog,
                        selector_hints,
                        profile=profile,
                        observed_settings=observed_settings,
                        hardware_groups=hardware_groups,
                    )
                selector_total = len(
                    dict(selector_plan.selectors).keys() | selector_hints.keys()
                )
            snapshot = replace(
                previous,
                capabilities=capabilities,
                group_status=status,
                module_flags=module_flags,
                module_flag_times=flag_times,
                configuration=configuration,
                observation_times=times,
                selector_hints=selector_hints,
                selector_observation_times={
                    name: stamp
                    for name, stamp in selector_times.items()
                    if name in selector_hints
                },
                cached_selectors=cached_selectors,
                selector_cursor=selector_cursor,
                selector_total=selector_total,
                selector_plan=selector_plan,
                inventory_cursor=inventory_cursor,
                inventory_attempted=frozenset(inventory_attempted),
                **hardware,
                inventory_pending=(
                    None if scope.rotate_inventory else previous.inventory_pending
                ),
                retry_counts={
                    name: count
                    for name, count in previous.retry_counts.items()
                    if name not in invalidated and name not in unobserved_names
                },
                property_reasons={
                    **{
                        name: reason
                        for name, reason in previous.property_reasons.items()
                        if name not in selected_names and name not in invalidated
                    },
                    **{
                        name: "monitoring_disabled"
                        for name in suspended
                        if previous.property_reasons.get(name) != "inactive"
                    },
                    **dict.fromkeys(
                        (unobserved_names & known_names) - suspended,
                        "module_not_observed",
                    ),
                    **dict.fromkeys(relay_inactive, "inactive"),
                    **dict.fromkeys(detached, "inactive"),
                },
            )
            completed = None
            if (
                session is not None
                and not owner_names
                and (names == set(scope.names) or rotation_stable)
            ):
                batch = routine_settings_batch(
                    scope,
                    settings,
                    previous,
                    profile.address,
                    rotation_stable=rotation_stable,
                )
                if batch is not None:
                    # Reuse the verified layout and the normal setting read
                    # contract before releasing this same serialized grant.
                    quality = {}
                    renewals = {}
                    dependency_observations = {}
                    observed = _read_settings(
                        session,
                        profile,
                        changeset,
                        batch,
                        controller,
                        inventory,
                        reasons=quality,
                        schema_verified=True,
                        catalog=catalog,
                        selector_renewals=renewals,
                        dependency_observations=dependency_observations,
                    )
                    completed = (
                        batch,
                        observed,
                        quality,
                        datetime.now(UTC),
                        renewals,
                        dependency_observations,
                    )
            return snapshot, settings, hints, completed

        def read(session):
            # Cold bootstrap is the first part of the same inventory cohort.
            # A restored or replaced owner still requires its own live cycle.
            cold_boundary = (
                datetime.now(UTC) if bootstrap and previous is None else None
            )
            changeset = session.read(profile.address, 0)
            if not changeset:
                raise VBusError("Controller changeset is unknown")
            if "Schema" not in _checked_parameters(
                session, profile, changeset, {"Schema": profile.schema_index}
            ):
                raise VBusError("Unrecognized controller parameter layout")
            capabilities, status, module_flags = read_relays(
                session,
                changeset,
                registry=profile.module_registry
                if changeset == profile.configuration_changeset
                else {},
            )
            flag_stamp = datetime.now(UTC)
            contracts = profile.settings_for(changeset, catalog)
            (
                selector_hints,
                fresh_selectors,
                batch,
                cursor,
                total,
                cached_selectors,
                selector_times,
                _,
                selector_plan,
            ) = read_selectors(session, changeset, contracts)
            effective_hints = {
                **(configuration_hints or {}),
                **selector_hints,
            }
            # Historical/live hints never authorize writes. _read_settings
            # independently checks live conditions and identity.
            contracts = observed_contracts(contracts)
            selected_names = scheduled_setting_names(contracts, effective_hints)
            # A restored exact layout contains historical scheduling evidence,
            # not live controls. Revalidate its operating/context and retained
            # independent controller-level settings before native readiness;
            # a broad catalogue scan must not delay the first released relay
            # observation. The existing planner reads remaining known settings,
            # while ordinary inventory admits previously unknown properties.
            warm_bootstrap = (
                bootstrap
                and previous is not None
                and previous.controller == controller
                and previous.profile == profile
                and previous.changeset == changeset
                and not previous.capabilities
                and not previous.configuration
                and (previous.retained_relays or previous.retained_settings)
            )
            read_names = (
                previous.startup_recovery_setting_names()
                if warm_bootstrap
                else selected_names
            )
            settings = tuple(
                setting for setting in contracts if setting.name in read_names
            )
            # Only freshly observed, exact selectors can explain omitted
            # contracts. Older hints guide scheduling, not quality claims.
            values = {
                name: row.value
                for name, row in fresh_selectors.items()
                if row.status == "read" and row.index == batch[name]
            }
            reasons = dict.fromkeys(
                inactive_contracts(
                    (
                        setting
                        for setting in contracts
                        if setting.weekly_slot is None
                        and setting.name not in selected_names
                        and setting.name not in read_names
                    ),
                    values,
                    catalog=catalog
                    if isinstance(catalog, Catalog)
                    and catalog.matches(profile.address, changeset)
                    else None,
                ),
                "inactive",
            )
            prior_roles = (
                previous
                if previous is not None
                and previous.controller == controller
                and previous.profile == profile
                and previous.changeset == changeset
                else None
            )
            hardware = read_hardware_registry(
                session,
                profile,
                changeset,
                catalog,
                prior_roles,
                refresh_after=cold_boundary,
            )
            resume_rotation = (
                prior_roles is not None
                and prior_roles.input_catalog_digest is not None
                and hardware["input_catalog_status"] == "catalog_verified"
                and prior_roles.input_catalog_digest == hardware["input_catalog_digest"]
                and prior_roles.known_relays.keys() == capabilities.keys()
                and (
                    not prior_roles.module_flags
                    or prior_roles.module_flags == module_flags
                )
                and all(
                    name not in prior_roles.selector_hints
                    or prior_roles.selector_hints[name] == row
                    for name, row in fresh_selectors.items()
                )
            )
            protocol_capability = None
            if changeset == profile.configuration_changeset:
                if (
                    previous is not None
                    and previous.controller == controller
                    and previous.changeset == changeset
                    and previous.profile == profile
                    and previous.protocol_capability is not None
                ):
                    protocol_capability = previous.protocol_capability
                elif not session.post_write_recovery:
                    # After the required layout/registration/selector reads,
                    # reuse this owned grant for one optional capability query.
                    # Never probe unknown profiles or add a background grant.
                    flags = session.read_capabilities(profile.address, optional=True)
                    protocol_capability = (flags, datetime.now(UTC))
            snapshot = RelayDiscovery(
                profile,
                capabilities,
                status,
                module_flags,
                controller,
                changeset,
                datetime.now(UTC),
                {},
                selector_hints,
                cursor,
                total,
                property_reasons=reasons,
                selector_plan=selector_plan,
                cached_selectors=cached_selectors,
                selector_observation_times=selector_times,
                protocol_capability=protocol_capability,
                module_flag_times=dict.fromkeys(module_flags, flag_stamp),
                inventory_cursor=(
                    prior_roles.inventory_cursor if resume_rotation else None
                ),
                inventory_pending=(
                    prior_roles.inventory_pending if resume_rotation else None
                ),
                inventory_reconciled_at=(
                    prior_roles.inventory_reconciled_at if resume_rotation else None
                ),
                **hardware,
            )
            return snapshot, settings, effective_hints, None

        scoped = scope is not None and previous is not None
        if scoped and previous.controller != controller:
            raise VBusError("Controller identity changed during discovery")
        resumed_names = (
            previous.inventory_pending[0]
            if scoped
            and scope.rotate_inventory
            and previous.inventory_pending is not None
            else None
        )
        if resumed_names is not None and scope.objects:
            scope = replace(scope, objects=frozenset())
        scoped_selector_names = set()
        recover_weekly_owners = scoped and any(
            cap.setting.weekly_slot is not None
            and not cap.owners
            and (
                cap.setting.name in scope.names
                or cap.setting.name in (resumed_names or ())
                or (
                    not scope.rotate_inventory
                    and ("weekly", cap.setting.weekly_slot) in scope.objects
                )
            )
            for cap in previous.known_settings.values()
        )
        reference_time = datetime.now(UTC)
        weekly_references_current = bool(
            recover_weekly_owners
            and previous.profile == profile
            and previous.changeset == profile.configuration_changeset
            and profile.weekly_owners
            and len(
                {
                    previous.selector_observation_times.get(owner.name)
                    for owner in profile.weekly_owners
                }
            )
            == 1
            and all(
                owner.name not in previous.cached_selectors
                and weekly_reference(previous.selector_hints, owner.name, owner.index)
                is not None
                and isinstance(
                    stamp := previous.selector_observation_times.get(owner.name),
                    datetime,
                )
                and stamp.tzinfo is not None
                and stamp <= reference_time
                for owner in profile.weekly_owners
            )
        )
        inventory_prepared = (
            scoped
            and scope.rotate_inventory
            and scope.hardware_refresh_after is not None
            and scope.hardware_refresh_after == previous.hardware_refresh_after
            and not previous.selector_coverage["pending"]
            and not previous.cached_selectors
            and not previous.structural_renewal_pending(scope.selector_renew_after)
            and not previous.hardware_pending
        )
        local_context = (
            scoped
            and (
                scope.names
                or (scope.routine and scope.monitoring_disabled)
                or (scope.rotate_inventory and previous.inventory_pending)
                or inventory_prepared
            )
            and not scope.relays
            and not scope.hardware_only
            and (
                not scope.rotate_inventory
                or previous.inventory_pending is not None
                or inventory_prepared
            )
            and (not scope.objects or inventory_prepared)
            and not scope.owners
            and not scope.recovery_relays
            and (not recover_weekly_owners or weekly_references_current)
            and previous.profile == profile
            and previous.changeset is not None
        )
        local_plan = local_context and (
            scope.routine
            or (scope.rotate_inventory and previous.inventory_pending is not None)
        )
        if scoped and scope.names and not local_plan:
            exact_catalog = (
                catalog
                if isinstance(catalog, Catalog)
                and previous.changeset == profile.configuration_changeset
                and catalog.matches(profile.address, previous.changeset)
                else None
            )
            contracts = profile.settings_for(previous.changeset, catalog)
            base_selectors = selector_layout(profile, contracts, exact_catalog)
            observed_settings = previous.native_observed_setting_names(exact_catalog)
            hardware_groups = {
                group.key
                for group in profile.groups
                if (device := physical_owners.get(group.address)) is not None
                and device.channel == controller.channel
            }
            selector_plan = previous.selector_plan
            if selector_plan is None or not selector_plan.reusable_for(
                base_selectors,
                exact_catalog,
                profile,
                previous.selector_hints,
                observed_settings,
                hardware_groups,
            ):
                selector_plan = selector_read_plan(
                    base_selectors,
                    exact_catalog,
                    previous.selector_hints,
                    profile=profile,
                    observed_settings=observed_settings,
                    hardware_groups=hardware_groups,
                )
            scoped_selector_names = (
                set(scope.names) & dict(selector_plan.selectors).keys()
            )
        local_plan = local_context and (local_plan or not scoped_selector_names)
        # Reuse the executor and coordinator guard even for a pure plan.
        # Unrelated failed objects are retained by planned_setting_grants,
        # not a reason to perform a separate layout-only planning grant.
        # Each actual property grant still verifies the live layout.
        operation = (
            partial(read_scoped, None)
            if local_plan
            else partial(
                self._read_only_session,
                profile.address,
                read_scoped if scoped else read,
            )
        )
        if not local_plan:
            header_selectors = {}
            plan = previous.selector_plan if scoped else None
            if plan is not None and not scope.recovery_relays:
                if scope.rotate_inventory and previous.inventory_pending is None:
                    header_selectors, _ = selector_read_turn(
                        plan.structural_selector_layout,
                        plan.selectors,
                        catalog,
                        previous.selector_hints,
                        previous.cached_selectors,
                        previous.selector_observation_times,
                        profile,
                        previous.selector_cursor,
                        references=plan.references,
                        renew_after=scope.selector_renew_after,
                    )
                elif scoped_selector_names:
                    header_selectors = {
                        name: index
                        for name, index in plan.selectors
                        if name in scoped_selector_names
                    }
            header_selectors, header_packed, _ = prepare_selector_read_batch(
                header_selectors,
                catalog,
                structural=plan.structural_selector_layout if plan else (),
                hints=previous.selector_hints if scoped else {},
                cached=previous.cached_selectors if scoped else (),
            )
            operation.grant_identity = physical_plan_identity(
                "discovery-header",
                controller,
                previous.changeset if previous else None,
                (
                    tuple(sorted(scope.names)),
                    tuple(sorted(scope.owners)),
                    tuple(sorted(scope.objects, key=repr)),
                    scope.relays,
                    scope.hardware_only,
                    scope.rotate_inventory,
                    tuple(sorted(scope.recovery_relays)),
                    tuple(sorted(scope.monitoring_disabled)),
                    scope.intent,
                )
                if scope
                else None,
                profile.address,
                owner_context,
                (
                    previous.selector_cursor,
                    previous.inventory_cursor,
                    previous.inventory_pending,
                    previous.hardware_refresh_after,
                    previous.input_cursor,
                    previous.output_cursor,
                    tuple(sorted(header_selectors.items())),
                    header_packed,
                )
                if scoped
                else None,
                id(catalog),
            )
            header_identity = operation.grant_identity
            header_members = {
                name: physical_plan_identity(
                    "selector_member_completion",
                    controller,
                    previous.changeset if scoped else None,
                    name,
                    index,
                )
                for name, index in header_selectors.items()
            }
            header_unprojected = (
                not scoped
                or plan is None
                or scope.rotate_inventory
                or scope.relays
                or scope.hardware_only
                or scope.recovery_relays
            )

            def header_completion(result):
                current = result[0]
                expected = set(header_members.values())
                verified = {
                    header_members[name]
                    for name, index in header_selectors.items()
                    if (row := current.selector_hints.get(name)) is not None
                    and row.status == "read"
                    and row.index == index
                    and name not in current.cached_selectors
                    and current.selector_observation_times.get(name)
                    != previous.selector_observation_times.get(name)
                }
                if header_unprojected or not expected:
                    expected.add(
                        physical_plan_identity("unprojected_header", header_identity)
                    )
                return GrantCompletion(
                    header_identity, frozenset(expected), frozenset(verified)
                )

            (read_scoped if scoped else read).semantic_completion = header_completion
        try:
            snapshot, settings, hints, completed = yield operation
        except ReadDeferred:
            return previous
        changeset = snapshot.changeset
        configuration = dict(snapshot.configuration)
        retained_settings = dict(snapshot.retained_settings)
        reasons = dict(snapshot.property_reasons)
        dependency_observations = dict(snapshot.dependency_observations)
        dependency_observation_times = dict(snapshot.dependency_observation_times)
        times = (
            dict(snapshot.observation_times)
            if scoped
            else dict.fromkeys(snapshot.capabilities, snapshot.observed_at)
        )

        # A failed fresh reference must not remove the last known program
        # from the recovery plan. Prior linkage is scheduling evidence only;
        # the same grant verifies whether the owner is still linked.
        same_layout = (
            previous is not None
            and previous.controller == controller
            and previous.changeset == changeset
        )
        known_names = set()
        known_by_object = {}
        known_weekly_owners = {}
        if same_layout:
            selected_names = {setting.name for setting in settings}
            for cap in previous.known_settings.values():
                setting = cap.setting
                known_names.add(setting.name)
                if setting.name not in selected_names:
                    key = setting.object_key(profile.address)
                    known_by_object.setdefault(key, set()).add(setting.name)
                if setting.weekly_slot is not None:
                    known_weekly_owners.setdefault(setting.weekly_slot, set()).update(
                        cap.owners
                    )
            # Selected contracts may have a different current owner than
            # their historical binding. Account for the exact planned grant,
            # while retaining unresolved unselected siblings.
            for setting in settings:
                if setting.name in known_names:
                    key = setting.object_key(profile.address)
                    known_by_object.setdefault(key, set()).add(setting.name)

        def checked_read(session, batch, weekly=False):
            # Ordinary reads already verify the changeset and Schema before
            # values and again at the end. Relay/weekly eligibility can stop
            # before that read, so retain their independent entry anchor.
            entry_anchor = weekly or any(
                setting.owner_relay is not None for setting in batch
            )
            if entry_anchor and "Schema" not in _checked_parameters(
                session, profile, changeset, {"Schema": profile.schema_index}
            ):
                raise VBusError("Unrecognized controller parameter layout")
            # Evidence belongs to this completed grant, not the scheduling hints.
            quality = {}
            if weekly:
                allocation = {}
                observed = _read_weekly_settings(
                    session,
                    profile,
                    changeset,
                    batch,
                    controller,
                    hints,
                    reasons=quality,
                    known_owners=known_weekly_owners.get(batch[0].weekly_slot, ()),
                    catalog=catalog,
                    schema_verified=entry_anchor,
                    allocation_observations=allocation,
                    full_reference_scan=weekly_references_current,
                )
                return observed, quality, allocation, {}
            renewals = {}
            dependencies = {}
            observed = _read_settings(
                session,
                profile,
                changeset,
                batch,
                controller,
                inventory,
                reasons=quality,
                schema_verified=entry_anchor,
                catalog=catalog,
                selector_renewals=renewals,
                dependency_observations=dependencies,
            )
            return observed, quality, renewals, dependencies

        grants, prior_failures = planned_setting_grants(
            profile,
            settings,
            previous,
            controller,
            changeset,
            physical_owners,
            hints,
            known_weekly_owners,
            completed,
            scoped,
            scope,
        )

        if local_plan and not scope.routine and not grants:
            # An explicit read demand must establish live layout even when
            # selection yields no properties. Do not execute the plan again.
            layout_read = partial(
                self._read_only_session, profile.address, verify_scoped_layout
            )
            layout_read.grant_identity = physical_plan_identity(
                "layout", controller, changeset
            )
            yield layout_read

        def grant_objects(batch):
            return tuple(
                dict.fromkeys(setting.object_key(profile.address) for setting in batch)
            )

        retry_counts = dict(
            previous.retry_counts
            if not scoped and same_layout
            else snapshot.retry_counts
        )
        selected = {setting.object_key(profile.address) for setting in settings}
        failed = dict.fromkeys(
            key
            for key in prior_failures
            if scoped and (key not in scope.objects or key not in selected)
        )
        pending_names = {setting.name for batch, _ in grants for setting in batch}
        dependency_previous = previous if same_layout else None
        prior_live = dependency_previous if progressive else None
        external_due = same_layout and scoped and scope.routine
        known_before = (
            previous.known_settings
            if external_due
            else prior_live.configuration
            if prior_live is not None
            else {}
        )
        dependency_contracts = profile.settings_for(changeset, catalog)
        invalidated = set()
        invalidated_bindings = set()
        attempted_by_object = {}
        cohort_attempted = set(snapshot.inventory_attempted)
        transport_failed = set()
        interrupted = None

        def invalidate(changed):
            if not changed:
                return set()
            dependents, _, _ = dependency_previous.affected_configuration(*changed)
            affected = dependents | changed
            invalidated.update(affected)
            invalidated_bindings.update(
                uid
                for uid, capability in known_before.items()
                if capability.setting.name in affected
            )
            eligible_contracts = observed_contracts(
                dependency_previous.profile.settings_for(
                    dependency_previous.changeset, catalog
                )
            )
            affected_contracts = tuple(
                setting for setting in eligible_contracts if setting.name in affected
            )
            expected = {}
            ambiguous = set()
            for setting in affected_contracts:
                for name, index in setting.expected.items():
                    if name in expected and expected[name] != index:
                        ambiguous.add(name)
                    else:
                        expected[name] = index
            for name in ambiguous:
                expected.pop(name, None)
            current_values = {
                name: row.value
                for name, index in expected.items()
                if name not in snapshot.cached_selectors
                and (row := snapshot.selector_hints.get(name)) is not None
                and row.status == "read"
                and row.index == index
                and type(row.value) is int
            }
            reasons.update(
                dict.fromkeys(
                    inactive_contracts(
                        affected_contracts, current_values, catalog=catalog
                    ),
                    "inactive",
                )
            )
            cohort_attempted.difference_update(affected)
            for name in affected:
                retry_counts.pop(name, None)
            return dependents

        def reconcile_dependency_observations(fresh, observed, stamp):
            nonlocal snapshot
            if not fresh:
                return
            dependency_observations.update(fresh)
            dependency_observation_times.update(dict.fromkeys(fresh, stamp))
            stale = {}
            candidates = {}
            candidate_times = {}
            if dependency_previous is not None:
                candidates = {
                    **dependency_previous.configuration,
                    **configuration,
                }
                candidate_times = {
                    **dependency_previous.observation_times,
                    **times,
                }
                for uid, cap in candidates.items():
                    if uid in observed:
                        continue
                    cap_stamp = candidate_times.get(uid)
                    context = dict(cap.dependency_context)
                    for name, row in fresh.items():
                        expected_index = cap.setting.expected.get(name)
                        if (
                            name == cap.setting.name
                            or expected_index is None
                            or (cap_stamp is not None and stamp <= cap_stamp)
                        ):
                            continue
                        if row.status != "read" or row.index != expected_index:
                            continue
                        if name not in context or row.value != context[name]:
                            stale[uid] = cap
                            break
            fresh_values = {
                name: row.value
                for name, row in fresh.items()
                if row.status == "read"
                and type(row.value) is int
                and any(
                    setting.name != name and setting.expected.get(name) == row.index
                    for setting in dependency_contracts
                )
            }
            inactive = inactive_contracts(
                dependency_contracts,
                fresh_values,
                catalog=catalog
                if isinstance(catalog, Catalog)
                and catalog.matches(profile.address, changeset)
                else None,
            )
            stale_names = {cap.setting.name for cap in stale.values()}.intersection(
                inactive
            )
            for name in stale_names:
                stale.update(
                    (uid, cap)
                    for uid, cap in configuration.items()
                    if cap.setting.name == name
                )
            for uid, cap in stale.items():
                live = configuration.pop(uid, None)
                if live is None:
                    continue
                observed_at = times.pop(
                    uid,
                    candidate_times.get(uid),
                )
                retained_settings[uid] = (live, observed_at)
                invalidated_bindings.add(uid)
                invalidated.add(cap.setting.name)
                reasons[cap.setting.name] = (
                    "inactive"
                    if cap.setting.name in inactive
                    else "requirements_not_confirmed"
                )
                retry_counts.pop(cap.setting.name, None)
            snapshot = replace(
                snapshot,
                configuration=dict(configuration),
                retained_settings=dict(retained_settings),
                observation_times=dict(times),
                dependency_observations=dict(dependency_observations),
                dependency_observation_times=dict(dependency_observation_times),
                property_reasons=dict(reasons),
                unverified_bindings=(
                    snapshot.unverified_bindings | invalidated_bindings
                ).difference(configuration),
            )

        def settled(name):
            return (
                reasons.get(name)
                in ("inactive", "monitoring_disabled", "layout_mismatch")
                or retry_counts.get(name, 0) >= PROPERTY_RETRY_LIMIT
            )

        def remaining_failures():
            live = {cap.setting.name for cap in configuration.values()}
            return tuple(
                key
                for key in failed
                if key in transport_failed
                or not (
                    known_by_object.get(key, set())
                    & attempted_by_object.get(key, set())
                )
                or any(
                    (
                        name not in live
                        or reasons.get(name) == "requirements_not_confirmed"
                    )
                    and not settled(name)
                    for name in known_by_object[key]
                )
            )

        if prior_live is not None:
            changed = set()
            for uid in prior_live.capabilities.keys() | snapshot.capabilities.keys():
                old = prior_live.capabilities.get(uid)
                current = snapshot.capabilities.get(uid)
                if old != current:
                    changed.add((current or old).name)
            for name, row in snapshot.selector_hints.items():
                prior = prior_live.selector_hints.get(
                    name, (configuration_hints or {}).get(name)
                )
                if prior is not None and row != prior:
                    changed.add(name)
            invalidate(changed)

        def checkpoint(*, deferred=False):
            # Unattempted live observations retain their original stamps.
            # Never revive a historical capability or one whose dependency
            # has just changed. Completed grants replace their entire scope.
            waiting = {
                uid: cap
                for uid, cap in (prior_live.configuration.items() if prior_live else ())
                if physical_owners.get(cap.device.address) == cap.device
                and cap.setting.name in pending_names
                and cap.setting.name not in invalidated
                and reasons.get(cap.setting.name) != "inactive"
            }
            failures = remaining_failures()
            # A selected failed object is still a retry until its pending
            # grant completes. Publish that evidence on every checkpoint,
            # not only after explicit deferral: otherwise the coordinator
            # can mistake its own unfinished retry for new P1 demand.
            pending_failures = {
                setting.object_key(profile.address)
                for setting in settings
                if setting.name in pending_names
            }
            failures = tuple(
                dict.fromkeys(
                    [
                        *failures,
                        *(key for key in prior_failures if key in pending_failures),
                    ]
                )
            )
            return replace(
                snapshot,
                configuration={**waiting, **configuration},
                retained_settings=dict(retained_settings),
                observation_times={
                    **{uid: prior_live.last_observation(uid)[1] for uid in waiting},
                    **times,
                },
                dependency_observations=dict(dependency_observations),
                dependency_observation_times=dict(dependency_observation_times),
                incomplete=bool(failures) if deferred else True,
                failed_objects=failures,
                retry_counts=dict(retry_counts),
                property_reasons=dict(reasons),
                unverified_bindings=(
                    snapshot.unverified_bindings | invalidated_bindings
                ).difference(waiting, configuration),
                # A foreground action can supersede this scan between grants.
                # Only the final result commits the background rotation cursor.
                # Publish the remaining names and proposed cursor at every
                # intermediate boundary, not just explicit budget deferral.
                inventory_cursor=(
                    previous.inventory_cursor if previous is not None else None
                ),
                inventory_attempted=frozenset(cohort_attempted),
                inventory_pending=(
                    (frozenset(pending_names), snapshot.inventory_cursor)
                    if scoped and scope.rotate_inventory
                    else previous.inventory_pending
                    if previous is not None
                    else None
                ),
            )

        if progressive and grants and completed is None and not local_plan:
            yield checkpoint()

        def settings_plan(batch, weekly_read):
            return physical_plan_identity(
                "settings",
                controller,
                changeset,
                tuple(batch),
                scope.intent if scoped else None,
                weekly_read,
                weekly_references_current if weekly_read else False,
                owner_context,
                tuple(sorted(hints.items())) if weekly_read else (),
                tuple(sorted(known_weekly_owners.get(batch[0].weekly_slot, ())))
                if weekly_read
                else (),
                id(catalog),
            )

        def setting_completion(batch, identity, result):
            variants = {}
            for setting in batch:
                key = (setting.object_key(profile.address), setting.name)
                variants.setdefault(key, []).append(setting)
            expected = {}
            for key, contracts in variants.items():
                members = {
                    physical_plan_identity(
                        "setting_member_completion",
                        controller,
                        changeset,
                        setting.object_key(profile.address),
                        setting.name,
                        setting.index,
                        tuple(sorted(setting.expected.items())),
                        setting.observation_contract,
                    )
                    for setting in contracts
                }
                expected[key] = (
                    next(iter(members))
                    if len(members) == 1
                    else physical_plan_identity(
                        "setting_alternative_completion",
                        controller,
                        changeset,
                        key,
                        tuple(sorted(members)),
                    )
                )
            completed = set()
            if isinstance(result, tuple) and len(result) >= 3:
                observed, quality, _ = result[:3]
                for key, contracts in variants.items():
                    if quality.get(key[1]) == "inactive" or any(
                        capability.setting in contracts
                        and capability.controller == controller
                        and capability.changeset == changeset
                        for capability in observed.values()
                    ):
                        completed.add(expected[key])
            return GrantCompletion(
                identity, frozenset(expected.values()), frozenset(completed)
            )

        for index, (batch, weekly_read) in enumerate(grants):
            pending_names.difference_update(setting.name for setting in batch)
            allocation = {}
            try:
                if completed is not None:
                    (
                        _,
                        observed,
                        quality,
                        stamp,
                        allocation,
                        fresh_dependencies,
                    ) = completed
                    completed = None
                else:
                    identity = settings_plan(batch, weekly_read)
                    checked_operation = partial(
                        checked_read, batch=batch, weekly=weekly_read
                    )
                    checked_operation.semantic_completion = partial(
                        setting_completion, batch, identity
                    )
                    operation = partial(
                        self._read_only_session,
                        profile.address,
                        checked_operation,
                    )
                    operation.grant_identity = identity
                    if describe_plan:
                        operation.grant_sequence = tuple(
                            (
                                settings_plan(pending, weekly),
                                tuple(pending),
                            )
                            for pending, weekly in grants[index:]
                        )
                    (
                        observed,
                        quality,
                        allocation,
                        fresh_dependencies,
                    ) = yield operation
                    stamp = datetime.now(UTC)
            except ReadDeferred:
                pending_names.update(setting.name for setting in batch)
                return checkpoint(deferred=True)
            except VBusTransientError as error:
                objects = grant_objects(batch)
                transport_failed.update(objects)
                # Keep completed observations; unread controls remain
                # historical. Commissioned refreshes stop after the first
                # channel fault instead of continuing optional grants.
                if interrupt_on_failure or error.phase != "response":
                    if interrupt_on_failure:
                        interrupted = error
                    # Give unattempted objects a turn before retrying the
                    # same interruption. Preserve their native order.
                    unread = {
                        key: None
                        for pending, _ in grants[index + 1 :]
                        for key in grant_objects(pending)
                    }
                    failed = {**unread, **failed}
                    failed.update(dict.fromkeys(objects))
                    reasons.update(
                        dict.fromkeys(pending_names, "parameter_unavailable")
                    )
                    reasons.update(
                        dict.fromkeys(
                            (setting.name for setting in batch), "parameter_unavailable"
                        )
                    )
                    break
                failed.update(dict.fromkeys(objects))
                reasons.update(
                    dict.fromkeys(
                        (setting.name for setting in batch), "parameter_unavailable"
                    )
                )
            else:
                reconcile_dependency_observations(fresh_dependencies, observed, stamp)
                plan = snapshot.selector_plan
                if (
                    allocation
                    and isinstance(catalog, Catalog)
                    and changeset == profile.configuration_changeset
                    and catalog.matches(profile.address, changeset)
                ):
                    # A compatible restored snapshot can have no derived
                    # plan yet. Do not lose live allocation evidence in
                    # that case or require a full selector rotation.
                    exact_plan = (
                        plan is not None
                        and plan.catalog is catalog
                        and plan.profile is profile
                    )
                    base = dict(
                        plan.base
                        if exact_plan
                        else selector_layout(
                            profile, profile.settings_for(changeset, catalog), catalog
                        )
                    )
                    if weekly_read:
                        fresh = {
                            name: row
                            for name, row in allocation.items()
                            if name in base
                        }
                    else:
                        # An unchanged exact guard still satisfies renewal
                        # demand. Only a changed guard invalidates dependents.
                        # Never promote an unconfirmed companion or a new ID.
                        layout = dict(plan.selectors) if exact_plan else base
                        fresh = {
                            name: row
                            for name, row in allocation.items()
                            if name in snapshot.selector_hints
                            and row.index == layout.get(name)
                            and name in catalog.exact_index_names
                            and catalog.by_name[name].index == row.index
                            and row.index not in catalog.sensitive_indices
                        }
                    if fresh:
                        # Commit only after the existing grant has completed.
                        # Use the same selector owner and invalidation rule as
                        # structural discovery. A changed guard also invalidates
                        # typed bindings outside this grant, without dropping
                        # their last observed values or entity identities.
                        if not weekly_read and dependency_previous is not None:
                            changed = {
                                name
                                for name, row in fresh.items()
                                if row != snapshot.selector_hints[name]
                            }
                            if changed:
                                affected = invalidate(changed) | changed
                                for uid, cap in {
                                    **dependency_previous.known_settings,
                                    **configuration,
                                }.items():
                                    name = cap.setting.name
                                    if name not in affected or uid in observed:
                                        continue
                                    guards = changed & cap.setting.expected.keys()
                                    context = dict(cap.dependency_context)
                                    # A verified action can precede renewal of
                                    # the same exact selector in this read scope.
                                    if (
                                        guards
                                        and snapshot.current_read_binding(uid, cap)
                                        and all(
                                            (row := fresh[guard]).status == "read"
                                            and type(row.value) is int
                                            and row.index == cap.setting.expected[guard]
                                            and row.value
                                            == (
                                                cap.raw
                                                if guard == name
                                                else context.get(guard)
                                            )
                                            for guard in guards
                                        )
                                    ):
                                        continue
                                    configuration.pop(uid, None)
                                    times.pop(uid, None)
                                    invalidated_bindings.add(uid)
                                    if reasons.get(name) not in (
                                        "monitoring_disabled",
                                        "layout_mismatch",
                                    ):
                                        reasons[name] = "requirements_not_confirmed"
                        selector_hints = {**snapshot.selector_hints, **fresh}
                        cached_selectors = invalidate_native_function_context(
                            catalog,
                            snapshot.selector_hints,
                            fresh,
                            snapshot.cached_selectors,
                            profile=profile,
                        )
                        if not exact_plan or not plan.matches(selector_hints):
                            plan = selector_read_plan(
                                base.items(),
                                catalog,
                                selector_hints,
                                profile=profile,
                                observed_settings=(
                                    plan.observed_settings
                                    if exact_plan
                                    else snapshot.native_observed_setting_names(catalog)
                                ),
                                hardware_groups=(
                                    plan.hardware_groups
                                    if exact_plan
                                    else {
                                        group.key
                                        for group in profile.groups
                                        if (
                                            device := physical_owners.get(group.address)
                                        )
                                        is not None
                                        and device.channel == controller.channel
                                    }
                                ),
                                include_preferences=(
                                    plan.include_preferences if exact_plan else True
                                ),
                            )
                        snapshot = replace(
                            snapshot,
                            selector_hints=selector_hints,
                            selector_observation_times={
                                **snapshot.selector_observation_times,
                                **dict.fromkeys(fresh, stamp),
                            },
                            cached_selectors=cached_selectors,
                            selector_plan=plan,
                            selector_total=len(
                                dict(plan.selectors).keys() | selector_hints.keys()
                            ),
                        )
                        hints.update(fresh)
                if known_before:
                    dependents = invalidate(
                        {
                            cap.setting.name
                            for uid, cap in observed.items()
                            if uid in known_before and known_before[uid].raw != cap.raw
                        }
                    )
                    # Only ordinary due reads introduce this new withdrawal.
                    # Explicit action reconciliation already invalidated its
                    # affected cohort before reading it. A recovered historical
                    # value is not a second external edit; do not discard
                    # dependencies independently verified by earlier grants.
                    if external_due:
                        for uid, cap in known_before.items():
                            name = cap.setting.name
                            if name not in dependents or uid in observed:
                                continue
                            configuration.pop(uid, None)
                            times.pop(uid, None)
                            invalidated_bindings.add(uid)
                            if reasons.get(name) not in (
                                "monitoring_disabled",
                                "layout_mismatch",
                            ):
                                reasons.pop(name, None)
                configuration.update(observed)
                blocked_names = {
                    setting.name
                    for setting in batch
                    if quality.get(setting.name, "requirements_not_confirmed")
                    == "requirements_not_confirmed"
                    and any(
                        name != setting.name
                        and (
                            (row := fresh_dependencies.get(name)) is None
                            or row.status != "read"
                        )
                        for name in setting.expected
                    )
                }
                if same_layout and blocked_names:
                    binding_snapshot = replace(
                        snapshot,
                        observation_times={**previous.observation_times, **times},
                        dependency_observations=dependency_observations,
                        dependency_observation_times=dependency_observation_times,
                        unverified_bindings=(
                            snapshot.unverified_bindings | invalidated_bindings
                        ),
                    )
                    for uid, cap in previous.configuration.items():
                        context = dict(cap.dependency_context)
                        if (
                            cap.setting.name in blocked_names
                            and scoped
                            and cap.setting.name not in scope.names
                            and all(
                                type(context.get(name)) is int
                                for name in cap.setting.expected
                                if name != cap.setting.name
                            )
                            and uid not in observed
                            and binding_snapshot.current_read_binding(uid, cap)
                        ):
                            configuration.setdefault(uid, cap)
                            times.setdefault(uid, previous.observation_times.get(uid))
                positive_alternatives = (
                    {
                        cap.setting.name
                        for uid, cap in configuration.items()
                        if quality.get(cap.setting.name) == "inactive"
                        and cap.setting not in batch
                        and snapshot.current_read_binding(uid, cap)
                    }
                    if quality
                    else set()
                )
                reasons.update(
                    (name, reason)
                    for name, reason in quality.items()
                    if name not in positive_alternatives
                )
                for cap in observed.values():
                    reasons.pop(cap.setting.name, None)
                times.update(dict.fromkeys(observed, stamp))
                snapshot = replace(
                    snapshot,
                    configuration=dict(configuration),
                    retained_settings=dict(retained_settings),
                    observation_times=dict(times),
                    dependency_observations=dict(dependency_observations),
                    dependency_observation_times=dict(dependency_observation_times),
                    property_reasons=dict(reasons),
                    unverified_bindings=(
                        snapshot.unverified_bindings | invalidated_bindings
                    ).difference(configuration),
                )
                # An attempted known property without verified readback
                # remains P1. Only a proven invalid contract ends that demand.
                settled_names = {
                    cap.setting.name for cap in observed.values()
                } | positive_alternatives
                batch_names = {setting.name for setting in batch}
                for setting in batch:
                    key = setting.object_key(profile.address)
                    attempted_by_object.setdefault(key, set()).add(setting.name)
                if snapshot.hardware_refresh_after is not None:
                    cohort_attempted.update(batch_names)
                for name in batch_names & known_names:
                    if name in settled_names or reasons.get(name) in (
                        "inactive",
                        "monitoring_disabled",
                        "layout_mismatch",
                    ):
                        retry_counts.pop(name, None)
                    else:
                        retry_counts[name] = retry_counts.get(name, 0) + 1
                for setting in batch:
                    if setting.name not in known_names or setting.name in settled_names:
                        continue
                    reasons.setdefault(setting.name, "requirements_not_confirmed")
                    if not settled(setting.name):
                        failed.setdefault(setting.object_key(profile.address), None)
            if progressive and index + 1 < len(grants):
                yield checkpoint()
        if interrupted is not None:
            if progressive:
                yield checkpoint()
            raise interrupted
        # Selection may not produce a weekly grant when its owner references
        # were refused or unresolved. Keep that admitted property in the same
        # bounded failed-object rotation, rather than losing its P1 demand.
        live_names = {cap.setting.name for cap in configuration.values()}
        for setting in settings:
            if setting.name in known_names - live_names:
                reasons.setdefault(setting.name, "requirements_not_confirmed")
                if not settled(setting.name):
                    failed.setdefault(setting.object_key(profile.address), None)
        if scoped:
            for name in (scope.names & known_names) - live_names:
                reasons.setdefault(name, "requirements_not_confirmed")
        remaining = remaining_failures()
        return replace(
            snapshot,
            configuration=configuration,
            retained_settings=retained_settings,
            observation_times=times,
            dependency_observations=dependency_observations,
            dependency_observation_times=dependency_observation_times,
            incomplete=bool(remaining),
            failed_objects=remaining,
            inventory_attempted=frozenset(cohort_attempted),
            retry_counts=retry_counts,
            property_reasons=reasons,
            unverified_bindings=(
                snapshot.unverified_bindings | invalidated_bindings
            ).difference(configuration),
        )

    def read_configuration_batch(
        self,
        telemetry,
        controller,
        names,
        changeset,
        packed=None,
        stable=None,
        probe_gap=None,
        *,
        catalog=None,
        semantic_names=(),
        completion=None,
    ):
        """One bounded read batch; preserve explicit semantic lookup contracts."""
        inventory = device_inventory(telemetry)
        profile, actual = find_profile(inventory)
        if profile is None and not any(
            device.address == controller.address for device in inventory
        ):
            # A partial HTTP snapshot is not evidence of controller replacement.
            # Retry only the uncommitted capture batch, without authorizing reads
            # until the exact controller is positively observed again.
            raise VBusTransientError("Controller telemetry is unavailable", "telemetry")
        if profile is None or actual != controller:
            raise VBusError("Controller identity changed during discovery")
        expected = dict(names)
        for flags in (packed or {}).values():
            for name, index in flags.items():
                if name in expected and expected[name] != index:
                    raise VBusError("Conflicting configuration parameter layout")
                expected[name] = index

        semantic_names = frozenset(semantic_names)
        if semantic_names and (
            catalog is None
            or not catalog.matches(profile.address, changeset)
            or not semantic_names.issubset(names)
        ):
            raise VBusError("Unverified semantic measurement layout")
        direct = ()
        unresolved = set()
        if catalog is not None:
            try:
                zero_hash = catalog.zero_hash_names & expected.keys()
                runtime_names = set()
                if zero_hash and catalog.matches(profile.address, changeset):
                    # Reuse the already reviewed, bounded hardware role plans.
                    # Declaration-only measurements have no active-read grant.
                    if profile.native_input_registry:
                        inputs = profile.input_layout_for(catalog)
                        runtime_names.update(
                            name for name, row in inputs.items() if row[4] is not None
                        )
                    if profile.native_output_registry:
                        outputs = profile.native_output_registry()
                        runtime_names.update(
                            name
                            for name, index, _, _ in outputs.values()
                            if expected.get(name) == index
                        )
                runtime_names.update(
                    name
                    for name in zero_hash
                    if bx_plus_selector_runtime_read(catalog, name, expected[name])
                )
                direct = (
                    catalog.verified_index_names(
                        profile.address,
                        changeset,
                        expected,
                        runtime_names=runtime_names,
                    )
                    - semantic_names
                )
                # Keep the existing guard/packed semantics even when a caller
                # explicitly asks for a dependency with no native hash.
                guarded = set(stable or {}) | set(packed or {})
                for dependents in (stable or {}).values():
                    guarded.update(dependents)
                for flags in (packed or {}).values():
                    guarded.update(flags)
                # Capture's zero-hash suppression must not erase a separately
                # admitted measurement's explicit exact-name lookup. This is
                # not an index-read exception; it still needs live resolution.
                unresolved = zero_hash - direct - guarded - semantic_names
            except CatalogError as error:
                raise VBusError(str(error)) from error
        requested = {
            name: index for name, index in expected.items() if name not in unresolved
        }

        def read(session):
            return session.read_parameter_observations(
                profile.address,
                requested,
                changeset,
                expected=requested,
                schema=profile.schema_index,
                packed=packed,
                **({"stable": stable} if stable else {}),
                **({"direct": direct} if direct else {}),
            )

        if completion is not None:

            def semantic_completion(observations):
                result = dict(observations)
                result.update(
                    (name, ParameterObservation(None, None, "not_resolved"))
                    for name in unresolved
                )
                return completion(result)

            read.semantic_completion = semantic_completion
        observations = self._read_only_session(
            profile.address, read, probe_gap=probe_gap
        )
        observations.update(
            (name, ParameterObservation(None, None, "not_resolved"))
            for name in unresolved
        )
        return {name: observations[name] for name in names}

    def _run_action_steps(self, steps):
        """Keep isolated callers serialized across their logical action."""
        with self._lock:
            result = None
            try:
                while True:
                    try:
                        step = (
                            steps.throw(result)
                            if isinstance(result, BaseException)
                            else steps.send(result)
                        )
                    except StopIteration as finished:
                        return finished.value
                    try:
                        result = step()
                    except (OSError, VBusError) as error:
                        result = error
            finally:
                steps.close()

    def set_configuration(
        self, telemetry, capability, value, catalog=None, prepare=None
    ):
        return self._run_action_steps(
            self.configuration_action_steps(
                telemetry, capability, value, catalog, prepare
            )
        )

    def configuration_action_steps(
        self, telemetry, capability, value, catalog=None, prepare=None
    ):
        """Same serialized owner; save once and confirm via a new VBus session."""
        inventory = device_inventory(telemetry)
        profile, controller = find_profile(inventory)
        if (
            profile is None
            or controller != capability.controller
            or find_device(inventory, capability.device.address) != capability.device
        ):
            raise VBusError("Configuration capability or controller identity changed")
        alternatives = tuple(
            candidate
            for candidate in profile.settings_for(capability.changeset, catalog)
            if candidate.name == capability.setting.name
        )
        # An existing source-verified control may have been registered just
        # before initial catalogue acquisition. Use its newly bound contract
        # only if the authorization and every encoding constraint are identical.
        matches = tuple(
            candidate
            for candidate in alternatives
            if candidate == capability.setting
            or (
                capability.setting.value_definition is None
                and replace(candidate, value_definition=None) == capability.setting
            )
        )
        if len(matches) != 1:
            raise VBusError("Configuration parameter is no longer supported")
        setting = matches[0]
        wanted = encode_action(setting, value)
        # A logical setting can have several firmware contracts (unit variant,
        # assignment evidence). Recheck competing live contracts, not just the
        # one in an older entity snapshot. First read selectors to bound work.

        def current_contract(session, requested=None):
            reasons = {} if requested is not None else None
            if setting.weekly_slot is not None:
                current = _read_weekly_settings(
                    session,
                    profile,
                    capability.changeset,
                    (setting,),
                    controller,
                    complete=True,
                    reasons=reasons,
                ).get(capability.unique_id)
                inactive = (
                    reasons is not None and reasons.get(setting.name) == "inactive"
                )
            else:
                selectors = {
                    candidate.installed_by.name: candidate.installed_by.index
                    for candidate in alternatives
                    if candidate.installed_by
                }
                observed = (
                    session.read_parameter_observations(
                        profile.address,
                        selectors,
                        capability.changeset,
                        expected=selectors,
                        schema=profile.schema_index,
                    )
                    if selectors
                    else {}
                )
                values = {
                    name: row.value
                    for name, row in observed.items()
                    if row.status == "read" and row.index == selectors[name]
                }
                candidates = tuple(
                    candidate
                    for candidate in alternatives
                    if candidate.installed_by is None
                    or candidate.installed_by.matches(values)
                )
                current = _read_settings(
                    session,
                    profile,
                    capability.changeset,
                    candidates,
                    controller,
                    inventory,
                    requested=requested,
                    reasons=reasons,
                ).get(capability.unique_id)
                # Missing selectors do not disprove competing contracts.
                inactive = reasons is not None and (
                    setting.name in inactive_contracts(alternatives, values)
                    or (
                        reasons.get(setting.name) == "inactive"
                        and all(
                            candidate in candidates or candidate.inactive(values)
                            for candidate in alternatives
                        )
                    )
                )
            # Both ordinary and packed controls use the same released
            # rejection path. No mutation or readback is implied.
            if current is None and inactive:
                raise ConfigurationConstraintRejected(
                    "Configuration parameter is no longer supported", inactive=True
                )
            return current

        # Hold the existing owner lock across both sessions. Never retry a save
        # when acknowledgement, release or verification is uncertain.
        def same_context(current):
            return (
                current is not None
                and current.device == capability.device
                and current.setting == setting
                and current.owners == capability.owners
                and current.active_owners == capability.active_owners
                and current.program_reference == capability.program_reference
                and current.reference_context == capability.reference_context
            )

        verified_indices = {}
        attempted = False

        def write_step():
            nonlocal attempted
            rejection = None
            with self._session(profile.address, reuse=True, mutation=True) as session:
                try:
                    with session.read_only_lookup_cache(verified_indices):
                        current = current_contract(session, wanted)
                except ConfigurationConstraintRejected as error:
                    # Prove release before reporting a rejected request.
                    rejection = error
                else:
                    if not same_context(current) or (
                        setting.weekly_slot is not None
                        and current.raw != capability.raw
                    ):
                        raise VBusError(
                            "Configuration parameter is no longer supported"
                        )
                    if prepare is not None:
                        prepare(current, wanted)
                    if current.raw == wanted:
                        return current
                    if setting.weekly_slot is not None:
                        attempted = True
                        session.write_packed_verified(
                            profile.address,
                            setting.index,
                            current.raw,
                            wanted,
                            capability.changeset,
                        )
                    elif self.fresh_grants:
                        session.write_ack(
                            profile.address,
                            setting.index,
                            wanted,
                            save=setting.save,
                        )
                    else:
                        session.write_verified(
                            profile.address,
                            setting.index,
                            wanted,
                            capability.changeset,
                            save=setting.save,
                        )
            if rejection is not None:
                raise rejection
            return None

        def verify_step():
            with self._session(
                profile.address,
                reuse=(
                    self.fresh_grants
                    and not setting.save
                    and setting.weekly_slot is None
                ),
            ) as session:
                with session.read_only_lookup_cache(
                    verified_indices
                    if not setting.save and setting.weekly_slot is None
                    else None
                ):
                    verified = current_contract(session)
                if not same_context(verified) or verified.raw != wanted:
                    raise VBusError("Configuration reconnect readback differs")
            return verified

        def reconcile_step():
            with self._session(profile.address) as session:
                return current_contract(session)

        try:
            current = yield write_step
            if current is not None:
                return current
            return (yield verify_step)
        except (OSError, VBusError) as error:
            if not attempted:
                raise
            outcome = "unavailable"
            confirmed = None
            try:
                observed = yield reconcile_step
                if same_context(observed):
                    confirmed = observed
                    outcome = (
                        "previous"
                        if observed.raw == capability.raw
                        else "requested"
                        if observed.raw == wanted
                        else "partial"
                    )
            except (OSError, VBusError):
                pass
            raise ConfigurationWriteUncertain(outcome, confirmed) from error

    def _relay_target(self, telemetry, capability):
        inventory = device_inventory(telemetry)
        profile, controller = find_profile(inventory)
        if (
            profile is None
            or controller != capability.controller
            or capability.group not in profile.groups
            or not capability.matches(inventory)
        ):
            raise VBusError("Relay capability or controller identity changed")
        return profile, controller

    def _verified_relay(self, session, profile, controller, capability):
        changeset = session.read(profile.address, 0)
        if changeset != capability.changeset:
            raise VBusError("Controller changeset changed; rediscover first")
        _, relays = _read_group(
            session,
            profile,
            changeset,
            capability.group,
            controller,
            capability.device,
            (capability.number,),
            verify_schema=True,
        )
        current = relays.get(capability.unique_id)
        if current is None or current.index != capability.index:
            raise VBusError("Relay parameter is no longer supported")
        if (
            current.registration_source != capability.registration_source
            or current.options != capability.options
        ):
            raise VBusError("Relay options changed; rediscover first")
        return current

    def _write_relay(self, session, profile, current, option):
        if option not in current.options:
            raise VBusError("Unsupported relay mode")
        wanted = MODE_VALUES[option]
        if current.value != wanted:
            value = session.write_verified(
                profile.address, current.index, wanted, current.changeset
            )
            current = replace(current, value=value)
        return current

    def set_mode(self, telemetry, capability, option):
        return self._run_action_steps(
            self.relay_action_steps(telemetry, capability, option)
        )

    def relay_action_steps(self, telemetry, capability, option):
        """Separate the SET grant and independent verification grant."""
        profile, controller = self._relay_target(telemetry, capability)
        if option not in capability.options:
            raise VBusError("Unsupported relay mode")
        verified_indices = {}
        wanted = MODE_VALUES[option]

        def write_step():
            with self._session(profile.address, reuse=True, mutation=True) as session:
                with session.read_only_lookup_cache(verified_indices):
                    current = self._verified_relay(
                        session, profile, controller, capability
                    )
                if not self.fresh_grants:
                    return True, self._write_relay(session, profile, current, option)
                if current.value == wanted:
                    return True, current
                session.write_ack(profile.address, current.index, wanted)
                return False, current

        complete, current = yield write_step
        if complete:
            return current

        def verify_step():
            # A failed ACK or RELEASE cannot replay the mutation.
            with self._session(profile.address, reuse=True) as session:
                with session.read_only_lookup_cache(verified_indices):
                    verified = self._verified_relay(
                        session, profile, controller, current
                    )
                if verified.value != wanted:
                    raise VBusError("VBus write readback differs")
            return verified

        return (yield verify_step)

    def raw_protocol_step(
        self, address, kind, commands, reuse, passive, stop, result, timeout
    ):
        """Use the existing serialized session with no native parameter discovery."""
        mutation = kind == "grant" and any(raw_mutation(frame) for frame, _ in commands)
        if stop.is_set():
            return
        with self._lock:
            if passive and self._test_observer is None:
                context = open_passive_vbus(
                    self.host, self.password, trace=True, test_route=(address, None)
                )
                self._test_observer = context, context.__enter__()
            try:
                with self._session(
                    address,
                    acquire=kind == "grant",
                    reuse=reuse,
                    mutation=mutation,
                    test_trace=result,
                    test_stop=stop,
                    raw_test=True,
                ) as session:
                    if kind == "listen":
                        stop.wait(commands)
                    else:
                        result["steps"].append({"command": "ACQUIRE"})
                        for frame, expected in commands:
                            if stop.is_set():
                                break
                            reply = session.raw_exchange(frame, timeout, expected)
                            result["steps"].append(
                                {
                                    "tx": frame.hex(),
                                    "response": {
                                        "source": reply.source,
                                        "destination": reply.destination,
                                        "command": reply.command,
                                        "index": reply.index,
                                        "value": reply.value,
                                    },
                                }
                            )
                            if reply.command & 0xFF80 == 0x4300:
                                result["refused"] = True
                                break
                if kind == "grant":
                    result["steps"].append({"command": "RELEASE"})
            finally:
                if self._test_observer is not None:
                    result["passive"] = self._test_observer[1]()

    def protocol_test_step(
        self, telemetry, capability, kind, commands, reuse, passive, stop, result
    ):
        """Run one bounded experiment through the existing serialized writer."""
        profile, controller = self._relay_target(telemetry, capability)
        mutation = kind == "grant" and any(cmd == "SET" for cmd, _ in commands)
        if kind == "grant" and any(
            cmd in ("SET", "EXPECT") and value not in capability.options
            for cmd, value in commands
        ):
            raise VBusError("Unsupported relay mode")
        if stop.is_set():
            return capability
        current = capability
        with self._lock:
            if passive and self._test_observer is None:
                context = open_passive_vbus(
                    self.host,
                    self.password,
                    trace=True,
                    test_route=(profile.address, capability.index),
                )
                self._test_observer = context, context.__enter__()
            try:
                with self._session(
                    profile.address,
                    acquire=kind == "grant",
                    reuse=reuse,
                    mutation=mutation,
                    test_trace=result,
                    test_index=capability.index,
                    test_stop=stop,
                ) as session:
                    if kind == "listen":
                        stop.wait(commands)
                    elif not stop.is_set():
                        current = self._verified_relay(
                            session, profile, controller, capability
                        )
                        result["steps"].append(
                            {"command": "ACQUIRE", "value": current.changeset}
                        )
                        for command, value in commands:
                            if stop.is_set():
                                break
                            if command == "SET":
                                # Recheck the same native contract before each
                                # independent physical change in this grant.
                                current = self._verified_relay(
                                    session, profile, controller, current
                                )
                                if stop.is_set():
                                    break
                                current = self._write_relay(
                                    session, profile, current, value
                                )
                                observed = current.current_option
                            elif command == "CHANGESET":
                                observed = session.read(profile.address, 0)
                                if observed != current.changeset:
                                    raise VBusError(
                                        "Controller changeset changed; rediscover first"
                                    )
                            else:
                                raw = session.read(profile.address, current.index)
                                current = replace(current, value=raw)
                                observed = current.current_option
                                if observed is None:
                                    raise VBusError("Unsupported current relay mode")
                            result["steps"].append(
                                {
                                    "command": command,
                                    "requested": value,
                                    "value": observed,
                                    "monotonic": monotonic(),
                                }
                            )
                            if command == "EXPECT" and observed != value:
                                result["expectation_failed"] = True
                                break
                if kind == "grant":
                    result["steps"].append({"command": "RELEASE"})
            finally:
                if self._test_observer is not None:
                    result["passive"] = self._test_observer[1]()
        return current
