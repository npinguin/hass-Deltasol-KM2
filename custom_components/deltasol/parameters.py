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
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import cached_property, partial
from threading import RLock, Timer
from time import monotonic, sleep

from .bx_plus import (
    SETTINGS,
    WEEKLY_OWNERS,
    native_menu_review_reason,
    weekly_settings_for,
)
from .catalog import CatalogError, decoded_value
from .configuration import (
    ActorReferences,
    ConfigurationCapability,
    Setting,
    WeeklyOwner,
    WeeklyProgram,
    bind_setting,
    encode_action,
    is_operating_control,
    observed_function_assignments,
)
from .vbus import (
    ERROR_CODES,
    ParameterObservation,
    VBusError,
    VBusTransientError,
    open_vbus,
)

# Initial conservative reconnect guard; tune against physical KM2 evidence.
SESSION_GAP_SECONDS = 1.5
SESSION_IDLE_SECONDS = 10
RELAY_RETRY_DELAYS = (2, 5)
SESSION_FAILURE_GAPS = (2, 5, 10, 20, 30)
NO_REFRESH_LEAD = timedelta(0)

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

    @cached_property
    def _dependency_index(self):
        """Static profile relationships, not current controller availability."""
        index = {}
        for setting in self.settings:
            for name in setting.expected:
                index.setdefault(name, []).append(setting)
        return {name: tuple(settings) for name, settings in index.items()}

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

    def _bind_catalog(self, catalog):
        """Compile only the static, already provenance-checked metadata."""
        try:
            definitions = catalog.by_name
        except CatalogError:
            return (), {}
        bound = []
        rejected = {}
        for setting in self.settings:
            try:
                bound.append(bind_setting(setting, definitions))
            except CatalogError as error:
                rejected.setdefault(setting.name, set()).add(str(error))
        if self.weekly_factory is not None:
            bound.extend(self.weekly_factory(definitions))
        return tuple(bound), {
            name: tuple(sorted(reasons)) for name, reasons in rejected.items()
        }


def bx_plus_telemetry_binding(key, endpoint, controller):
    """Logical owner and capability for exact native BX Plus packet fields.

    RESOL resol-vbus specification 20240922 (blob 4b3058e2...):
    7113 is the aggregate module temperature packet, 7E6n the per-module
    telemetry packet, 665n the resistor packet / addressed command target.
    The mapping describes semantics, not proof of installation or authority.
    """
    identity = http_field_identity(key, endpoint)
    if identity is None or controller is None or controller.address != 0x7112:
        return None
    device, (destination, protocol, command, field_id) = identity
    if (
        device.channel != controller.channel
        or device.serial != controller.serial
        or protocol != 0x10
    ):
        return None
    address = device.address
    if command == 0x0100 and destination == 0x0010:
        if address == 0x7112:
            for number in range(1, 10):
                if field_id == f"{2 * (number - 1):03d}_2_0" and endpoint.unit in (
                    "°C",
                    "°F",
                ):
                    return address, f"input/S{number}/temperature"
            for number in range(1, 6):
                if field_id == f"{39 + number:03d}_1_0" and endpoint.unit == "%":
                    return address, f"output/R{number}/actual_speed"
            # Exact generated RESOL packet IDs, corroborated by the native
            # German BX Plus field definitions. No active-read binding inferred.
            inputs = {
                "018_2_0": ("input/S10/irradiance", ("W/qm", "W/m²")),
                "020_2_0": ("input/S11/temperature", ("°C", "°F")),
                "022_2_0": ("input/S12/temperature", ("°C", "°F")),
                "024_4_0": ("input/S9/flow", ("l/h", "L/h")),
                "028_4_0": ("input/S11/flow", ("l/h", "L/h")),
                "032_4_0": ("input/S12/flow", ("l/h", "L/h")),
                "036_2_0": ("input/S11/pressure", ("bar",)),
                "038_2_0": ("input/S12/pressure", ("bar",)),
            }
            if (binding := inputs.get(field_id)) and endpoint.unit in binding[1]:
                return address, binding[0]
            if not endpoint.unit:
                if field_id == "048_4_0":
                    return address, "system/date"
                if field_id == "052_4_0":
                    return address, "diagnostic/error_mask"
                if field_id in (
                    "052_1_1",
                    "052_1_2",
                    "052_1_32",
                    "052_1_64",
                    "052_1_128",
                    "052_1_512",
                    "052_1_1024",
                    "052_1_4096",
                    "052_1_8192",
                    "052_1_16384",
                ):
                    return (
                        address,
                        f"diagnostic/error_flag/{field_id.rsplit('_', 1)[1]}",
                    )
                if field_id == "068_4_0":
                    return address, "diagnostic/warning_mask"
                if field_id in ("068_1_4", "068_1_8", "068_1_16", "068_1_2048"):
                    return (
                        address,
                        f"diagnostic/warning_flag/{field_id.rsplit('_', 1)[1]}",
                    )
            if endpoint.unit == "%" and field_id in ("064_1_0", "065_1_0"):
                return address, f"output/{'A' if field_id == '064_1_0' else 'B'}/signal"
        elif address == 0x7113 or address in (0x7E61, 0x7E62):
            for module in (1, 2):
                if address not in (0x7113, 0x7E60 + module):
                    continue
                start = 12 * (module - 1) if address == 0x7113 else 0
                for number in range(1, 7):
                    if (
                        field_id == f"{start + 2 * (number - 1):03d}_2_0"
                        and endpoint.unit in ("°C", "°F")
                    ):
                        return 0x6650 + module, f"input/S{number}/temperature"
                if address != 0x7113 and endpoint.unit == "%":
                    for number in range(1, 6):
                        if field_id == f"{11 + number:03d}_1_0":
                            return 0x6650 + module, f"output/R{number}/actual_speed"
        elif 0x7121 <= address <= 0x7127:
            if field_id == "000_2_0" and endpoint.unit in ("°C", "°F"):
                return address, "flow/target_temperature"
            if field_id == "002_1_0" and not endpoint.unit:
                return address, "operating/status"
        elif 0x7131 <= address <= 0x7137:
            fields = {
                "000_4_0": ("energy/total", ("Wh", "kWh", "MWh", "GWh")),
                "004_4_0": ("power", ("W", "kW")),
                "008_4_0": ("energy/today", ("Wh", "kWh", "MWh", "GWh")),
                "012_4_0": ("energy/week", ("Wh", "kWh", "MWh", "GWh")),
                "016_4_0": ("volume/total", ("l", "L")),
            }
            if (binding := fields.get(field_id)) and endpoint.unit in binding[1]:
                return address, binding[0]
    elif (
        command == 0x0100
        and address in (0x6651, 0x6652)
        and destination == controller.address
    ):
        for number in range(1, 7):
            if field_id == f"{4 * (number - 1):03d}_4_0" and endpoint.unit in (
                "Ω",
                "Ohm",
            ):
                return address, f"input/S{number}/resistance"
    elif command == 0x0200 and address == 0x7112 and 0x6651 <= destination <= 0x665F:
        # Addressed module command channels, not actual relay output and
        # not aliases across destinations, even when labels/values agree.
        for number in range(1, 6):
            for channel in (1, 2):
                offset = 8 * (number - 1) + 4 * (channel - 1)
                if field_id == f"{offset:03d}_1_0" and endpoint.unit == "%":
                    return destination, f"command/R{number}/{channel}/speed"
                if field_id == f"{offset + 1:03d}_3_0" and endpoint.unit == "s":
                    return destination, f"command/R{number}/{channel}/timer"
        if not endpoint.unit:
            for number in range(1, 7):
                if field_id == f"{39 + number:03d}_1_0":
                    return destination, f"command/S{number}/output_type"
    return None


def bx_plus_temperature_parameter_binding(
    key, endpoint, controller, catalog, inventory
):
    """Pinned BX Plus scalar temperature contract, never a write binding."""
    identity = http_field_identity(key, endpoint)
    binding = bx_plus_telemetry_binding(key, endpoint, controller)
    if identity is None or binding is None or not binding[1].endswith("/temperature"):
        return None
    address, capability = binding
    number = int(capability.split("/")[1][1:])
    if address == controller.address:
        if identity[0] != controller or not 1 <= number <= 9:
            return None
        owner, base = "Regler", 225
    elif address in (0x6651, 0x6652):
        module = find_device(inventory or {}, address)
        if (
            module is None
            or module.serial != controller.serial
            or module.channel != controller.channel
        ):
            return None
        owner = f"Modul{address - 0x6650}"
        base = 920 if address == 0x6651 else 1022
    else:
        return None
    suffix = "C" if endpoint.unit == "°C" else "F"
    parent = f"Sensor_{owner}_S{number}_Wert"
    name = f"{parent}_{suffix}"
    index = base + 17 * (number - 1) + (suffix == "F")
    row = catalog.by_name.get(name)
    kind = (
        "TemperatureCelsiusSensor" if suffix == "C" else "TemperatureFahrenheitSensor"
    )
    if (
        row is None
        or row.index != index
        or row.excluded is not None
        or row.metadata.get("rpt_storage") != "volatile"
        or row.metadata.get("compound_ref") != parent
        or row.metadata.get("storeFactor") != "0.1"
        or kind not in row.metadata.get("type_chain", ())
    ):
        return None
    return name, index


def bx_plus_telemetry_parameter_candidates(
    key, endpoint, controller, catalog, inventory
):
    """Exact typed read candidates; never assert live or equivalent observations.

    Reuse the native packet mapping and pinned layout, not field labels or
    coincident captured values. Each group is one candidate source; all its
    components must be read and coherently decoded before use.
    """
    binding = bx_plus_telemetry_binding(key, endpoint, controller)
    if binding is None:
        return ()
    address, capability = binding
    owner = find_device(inventory or {}, address)
    if (
        owner is None
        or owner.serial != controller.serial
        or owner.channel != controller.channel
    ):
        return ()

    def component(name, index, storage, kind, **metadata):
        row = catalog.by_name.get(name)
        if (
            row is None
            or row.index != index
            or row.metadata.get("rpt_storage") != storage
            or kind not in row.metadata.get("type_chain", ())
            or any(row.metadata.get(k) != v for k, v in metadata.items())
            or (
                row.excluded is not None
                and not (
                    storage == "abstract"
                    and row.metadata.get("compound_parent_read_candidate") is True
                    and row.excluded == "non_value_definition"
                )
            )
        ):
            return None
        return name, index

    if capability.endswith("/temperature"):
        direct = bx_plus_temperature_parameter_binding(
            key, endpoint, controller, catalog, inventory
        )
        if direct is None:
            return bx_plus_review_candidates(address, capability, catalog)
        name, index = direct
        parent = name[:-2]
        base = index - (1 if endpoint.unit == "°C" else 2)
        proxy = component(
            parent,
            base,
            "abstract",
            "TemperatureProxy",
            selector_ref="TemperatureHysteresisSelector",
            compound_parent_read_candidate=True,
        )
        selector = component(
            "TemperatureHysteresisSelector",
            60,
            "preferences",
            "VtTemperatureHysteresisSelector",
        )
        # Both selected variants must have the identical typed scale.
        variants = [
            component(
                f"{parent}_{suffix}",
                base + offset,
                "volatile",
                kind,
                compound_ref=parent,
                storeFactor="0.1",
            )
            for offset, suffix, kind in (
                (1, "C", "TemperatureCelsiusSensor"),
                (2, "F", "TemperatureFahrenheitSensor"),
            )
        ]
        candidates = [("temperature_scalar", (direct,))]
        if proxy and selector and all(variants):
            candidates.append(("temperature_proxy", (selector, proxy)))
        return tuple(candidates)

    if not 0x7131 <= address <= 0x7137:
        return bx_plus_review_candidates(address, capability, catalog)
    slot = address - 0x7130
    prefix = f"Wmz{slot}"
    base = 17260 + 133 * (slot - 1)
    selector = component(f"{prefix}_Type", base, "preferences", "WmzX_Type")
    if selector is None:
        return ()
    energy = {
        "energy/total": ("Wert", 19),
        "energy/today": ("WertHeute", 23),
        "energy/week": ("WertWoche", 31),
    }
    if capability in energy:
        name, offset = energy[capability]
        parent = f"{prefix}_{name}"
        parts = (
            component(
                f"{parent}_Wh",
                base + offset,
                "persistent",
                "EnergyWattHour",
                struct_ref=parent,
            ),
            component(
                f"{parent}_GWh",
                base + offset + 1,
                "persistent",
                "EnergyGigaWattHour",
                struct_ref=parent,
            ),
        )
        return (("energy_counter", (selector, *parts)),) if all(parts) else ()
    if capability == "volume/total":
        volume = component(
            f"{prefix}_Volumen_L",
            base + 55,
            "persistent",
            "VolumeLiter",
            struct_ref=f"{prefix}_Volumen",
        )
        return (("volume_counter", (selector, volume)),) if volume else ()
    if capability == "power":
        # The exact volatile watt child is a candidate, not an energy counter.
        # Its catalogue type is also asserted against the pinned archive.
        power = catalog.by_name.get(f"{prefix}_Leistung_W")
        if (
            power is not None
            and power.index == base + 86
            and power.excluded is None
            and power.metadata.get("rpt_storage") == "volatile"
            and power.metadata.get("compound_ref") == f"{prefix}_Leistung"
            and power.metadata.get("unit", "").strip() == "W"
        ):
            return (("power_scalar", (selector, (power.name, power.index))),)
    return ()


def bx_plus_review_candidates(address, capability, catalog):
    """Pinned native candidates, not an authorization for a runtime fallback.

    Packet labels are not native RPT channel numbers. Keep the candidate
    routes separate until physical identity and decoding are established.
    """
    refs = []
    if address == 0x7112:
        analog = {
            "input/S10/irradiance": ("SensorEinstrahlung_Regler_S16_Wert", 682),
            "input/S9/flow": ("SensorVolumenstrom_Regler_S13_Wert_LpH", 582),
            "input/S11/flow": ("SensorVolumenstrom_Regler_S19_Wert_LpH", 647),
            "input/S12/flow": ("SensorVolumenstrom_Regler_S20_Wert_LpH", 660),
            "input/S11/pressure": ("SensorDruck_Regler_S19_Wert_Bar", 711),
            "input/S12/pressure": ("SensorDruck_Regler_S20_Wert_Bar", 722),
        }
        if capability in analog:
            refs.append(analog[capability])
        if capability in ("input/S11/temperature", "input/S12/temperature"):
            # Both numbering interpretations remain review-only. Neither
            # equal labels nor an inactive capture can resolve this ambiguity.
            numbers = (11, 19) if capability.startswith("input/S11/") else (12, 20)
            for number in numbers:
                base = 225 + 17 * (number - 1)
                for suffix, offset in (("C", 0), ("F", 1)):
                    refs.append(
                        (f"Sensor_Regler_S{number}_Wert_{suffix}", base + offset)
                    )
    if address in (0x7112, 0x6651, 0x6652) and capability.endswith("/actual_speed"):
        group = {
            0x7112: ("Regler", 1972),
            0x6651: ("Modul1", 2168),
            0x6652: ("Modul2", 2238),
        }
        owner, base = group[address]
        number = int(capability.split("/")[1][1:])
        if 1 <= number <= 5:
            refs.append((f"Relais_{owner}_R{number}_Wert", base + 14 * (number - 1)))
    if 0x7121 <= address <= 0x7127:
        slot = address - 0x7120
        prefix = f"Heizung_Heizkreis{slot}"
        offset = 495 * (slot - 1)
        if capability == "operating/status":
            refs.append((f"{prefix}_Status", 13686 + offset))
        elif capability == "flow/target_temperature":
            refs.extend(
                (
                    (f"{prefix}_TVorlaufSoll_C", 13812 + offset),
                    (f"{prefix}_TVorlaufSoll_F", 13813 + offset),
                )
            )
    return tuple(
        ("review_only", ((name, index),))
        for name, index in refs
        if (row := catalog.by_name.get(name)) is not None
        and row.index == index
        and row.excluded is None
        and row.type_id == f"Vt{name}"
        and row.metadata.get("rpt_storage") == "volatile"
    )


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
        settings=SETTINGS,
    ),
)


@dataclass(frozen=True)
class DeviceIdentity:
    """Identity from the existing telemetry, not the user-facing device name."""

    channel: int
    address: int
    source: str
    serial: str

    @property
    def native_key(self):
        """Physical identity independent of localized or repeated source labels."""
        return f"{self.serial}/{self.channel:02X}/{self.address:04X}"


def http_field_identity(key, endpoint):
    """Exact native packet/field route; never infer property equivalence by label.

    DLx JSON converter omits protocol 10 from ordinary VBus packet IDs.
    Treat only that documented representation difference as an alias.
    """
    header, separator, field_id = key.partition("__")
    parts = header.split("_")
    if not separator or not field_id or len(parts) not in (4, 5):
        return None
    if len(parts) == 4:
        parts.insert(3, "10")
    if any(
        len(value) != width for value, width in zip(parts, (2, 4, 4, 2, 4), strict=True)
    ):
        return None
    if any(char not in "0123456789abcdefABCDEF" for value in parts for char in value):
        return None
    serial = (endpoint.product_details or {}).get("serial")
    if not serial or not endpoint.bus_src:
        return None
    channel, destination, address, protocol, command = (
        int(value, 16) for value in parts
    )
    device = DeviceIdentity(channel, address, endpoint.bus_src, serial)
    return device, (destination, protocol, command, field_id)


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
            identities[key] = (
                f"{controller.serial}/{controller.channel:02X}/{address:04X}/"
                f"{capability}"
            )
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
        return temperature_read_plan(
            key, endpoint, controller, changeset, catalog, inventory, capture
        )
    candidates = telemetry_parameter_candidates(
        key, endpoint, controller, changeset, catalog, inventory
    )
    if len(candidates) == 1 and candidates[0][0] in (
        "energy_counter",
        "volume_counter",
        "power_scalar",
    ):
        return candidates[0]
    return None


def telemetry_read_guards(plans):
    """Check selectors and counter rollover within the existing serialized grant."""
    stable = {}
    for kind, components in plans:
        if kind == "temperature_scalar":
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
    if not profile or not profile.telemetry_binding:
        return {}
    groups = {}
    # A fallback plan must also consider a historically bound route whose
    # current metadata conflicts. Live selection must use current metadata.
    routes = (
        {**current, **historical} if historical_bindings else {**historical, **current}
    )
    for key, endpoint in routes.items():
        binding = profile.telemetry_binding(key, endpoint, controller)
        if binding is None:
            continue
        address, capability = binding
        if address not in (0x6651, 0x6652) or not capability.endswith("/temperature"):
            continue
        device = find_device(inventory, address)
        if device is None or device.serial != controller.serial:
            continue
        groups.setdefault(binding, []).append(key)
    aliases = {}
    for keys in groups.values():
        # Keep a deterministic order, preferring the module-local broadcast.
        ordered = tuple(
            sorted(
                keys,
                key=lambda key: (
                    http_field_identity(key, routes[key])[0].address == 0x7113,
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


def find_device(inventory, address):
    """Require exactly one observed identity on the supported local bus."""
    matches = [device for device in inventory if device.address == address]
    return matches[0] if len(matches) == 1 and matches[0].channel == 0 else None


def find_profile(inventory):
    """Do not write if the observed controller identity is ambiguous."""
    matches = [
        (profile, device)
        for profile in PROFILES
        if (device := find_device(inventory, profile.address))
    ]
    return matches[0] if len(matches) == 1 else (None, None)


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


@dataclass(frozen=True)
class RefreshScope:
    """Read exact dependent properties or recover an entire failed object."""

    objects: frozenset[tuple[str, str | int]] = frozenset()
    owners: frozenset[str] = frozenset()
    names: frozenset[str] = frozenset()
    relays: bool = False
    recovery_relays: frozenset[str] = frozenset()
    rotate_inventory: bool = False
    monitoring_disabled: frozenset[str] = frozenset()
    routine: bool = False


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
    incomplete: bool = False
    failed_objects: tuple[tuple[str, str | int], ...] = ()
    property_reasons: dict[str, str] = field(default_factory=dict)
    # Runtime-only cursor; a restart independently revalidates the inventory.
    inventory_cursor: str | None = None

    @property
    def selector_coverage(self):
        """Separate attempted selectors from positively read observations."""
        counts = Counter(item.status for item in self.selector_hints.values())
        attempted = len(self.selector_hints)
        return {
            "total": self.selector_total,
            "attempted": attempted,
            "observed": counts["read"],
            "refused": counts["read_refused"],
            "unresolved": counts["not_resolved"],
            "layout_mismatch": counts["layout_mismatch"],
            "pending": self.selector_total - attempted,
        }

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

    def affected_configuration(self, name, *, timer_owner=None):
        """Reuse exact profile contracts and positively observed native links."""
        contracts = (
            self.profile.dependent_settings(self.changeset, name)
            if self.profile
            else ()
        )
        owners = (
            self.profile.affected_weekly_owners(self.changeset, name)
            if self.profile
            else set()
        )
        if timer_owner:
            owners.add(timer_owner)
        dependents = {setting.name for setting in contracts if setting.name != name}
        objects = {setting.object_key(self.controller.address) for setting in contracts}
        for cap in self.known_settings.values():
            if cap.setting.name == name:
                continue
            if (
                cap.setting.name in dependents
                or name in cap.setting.expected
                or name in dict(cap.reference_context)
                or owners.intersection(cap.owners)
            ):
                dependents.add(cap.setting.name)
                objects.add(cap.setting.object_key(self.controller.address))
        return dependents, objects, owners

    def property_quality(self, uid):
        """Describe retained evidence without granting live authority."""
        if uid in self.configuration or uid in self.capabilities:
            return "available"
        known, _ = self.last_observation(uid)
        setting = getattr(known, "setting", None)
        if setting is None:
            return "requirements_not_confirmed"
        if setting.name in self.property_reasons:
            return self.property_reasons[setting.name]
        if setting.object_key(self.controller.address) in self.failed_objects:
            return "parameter_unavailable"
        return "requirements_not_confirmed"

    def inventory_checkpoint(self):
        """Persist observations, not authorization or serialized contracts."""

        def observation(cap):
            _, stamp = self.last_observation(cap.unique_id)
            return {
                "device": [cap.device.address, cap.device.source],
                "observed_at": stamp.isoformat() if stamp else None,
            }

        return {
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
        for setting in profile.settings_for(changeset, catalog):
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
        return snapshot

    def operational_deadline(self, now, interval, *, lead=NO_REFRESH_LEAD):
        """Seconds until the oldest live operational read should start."""
        uids = (
            *self.capabilities,
            *(
                uid
                for uid, cap in self.configuration.items()
                if is_operating_control(cap.setting)
            ),
        )
        remaining = interval.total_seconds()
        for uid in uids:
            stamp = self.observation_times.get(uid, self.observed_at)
            if stamp is None:
                return 0
            remaining = min(remaining, (stamp + interval - lead - now).total_seconds())
        return max(0, remaining)

    def due_scope(
        self, now, interval, static_interval, *, lead=NO_REFRESH_LEAD, excluded_names=()
    ):
        """Schedule observed properties by age, reserving capacity for static reads."""
        operational = {}
        static = {}
        for uid, capability in self.configuration.items():
            setting = capability.setting
            if setting.name in excluded_names:
                continue
            stamp = self.observation_times.get(uid, self.observed_at)
            urgent = is_operating_control(setting)
            deadline = interval - lead if urgent else static_interval
            if stamp is None or now - stamp >= deadline:
                age_key = stamp.timestamp() if stamp else float("-inf")
                candidates = operational if urgent else static
                candidates[setting.name] = min(
                    age_key, candidates.get(setting.name, float("inf"))
                )
        # Select the oldest distinct operating names first. An overdue
        # backlog must not grow the routine refresh without bound.
        names = set(
            sorted(operational, key=lambda name: (operational[name], name))[
                :OPERATING_NAMES_PER_REFRESH
            ]
        )
        if static:
            names.add(min(static, key=lambda name: (static[name], name)))
        relays = any(
            (stamp := self.observation_times.get(uid, self.observed_at)) is None
            or now - stamp >= interval - lead
            for uid in self.capabilities
        )
        return RefreshScope(names=frozenset(names), relays=relays)

    def invalidate_configuration(self, names):
        """Keep unrelated live evidence and retain only invalidated history."""
        return replace(
            self,
            configuration={
                uid: cap
                for uid, cap in self.configuration.items()
                if cap.setting.name not in names
            },
        ).reconcile(self)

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
        else:
            capabilities = {**capabilities, uid: capability}
        return replace(
            self,
            capabilities=capabilities,
            configuration=configuration,
            selector_hints=selector_hints,
            property_reasons={
                name: reason
                for name, reason in self.property_reasons.items()
                if name not in dependents
            },
        ).reconcile(self, verified_uid=uid)

    def last_observation(self, uid):
        """Return historical evidence; this is never a live capability gate."""
        for live, retained in (
            (self.capabilities, self.retained_relays),
            (self.configuration, self.retained_settings),
        ):
            if uid in live:
                return live[uid], self.observation_times.get(uid, self.observed_at)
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
        return {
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
                        previous.observation_times.get(uid, previous.observed_at),
                    )
                    for uid, cap in old.items()
                    if uid not in current
                },
            }

        live = self.capabilities.keys() | self.configuration.keys()
        if verified_uid is None:
            times = {
                uid: self.observation_times.get(uid, self.observed_at) for uid in live
            }
        else:
            times = {
                uid: previous.observation_times.get(uid, previous.observed_at)
                for uid in live
            }
            if verified_uid in times:
                times[verified_uid] = datetime.now(UTC)
        return replace(
            self,
            retained_relays=retain(
                previous.capabilities, previous.retained_relays, self.capabilities
            ),
            retained_settings=retain(
                previous.configuration, previous.retained_settings, self.configuration
            ),
            observation_times=times,
        )


SELECTORS_PER_REFRESH = 4
INITIAL_SELECTORS_PER_REFRESH = 16
SETTINGS_PER_GRANT = 32
OPERATING_NAMES_PER_REFRESH = 8
ROUTINE_NAMES_PER_GRANT = 12
FAILED_OBJECTS_PER_REFRESH = 1


def scheduled_setting_names(contracts, hints):
    """Select installed candidates; a hint never grants live write authority."""
    return {
        setting.name
        for setting in contracts
        if setting.weekly_slot is not None
        or setting.installed_by is None
        or (
            (row := hints.get(setting.installed_by.name)) is not None
            and row.status == "read"
            and row.index == setting.installed_by.index
            and setting.installed_by.matches({setting.installed_by.name: row.value})
        )
    }


def inactive_rotation_names(contracts, hints, reasons):
    """Exclude only retained, already disproved ordinary property variants.

    A negative exact selector is scheduling evidence, never authority.
    Unknown/refused/changed selectors and explicit recovery remain eligible.
    """
    variants = {}
    for setting in contracts:
        variants.setdefault(setting.name, []).append(setting)
    return {
        name
        for name, candidates in variants.items()
        if reasons.get(name) == "inactive"
        and all(
            setting.weekly_slot is None
            and (selector := setting.installed_by) is not None
            and (row := hints.get(selector.name)) is not None
            and row.status == "read"
            and row.index == selector.index
            and type(row.value) is int
            and not selector.matches({selector.name: row.value})
            for setting in candidates
        )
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


def setting_batches(settings, controller_address, isolated_objects=()):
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
        or previous.failed_objects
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

    if scope.rotate_inventory:
        # Only the original due operating names are eligible; background
        # rotation stays in its own normal grants.
        if not scope.relays:
            return None
        live_names = {
            cap.setting.name
            for cap in previous.configuration.values()
            if is_operating_control(cap.setting)
        }
        static_names = {
            setting.name for setting in settings if not is_operating_control(setting)
        }
        operating = tuple(
            setting
            for setting in settings
            if setting.name in scope.names & live_names
            and setting.name not in static_names
        )
        return bounded_batch(operating, SETTINGS_PER_GRANT)

    if scope.relays and any(is_operating_control(setting) for setting in settings):
        # A due static property should not force another operational grant.
        # Keep the whole mixed batch when it fits; otherwise retain all
        # variants of operational names and leave the other work pending.
        combined = bounded_batch(settings, SETTINGS_PER_GRANT)
        if combined is not None:
            return combined
        static_names = {
            setting.name for setting in settings if not is_operating_control(setting)
        }
        operating = tuple(
            setting for setting in settings if setting.name not in static_names
        )
        return bounded_batch(operating, SETTINGS_PER_GRANT)
    return bounded_batch(settings, ROUTINE_NAMES_PER_GRANT)


def _checked_parameters(session, profile, changeset, expected):
    """Resolve dynamically and verify the reference layout."""
    found = session.read_parameter_observations(
        profile.address, expected, changeset, strict=True, expected=expected
    )
    if any(
        result.status == "layout_mismatch"
        or (result.index is not None and result.index != expected[name])
        for name, result in found.items()
    ):
        raise VBusError("Unrecognized controller parameter layout")
    return {
        name: result.value for name, result in found.items() if result.status == "read"
    }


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
        return session.read_parameter_observations(
            profile.address,
            expected,
            changeset,
            expected=expected,
            schema=schema,
        )

    def merge(observed, expected):
        for name in expected:
            values.pop(name, None)
            values.pop(name + "#verified", None)
        values.update(
            {
                name: row.value
                for name, row in observed.items()
                if row.status == "read" and row.index == expected[name]
            }
        )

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
            session, profile, changeset, group, controller, device, numbers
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


def inactive_contracts(settings, values):
    """Only classify inactive when every variant has a disproved live selector."""
    variants = {}
    for setting in settings:
        variants.setdefault(setting.name, []).append(setting)
    return {
        name
        for name, candidates in variants.items()
        if all(
            (selector := setting.installed_by) is not None
            and type(values.get(selector.name)) is int
            and not selector.matches(values)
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
):
    """Re-read exact hashes and conditional dependencies, never probe writes."""
    # Reuse only same-grant relay registration evidence. Both polling and
    # actions independently verify the relay and the exact EM exception.
    contracts = tuple(settings)
    eligible = []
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
                )
            relays = relay_reads[key]
            if not any(
                cap.group == group
                and cap.number == setting.owner_relay
                and cap.device == device
                and cap.speed_control
                and cap.current_option == "Auto"
                for cap in relays.values()
            ):
                continue
        eligible.append(setting)
    settings = eligible
    expected = {}
    for setting in settings:
        for name, index in setting.expected.items():
            if name in expected and expected[name] != index:
                raise VBusError("Conflicting configuration parameter layout")
            expected[name] = index
    if not expected:
        return {}
    # Ordinary refresh needs the complete native Type registry, but details
    # of nonmatching function slots have no assignment meaning. Independent
    # action validation still reads the complete static contract.
    selections = (
        {
            reference
            for setting in settings
            for reference in setting.function_selections()
        }
        if reasons is not None
        else set()
    )
    first = (
        {
            name: index
            for setting in settings
            for name, index in setting.observation_expected.items()
        }
        if selections
        else expected
    )
    observed = session.read_parameter_observations(
        profile.address,
        first,
        changeset,
        expected=first,
        schema=profile.schema_index,
    )
    values = {
        name: result.value
        for name, result in observed.items()
        if result.status == "read" and result.index == expected[name]
    }
    # The first phase verified the exact live Schema in this grant.
    # Later read-only phases retain their own live changeset and semantic
    # index checks. Independent actions continue to verify Schema each time.
    followup_schema = profile.schema_index if reasons is None else None
    details = {
        name: index
        for reference in selections
        for name, index in reference.detail_layout(values).items()
        if name not in observed
    }
    if details:
        rows = session.read_parameter_observations(
            profile.address,
            details,
            changeset,
            expected=details,
            schema=followup_schema,
        )
        observed.update(rows)
        values.update(
            {
                name: row.value
                for name, row in rows.items()
                if row.status == "read" and row.index == expected[name]
            }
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
        programs = session.read_parameter_observations(
            profile.address,
            program_expected,
            changeset,
            expected=program_expected,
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
        observed_links = session.read_parameter_observations(
            profile.address,
            links,
            changeset,
            expected=links,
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
        variants = {}
        for setting in contracts:
            variants.setdefault(setting.name, []).append(setting)
        inactive = inactive_contracts(contracts, values)
        for name, candidates in variants.items():
            if name in inactive:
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
    return {uid: cap for uid, cap in result.items() if uid not in ambiguous}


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
        or owner.name in known_owners
        or weekly_reference(hints, owner.name, owner.index) in slots
    )
    if not candidates:
        return {}

    def read(expected, packed=None):
        return session.read_parameter_observations(
            profile.address,
            expected,
            changeset,
            expected=expected,
            schema=profile.schema_index,
            packed=packed,
        )

    refs = read({owner.name: owner.index for owner in candidates})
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
    values = {
        name: row.value
        for name, row in observations.items()
        if row.status == "read" and row.index == conditions[name]
    }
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
    values = {
        name: row.value
        for name, row in observations.items()
        if row.status == "read" and row.index == expected[name]
    }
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


def _group_registration(profile, changeset, group, controller, device, observed):
    """Evaluate the same registration contract for one positively observed group."""
    registration_source = "controller"
    evidence = {}
    if group.flags:
        flags = {}
        for name, expected_index in group.flags:
            result = observed[name]
            if result.index is not None and result.index != expected_index:
                result = replace(result, value=None, status="layout_mismatch")
            elif result.status == "read":
                if result.index == expected_index and result.value in (0, 1):
                    flags[name] = result.value
                else:
                    result = replace(result, value=None, status="invalid_value")
            evidence[name] = result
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
    session, profile, changeset, group, controller, device, numbers, module_flags=None
):
    """Read presence and registration before any module relay parameters."""
    flags = dict(group.flags)
    observed = (
        session.read_parameter_observations(
            profile.address, flags, changeset, expected=flags
        )
        if flags
        else {}
    )
    status, source, evidence = _group_registration(
        profile, changeset, group, controller, device, observed
    )
    if module_flags is not None and flags:
        module_flags[group.key] = evidence
    if source is None:
        return status, {}
    values = _checked_parameters(
        session, profile, changeset, _relay_parameters(group, numbers)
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
):
    """Retry reads, releasing async ownership between attempts."""

    async def read(operation):
        for delay in (None,) if initial else (*RELAY_RETRY_DELAYS, None):
            try:
                if not telemetry.last_update_success:
                    raise VBusTransientError(
                        "Controller telemetry is unavailable", "telemetry"
                    )
                if lock is None:
                    if guard is not None:
                        guard()
                    return await run_parameter_job(telemetry.hass, operation)
                async with lock:
                    if guard is not None:
                        guard()
                    return await run_parameter_job(telemetry.hass, operation)
            except VBusTransientError:
                if delay is None:
                    raise
                if guard is not None:
                    guard()
                await asyncio.sleep(delay)

    arguments = (telemetry.data, configuration_hints, catalog, previous)
    if scope is not None:
        arguments += (scope,)
    batches = telemetry.api.relay_discovery_batches(
        *arguments, **({"progressive": True} if progress else {})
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
            if isinstance(operation, RelayDiscovery):
                # This is a completed, positively released grant, not I/O.
                if guard is not None:
                    guard()
                if not telemetry.last_update_success:
                    raise VBusTransientError(
                        "Controller telemetry is unavailable", "telemetry"
                    )
                progress(operation)
                result = None
                continue
            try:
                result = await read(operation)
            except VBusTransientError as error:
                result = error
            # No exclusive async or transport owner is held here. A queued
            # action or capture batch can take its normal scheduling turn.
            await asyncio.sleep(0)
    finally:
        batches.close()


class RelayParameters:
    """One serialized owner for all relay groups on the controller."""

    def __init__(self, host, password, *, keep_connected=False):
        self.host = host
        self.password = password
        self.keep_connected = keep_connected
        self._lock = RLock()
        self._connection_context = None
        self._connection_session = None
        self._idle_deadline = 0.0
        self._idle_timer = None
        self._next_session = 0.0
        self._failure_streak = 0
        self._health = {
            "sessions": 0,
            "lookup_requests": 0,
            "read_requests": 0,
            "lookup_cache_hits": 0,
            "tcp_connections": 0,
            "reused_connections": 0,
            "successful_sessions": 0,
            "failed_sessions": 0,
            "release_attempts": 0,
            "release_failures": 0,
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
        }

    def transport_health(self):
        """Return an immutable snapshot without blocking the event loop."""
        return self._health

    def cooldown_remaining(self):
        return max(0, self._next_session - monotonic())

    def _cooldown(self):
        if not self._failure_streak:
            return SESSION_GAP_SECONDS
        return SESSION_FAILURE_GAPS[
            min(self._failure_streak, len(SESSION_FAILURE_GAPS)) - 1
        ]

    def _close_connection(self):
        """Close only under the existing owner lock."""
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None
        context = self._connection_context
        self._connection_context = None
        self._connection_session = None
        if context is not None:
            context.__exit__(None, None, None)

    def close(self):
        """Drain and close the connection when the config entry unloads."""
        with self._lock:
            self._close_connection()

    def _expire_connection(self, context):
        with self._lock:
            if self._connection_context is not context:
                return
            self._idle_timer = None
            remaining = self._idle_deadline - monotonic()
            if remaining <= 0:
                self._close_connection()
            else:
                self._schedule_idle_close(context, remaining)

    def _schedule_idle_close(self, context, delay):
        self._idle_timer = Timer(delay, self._expire_connection, args=(context,))
        self._idle_timer.daemon = True
        self._idle_timer.start()

    def _retain_connection(self):
        self._idle_deadline = monotonic() + SESSION_IDLE_SECONDS
        if self._idle_timer is None:
            self._schedule_idle_close(self._connection_context, SESSION_IDLE_SECONDS)

    def _record_session(
        self, session, error, elapsed, connect_seconds, cooldown_wait, *, reused=False
    ):
        previous = self._health
        phases = {
            "session": elapsed,
            "connect_and_auth": connect_seconds,
            "cooldown_wait": cooldown_wait,
        }
        real_session = session is not None and isinstance(session.phase_seconds, dict)
        if real_session:
            phases.update(session.phase_seconds)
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
        if error is not None:
            code = ERROR_CODES.get(str(error), "parameter_error")
            counts[code] = counts.get(code, 0) + 1
            failure = {
                "error": code,
                "phase": getattr(error, "phase", None),
                "observed_at": datetime.now(UTC).isoformat(),
            }
        acquisition = (
            session.acquisition_stats
            if real_session and isinstance(session.acquisition_stats, dict)
            else None
        )
        self._health = {
            **previous,
            "last_acquisition": acquisition or previous["last_acquisition"],
            "last_failed_acquisition": (
                acquisition
                if acquisition is not None and not acquisition["accepted_offers"]
                else previous["last_failed_acquisition"]
            ),
            "sessions": previous["sessions"] + 1,
            "lookup_requests": previous["lookup_requests"]
            + (session.lookup_requests if real_session else 0),
            "read_requests": previous["read_requests"]
            + (session.read_requests if real_session else 0),
            "lookup_cache_hits": previous["lookup_cache_hits"]
            + (session.lookup_cache_hits if real_session else 0),
            "tcp_connections": previous["tcp_connections"]
            + int(session is not None and not reused),
            "reused_connections": previous["reused_connections"] + int(reused),
            "successful_sessions": previous["successful_sessions"] + (error is None),
            "failed_sessions": previous["failed_sessions"] + (error is not None),
            "release_attempts": previous["release_attempts"]
            + (session.release_attempts if real_session else 0),
            "release_failures": previous["release_failures"]
            + (int(session.release_failed) if real_session else 0),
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

    @contextmanager
    def _session(self, address, *, acquire=True, reuse=False):
        """Serialize grants; reuse only a positively released read connection."""
        with self._lock:
            waiting = monotonic()
            delay = self._next_session - waiting
            if delay > 0:
                sleep(delay)
            started = monotonic()
            connect_seconds = None
            session = None
            failure = None
            reused = False
            retain = reuse and self.keep_connected
            try:
                if not retain or monotonic() >= self._idle_deadline:
                    self._close_connection()
                if self._connection_session is not None:
                    try:
                        self._connection_session.discard_idle_data()
                    except VBusTransientError:
                        # No grant or command has started; open a fresh socket.
                        self._close_connection()
                    else:
                        reused = True
                if self._connection_session is None:
                    context = open_vbus(self.host, self.password)
                    self._connection_session = context.__enter__()
                    self._connection_context = context
                session = self._connection_session
                connect_seconds = 0.0 if reused else monotonic() - started
                if reused:
                    session.reset_operation_metrics()
                if acquire:
                    with session.bus(address):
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
                raise
            else:
                self._failure_streak = 0
            finally:
                if (
                    retain
                    and failure is None
                    and session is not None
                    and session.release_failed is False
                    and session.release_confirmation
                    in ("controller_offer", "controller_live_packet")
                ):
                    self._retain_connection()
                else:
                    self._close_connection()
                elapsed = monotonic() - started
                self._next_session = monotonic() + self._cooldown()
                self._record_session(
                    session,
                    failure,
                    elapsed,
                    elapsed if connect_seconds is None else connect_seconds,
                    started - waiting if delay > 0 else 0.0,
                    reused=reused,
                )

    def _read_only_session(self, address, operation):
        """One bounded same-connection resync after a confirmed release."""
        with self._session(address, acquire=False, reuse=True) as session:
            session.read_resync_attempts = 0
            session.read_resync_successes = 0
            try:
                with session.bus(address), session.read_only_lookup_cache():
                    result = operation(session)
            except VBusTransientError as error:
                if (
                    error.phase != "response"
                    or session.release_failed is not False
                    or session.release_confirmation
                    not in ("controller_offer", "controller_live_packet")
                ):
                    raise
                session.read_resync_attempts += 1
                # The earlier bus grant has ended. Await a new offer, then
                # restart the entire read-only operation, not just one value.
                with session.bus(address), session.read_only_lookup_cache():
                    result = operation(session)
                session.read_resync_successes += 1
            return result

    def discover(
        self,
        telemetry,
        configuration_hints=None,
        catalog=None,
        previous=None,
        scope=None,
    ):
        """Run the same grant sequence synchronously for direct API callers."""
        batches = self.discovery_batches(
            telemetry, configuration_hints, catalog, previous, scope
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

    def discovery_batches(
        self,
        telemetry,
        configuration_hints=None,
        catalog=None,
        previous=None,
        scope=None,
        *,
        progressive=False,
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

        def observed_contracts(contracts):
            return tuple(
                setting
                for setting in contracts
                if (setting.owner_address or profile.address) in physical_owners
            )

        def read_relays(session, changeset):
            capabilities = {}
            status = {}
            module_flags = {}
            observed_groups = []
            flags = {}
            for group in profile.groups:
                device = find_device(inventory, group.address)
                if device is None or device.serial != controller.serial:
                    status[group.key] = "not_observed_or_ambiguous"
                    continue
                observed_groups.append((group, device))
                flags.update(group.flags)
            observations = (
                session.read_parameter_observations(
                    profile.address, flags, changeset, expected=flags
                )
                if flags
                else {}
            )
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
                _checked_parameters(session, profile, changeset, expected)
                if expected
                else {}
            )
            for group, device, numbers, source in confirmed:
                status[group.key], relays = _group_capabilities(
                    group, controller, device, numbers, changeset, values, source
                )
                capabilities.update(relays)
            return capabilities, status, module_flags

        def read_selectors(session, changeset, contracts):
            selector_hints = {}
            fresh_selectors = {}
            batch = {}
            cursor = 0
            selectors = []
            # A completed capture is historical. Rotate a small number of
            # exact, authorized selectors through normal polling so a native
            # installer change is discovered without a new 12,812-item scan.
            if catalog is not None:
                selectors = sorted(
                    {
                        (setting.installed_by.name, setting.installed_by.index)
                        for setting in contracts
                        if setting.installed_by and setting.weekly_slot is None
                    },
                    key=lambda item: item[1],
                )
                if (
                    previous is not None
                    and previous.controller == controller
                    and previous.changeset == changeset
                ):
                    selector_hints.update(previous.selector_hints)
                    cursor = previous.selector_cursor
                if any(setting.weekly_slot is not None for setting in contracts):
                    # Discover installed functions before the potentially much
                    # larger weekly-owner reference set. Both remain bounded.
                    known = set(selectors)
                    selectors.extend(
                        sorted(
                            {
                                (owner.name, owner.index)
                                for owner in profile.weekly_owners
                            }
                            - known,
                            key=lambda item: item[1],
                        )
                    )
                if selectors:
                    missing = [
                        (name, index)
                        for name, index in selectors
                        if name not in selector_hints
                    ]
                    if missing:
                        batch = dict(missing[:INITIAL_SELECTORS_PER_REFRESH])
                    else:
                        cursor %= len(selectors)
                        count = min(SELECTORS_PER_REFRESH, len(selectors))
                        batch = dict(
                            selectors[(cursor + i) % len(selectors)]
                            for i in range(count)
                        )
                        cursor = (cursor + count) % len(selectors)
                    fresh_selectors = session.read_parameter_observations(
                        profile.address,
                        batch,
                        changeset,
                        expected=batch,
                        schema=profile.schema_index,
                    )
                    selector_hints.update(fresh_selectors)
            return selector_hints, fresh_selectors, batch, cursor, len(selectors)

        def read_scoped(session):
            # Named automatic work needs no bus I/O to select contracts.
            # Its property grants independently verify live layout below.
            changeset = previous.changeset
            if session is not None and (
                session.read(profile.address, 0) != changeset
                or "Schema"
                not in _checked_parameters(
                    session, profile, changeset, {"Schema": profile.schema_index}
                )
            ):
                raise VBusError("Controller changeset changed during discovery")
            if scope.recovery_relays:
                # Recover only the affected relay(s) after a channel failure.
                # Other observations remain historical until revalidated.
                capabilities = {}
                status = {}
                module_flags = {}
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
                return (
                    replace(
                        previous,
                        capabilities=capabilities,
                        configuration={},
                        group_status=status,
                        module_flags=module_flags,
                        observation_times=dict.fromkeys(
                            capabilities, datetime.now(UTC)
                        ),
                    ),
                    (),
                    {},
                    None,
                )
            objects = set(scope.objects)
            names = set(scope.names)
            owner_names = set(scope.owners)
            capabilities = previous.capabilities
            status = previous.group_status
            module_flags = previous.module_flags
            relay_stamp = None
            if scope.relays:
                capabilities, status, module_flags = read_relays(session, changeset)
                relay_stamp = datetime.now(UTC)
                # A local controller action can invalidate pump properties just
                # like an HA action. Revalidate only its known dependencies.
                old_relays = previous.capabilities
                for uid in old_relays.keys() | capabilities.keys():
                    old = old_relays.get(uid)
                    current = capabilities.get(uid)
                    if old == current:
                        continue
                    capability = current or old
                    dependents, _, affected_owners = previous.affected_configuration(
                        capability.name
                    )
                    names.update(dependents)
                    owner_names.update(affected_owners)
            contracts = profile.settings_for(changeset, catalog)
            hints = {**(configuration_hints or {}), **previous.selector_hints}
            selector_hints = dict(previous.selector_hints)
            selector_cursor = previous.selector_cursor
            selector_total = previous.selector_total
            inventory_cursor = previous.inventory_cursor
            invalidated = set()
            new_names = set()
            fresh = {}
            selectors_unchanged = False
            if scope.rotate_inventory:
                selector_hints, fresh, _, selector_cursor, selector_total = (
                    read_selectors(session, changeset, contracts)
                )
                live_names = {
                    cap.setting.name for cap in previous.configuration.values()
                }
                for name, row in fresh.items():
                    prior = hints.get(name)
                    if row == prior:
                        continue
                    dependents, _, affected_owners = previous.affected_configuration(
                        name
                    )
                    if prior is None:
                        # A first observation is not a change. Do not fan
                        # out reads for every uninstalled or unresolved slot.
                        if row.status == "read":
                            new_names.update(dependents - live_names)
                        continue
                    invalidated.update(dependents)
                    invalidated.add(name)
                    names.update(dependents)
                    owner_names.update(affected_owners)
                # First observations are discovery, not changes to prior
                # evidence. They must not block already-live operating reads
                # whose own exact conditions will be verified in this grant.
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
            for cap in previous.known_settings.values():
                if cap.setting.weekly_slot and owner_names.intersection(cap.owners):
                    objects.add(("weekly", cap.setting.weekly_slot))
            # Each selected property revalidates its own installed selector
            # in the grant. Only shared weekly links need a planning read.
            observed = {name: fresh[name] for name in owners if name in fresh}
            remaining_owners = {
                name: index for name, index in owners.items() if name not in observed
            }
            if remaining_owners:
                observed.update(
                    session.read_parameter_observations(
                        profile.address,
                        remaining_owners,
                        changeset,
                        expected=remaining_owners,
                        schema=profile.schema_index,
                    )
                )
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
            candidates = scheduled_setting_names(contracts, hints)
            candidates.update(
                cap.setting.name for cap in previous.known_settings.values()
            )
            rotation_stable = (
                scope.rotate_inventory
                and scope.relays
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
            if scope.rotate_inventory:
                # Select one dependency-complete background grant by stable
                # semantic key, not by a mutable positional list offset.
                inactive = inactive_rotation_names(
                    contracts, hints, previous.property_reasons
                )
                ordinary = (
                    setting
                    for setting in contracts
                    if setting.name in candidates
                    and setting.name not in inactive
                    and setting.name not in scope.monitoring_disabled
                    and setting.weekly_slot is None
                )
                rotation = {
                    min(setting.name for setting in batch): {
                        setting.name for setting in batch
                    }
                    for batch in setting_batches(ordinary, profile.address)
                }
                for slot in weekly_rotation_slots(
                    previous, profile.weekly_owners, hints
                ):
                    batch_names = {
                        setting.name
                        for setting in contracts
                        if setting.weekly_slot == slot
                    }
                    if batch_names:
                        rotation[min(batch_names)] = batch_names
                remaining = sorted(
                    key
                    for key in rotation
                    if inventory_cursor is None or key > inventory_cursor
                )
                # Give a newly discovered installed property one bounded
                # grant without advancing past the normal rotation cursor.
                # Unchanged known controls retain their original timestamps.
                priority = next(
                    (key for key in sorted(rotation) if rotation[key] & new_names),
                    None,
                )
                if priority is not None:
                    names.update(rotation[priority])
                else:
                    if remaining:
                        names.update(rotation[remaining[0]])
                    inventory_cursor = remaining[0] if len(remaining) > 1 else None
            selected_names = {
                setting.name
                for setting in contracts
                if (
                    setting.object_key(profile.address) in objects
                    or setting.name in names
                )
                and setting.name in candidates
            }
            # Keep competing contracts together even if ownership differs.
            settings = tuple(
                setting for setting in contracts if setting.name in selected_names
            )
            # Explicit dependency/recovery demand always wins over optional
            # monitoring. Suspended leaves retain history, not live authority.
            suspended = scope.monitoring_disabled - selected_names
            # Do not restamp or invalidate unrelated live observations.
            configuration = {
                uid: cap
                for uid, cap in previous.configuration.items()
                if physical_owners.get(cap.device.address) == cap.device
                and cap.setting.object_key(profile.address) not in objects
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
            if catalog is not None and selector_total:
                selector_hints.update(observed)
            snapshot = replace(
                previous,
                capabilities=capabilities,
                group_status=status,
                module_flags=module_flags,
                configuration=configuration,
                observation_times=times,
                selector_hints=selector_hints,
                selector_cursor=selector_cursor,
                selector_total=selector_total,
                inventory_cursor=inventory_cursor,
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
                        unobserved_names
                        & {
                            cap.setting.name for cap in previous.known_settings.values()
                        },
                        "requirements_not_confirmed",
                    ),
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
                    observed = _read_settings(
                        session,
                        profile,
                        changeset,
                        batch,
                        controller,
                        inventory,
                        reasons=quality,
                    )
                    completed = batch, observed, quality, datetime.now(UTC)
            return snapshot, settings, hints, completed

        def read(session):
            changeset = session.read(profile.address, 0)
            if not changeset:
                raise VBusError("Controller changeset is unknown")
            if "Schema" not in _checked_parameters(
                session, profile, changeset, {"Schema": profile.schema_index}
            ):
                raise VBusError("Unrecognized controller parameter layout")
            capabilities, status, module_flags = read_relays(session, changeset)
            contracts = profile.settings_for(changeset, catalog)
            selector_hints, fresh_selectors, batch, cursor, total = read_selectors(
                session, changeset, contracts
            )
            effective_hints = {
                **(configuration_hints or {}),
                **selector_hints,
            }
            # Historical/live hints never authorize writes. _read_settings
            # independently checks live conditions and identity.
            contracts = observed_contracts(contracts)
            selected_names = scheduled_setting_names(contracts, effective_hints)
            settings = tuple(
                setting for setting in contracts if setting.name in selected_names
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
                    ),
                    values,
                ),
                "inactive",
            )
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
            )
            return snapshot, settings, effective_hints, None

        scoped = scope is not None and previous is not None
        if scoped and previous.controller != controller:
            raise VBusError("Controller identity changed during discovery")
        local_plan = (
            scoped
            and scope.routine
            and scope.names
            and not scope.relays
            and not scope.rotate_inventory
            and not scope.objects
            and not scope.owners
            and not scope.recovery_relays
            and not previous.failed_objects
            and previous.profile == profile
            and previous.changeset is not None
        )
        # Reuse the executor and coordinator guard even for a pure plan.
        # No grant or cooldown is consumed before the real property batch.
        operation = (
            partial(read_scoped, None)
            if local_plan
            else partial(
                self._read_only_session,
                profile.address,
                read_scoped if scoped else read,
            )
        )
        snapshot, settings, hints, completed = yield operation
        changeset = snapshot.changeset
        configuration = dict(snapshot.configuration)
        reasons = dict(snapshot.property_reasons)
        times = (
            dict(snapshot.observation_times)
            if scoped
            else dict.fromkeys(snapshot.capabilities, snapshot.observed_at)
        )

        # A failed fresh reference must not remove the last known program
        # from the recovery plan. Prior linkage is scheduling evidence only;
        # the same grant verifies whether the owner is still linked.
        known_weekly_owners = {}
        if (
            previous is not None
            and previous.controller == controller
            and previous.changeset == changeset
        ):
            for cap in previous.known_settings.values():
                slot = cap.setting.weekly_slot
                if slot is not None:
                    known_weekly_owners.setdefault(slot, set()).update(cap.owners)

        def checked_read(session, batch, weekly=False):
            if session.read(profile.address, 0) != changeset:
                raise VBusError("Controller changeset changed during discovery")
            # Ordinary non-relay settings already verify the exact schema
            # before reading values in _read_settings. Relay-owned, weekly
            # and explicit scopes retain their separate precondition checks.
            if (
                weekly
                or (scoped and not scope.routine)
                or any(setting.owner_relay is not None for setting in batch)
            ) and "Schema" not in _checked_parameters(
                session, profile, changeset, {"Schema": profile.schema_index}
            ):
                raise VBusError("Unrecognized controller parameter layout")
            # Evidence belongs to this completed grant, not the scheduling hints.
            quality = {}
            if weekly:
                return (
                    _read_weekly_settings(
                        session,
                        profile,
                        changeset,
                        batch,
                        controller,
                        hints,
                        reasons=quality,
                        known_owners=known_weekly_owners.get(batch[0].weekly_slot, ()),
                    ),
                    quality,
                )
            observed = _read_settings(
                session,
                profile,
                changeset,
                batch,
                controller,
                inventory,
                reasons=quality,
            )
            return observed, quality

        completed_names = (
            {setting.name for setting in completed[0]} if completed else set()
        )
        ordinary = (
            setting
            for setting in settings
            if setting.weekly_slot is None and setting.name not in completed_names
        )
        weekly = {}
        for setting in settings:
            if setting.weekly_slot is not None:
                weekly.setdefault(setting.weekly_slot, []).append(setting)
        prior_failures = (
            previous.failed_objects
            if previous
            and previous.controller == controller
            and previous.changeset == changeset
            else ()
        )
        # No retry can positively observe a property of a missing physical
        # owner. Its historical identity remains eligible when it returns.
        prior_failures = tuple(
            key
            for key in prior_failures
            if key[0] != "device" or key[1] in physical_owners
        )
        grants = [
            (batch, False)
            for batch in setting_batches(ordinary, profile.address, prior_failures)
        ]
        grants.extend(
            (tuple(batch), True)
            for slot, batch in weekly.items()
            if known_weekly_owners.get(slot)
            or any(
                weekly_reference(hints, owner.name, owner.index) == slot
                for owner in profile.weekly_owners
            )
        )

        def grant_objects(batch):
            return tuple(
                dict.fromkeys(setting.object_key(profile.address) for setting in batch)
            )

        # Failed objects take priority on the next ordinary cycle; a full
        # scan still visits the other objects to discover external changes.
        priority = {key: index for index, key in enumerate(prior_failures)}
        operating_stamps = {}
        if scoped and scope.routine:
            for uid, cap in previous.configuration.items():
                if is_operating_control(cap.setting):
                    stamp = previous.last_observation(uid)[1]
                    operating_stamps[cap.setting.name] = (
                        stamp.timestamp() if stamp is not None else float("-inf")
                    )
        grants.sort(
            key=lambda grant: (
                min(
                    priority.get(key, len(priority)) for key in grant_objects(grant[0])
                ),
                not any(is_operating_control(setting) for setting in grant[0]),
                min(
                    (
                        operating_stamps.get(setting.name, float("inf"))
                        for setting in grant[0]
                    ),
                    default=float("inf"),
                ),
            )
        )
        if completed is not None:
            # Process the exact already-read batch through the usual
            # publication/recovery path before attempting remaining grants.
            grants.insert(0, (completed[0], False))
        known_names = (
            {cap.setting.name for cap in previous.known_settings.values()}
            if previous is not None
            else set()
        )
        selected = {setting.object_key(profile.address) for setting in settings}
        failed = dict.fromkeys(
            key
            for key in prior_failures
            if scoped and (key not in scope.objects or key not in selected)
        )
        pending_names = {setting.name for batch, _ in grants for setting in batch}
        prior_live = (
            previous
            if progressive
            and previous is not None
            and previous.controller == snapshot.controller
            and previous.changeset == changeset
            else None
        )
        invalidated = set()

        def invalidate(name):
            if prior_live is not None:
                dependents, _, _ = prior_live.affected_configuration(name)
                invalidated.update(dependents)
                invalidated.add(name)

        if prior_live is not None:
            for uid in prior_live.capabilities.keys() | snapshot.capabilities.keys():
                old = prior_live.capabilities.get(uid)
                current = snapshot.capabilities.get(uid)
                if old != current:
                    invalidate((current or old).name)
            for name, row in snapshot.selector_hints.items():
                prior = prior_live.selector_hints.get(
                    name, (configuration_hints or {}).get(name)
                )
                if prior is not None and row != prior:
                    invalidate(name)

        def checkpoint():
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
            return replace(
                snapshot,
                configuration={**waiting, **configuration},
                observation_times={
                    **{uid: prior_live.last_observation(uid)[1] for uid in waiting},
                    **times,
                },
                incomplete=True,
                failed_objects=tuple(failed),
                property_reasons=dict(reasons),
                # A foreground action can supersede this scan between grants.
                # Only the final result commits the background rotation cursor.
                inventory_cursor=(
                    previous.inventory_cursor if previous is not None else None
                ),
            )

        if progressive and grants and completed is None and not local_plan:
            yield checkpoint()
        for index, (batch, weekly_read) in enumerate(grants):
            pending_names.difference_update(setting.name for setting in batch)
            try:
                if completed is not None:
                    _, observed, quality, stamp = completed
                    completed = None
                else:
                    observed, quality = yield partial(
                        self._read_only_session,
                        profile.address,
                        partial(checked_read, batch=batch, weekly=weekly_read),
                    )
                    stamp = datetime.now(UTC)
            except VBusTransientError as error:
                # The failed grant has exhausted its own retries. Keep
                # completed observations; unread controls remain historical.
                if error.phase != "response":
                    # Give unattempted objects a turn before retrying the
                    # same interruption. Preserve their native order.
                    unread = {
                        key: None
                        for pending, _ in grants[index + 1 :]
                        for key in grant_objects(pending)
                    }
                    failed = {**unread, **failed}
                    failed.update(dict.fromkeys(grant_objects(batch)))
                    reasons.update(
                        dict.fromkeys(pending_names, "parameter_unavailable")
                    )
                    reasons.update(
                        dict.fromkeys(
                            (setting.name for setting in batch), "parameter_unavailable"
                        )
                    )
                    break
                failed.update(dict.fromkeys(grant_objects(batch)))
                reasons.update(
                    dict.fromkeys(
                        (setting.name for setting in batch), "parameter_unavailable"
                    )
                )
            else:
                if prior_live is not None:
                    for uid, cap in observed.items():
                        old = prior_live.configuration.get(uid)
                        if old is not None and old.raw != cap.raw:
                            invalidate(cap.setting.name)
                configuration.update(observed)
                reasons.update(quality)
                times.update(dict.fromkeys(observed, stamp))
                # A correlated refusal of a previously confirmed property is
                # a local failure, not proof of absence. Reuse the bounded
                # object recovery queue, without discarding healthy siblings.
                # An unknown catalogue property or a known inactive property
                # must not generate an endless retry workload.
                for setting in batch:
                    if setting.name in known_names and quality.get(setting.name) in (
                        "read_refused",
                        "parameter_unavailable",
                    ):
                        failed.setdefault(setting.object_key(profile.address), None)
            if progressive and index + 1 < len(grants):
                yield checkpoint()
        return replace(
            snapshot,
            configuration=configuration,
            observation_times=times,
            incomplete=bool(failed),
            failed_objects=tuple(failed),
            property_reasons=reasons,
        )

    def read_configuration_batch(
        self, telemetry, controller, names, changeset, packed=None, stable=None
    ):
        """One bounded read batch using the existing session and identity gates."""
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

        def read(session):
            return session.read_parameter_observations(
                profile.address,
                expected,
                changeset,
                expected=expected,
                schema=profile.schema_index,
                packed=packed,
                **({"stable": stable} if stable else {}),
            )

        observations = self._read_only_session(profile.address, read)
        return {name: observations[name] for name in names}

    def set_configuration(self, telemetry, capability, value, catalog=None):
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
            if setting.weekly_slot is not None:
                return _read_weekly_settings(
                    session,
                    profile,
                    capability.changeset,
                    (setting,),
                    controller,
                    complete=True,
                ).get(capability.unique_id)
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
            return _read_settings(
                session,
                profile,
                capability.changeset,
                candidates,
                controller,
                inventory,
                requested=requested,
            ).get(capability.unique_id)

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

        with self._lock:
            attempted = False
            try:
                rejection = None
                with self._session(profile.address) as session:
                    try:
                        current = current_contract(session, wanted)
                    except ConfigurationConstraintRejected as error:
                        # A rejected request has not written anything. Let the
                        # context manager prove release before reporting it.
                        rejection = error
                    else:
                        if not same_context(current) or (
                            setting.weekly_slot is not None
                            and current.raw != capability.raw
                        ):
                            raise VBusError(
                                "Configuration parameter is no longer supported"
                            )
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
                with self._session(profile.address) as session:
                    verified = current_contract(session)
                    if not same_context(verified) or verified.raw != wanted:
                        raise VBusError("Configuration reconnect readback differs")
            except (OSError, VBusError) as error:
                if not attempted:
                    raise
                outcome = "unavailable"
                try:
                    with self._session(profile.address) as session:
                        observed = current_contract(session)
                    if same_context(observed):
                        outcome = (
                            "previous"
                            if observed.raw == capability.raw
                            else "requested"
                            if observed.raw == wanted
                            else "partial"
                        )
                except (OSError, VBusError):
                    pass
                raise VBusError(f"VBus write outcome uncertain: {outcome}") from error
        return verified

    def set_mode(self, telemetry, capability, option):
        inventory = device_inventory(telemetry)
        profile, controller = find_profile(inventory)
        if (
            profile is None
            or controller != capability.controller
            or capability.group not in profile.groups
            or not capability.matches(inventory)
        ):
            raise VBusError("Relay capability or controller identity changed")
        if option not in capability.options:
            raise VBusError("Unsupported relay mode")
        with self._session(profile.address) as session:
            changeset = session.read(profile.address, 0)
            if changeset != capability.changeset:
                raise VBusError("Controller changeset changed; rediscover first")
            if "Schema" not in _checked_parameters(
                session, profile, changeset, {"Schema": profile.schema_index}
            ):
                raise VBusError("Unrecognized controller parameter layout")
            _, relays = _read_group(
                session,
                profile,
                changeset,
                capability.group,
                controller,
                capability.device,
                (capability.number,),
            )
            current = relays.get(capability.unique_id)
            if current is None or current.index != capability.index:
                raise VBusError("Relay parameter is no longer supported")
            if (
                current.registration_source != capability.registration_source
                or current.options != capability.options
                or option not in current.options
            ):
                raise VBusError("Relay options changed; rediscover first")
            wanted = MODE_VALUES[option]
            if current.value != wanted:
                value = session.write_verified(
                    profile.address, current.index, wanted, changeset
                )
                current = replace(current, value=value)
        return current
