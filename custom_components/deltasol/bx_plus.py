"""Exact BX Plus 2.08 profile definitions; no transport or HA ownership.

The pinned RPT catalogue and live changeset remain the authority for binding.
The existing generic configuration contracts and parameter owner validate actions.
"""

import re
from dataclasses import dataclass, replace
from decimal import Decimal
from functools import lru_cache

from .catalog import (
    BX_PLUS_CHANGESET,
    CatalogError,
    bx_plus_conditional_status_kind,
    bx_plus_technical_read_kind,
    explicit_options,
    is_sensitive,
    ordinal_options,
)
from .configuration import (
    BX_PLUS_SOLAR_SYSTEMS,
    ActorReferences,
    AnyDependencies,
    Dependency,
    FunctionSelection,
    PeerComparison,
    RangeDependency,
    RelativeConstraint,
    RequestedCondition,
    Setting,
    SolarSelection,
    WeeklyOwner,
    WeeklyProgram,
    bind_setting,
    find_device,
    http_field_identity,
    raw_steps,
)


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
            if (
                field_id == f"{4 * (number - 1):03d}_4_0"
                and isinstance(endpoint.unit, str)
                and endpoint.unit.casefold() in ("ω", "ohm", "ohms")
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


def bx_plus_telemetry_route_role(binding, source_address):
    """Classify an already verified native binding; never establish presence."""
    address, capability = binding
    if capability.endswith("/temperature") and address in (0x6651, 0x6652):
        if source_address == 0x7113:
            return "module_aggregate_temperature"
        if source_address in (0x7E61, 0x7E62):
            return "module_local_temperature"
    if 0x7121 <= address <= 0x7127 and source_address == address:
        return "heating_circuit"
    if 0x7131 <= address <= 0x7137:
        return "heat_meter"
    return None


def bx_plus_hardware_layout(address, relay_slots):
    """Declared physical ports, not installation or current signal evidence."""
    if address == 0x7112:
        limits = {
            "temperature_inputs": 8,
            "configurable_impulse_inputs": 1,
            "irradiance_inputs": 1,
            "digital_sensor_ports": 2,
            "pwm_or_0_10v_outputs": 2,
            "extension_modules_max": 2,
        }
        ports = {
            **{f"input/S{n}": "temperature_input" for n in range(1, 9)},
            "input/S9": "configurable_impulse_input",
            "input/S10": "irradiance_input",
            "input/S11": "digital_sensor_port",
            "input/S12": "digital_sensor_port",
            "output/A": "pwm_or_0_10v_output",
            "output/B": "pwm_or_0_10v_output",
        }
    elif address in (0x6651, 0x6652):
        limits = {"temperature_inputs": 6}
        ports = {f"input/S{n}": "temperature_input" for n in range(1, 7)}
    else:
        return {}, {}
    ports.update({f"output/R{n}": "relay" for n in range(1, relay_slots + 1)})
    return limits, ports


def bx_plus_output_registry():
    """Exact static role slots; return an independent registry mapping."""
    return dict(_bx_plus_output_layout())


@lru_cache(maxsize=1)
def _bx_plus_output_layout():
    """Exact native role slots; physical mapping is separately verified."""
    slots = {}
    outputs = (
        *(("relay", n) for n in range(40, 46)),
        *(("analog", n) for n in range(1, 5)),
        *(("relay", n) for n in range(1, 40)),
    )
    for kind, number in outputs:
        name, index = next(iter(ActorReferences.output_layout((kind, number)).items()))
        group = port = None
        if kind == "analog":
            slot = f"analog/A{number}"
            if number <= 2:
                group, port = "controller", f"output/{'AB'[number - 1]}"
        elif number >= 40:
            slot = f"virtual/R{number - 39}"
        elif number <= 14:
            slot = f"controller/R{number}"
            if number <= 5:
                group, port = "controller", f"output/R{number}"
        else:
            module, relay = divmod(number - 15, 5)
            slot = f"M{module + 1}/R{relay + 1}"
            if module < 2:
                group, port = f"M{module + 1}", f"output/R{relay + 1}"
        slots[slot] = (name, index, group, port)
    return tuple(slots.items())


# Exact Datenlogger_CSV_BX_Plus (not the adjacent generic MX menu).
# Native numbering is not physical terminal numbering.
BX_PLUS_TEMPERATURE_PORTS = {
    **{number: number for number in range(1, 9)},
    9: 13,
    11: 19,
    12: 20,
}


def _temperature_reference(catalog, owner, number, suffix):
    """Reuse the pinned scalar contract for telemetry and hardware inventory."""
    base = {"Regler": 225, "Modul1": 920, "Modul2": 1022}.get(owner)
    valid = (
        number in BX_PLUS_TEMPERATURE_PORTS.values()
        if owner == "Regler"
        else 1 <= number <= 6
    )
    if base is None or not valid or suffix not in ("C", "F"):
        return None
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
        or name not in catalog.exact_index_names
        or index in catalog.sensitive_indices
        or row.metadata.get("rpt_storage") != "volatile"
        or row.metadata.get("compound_ref") != parent
        or row.metadata.get("storeFactor") != "0.1"
        or kind not in row.metadata.get("type_chain", ())
    ):
        return None
    return name, index


def bx_plus_sensor_reference_slot(number):
    """Native 1..65 dispatch, verified against the DLL's sensor root records."""
    if type(number) is not int or not 1 <= number <= 65:
        return None
    if number <= 21:
        return f"controller/S{number}"
    if number <= 51:
        module, sensor = divmod(number - 22, 6)
        return f"M{module + 1}/S{sensor + 1}"
    if number <= 58:
        return f"virtual/Hk{number - 51}"
    return f"virtual/Fv{number - 58}"


def bx_plus_sensor_reference_sources(references, catalog, layout, condition_values):
    """Resolve BX Plus sensor roles from its exact admitted native input layout.

    The caller supplies only the compatible catalogue layout. Current typed
    terminal selection is independent of the existence of a measurement.
    """
    ports = {}
    mode_ports = {}
    mode_labels = {4: "BAS", 5: "RTA", 6: "Schalter", 7: "Impuls"}
    for name, (slot, index, physical, _, _) in layout.items():
        if physical is None:
            continue
        definition = catalog.by_name.get(name)
        if (
            definition is not None
            and name.startswith("Sensor_")
            and name.endswith("_Type")
            and "Sensor_Vt{0}_Type" in definition.metadata.get("type_chain", ())
        ):
            mode = condition_values({name: index}).get(name)
            if (
                type(mode) is int
                and mode in mode_labels
                and ordinal_options(definition).get(mode) == mode_labels[mode]
                and (
                    mode != 7
                    or slot in ("controller/S13", "controller/S14", "controller/S15")
                )
            ):
                mode_ports.setdefault((slot, mode), set()).add(physical)
        measurement = (
            "temperature"
            if name.endswith(("_Wert_C", "_Wert_F"))
            else "flow"
            if name.endswith(("_Wert_LpH", "_Wert_GpH"))
            else "pressure"
            if name.endswith(("_Wert_Bar", "_Wert_Psi"))
            else "irradiance"
            if name.startswith("SensorEinstrahlung_") and name.endswith("_Wert")
            else None
        )
        if measurement is not None:
            ports.setdefault((slot, measurement), set()).add(physical)
    result = {}
    for name, number in references:
        slot = bx_plus_sensor_reference_slot(number)
        if slot is None:
            continue
        definition = catalog.by_name.get(name)
        chain = definition.metadata.get("type_chain", ()) if definition else ()
        measurement = {
            "SensorNr": "temperature",
            "SensorVolumenstromNr": "flow",
            "SensorDurchflussNr": "flow",
            "SensorDruckNr": "pressure",
            "SensorEinstrahlungNr": "irradiance",
        }.get(chain[-1] if chain else None)
        switch_role = "SensorSchalterNr" in chain or name.endswith(
            ("_SensorSchalter_Nr", "_SensorSchalter1_Nr", "_ExtSchalter_Sensor1_Nr")
        )
        mode = None
        if switch_role:
            mode, measurement = 6, "switch_state"
        elif (
            name.endswith(
                ("_SensorBetriebsartenschalter1_Nr", "_Fernzugriff_SensorBAS_Nr")
            )
            or "SensorBetriebsartenschalterNr" in chain
        ):
            mode, measurement = 4, None
        elif "SensorFernverstellerNr" in chain or name.endswith(
            "_Fernzugriff_SensorFV_Nr"
        ):
            mode, measurement = 5, None
        elif "SensorVolumenstromImpulsNr" in chain:
            mode, measurement = 7, None
        if measurement == "irradiance":
            slot = slot.replace("controller/", "controller/irradiance/")
        physical = (
            mode_ports.get((slot, mode), set())
            if mode is not None
            else ports.get((slot, measurement), set())
        )
        if measurement == "temperature" and (slot, 6) in mode_ports:
            physical = set()
        # The exact BX Plus CSV repeats native S19 for the S12 pressure
        # route. This ambiguity belongs to this profile, not to other devices.
        if measurement == "pressure" and slot == "controller/S20":
            physical = set()
        result[name, number] = (
            slot,
            next(iter(physical)) if len(physical) == 1 else None,
            measurement,
        )
    return result


def bx_plus_installation_preference_conditions(catalog, definition):
    """Exact installation menu predicates, independent of write admission."""
    name = definition.name
    counter = re.fullmatch(r"Relais_Regler_R([1-5])_Betriebssekunden", name)
    if counter:
        role_name, index, _, _ = bx_plus_output_registry()[f"controller/R{counter[1]}"]
        role = catalog.by_name.get(role_name)
        metadata = definition.metadata
        if (
            catalog.menu_preference_fields.get(name) == definition
            and definition.index == index + 7
            and metadata.get("rpt_storage") == "persistent"
            and metadata.get("struct_ref") == name.removesuffix("_Betriebssekunden")
            and "Relais_Vt{0}_Betriebssekunden" in metadata.get("type_chain", ())
            and "Number" in metadata.get("type_chain", ())
            and any(
                ref.get("menu") == "Datenlogger_CSV_BX_Plus"
                for ref in metadata.get("menu_refs", ())
            )
            and role is not None
            and role.index == index
            and role_name in catalog.exact_index_names
        ):
            return ()
        return None

    # Actor selection exposes volatile generic proxies, while the actual
    # stored preferences belong to exact physical ports.
    output = re.fullmatch(
        r"(Relais_(?:Regler|Modul[12])_R[1-5]|Ausgang_Regler_A[12])_"
        r"(ODrehzahl|MinDrehzahl|MaxDrehzahl|OAdapter|OInvertiert|"
        r"OBlockierschutz|Signal|Profil)",
        name,
    )
    if output:
        root, suffix = output.groups()
        kind = root.split("_", 1)[0]
        analog = kind == "Ausgang"
        roles = [
            (role, index)
            for role, index, group, port in bx_plus_output_registry().values()
            if role == root + "_AktorFunktion"
            and group is not None
            and port is not None
        ]
        if len(roles) != 1:
            return None
        role_name, role_index = roles[0]
        role = catalog.by_name.get(role_name)
        offsets = (
            {
                "Signal": 2,
                "Profil": 3,
                "ODrehzahl": 4,
                "MinDrehzahl": 5,
                "MaxDrehzahl": 6,
                "OAdapter": 8,
                "OInvertiert": 9,
                "OBlockierschutz": 11,
            }
            if analog
            else {
                "ODrehzahl": 2,
                "MinDrehzahl": 3,
                "MaxDrehzahl": 4,
                "OAdapter": 8,
                "OInvertiert": 9,
                "OBlockierschutz": 10,
            }
        )
        metadata = definition.metadata
        if (
            suffix not in offsets
            or catalog.by_name.get(name) != definition
            or name not in catalog.exact_index_names
            or definition.index in catalog.sensitive_indices
            or definition.excluded is not None
            or definition.index != role_index + offsets[suffix]
            or metadata.get("struct_ref") != root
            or metadata.get("rpt_storage") != "preferences"
            or metadata.get("force_use") != "true"
            or f"{kind}_Vt{{0}}_{suffix}" not in metadata.get("type_chain", ())
            or role is None
            or role.index != role_index
            or role_name not in catalog.exact_index_names
            or role_index in catalog.sensitive_indices
            or role.metadata.get("rpt_storage") != "volatile"
            or role.metadata.get("struct_ref") != root
            or f"{kind}_Vt{{0}}_AktorFunktion"
            not in role.metadata.get("type_chain", ())
        ):
            return None
        if suffix in ("MinDrehzahl", "MaxDrehzahl", "OAdapter"):
            return (
                Dependency(
                    root + "_ODrehzahl", role_index + offsets["ODrehzahl"], (1,), (0, 1)
                ),
            )
        return ()

    if catalog.menu_preference_fields.get(name) != definition:
        return None
    if bx_plus_technical_read_kind(definition):
        return ()

    def menu_matches(menu, index):
        return definition.index == index and any(
            row.get("menu") == menu for row in definition.metadata.get("menu_refs", ())
        )

    basics = {
        "AutoSommerWinterzeit": 56,
        "TemperatureHysteresisSelector": 60,
        "FlowSelector": 61,
        "PressureSelector": 62,
        "EnergySelector": 63,
        "Display_Invertiert": 18260,
    }
    if name in basics and menu_matches("Grundeinstellungen", basics[name]):
        return ()
    if name == "Urlaubsfunktion_Tage" and menu_matches("Status", 19063):
        return ()
    # The independent exact CSV read does not require the computed message
    # marker or its reset action. It is a historical counter, not a setting.
    if (
        name == "Solar_Funktionskontrolle_Neustarts_Neustarts"
        and definition.index == 6460
        and definition.metadata.get("struct_ref")
        == "Solar_Funktionskontrolle_Neustarts"
        and definition.metadata.get("rpt_storage") == "persistent"
        and "Number" in definition.metadata.get("type_chain", ())
        and any(
            row.get("menu") == "Datenlogger_CSV_BX_Plus" and not row.get("mask")
            for row in definition.metadata.get("menu_refs", ())
        )
    ):
        return ()
    blocking = {
        "Blockierschutz_tStartzeit": 18396,
        "Blockierschutz_dtLaufzeit": 18397,
    }
    if name in blocking and menu_matches(
        "Grundeinstellungen_Blockierschutz", blocking[name]
    ):
        return ()

    sd_logging = {
        "SDKarte_Logging_Intervall": 18234,
        "SDKarte_Logging_Methode": 18235,
    }
    if name in sd_logging and menu_matches("SDKarte", sd_logging[name]):
        return (
            _SD_CARD_PRESENT,
            Dependency("SDKarte_Status_KarteVoll", 18231, (0,), (0, 1)),
        )

    drying = "Heizung_Estrichtrocknung"
    if (
        definition.metadata.get("struct_ref") == drying
        and name in (drying + "_Phase", drying + "_TVorlaufSoll")
        and menu_matches(
            "Status_" + drying, 17211 if name.endswith("_Phase") else 17206
        )
    ):
        return ()
    drying_fields = {
        "dtAnstiegszeit": 17217,
        "dtHaltezeit": 17218,
        "TStart": 17219,
        "TMax": 17222,
        "dTAnstieg": 17225,
    }
    if definition.metadata.get("struct_ref") == drying:
        index = drying_fields.get(name.removeprefix(drying + "_"))
        if index is not None and menu_matches(drying, index):
            return ()

    pump = "Anlage_WTUmwaelzpumpe"
    pump_fields = {
        "SollDrehzahl": (10646, ()),
        "ONachlauf": (10647, ()),
        "Nachlaufzeit": (10648, (Dependency(pump + "_ONachlauf", 10647, (1,)),)),
        "ORuhemodus": (10650, ()),
        "RuhemodusDauer": (10651, (Dependency(pump + "_ORuhemodus", 10650, (1,)),)),
    }
    if definition.metadata.get("struct_ref") == pump:
        field = pump_fields.get(name.removeprefix(pump + "_"))
        if field is not None and menu_matches(pump, field[0]):
            return (RangeDependency(pump + "_Relais_Nr", 10614, 1, 100), *field[1])

    # Read-only global Solar conditions use the configured scheme and options,
    # not the writer's additional active equipment and peer-limit guards.
    structure = definition.metadata.get("struct_ref")
    diagnostic_flags = {
        "dTZuHoch": 6405,
        "Nachtzirkulation": 6415,
        "VlRlVertauscht": 6424,
        "SpeicherMaximal": 6465,
        "Neustarts": 6454,
        "Datenspeicher": 6481,
        "Echtzeituhr": 6491,
    }
    for kind, index in diagnostic_flags.items():
        root = f"Solar_Funktionskontrolle_{kind}_Basis"
        if (
            structure == root
            and name == root + "_Aktiviert"
            and menu_matches("Solar_Funktionskontrolle", index)
        ):
            return ()
    if structure in ("Solar", "Solar_Urlaubsfunktion"):
        known_systems = (0, 1, *sorted(BX_PLUS_SOLAR_SYSTEMS))

        def topology(minimum=1):
            return Dependency(
                "Solar_SystemId",
                3416,
                tuple(
                    system
                    for system in sorted(BX_PLUS_SOLAR_SYSTEMS)
                    if (system // 100) % 100 >= minimum
                ),
                known_values=known_systems,
            )

        if structure == "Solar":
            expert = {
                "Solar_OVorlaufSensor": 3428,
                "Solar_ORuecklaufSensor": 3433,
                "Solar_Losreissimpuls": 3438,
            }
            if name in expert:
                return (
                    (topology(),)
                    if menu_matches("Solar_Experte", expert[name])
                    else None
                )
            menu = "Solar_Grundeinstellungen_Ladelogik"
            pendulum = Dependency("Solar_Beladungstyp", 3417, (0,), known_values=(0, 1))
            sequence = (topology(2), pendulum)
            parallel = (
                topology(2),
                Dependency(
                    "Solar_ParallelbeladungMoeglich", 3439, (1,), known_values=(0, 1)
                ),
            )
            properties = {
                "Solar_Beladungstyp": (3417, (topology(2),)),
                "Solar_Pendelpause": (3418, sequence),
                "Solar_Umwaelzzeit": (3419, sequence),
                "Solar_OPausendrehzahl": (3420, sequence),
                "Solar_Pausendrehzahl": (
                    3421,
                    (*sequence, Dependency("Solar_OPausendrehzahl", 3420, (1,))),
                ),
                "Solar_OPumpenverzoegerung": (3422, (topology(),)),
                "Solar_Pumpenverzoegerung": (
                    3423,
                    (topology(), Dependency("Solar_OPumpenverzoegerung", 3422, (1,))),
                ),
                "Solar_OSpreizladung": (3424, parallel),
                "Solar_Spreizladung_dTDifferenz": (
                    3425,
                    (*parallel, Dependency("Solar_OSpreizladung", 3424, (1,))),
                ),
            }
        else:
            menu = structure
            root = structure + "_"
            mode = Dependency(root + "Kuehlung", 6329, (2,), known_values=(0, 1, 2))
            cooling = Dependency(root + "Speicherkuehlung_Aktiviert", 6338, (1,))
            excess = Dependency(root + "Ueberwaermeabfuhr_Aktiviert", 6360, (1,))
            properties = {
                root + "Kuehlung": (6329, (topology(),)),
                root + "Kollektorkuehlung_TKolMax": (6330, (topology(), mode)),
                root + "Speicherkuehlung_Aktiviert": (6338, (topology(),)),
                root + "Speicherkuehlung_dTEin": (6339, (topology(), cooling)),
                root + "Speicherkuehlung_dTAus": (6342, (topology(), cooling)),
                root + "Ueberwaermeabfuhr_Aktiviert": (6360, (topology(),)),
                root + "Ueberwaermeabfuhr_TEin": (6373, (topology(), excess)),
                root + "Ueberwaermeabfuhr_TAus": (6376, (topology(), excess)),
            }
            for slot in range(1, 5):
                properties[root + f"Vorrang{slot}"] = (
                    6333 + slot - 1,
                    (topology(slot),),
                )
                properties[root + f"TSp{slot}Max"] = (
                    6345 + 3 * (slot - 1),
                    (topology(slot), cooling),
                )
        if name in properties:
            index, conditions = properties[name]
            if menu_matches(menu, index):
                return conditions
        return None

    normal = re.fullmatch(
        r"Sensor_(Regler|Modul[1-5])_S([1-9][0-9]*)_(Type|Offset|MinimumWert|MaximumWert)",
        name,
    )
    switch = re.fullmatch(
        r"SensorSchalter_(Regler|Modul[1-5])_S([1-9][0-9]*)_Invertiert", name
    )
    pulse = re.fullmatch(
        r"SensorVolumenstromImpuls_(Regler)_S(1[3-5])_VolumenProImpuls", name
    )
    if match := normal or switch or pulse:
        owner, number = match[1], int(match[2])
        module = 0 if owner == "Regler" else int(owner[-1])
        if not 1 <= number <= (6 if module else 15):
            return None
        base = (915 + 102 * (module - 1) if module else 220) + 17 * (number - 1)
        menu = f"EingaengeAusgaenge_Eingaenge_{owner}_S{number}"
        selector_name = f"Sensor_{owner}_S{number}_Type"
        selector = catalog.by_name.get(selector_name)
        if (
            selector is None
            or selector.index != base + 7
            or selector_name not in catalog.exact_index_names
            or ordinal_options(selector)
            != {
                0: "kein",
                1: "KTY",
                2: "Pt500",
                3: "Pt1000",
                4: "BAS",
                5: "RTA",
                6: "Schalter",
                7: "Impuls",
                8: "FW7",
            }
        ):
            return None
        if normal and normal[3] in ("MinimumWert", "MaximumWert"):
            if (
                owner != "Regler"
                or number != 1
                or definition.index != (231 if normal[3] == "MinimumWert" else 234)
                or definition.metadata.get("struct_ref") != "Sensor_Regler_S1"
                or definition.metadata.get("rpt_storage") != "abstract"
                or "TemperatureProxy" not in definition.metadata.get("type_chain", ())
                or not any(
                    row.get("menu") == "Status_MessBilanzwerte_Sensor"
                    and row.get("menu_type") == "SensorBilanzwerte"
                    for row in definition.metadata.get("menu_refs", ())
                )
            ):
                return None
            return (Dependency(selector_name, base + 7, (1, 2, 3), tuple(range(9))),)
        if normal:
            index = base + (7 if normal[3] == "Type" else 8)
            allowed = () if normal[3] == "Type" else (1, 2, 3)
        elif switch:
            index = (
                1428 + 4 * (6 * (module - 1) + number - 1)
                if module
                else 763 + 4 * (number - 1)
            )
            allowed = (6,)
        else:
            index = 731 + 2 * (number - 13)
            allowed = (7,)
        if menu_matches(menu, index):
            return (Dependency(selector_name, base + 7, allowed),) if allowed else ()
        return None

    digital = re.fullmatch(
        r"SensorGrundfosDigital_Regler_S(19|20)_(Type|FlowRange)", name
    )
    if digital:
        number = int(digital[1])
        index = 749 + 5 * (number - 19)
        selector_name = f"SensorGrundfosDigital_Regler_S{number}_Type"
        selector = catalog.by_name.get(selector_name)
        if (
            selector is not None
            and selector.index == index
            and selector_name in catalog.exact_index_names
            and ordinal_options(selector).get(1) == "VFD"
            and menu_matches(
                f"EingaengeAusgaenge_Eingaenge_Regler_S{number}",
                index + (digital[2] == "FlowRange"),
            )
        ):
            return (
                (Dependency(selector_name, index, (1,)),)
                if digital[2] == "FlowRange"
                else ()
            )
    irradiation = {
        "SensorEinstrahlung_Regler_S16_Type": 683,
        "SensorEinstrahlung_Regler_S16_Offset": 684,
    }
    if name in irradiation and menu_matches(
        "EingaengeAusgaenge_Eingaenge_Regler_S16", irradiation[name]
    ):
        return ()
    return None


def bx_plus_input_registry(catalog):
    """Exact 2.08 input references, separate from installed hardware."""
    layout = {}

    def add(native, slot, physical, index, suffix, storage, kind, options):
        name = f"{native}_{suffix}"
        row = catalog.by_name.get(name)
        if (
            row is None
            or row.excluded is not None
            or is_sensitive(row)
            or row.index != index
            or name not in catalog.exact_index_names
            or index in catalog.sensitive_indices
            or row.metadata.get("rpt_storage") != storage
            or row.metadata.get("struct_ref") != native
            or row.metadata.get("unresolved_base")
            or kind not in row.metadata.get("type_chain", ())
        ):
            return
        if options == {}:
            options = explicit_options(row) or ordinal_options(row)
        layout[name] = (slot, row.index, physical, row.type_id, options)

    native_to_port = {
        native: physical for physical, native in BX_PLUS_TEMPERATURE_PORTS.items()
    }
    groups = (
        ("Virtuell", "Hk", 7, 1695),
        ("Virtuell", "Fv", 7, 1814),
        ("Regler", "S", 21, 220),
        *((f"Modul{n}", "S", 6, 915 + 102 * (n - 1)) for n in range(1, 6)),
    )
    for owner, prefix, count, base in groups:
        group = (
            "controller"
            if owner == "Regler"
            else "virtual"
            if owner == "Virtuell"
            else "M" + owner[-1]
        )
        for number in range(1, count + 1):
            native = f"Sensor_{owner}_{prefix}{number}"
            slot = f"{group}/{prefix}{number}"
            index = base + 17 * (number - 1)
            port_number = native_to_port.get(number) if owner == "Regler" else number
            physical = (
                (group, f"input/S{port_number}")
                if prefix == "S"
                and port_number is not None
                and any(
                    _temperature_reference(catalog, owner, number, unit)
                    for unit in ("C", "F")
                )
                else None
            )
            # None = catalogue-only; an empty dict = exact raw read.
            # Decode only explicitly numbered or corroborated ordinal types.
            specs = [
                (
                    "Moeglich",
                    2,
                    "volatile",
                    "Boolean",
                    {0: "not_possible", 1: "possible"},
                ),
                ("Wert_C", 5, "volatile", "TemperatureCelsiusSensor", None),
                ("Wert_F", 6, "volatile", "TemperatureFahrenheitSensor", None),
            ]
            if owner == "Virtuell":
                specs.append(("Status", 3, "volatile", "WfX_Status", {}))
            elif owner != "Regler" or number <= 15:
                specs.append(("Type", 7, "preferences", "Sensor_Vt{0}_Type", {}))
            for suffix, offset, storage, kind, options in specs:
                add(
                    native,
                    slot,
                    physical,
                    index + offset,
                    suffix,
                    storage,
                    kind,
                    options,
                )

    # The original M1/S3 State word (1435) immediately precedes its
    # reviewed inversion preference (1436). Admit other instances only
    # where the same exact type, inversion and volatile State descriptors
    # corroborate the reviewed per-port inversion layout.
    for name, (slot, index, physical, _, options) in tuple(layout.items()):
        match = re.fullmatch(r"Sensor_(Regler|Modul[1-5])_S([1-9][0-9]*)_Type", name)
        if not match or not options or options.get(6) != "Schalter":
            continue
        owner, number = match[1], int(match[2])
        root = f"SensorSchalter_{owner}_S{number}"
        inversion = catalog.by_name.get(root + "_Invertiert")
        state = catalog.by_name.get(root + "_Wert")
        if (
            inversion is None
            or state is None
            or inversion.name not in catalog.exact_index_names
            or inversion.index in catalog.sensitive_indices
            or "Boolean" not in inversion.metadata.get("type_chain", ())
            or inversion.metadata.get("struct_ref") != root
            or inversion.metadata.get("rpt_storage") != "preferences"
            or bx_plus_installation_preference_conditions(catalog, inversion)
            != (Dependency(name, index, (6,)),)
        ):
            continue
        add(root, slot, physical, inversion.index - 1, "Wert", "volatile", "State", {})
        # For an unmapped native input the physical preference owner cannot
        # acquire this word. Keep the exact stored configuration alongside
        # its existing registry evidence, not as a fabricated HA port.
        if physical is None:
            add(
                root,
                slot,
                None,
                inversion.index,
                "Invertiert",
                "preferences",
                "Boolean",
                {0: "normal", 1: "inverted"},
            )

    # Specialized physical input families in the exact BX Plus menu.
    # Declare measurements but do not grant them active fallback authority.
    native = "SensorEinstrahlung_Regler_S16"
    slot = "controller/irradiance/S16"
    physical = ("controller", "input/S10")
    add(native, slot, physical, 682, "Wert", "volatile", "Irradiation", None)
    add(
        native,
        slot,
        physical,
        683,
        "Type",
        "preferences",
        "SensorEinstrahlung_Vt{0}_Type",
        {},
    )
    for number, base in ((13, 577), (19, 642), (20, 655)):
        native = f"SensorVolumenstrom_Regler_S{number}"
        slot = f"controller/S{number}"
        physical = ("controller", f"input/S{native_to_port[number]}")
        for suffix, offset, kind, options in (
            ("Status", 1, "WfX_Status", {}),
            ("Wert_LpH", 5, "FlowSensorLiterPerHour", None),
            ("Wert_GpH", 6, "FlowSensorGallonsPerHour", None),
        ):
            add(
                native, slot, physical, base + offset, suffix, "volatile", kind, options
            )
    for number, base in ((19, 708), (20, 719)):
        native = f"SensorDruck_Regler_S{number}"
        slot = f"controller/S{number}"
        physical = ("controller", f"input/S{native_to_port[number]}")
        for suffix, offset, kind, options in (
            ("Status", 1, "WfX_Status", {}),
            ("Wert_Bar", 3, "PressureSensorBar", None),
            ("Wert_Psi", 4, "PressureSensorPsi", None),
        ):
            add(
                native, slot, physical, base + offset, suffix, "volatile", kind, options
            )
    # These three native slots have stored configuration, but no proven
    # BX Plus terminal mapping. Read their exact registry evidence without
    # creating a physical port, admitting fallback or guessing an enum.
    for number, base in ((17, 737), (18, 743)):
        native = f"SensorGrundfosAnalog_Regler_S{number}"
        slot = f"controller/S{number}"
        for suffix, offset in (
            ("Type", 0),
            ("VolumenstromMinimum", 2),
            ("VolumenstromMaximum", 3),
            ("DruckMaximum", 4),
        ):
            add(
                native,
                slot,
                None,
                base + offset,
                suffix,
                "preferences",
                f"SensorGrundfosAnalog_Vt{{0}}_{suffix}",
                {},
            )
    add(
        "SensorFlowrotor_Regler_S21",
        "controller/S21",
        None,
        759,
        "Type",
        "preferences",
        "SensorFlowrotor_Vt{0}_Type",
        {},
    )
    for number, base in ((19, 748), (20, 753)):
        native = f"SensorGrundfosDigital_Regler_S{number}"
        slot = f"controller/S{number}"
        physical = ("controller", f"input/S{native_to_port[number]}")
        for suffix, offset, storage, options in (
            ("Type", 1, "preferences", {}),
            ("FlowRange", 2, "preferences", {}),
            ("Wert1", 3, "volatile", None),
            ("Wert2", 4, "volatile", None),
        ):
            add(
                native,
                slot,
                physical,
                base + offset,
                suffix,
                storage,
                f"SensorGrundfosDigital_Vt{{0}}_{suffix}",
                options,
            )
    # Native capability bits have the same meaning as the already-reviewed
    # ordinary input Moeglich word. Only admit exact compatible descriptors
    # belonging to a specialized structure already identified above.
    for name, (slot, _, physical, _, _) in tuple(layout.items()):
        definition = catalog.by_name[name]
        root = definition.metadata.get("struct_ref")
        if not isinstance(root, str) or not root.startswith(
            (
                "SensorVolumenstrom_",
                "SensorDruck_",
                "SensorEinstrahlung_",
                "SensorGrundfosDigital_",
            )
        ):
            continue
        possible = catalog.by_name.get(root + "_Moeglich")
        if possible is not None:
            add(
                root,
                slot,
                physical,
                possible.index,
                "Moeglich",
                "volatile",
                "Boolean",
                {0: "not_possible", 1: "possible"},
            )
    return layout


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
        owner = "Regler"
        number = BX_PLUS_TEMPERATURE_PORTS[number]
    elif address in (0x6651, 0x6652):
        module = find_device(inventory or {}, address)
        if (
            module is None
            or module.serial != controller.serial
            or module.channel != controller.channel
        ):
            return None
        owner = f"Modul{address - 0x6650}"
    else:
        return None
    suffix = "C" if endpoint.unit == "°C" else "F"
    return _temperature_reference(catalog, owner, number, suffix)


def bx_plus_output_measurement_definition(catalog, name):
    """The BX logger's exact read-only actual relay and analogue percentages."""
    expected = {
        f"Relais_{owner}_R{number}_Wert": (base + 14 * (number - 1), "Relais")
        for owner, base in (("Regler", 1972), ("Modul1", 2168), ("Modul2", 2238))
        for number in range(1, 6)
    }
    expected.update(
        Ausgang_Regler_A1_Wert=(2603, "Ausgang"),
        Ausgang_Regler_A2_Wert=(2618, "Ausgang"),
    )
    if name not in expected or not catalog.matches(0x7112, BX_PLUS_CHANGESET):
        return None
    index, kind = expected[name]
    row = catalog.by_name.get(name)
    if (
        row is None
        or row.index != index
        or row.excluded is not None
        or name not in catalog.exact_index_names
        or name not in catalog.zero_hash_names
        or index in catalog.sensitive_indices
    ):
        return None
    metadata = row.metadata
    if (
        metadata.get("rpt_storage") != "volatile"
        or metadata.get("struct_ref") != name.removesuffix("_Wert")
        or tuple(metadata.get("type_chain", ()))
        != (f"Vt{name}", f"{kind}_Vt{{0}}_Wert", "Percent", "Number")
        or metadata.get("unit") != "%"
        or metadata.get("minimum") != "0"
        or metadata.get("maximum") != "100"
        or metadata.get("storeFactor", "1") != "1"
        or metadata.get("displayFactor", "1") != "1"
        or not any(
            ref.get("menu") == "Datenlogger_CSV_BX_Plus"
            for ref in metadata.get("menu_refs", ())
        )
    ):
        return None
    return row


# Packet native units and reviewed BX Plus CSV scalar definitions. The
# guard tuples contain the exact permitted native ordinals and labels.
BX_PLUS_SPECIALIZED_MEASUREMENTS = {
    "SensorEinstrahlung_Regler_S16_Wert": (
        "input/S10/irradiance",
        ("W/qm", "W/m²"),
        682,
        "Irradiation",
        "W/m²",
        "1",
        "0",
        "1500",
        (
            (
                "SensorEinstrahlung_Regler_S16_Type",
                683,
                "SensorEinstrahlung_Vt{0}_Type",
                dict(enumerate("ABCDEFGHJK")),
            ),
        ),
    ),
}
for _number, _port, _index, _status, _mode in (
    (
        13,
        9,
        582,
        578,
        ("Sensor_Regler_S13_Type", 431, "Sensor_Vt{0}_Type", {7: "Impuls"}),
    ),
    (
        19,
        11,
        647,
        643,
        (
            "SensorGrundfosDigital_Regler_S19_Type",
            749,
            "SensorGrundfosDigital_Vt{0}_Type",
            {1: "VFD"},
        ),
    ),
    (
        20,
        12,
        660,
        656,
        (
            "SensorGrundfosDigital_Regler_S20_Type",
            754,
            "SensorGrundfosDigital_Vt{0}_Type",
            {1: "VFD"},
        ),
    ),
):
    _root = f"SensorVolumenstrom_Regler_S{_number}"
    BX_PLUS_SPECIALIZED_MEASUREMENTS[_root + "_Wert_LpH"] = (
        f"input/S{_port}/flow",
        ("l/h", "L/h"),
        _index,
        "FlowSensorLiterPerHour",
        "l/h",
        "1",
        "0",
        "99999",
        (
            _mode,
            ("FlowSelector", 61, "VtFlowSelector", {0: "Liter"}),
            (_root + "_Status", _status, "WfX_Status", {7: "OK", 10: "Aktiv"}),
        ),
    )
BX_PLUS_SPECIALIZED_MEASUREMENTS["SensorDruck_Regler_S19_Wert_Bar"] = (
    "input/S11/pressure",
    ("bar",),
    711,
    "PressureSensorBar",
    "bar",
    "0.01",
    "0",
    "99.99",
    (
        (
            "SensorGrundfosDigital_Regler_S19_Type",
            749,
            "SensorGrundfosDigital_Vt{0}_Type",
            {2: "RPD"},
        ),
        ("PressureSelector", 62, "VtPressureSelector", {0: "bar"}),
        ("SensorDruck_Regler_S19_Status", 709, "WfX_Status", {7: "OK", 10: "Aktiv"}),
    ),
)
for _number, _port, _base, _mode in ((19, 11, 531, 749), (20, 12, 548, 754)):
    for _suffix, _unit, _offset, _kind in (
        ("C", "°C", 0, "TemperatureCelsiusSensor"),
        ("F", "°F", 1, "TemperatureFahrenheitSensor"),
    ):
        _root = f"Sensor_Regler_S{_number}"
        BX_PLUS_SPECIALIZED_MEASUREMENTS[f"{_root}_Wert_{_suffix}"] = (
            f"input/S{_port}/temperature",
            (_unit,),
            _base + _offset,
            _kind,
            _unit,
            "0.1",
            "-999.9",
            "999.9",
            (
                (
                    f"SensorGrundfosDigital_Regler_S{_number}_Type",
                    _mode,
                    "SensorGrundfosDigital_Vt{0}_Type",
                    {1: "VFD", 2: "RPD", 3: "RHD"},
                ),
                (
                    "TemperatureHysteresisSelector",
                    60,
                    "VtTemperatureHysteresisSelector",
                    {_offset: "Fahrenheit" if _offset else "Celsius"},
                ),
                (_root + "_Moeglich", _base - 3, "Boolean", {1: "Ja"}),
            ),
        )


def bx_plus_specialized_input_contract(catalog, name):
    """One exact typed scalar and its independent live native prerequisites."""
    spec = BX_PLUS_SPECIALIZED_MEASUREMENTS.get(name)
    if spec is None or not catalog.matches(0x7112, BX_PLUS_CHANGESET):
        return None
    _, units, index, kind, unit, factor, minimum, maximum, guards = spec

    def definition(name, index, kind, storage):
        row = catalog.by_name.get(name)
        if (
            row is None
            or row.index != index
            or row.excluded is not None
            or name not in catalog.exact_index_names
            or index in catalog.sensitive_indices
            or row.metadata.get("rpt_storage") != storage
            or kind not in row.metadata.get("type_chain", ())
            or (storage == "volatile" and name not in catalog.zero_hash_names)
        ):
            return None
        return row

    row = definition(name, index, kind, "volatile")
    if row is None:
        return None
    metadata = row.metadata
    # The CSV explicitly lists Celsius. Its exact Fahrenheit sibling is
    # selected by the same native TemperatureProxy, not a second port.
    menu_row = row
    if unit == "°F":
        parent = catalog.by_name.get(name[:-2])
        menu_row = catalog.by_name.get(name[:-2] + "_C")
        if (
            parent is None
            or parent.index != index - 2
            or parent.metadata.get("selector_ref") != "TemperatureHysteresisSelector"
            or parent.metadata.get("rpt_storage") != "abstract"
            or parent.metadata.get("compound_parent_read_candidate") is not True
            or parent.metadata.get("struct_ref") != metadata.get("struct_ref")
            or metadata.get("compound_ref") != parent.name
            or menu_row is None
            or menu_row.index != index - 1
            or menu_row.metadata.get("compound_ref") != parent.name
            or bx_plus_specialized_input_contract(catalog, menu_row.name) is None
        ):
            return None
    if (
        metadata.get("unit", "").strip() != unit
        or metadata.get("storeFactor", "1") != factor
        or metadata.get("displayFactor", factor) != factor
        or metadata.get("minimum") != minimum
        or metadata.get("maximum") != maximum
        or metadata.get("struct_ref") != name.split("_Wert")[0]
        or not any(
            ref.get("menu") == "Datenlogger_CSV_BX_Plus"
            for ref in menu_row.metadata.get("menu_refs", ())
        )
    ):
        return None
    for guard, guard_index, guard_kind, allowed in guards:
        guard_row = definition(
            guard,
            guard_index,
            guard_kind,
            "volatile" if guard_kind in ("Boolean", "WfX_Status") else "preferences",
        )
        if guard_row is None:
            return None
        options = ordinal_options(guard_row)
        if guard_kind == "Boolean":
            items = guard_row.metadata.get("value_text", ())
            options = {i: item.get("label") for i, item in enumerate(items)}
        if any(options.get(value) != label for value, label in allowed.items()):
            return None
    return (
        row,
        units,
        tuple(
            (guard, guard_index, frozenset(allowed))
            for guard, guard_index, _, allowed in guards
        ),
    )


def bx_plus_specialized_input_plan(catalog, capability, unit):
    for name, spec in BX_PLUS_SPECIALIZED_MEASUREMENTS.items():
        if spec[0] != capability or unit not in spec[1]:
            continue
        contract = bx_plus_specialized_input_contract(catalog, name)
        if contract is not None:
            row, _, guards = contract
            return "specialized_input", (
                *((guard, index) for guard, index, _ in guards),
                (row.name, row.index),
            )
    return None


def bx_plus_heating_telemetry_plan(catalog, slot, capability, unit):
    """Match exact native packet target/reason to a guarded installed circuit."""
    if not 1 <= slot <= 7 or not catalog.matches(0x7112, BX_PLUS_CHANGESET):
        return None
    root = f"Heizung_Heizkreis{slot}"
    base = 13684 + 495 * (slot - 1)
    type_row, number = (
        catalog.by_name.get(root + suffix) for suffix in ("_Type", "_Nr")
    )
    if (
        type_row is None
        or number is None
        or type_row.index != base
        or number.index != base + 1
        or ordinal_options(type_row) != {0: "Frei", 1: "Intern"}
        or "Number" not in number.metadata.get("type_chain", ())
        or any(
            row.name not in catalog.exact_index_names
            or row.metadata.get("struct_ref") != root
            or row.metadata.get("rpt_storage") != "preferences"
            or row.index in catalog.sensitive_indices
            for row in (type_row, number)
        )
    ):
        return None
    guards = ((type_row.name, type_row.index), (number.name, number.index))
    if capability == "operating/status" and not unit:
        # VSF explicitly labels the byte Betriebsstatus: it is NOT WfX_Status.
        row = bx_plus_heating_reason_definition(catalog, root)
        if row is not None:
            return "heating_reason", (*guards, (row.name, row.index))
    if capability == "flow/target_temperature" and unit in ("°C", "°F"):
        runtime = bx_plus_runtime_temperature(catalog, root + "_TVorlaufSoll")
        if runtime is not None:
            child, _ = runtime[1][unit == "°F"]
            return (
                "heating_target",
                (
                    *guards,
                    ("TemperatureHysteresisSelector", 60),
                    (child.name, child.index),
                ),
            )
    return None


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

    if address == controller.address:
        plan = bx_plus_specialized_input_plan(catalog, capability, endpoint.unit)
        if plan is not None:
            return (plan,)
    if 0x7121 <= address <= 0x7127:
        plan = bx_plus_heating_telemetry_plan(
            catalog, address - 0x7120, capability, endpoint.unit
        )
        return (plan,) if plan else ()

    if capability.startswith("output/"):
        port = capability.split("/")[1]
        if capability.endswith("/actual_speed"):
            group = {
                0x7112: "Regler",
                0x6651: "Modul1",
                0x6652: "Modul2",
            }.get(address)
            if group is None:
                return ()
            name = f"Relais_{group}_{port}_Wert"
        elif address == controller.address and port in ("A", "B"):
            name = f"Ausgang_Regler_A{1 if port == 'A' else 2}_Wert"
        else:
            return ()
        if row := bx_plus_output_measurement_definition(catalog, name):
            return (("output_percent", ((name, row.index),)),)
        return ()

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
    if address == 0x7112 and capability == "input/S12/pressure":
        # The BX CSV repeats S19 for S12 pressure; the native S20 pressure
        # definition also exists. Preserve the unresolved conflicting routes.
        refs.extend(
            (
                ("SensorDruck_Regler_S20_Wert_Bar", 722),
                ("SensorDruck_Regler_S19_Wert_Bar", 711),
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


def native_menu_review_reason(name):
    """Explain an unbound exact BX Plus menu preference, never authorize a write.

    Review categories are scope/evidence decisions, not native access flags.
    In particular, program options and remaining operating values stay open.
    """
    family = re.sub(r"(?<=\D)\d+", "X", name)
    relay = re.fullmatch(
        r"Relais_(Regler|Modul[1-5])_R([1-9][0-9]*)_(Handbetrieb|Betriebssekunden)",
        name,
    )
    if relay:
        group = "controller" if relay[1] == "Regler" else "M" + relay[1][-1]
        slot = bx_plus_output_registry().get(f"{group}/R{relay[2]}")
        if slot is not None:
            if slot[2] is None:
                return "unsupported_native_topology_slot"
            if relay[3] == "Handbetrieb":
                return "existing_relay_owner"
    if name in (
        "Solar_Funktionskontrolle_Unterbrechung_Basis_Aktiviert",
        "Solar_Funktionskontrolle_Kurzschluss_Basis_Aktiviert",
        "Anlage_WTUmwaelzpumpe_Aktiviert_Modus",
    ):
        return "native_menu_permanently_hidden"
    if re.fullmatch(
        r"Solar_(?:Sp5_(?:Vorrang|Aktiviert_Modus|Aktiviert_SensorSchalter_Nr)"
        r"|Urlaubsfunktion_(?:Vorrang5|TSp5Max)|Wf1_Bereitschaft_Vorrang5)",
        name,
    ):
        return "unsupported_native_topology_slot"
    if re.search(
        r"_Status_|_Brennerstarts$|_Betriebssekunden$|_Zaehlerstand(?:Heute|Jahr|Monat|Woche)?$"
        r"|^WmzX_(?:Volumen|Wert)|^Sensor_Regler_SX_Wert$|_Neustarts_Neustarts$"
        r"|_Estrichtrocknung_(?:Phase|TVorlaufSoll)$|_HeizkreisX_TVorlaufSoll$",
        family,
    ):
        return "runtime_or_history_preserved"
    if re.search(
        r"_Nr$|Maske$|^Schema$|^Solar_SystemId$|^ModulX_Aktiviert$|_RelaisX_Funktion$",
        family,
    ):
        return "hardware_or_topology_assignment"
    if re.match(
        r"MesseModus_|EntwicklerModus_|Produktionstest_|Heizung_Estrichtrocknung_",
        family,
    ):
        return "engineering_or_commissioning_only"
    if re.search(
        r"^WmzX_(?:FrostschutzArt|FrostschutzGehalt)$"
        r"|^Sensor(?:Einstrahlung|Flowrotor|GrundfosAnalog|GrundfosDigital|"
        r"Luftfeuchtigkeit|Schalter|VolumenstromImpuls)?_(?:ModulX|Regler)_"
        r"|^Heizung_RelaisAnforderungX_Ausgang_(?:TemperaturX|SpannungX|"
        r"ODauerSpannung|DauerSpannung|TMin|TMax|OVorlauf)$"
        r"|^WmzX_(?:OBezugsrelaisX|OVolumenstromSensor)$"
        r"|_Invertiert$|_VentilInvertiert$|_System$|_Heizsystem$|_Kuehlsystem$"
        r"|_Variante$|_Typ$|_Justierzeit$",
        family,
    ):
        return "commissioning_or_control_scheme"
    if re.search(
        r"Frostschutz|Kesselschutz|Druckueberwachung|Volumenstromueberwachung|"
        r"Taupunkt|Ueberwaerme|ThDesinfektion|Solar_Funktionskontrolle|"
        r"Blockierschutz|_TVorlauf(?:Min|Max)$|_TMax_Kesselruecklauf$"
        r"|_Onot$|_Tnot$|_OSpMaxAus$|_OSchornsteinfeger$|_TFrost$|_TSpeicherFrost$",
        family,
    ):
        return "protection_or_safety_configuration"
    # Exact native setup/registry evidence (research 4.38–4.44).
    # DS-PAR-03 preserves installed program and hardware mapping; these
    # options are not independent operating preferences.
    if family in (
        "Anlage_WfX_Feststoffkessel_OMischer",
        "Anlage_WfX_Funktionsblock_OVolumenstrom",
        "Heizung_WfX_BwVorerwaermung_OVentil",
        "Heizung_WfX_ThBwErwaermung_OLadepumpe",
        "Heizung_HeizkreisX_RaumthermostatX_Option",
        "Heizung_HeizkreisX_ONachheizung",
        "Solar_OVorlaufSensor",
        "Solar_ORuecklaufSensor",
        "Solar_WfX_DrainBack_OBooster",
    ):
        return "native_registration_clears_assignment"
    if family in (
        "Heizung_HeizkreisX_OFernzugriff",
        "Heizung_HeizkreisX_Fernzugriff_Modus",
    ):
        return "native_input_source_configuration"
    if family in (
        "Heizung_RelaisAnforderungX_OAusgangX",
        "Heizung_RelaisAnforderungX_ORelaisX",
    ):
        return "native_output_assignment_configuration"
    if family in (
        "Heizung_RelaisAnforderungX_Aktiviert_Modus",
        "Heizung_RelaisPumpeX_Aktiviert_Modus",
        "Heizung_RelaisVentilX_Aktiviert_Modus",
    ):
        return "native_function_registry_membership"
    if family.endswith("_Handbetrieb"):
        return "manual_override_contract_unverified"
    if "_DrainBack_" in family:
        return "hydraulic_applicability_review_required"
    if re.search(
        r"_Aktiviert(?:_Modus)?$|_Modus$|_O[A-Z][A-Za-z]*X?$|_Option$|_ModusSchaltuhr$",
        family,
    ):
        return "program_option_review_required"
    return "native_operating_contract_unverified"


def _weekly_owners():
    for slot in range(1, 17):
        for prefix, base, stride, timer, ref, types in (
            ("Anlage_Wf", 6559, 251, 15, 61, (3, 5, 9)),
            ("Heizung_Wf", 11266, 151, 22, 80, (2,)),
        ):
            root = f"{prefix}{slot}"
            index = base + stride * (slot - 1)
            yield WeeklyOwner(
                root + "_SchaltuhrNr",
                index + ref,
                (
                    Dependency(root + "_Type", index, types),
                    Dependency(root + "_Aktiviert_Modus", index + 7, (1, 2)),
                    Dependency(root + "_OSchaltuhr", index + timer, (1,)),
                ),
                (
                    Dependency(root + "_Type", index, (4,)),
                    Dependency(root + "_Aktiviert_Modus", index + 7, (1, 2)),
                    Dependency(root + "_Zirkulation_Variante", index + 139, (1, 2, 4)),
                )
                if prefix == "Heizung_Wf"
                else (),
            )
    for slot in range(1, 8):
        root = f"Heizung_Heizkreis{slot}"
        index = 13684 + 495 * (slot - 1)
        conditions = (
            Dependency(root + "_Type", index, (1,)),
            Dependency(root + "_Aktiviert_Modus", index + 5, (1, 2)),
        )
        yield WeeklyOwner(
            root + "_SchaltuhrNr",
            index + 133,
            (
                *conditions,
                Dependency(root + "_System", index + 13, (0, 2)),
                Dependency(root + "_Heizsystem", index + 294, (1, 2, 3, 5)),
                Dependency(root + "_OSchaltuhr", index + 19, (1,)),
            ),
        )
        for room in range(1, 6):
            room_root = f"{root}_Raumthermostat{room}"
            offset = index + 136 + 32 * (room - 1)
            yield WeeklyOwner(
                room_root + "_SchaltuhrNr",
                offset + 29,
                (
                    *conditions,
                    Dependency(room_root + "_Option", offset - 1, (1,)),
                    Dependency(room_root + "_Aktiviert", offset, (1, 2)),
                    Dependency(room_root + "_OSchaltuhr", offset + 1, (1,)),
                    Dependency(room_root + "_Typ", offset + 3, (0,)),
                    RangeDependency(room_root + "_Sensor1_Nr", offset + 14, 1, 65),
                ),
            )


WEEKLY_OWNERS = tuple(_weekly_owners())


# Exact RPT menu property groups, independent of editor admission.
# Each tuple is (option name/index/value or None, ((property suffix, index), ...)).
# The current installed Type selects the family; the native option selects
# its subordinate preferences. UserLevel and Indented1 are not predicates.
_ARRANGEMENT_READ_PROPERTIES = {
    1: (
        "Parallelrelais",
        (
            (
                None,
                (
                    ("Parallelrelais_ONachlauf", 6621),
                    ("Parallelrelais_OVerzoegerung", 6623),
                ),
            ),
            (
                ("Parallelrelais_ONachlauf", 6621, 1),
                (("Parallelrelais_dtNachlauf", 6622),),
            ),
            (
                ("Parallelrelais_OVerzoegerung", 6623, 1),
                (("Parallelrelais_dtVerzoegerung", 6624),),
            ),
        ),
    ),
    2: (
        "Mischer",
        (
            (
                None,
                (
                    ("Mischer_TZiel", 6629),
                    ("Mischer_dtIntervall", 6625),
                ),
            ),
        ),
    ),
    3: (
        "Boilerladung",
        (
            (
                None,
                (
                    ("Boilerladung_TBoilerEin", 6632),
                    ("Boilerladung_TBoilerAus", 6635),
                    ("OSchaltuhr", 6574),
                ),
            ),
        ),
    ),
    4: ("Fehlerrelais", ()),
    5: (
        "Waermeaustausch",
        (
            (
                None,
                (
                    ("Waermeaustausch_dTEin", 6639),
                    ("Waermeaustausch_dTAus", 6642),
                    ("Waermeaustausch_dTSoll", 6645),
                    ("Waermeaustausch_TMax", 6651),
                    ("Waermeaustausch_TMin", 6654),
                    ("OSchaltuhr", 6574),
                    ("Waermeaustausch_Anstieg", 6660),
                    ("Waermeaustausch_HMinMax", 6657),
                ),
            ),
        ),
    ),
    6: (
        "Feststoffkessel",
        (
            (
                None,
                (
                    ("Feststoffkessel_dTEin", 6663),
                    ("Feststoffkessel_dTAus", 6666),
                    ("Feststoffkessel_dTSoll", 6669),
                    ("Feststoffkessel_TMax", 6672),
                    ("Feststoffkessel_TMin", 6675),
                    ("Feststoffkessel_Anstieg", 6678),
                    ("Feststoffkessel_OZieltemperatur", 6681),
                    ("Feststoffkessel_OMischer", 6685),
                ),
            ),
            (
                ("Feststoffkessel_OZieltemperatur", 6681, 1),
                (("Feststoffkessel_Zieltemperatur_TZiel", 6682),),
            ),
            (
                ("Feststoffkessel_OMischer", 6685, 1),
                (
                    ("Feststoffkessel_Mischer_dTAuf", 6686),
                    ("Feststoffkessel_Mischer_dTZu", 6689),
                    ("Feststoffkessel_Mischer_dtIntervall", 6692),
                ),
            ),
        ),
    ),
    8: (
        "Ruecklaufanhebung",
        (
            (
                None,
                (
                    ("Ruecklaufanhebung_dTEin", 6695),
                    ("Ruecklaufanhebung_dTAus", 6698),
                    ("Ruecklaufanhebung_OSommerAus", 6694),
                ),
            ),
            (
                ("Ruecklaufanhebung_OSommerAus", 6694, 1),
                (("Ruecklaufanhebung_TSommerAus", 6701),),
            ),
        ),
    ),
    9: (
        "Funktionsblock",
        (
            (
                None,
                (
                    ("Funktionsblock_OThermostat1", 6705),
                    ("Funktionsblock_OThermostat2", 6706),
                    ("Funktionsblock_ODifferenz", 6704),
                    ("OSchaltuhr", 6574),
                    ("Funktionsblock_OBezugsrelais", 6735),
                    ("Funktionsblock_OVolumenstrom", 6747),
                    ("Funktionsblock_OMindestausschaltzeit", 6743),
                ),
            ),
            (
                ("Funktionsblock_OThermostat1", 6705, 1),
                (
                    ("Funktionsblock_TTh1Ein", 6716),
                    ("Funktionsblock_TTh1Aus", 6719),
                ),
            ),
            (
                ("Funktionsblock_OThermostat2", 6706, 1),
                (
                    ("Funktionsblock_TTh2Ein", 6722),
                    ("Funktionsblock_TTh2Aus", 6725),
                ),
            ),
            (
                ("Funktionsblock_ODifferenz", 6704, 1),
                (
                    ("Funktionsblock_dTEin", 6707),
                    ("Funktionsblock_dTAus", 6710),
                    ("Funktionsblock_dTSoll", 6713),
                    ("Funktionsblock_Anstieg", 6732),
                ),
            ),
            (
                ("Funktionsblock_OBezugsrelais", 6735, 1),
                (("Funktionsblock_Bezugsrelais_Modus", 6736),),
            ),
            (
                ("Funktionsblock_OVolumenstrom", 6747, 1),
                (
                    ("Funktionsblock_VolumenstromEin", 6748),
                    ("Funktionsblock_VolumenstromAus", 6751),
                ),
            ),
            (
                ("Funktionsblock_OMindestausschaltzeit", 6743, 1),
                (("Funktionsblock_dtMindestausschaltzeit", 6744),),
            ),
        ),
    ),
    10: (
        "Strahlungsschalter",
        (
            (
                None,
                (
                    ("Strahlungsschalter_Einstrahlung", 6756),
                    ("Strahlungsschalter_dtDauer", 6757),
                    ("Strahlungsschalter_Invertiert", 6758),
                ),
            ),
        ),
    ),
    11: (
        "RLBeimischung",
        (
            (
                None,
                (
                    ("RLBeimischung_dTEin", 6759),
                    ("RLBeimischung_dTAus", 6762),
                    ("RLBeimischung_dTSoll", 6765),
                    ("RLBeimischung_TMax_Kesselruecklauf", 6768),
                    ("RLBeimischung_Mischerstellzeit", 6772),
                    ("RLBeimischung_OHeizkreisIntern", 6782),
                ),
            ),
            (
                ("RLBeimischung_OHeizkreisIntern", 6782, 0),
                (
                    ("RLBeimischung_Mischerlaufzeit", 6771),
                    ("RLBeimischung_Justierzeit", 6773),
                ),
            ),
        ),
    ),
    12: (
        "Volumenstromueberwachung",
        (
            (
                None,
                (("Volumenstromueberwachung_Ueberwachungszeit", 6789),),
            ),
        ),
    ),
}


def _arrangement_read_property_conditions(slot, type_value, name, offset, catalog):
    """Match reviewed properties to their exact installed RPT menu and index."""
    if catalog is None or type_value not in _ARRANGEMENT_READ_PROPERTIES:
        return None
    kind, groups = _ARRANGEMENT_READ_PROPERTIES[type_value]
    definition = catalog.menu_preference_fields.get(name)
    if definition is None or not any(
        ref.get("menu") == f"{slot}_{kind}"
        for ref in definition.metadata.get("menu_refs", ())
    ):
        return None
    suffix = name.removeprefix(slot + "_")
    for option, properties in groups:
        if (suffix, definition.index - offset) not in properties:
            continue
        if option is None:
            return ()
        flag, index, value = option
        return (Dependency(f"{slot}_{flag}", index + offset, (value,)),)
    return None


# Exact native read selections, independently of editor and writer settings.
# Existing SolarSelection owns the topology and selected-target semantics.
BX_PLUS_READ_SOLAR_SELECTIONS = tuple(
    (
        root.format(number),
        SolarSelection(
            root.format(number) + "_" + suffix,
            index + stride * (number - 1),
            stores=stores,
        ),
    )
    for root, suffix, index, stride, count, stores in (
        ("Solar_Wf{}_Roehrenkollektor", "KollektorMaske", 3839, 18, 3, False),
        ("Solar_Wf{}_Bypass", "KollektorMaske", 3893, 31, 3, False),
        ("Solar_Wf{}_CsBypass", "KollektorMaske", 3986, 0, 1, False),
        ("Solar_Wf{}_Frostschutz", "KollektorMaske", 4005, 30, 3, False),
        ("Solar_Wf{}_ExtWT", "SpeicherMaske", 4089, 49, 5, True),
        ("Solar_Wf{}", "NhUnterdrueckung_SpeicherMaske", 4461, 120, 16, True),
        ("Solar_Wf{}", "Parallelrelais_SpeicherMaske", 4464, 120, 16, True),
        ("Solar_Wf{}", "Ueberwaerme_KollektorMaske", 4478, 120, 16, False),
        ("Solar_Wf{}", "Volumenstromueberwachung_SpeicherMaske", 4488, 120, 16, True),
        ("Solar_Funktionskontrolle_SpeicherMaximal", "SpeicherMaske", 6471, 0, 1, True),
        ("Heizung_Wf{}", "SolarAus_SpeicherMaske", 11283, 151, 16, True),
        (
            "Heizung_Heizkreis{}",
            "Nachheizung_SolarAus_SpeicherMaske",
            14142,
            495,
            7,
            True,
        ),
    )
    for number in range(1, count + 1)
)


def _solar_native_read_conditions(slot, type_value, name, catalog):
    """Reviewed logical Solar selections and menu properties, not writer gates."""
    if catalog is None:
        return None
    suffix = name.removeprefix(slot + "_")
    definition = catalog.by_name.get(name)
    if definition is None or definition.index in catalog.sensitive_indices:
        return None

    def in_menu(menu):
        return menu is None or any(
            row.get("menu") == menu for row in definition.metadata.get("menu_refs", ())
        )

    def reference(index, conditions=(), *, menu=None, native_type=None):
        if (
            definition.index == index
            and name in catalog.exact_index_names
            and in_menu(menu)
            and (
                native_type is None
                or native_type in definition.metadata.get("type_chain", ())
            )
        ):
            return conditions
        return None

    def preference(index, conditions=(), *, menu=None):
        root = definition.metadata.get("struct_ref")
        if (
            definition.index == index
            and isinstance(root, str)
            and (root == slot or root.startswith(slot + "_"))
            and catalog.function_preference_fields.get(slot, {}).get(name) == definition
            and in_menu(menu)
        ):
            return conditions
        return None

    def topology(slot_number, *, stores):
        systems = tuple(sorted(BX_PLUS_SOLAR_SYSTEMS))
        return Dependency(
            "Solar_SystemId",
            3416,
            tuple(
                system
                for system in systems
                if ((system // 100) % 100 if stores else system // 10000) >= slot_number
            ),
            known_values=(0, 1, *systems),
        )

    # Global references belong to the controller, not an installed function.
    controller_fields = {
        "Solar_VorlaufSensor_Nr": (
            3430,
            "Solar_Experte",
            "SensorNr",
            (topology(1, stores=False), Dependency("Solar_OVorlaufSensor", 3428, (1,))),
        ),
        "Solar_RuecklaufSensor_Nr": (
            3435,
            "Solar_Experte",
            "SensorNr",
            (
                topology(1, stores=False),
                Dependency("Solar_ORuecklaufSensor", 3433, (1,)),
            ),
        ),
        "Solar_Urlaubsfunktion_Ueberwaermeabfuhr_Relais1_Nr": (
            6362,
            "Solar_Urlaubsfunktion",
            "AktorNr",
            (
                topology(1, stores=True),
                Dependency(
                    "Solar_Urlaubsfunktion_Ueberwaermeabfuhr_Aktiviert", 6360, (1,)
                ),
            ),
        ),
        "Solar_Urlaubsfunktion_Ueberwaermeabfuhr_Sensor1_Nr": (
            6370,
            "Solar_Urlaubsfunktion",
            "SensorNr",
            (
                topology(1, stores=True),
                Dependency(
                    "Solar_Urlaubsfunktion_Ueberwaermeabfuhr_Aktiviert", 6360, (1,)
                ),
            ),
        ),
        "Solar_Funktionskontrolle_SpeicherMaximal_SpeicherMaske": (
            6471,
            "Solar_Funktionskontrolle",
            "SpeicherMaske",
            (
                topology(1, stores=True),
                Dependency(
                    "Solar_Funktionskontrolle_SpeicherMaximal_Basis_Aktiviert",
                    6465,
                    (1,),
                ),
            ),
        ),
    }
    if name in controller_fields:
        if definition.metadata.get("struct_ref") != slot:
            return None
        index, menu, native_type, conditions = controller_fields[name]
        return reference(index, conditions, menu=menu, native_type=native_type)

    collector = re.fullmatch(r"Solar_Kol([1-3])", slot)
    if collector:
        number = int(collector[1])
        offset = 14 * (number - 1)
        installed = (topology(number, stores=False),)
        if suffix == "Sensor1_Nr":
            return reference(3536 + offset, installed, native_type="SensorNr")
        properties = {
            "Omin": (3533, installed),
            "Onot": (3534, installed),
            "Tmin": (
                3539,
                (*installed, Dependency(slot + "_Omin", 3533 + offset, (1,))),
            ),
            "Tnot": (
                3542,
                (*installed, Dependency(slot + "_Onot", 3534 + offset, (1,))),
            ),
        }
        if suffix in properties:
            index, conditions = properties[suffix]
            return preference(
                index + offset, conditions, menu=f"Solar_Grundeinstellungen_Kol{number}"
            )

    store = re.fullmatch(r"Solar_Sp([1-5])", slot)
    if store:
        number = int(store[1])
        offset = 36 * (number - 1)
        installed = (topology(number, stores=True),)
        if suffix == "Sensor1_Nr":
            return reference(3576 + offset, installed, native_type="SensorNr")
        properties = {
            "dTein": 3579,
            "dTaus": 3582,
            "dTsoll": 3585,
            "Tsoll": 3588,
            "Tmax": 3591,
            "Hmax": 3594,
            "Anstieg": 3597,
            "tMin": 3601,
            "MinDrehzahl": 3602,
        }
        if suffix in properties:
            return preference(properties[suffix] + offset, installed)
        if suffix == "Vorrang":
            return preference(3600 + offset, (topology(max(2, number), stores=True),))

    frost = re.fullmatch(r"Solar_Wf([1-3])_Frostschutz", slot)
    if frost:
        offset = 30 * (int(frost[1]) - 1)
        installed = (topology(1, stores=False),)
        if suffix == "KollektorMaske":
            return reference(
                4005 + offset, installed, menu=slot, native_type="KollektorMaske"
            )
        fields = {
            "TKolEin": (4011, installed),
            "TKolAus": (4014, installed),
            "TSpMin": (4017, (*installed, topology(1, stores=True))),
        }
        for number in range(1, 6):
            fields[f"Vorrang{number}"] = (
                4005 + number,
                (*installed, topology(number, stores=True)),
            )
        if suffix in fields:
            index, conditions = fields[suffix]
            return preference(index + offset, conditions, menu=slot)

    dedicated = re.fullmatch(
        r"Solar_Wf([1-9][0-9]*)_(Roehrenkollektor|Bypass|CsBypass|Zieltemperatur|ExtWT)",
        slot,
    )
    if dedicated:
        number, kind = int(dedicated[1]), dedicated[2]
        if bx_plus_function_alias("solar_optional", kind, number) != slot:
            return None
        base, stride, masks, properties = {
            "Roehrenkollektor": (
                3839,
                18,
                {"KollektorMaske": 3839},
                {"tBeginn": 3840, "tEnde": 3841, "Laufzeit": 3842, "Pausezeit": 3843},
            ),
            "Bypass": (
                3893,
                31,
                {"KollektorMaske": 3893},
                {"Variante": 3894, "dTein": 3908, "dTaus": 3911},
            ),
            "CsBypass": (
                3986,
                0,
                {"KollektorMaske": 3986},
                {"Einstrahlung": 3991, "Verzoegerung": 3992},
            ),
            "Zieltemperatur": (
                4344,
                0,
                {},
                {"Zieltemperatur": 4344, "Anstieg": 4347},
            ),
            "ExtWT": (
                4089,
                49,
                {"SpeicherMaske": 4089},
                {
                    "Nachlaufzeit": 4090,
                    "OZieltemperatur": 4091,
                    "Mindestlaufzeit": 4092,
                    "ZieltemperaturSekundaer": 4109,
                    "dTein": 4112,
                    "dTaus": 4115,
                    "dTAnstieg": 4121,
                },
            ),
        }[kind]
        offset = stride * (number - 1)
        if suffix == "Status_dTZiel" and kind in ("ExtWT", "Zieltemperatur"):
            conditions = (
                (Dependency(slot + "_OZieltemperatur", 4091 + offset, (1,), (0, 1)),)
                if kind == "ExtWT"
                else ()
            )
            return preference(
                (4133 if kind == "ExtWT" else 4352) + offset,
                conditions,
                menu="Status_" + slot,
            )
        if kind == "Bypass" and suffix == "VentilInvertiert":
            return preference(
                3907 + offset,
                (Dependency(slot + "_Variante", 3894 + offset, (1,), (0, 1)),),
                menu=slot,
            )
        extra = {
            "Roehrenkollektor": {"OSpMaxAus": 3848},
            "CsBypass": {"OSpMaxAus": 3993},
            "ExtWT": {"TFrost": 4118, "TSpeicherFrost": 4125},
        }.get(kind, {})
        if suffix in extra:
            return preference(extra[suffix] + offset, menu=slot)
        if suffix in masks:
            return reference(masks[suffix] + offset)
        if suffix in properties:
            conditions = (
                (Dependency(slot + "_OZieltemperatur", base + 2 + offset, (1,)),)
                if kind == "ExtWT" and suffix == "ZieltemperaturSekundaer"
                else ()
            )
            return preference(properties[suffix] + offset, conditions)

    if slot == "Solar_Wf1_Bereitschaft":
        installed = (topology(1, stores=True),)
        cooling = Dependency(slot + "_OSpeicherkuehlung", 4364, (1,), (0, 1))
        collector = Dependency(slot + "_Variante", 4363, (2,), (0, 1, 2))
        properties = {
            "Variante": (4363, installed),
            "OSpeicherkuehlung": (4364, installed),
            "TKolMax": (4370, (*installed, collector)),
            "dTEin": (4373, (*installed, cooling)),
            "dTAus": (4376, (*installed, cooling)),
        }
        for number in range(1, 6):
            properties[f"Vorrang{number}"] = (
                4365 + number - 1,
                (topology(number, stores=True),),
            )
        if suffix in properties:
            index, conditions = properties[suffix]
            return preference(index, conditions)

    if slot == "Solar_Wf1_DrainBack":
        installed = (topology(1, stores=True),)
        pulse = Dependency(slot + "_ODrainImpuls", 4393, (1,), (0, 1))
        booster = Dependency(slot + "_OBooster", 4392, (1,), (0, 1))
        properties = {
            "Befuellzeit": (4389, installed),
            "Erholungszeit": (4390, installed),
            "Initialisierungszeit": (4391, installed),
            "OBooster": (4392, installed),
            "ODrainImpuls": (4393, installed),
            "DrainImpuls_Verzoegerung": (4394, (*installed, pulse)),
            "DrainImpuls_Dauer": (4395, (*installed, pulse)),
        }
        if suffix in properties:
            index, conditions = properties[suffix]
            return preference(index, conditions)
        if suffix == "Relais1_Nr":
            return reference(4397, (*installed, booster))

    generic = re.fullmatch(r"Solar_Wf([1-9]|1[0-6])", slot)
    if generic:
        offset = 120 * (int(generic[1]) - 1)
        if type_value in (11, 12, 13, 14):
            kind = {
                11: "Zwillingspumpe",
                12: "Ueberwaerme",
                13: "Volumenstromueberwachung",
                14: "Druckueberwachung",
            }[type_value]
            menu = slot + "_" + kind

            def flag(field, index, allowed=(1,), known_values=(0, 1)):
                return Dependency(
                    slot + "_" + field, index + offset, allowed, known_values
                )

            if suffix == "Aktiviert_SensorSchalter_Nr":
                return reference(
                    4417 + offset,
                    (flag("Aktiviert_Modus", 4415, (2,), (0, 1, 2)),),
                    menu=menu,
                )
            if type_value == 11:
                flow = (flag("Zwillingspumpe_OVolumenstromueberwachung", 4466),)
                groups = {
                    "Zwillingspumpe_Laufzeit": (4465, ()),
                    "Zwillingspumpe_OVolumenstromueberwachung": (4466, ()),
                    "Zwillingspumpe_Volumenstromueberwachung_Verzoegerung": (
                        4467,
                        flow,
                    ),
                }
                references = {
                    "Relais1_Nr": (4436, (), "AktorNr"),
                    "Bezugsaktor1_Nr": (4457, (), "RelaisOderAusgangAlleNr"),
                    "Zwillingspumpe_Volumenstromueberwachung_Sensor1_Nr": (
                        4471,
                        flow,
                        "SensorVolumenstromNr",
                    ),
                }
            elif type_value == 12:
                groups = {
                    "Ueberwaerme_Variante": (4477, ()),
                    "Ueberwaerme_TKolMax": (4479, ()),
                    "Ueberwaerme_dTKolMaxVentil": (
                        4485,
                        (flag("Ueberwaerme_Variante", 4477),),
                    ),
                }
                references = {
                    "Relais1_Nr": (4436, (), "AktorNr"),
                    "Ueberwaerme_KollektorMaske": (4478, (), "KollektorMaske"),
                }
            elif type_value == 13:
                groups = {"Volumenstromueberwachung_Ueberwachungszeit": (4490, ())}
                references = {
                    "Bezugsrelais1_Nr": (4452, (), "RelaisAllNr"),
                    "Volumenstromueberwachung_SpeicherMaske": (
                        4488,
                        (),
                        "SpeicherMaske",
                    ),
                    "Volumenstromueberwachung_Sensor1_Nr": (
                        4494,
                        (),
                        "SensorVolumenstromNr",
                    ),
                }
            else:
                groups = {}
                for region, index in (("Ueberdruck", 4500), ("Minderdruck", 4512)):
                    prefix = "Druckueberwachung_" + region + "_"
                    enabled = (flag(prefix + "Aktiviert", index),)
                    groups.update(
                        {
                            prefix + "Aktiviert": (index, ()),
                            prefix + "pEin": (index + 1, enabled),
                            prefix + "pAus": (index + 4, enabled),
                            prefix + "OAbschaltung": (index + 7, enabled),
                        }
                    )
                references = {
                    "Druckueberwachung_Sensor1_Nr": (4524, (), "SensorDruckNr"),
                }
            if suffix in groups:
                index, conditions = groups[suffix]
                return preference(index + offset, conditions, menu=menu)
            if suffix in references:
                index, conditions, native_type = references[suffix]
                return reference(
                    index + offset, conditions, menu=menu, native_type=native_type
                )
        if type_value == 6 and suffix == "NhUnterdrueckung_SpeicherMaske":
            return reference(4461 + offset)
        if type_value == 7 and suffix == "Parallelrelais_SpeicherMaske":
            return reference(4464 + offset)
        if type_value == 6 and suffix == "NhUnterdrueckung_OSpSoll":
            return preference(4462 + offset)

    heating = re.fullmatch(r"Heizung_Wf([1-9]|1[0-6])", slot)
    if heating and type_value == 2:
        offset = 151 * (int(heating[1]) - 1)
        menu = slot + "_ThBwErwaermung"
        solar = (topology(1, stores=True),)
        enabled = (*solar, Dependency(slot + "_OSolarAus", 11282 + offset, (1,)))
        if suffix == "SolarAus_SpeicherMaske":
            return reference(
                11283 + offset, enabled, menu=menu, native_type="SpeicherMaske"
            )
        if suffix == "OSolarAus":
            return preference(11282 + offset, solar, menu=menu)
        if suffix == "SolarAus_OTSoll":
            return preference(11284 + offset, enabled, menu=menu)

    circuit = re.fullmatch(r"Heizung_Heizkreis([1-7])", slot)
    if circuit and type_value == 1:
        offset = 495 * (int(circuit[1]) - 1)
        menu = slot + "_Nachheizung"
        heating = (
            topology(1, stores=True),
            Dependency(
                slot + "_System", 13697 + offset, (0, 2), known_values=(0, 1, 2)
            ),
            Dependency(slot + "_ONachheizung", 13705 + offset, (1,)),
        )
        enabled = (
            *heating,
            Dependency(slot + "_Nachheizung_OSolarAus", 14141 + offset, (1,)),
        )
        if suffix == "Nachheizung_SolarAus_SpeicherMaske":
            return reference(
                14142 + offset, enabled, menu=menu, native_type="SpeicherMaske"
            )
        if suffix == "Nachheizung_OSolarAus":
            return preference(14141 + offset, heating, menu=menu)
        if suffix == "Nachheizung_SolarAus_OTSoll":
            return preference(14143 + offset, enabled, menu=menu)
    return None


def bx_plus_demand_status_read(catalog, name, index):
    """Two reviewed volatile status words, never a generic runtime scan."""
    match = re.fullmatch(r"Heizung_RelaisAnforderung([12])_Status", name)
    if not match or not catalog.matches(0x7112, BX_PLUS_CHANGESET):
        return False
    row = catalog.by_name.get(name)
    return (
        row is not None
        and index == row.index == 10726 + 221 * (int(match[1]) - 1)
        and name in catalog.exact_index_names
        and index not in catalog.sensitive_indices
        and row.metadata.get("rpt_storage") == "volatile"
        and row.metadata.get("struct_ref") == name.removesuffix("_Status")
        and "WfX_Status" in row.metadata.get("type_chain", ())
        and ordinal_options(row).get(10) == "Aktiv"
        and set(ordinal_options(row)) == set(range(11))
    )


# Exact historical zero-hash selector cohort, excluding the four analog
# actor roles already owned by the native output registry. Read only.
BX_PLUS_ZERO_HASH_SELECTOR_INDICES = {
    "Solar_Kol1_Sensor1_Nr": 3536,
    "Solar_Kol2_Sensor1_Nr": 3550,
    "Solar_Kol3_Sensor1_Nr": 3564,
    "Solar_Sp1_Sensor1_Nr": 3576,
    "Solar_Sp2_Sensor1_Nr": 3612,
    "Solar_Sp3_Sensor1_Nr": 3648,
    "Solar_Sp4_Sensor1_Nr": 3684,
    "Solar_Sp5_Sensor1_Nr": 3720,
    "Solar_ParallelbeladungMoeglich": 3439,
    "Heizung_Estrichtrocknung_TVorlaufSoll_C": 17207,
    "SDKarte_Status_KarteVorhanden": 18227,
    "SDKarte_Status_KarteVoll": 18231,
}


def bx_plus_function_status_definition(catalog, slot):
    """Exact reviewed volatile operation status, not configuration activity."""
    if not catalog.matches(0x7112, BX_PLUS_CHANGESET):
        return None
    for pattern, maximum, base, stride in (
        (r"Anlage_Wf([1-9][0-9]*)", 16, 6561, 251),
        (r"Solar_Wf([1-9][0-9]*)", 16, 4411, 120),
        (r"Heizung_Wf([1-9][0-9]*)", 16, 11268, 151),
        (r"Heizung_Heizkreis([1-9][0-9]*)", 7, 13686, 495),
        (r"Heizung_RelaisAnforderung([12])", 2, 10726, 221),
    ):
        match = re.fullmatch(pattern, slot)
        if match is None or int(match[1]) > maximum:
            continue
        name = slot + "_Status"
        index = base + stride * (int(match[1]) - 1)
        row = catalog.by_name.get(name)
        if (
            row is not None
            and row.index == index
            and name in catalog.exact_index_names
            and name in catalog.zero_hash_names
            and index not in catalog.sensitive_indices
            and row.metadata.get("rpt_storage") == "volatile"
            and row.metadata.get("struct_ref") == slot
            and "WfX_Status" in row.metadata.get("type_chain", ())
            and ordinal_options(row)
            == dict(
                enumerate(
                    (
                        "Frei",
                        "Unbekannt",
                        "HandAus",
                        "HandMin",
                        "HandMax",
                        "HandEin",
                        "Deaktiviert",
                        "OK",
                        "Fehler",
                        "Inaktiv",
                        "Aktiv",
                    )
                )
            )
        ):
            return row
    return None


BX_PLUS_HEATING_REASON_LABELS = (
    "Frei",
    "Laufzeit",
    "Deaktiviert",
    "Defekt",
    "Autojustierung",
    "RthAus",
    "Schornsteinfeger",
    "BwVorrang",
    "Frostschutz",
    "Party",
    "Sommer",
    "FvAus",
    "HkAus",
    "Nachtbetrieb",
    "Tagbetrieb",
    "Urlaub",
    "Estrich",
    "Blockierschutz",
    "Kuehlung",
    "Ueberwaermeabfuhr",
    "Pause",
    "FeuchteNotAus",
)


def bx_plus_heating_reason_definition(catalog, slot):
    """Reviewed hashed read-only native reason, not the configured mode."""
    match = re.fullmatch(r"Heizung_Heizkreis([1-7])", slot)
    if not match or not catalog.matches(0x7112, BX_PLUS_CHANGESET):
        return None
    name = slot + "_Betriebsstatus"
    row = catalog.by_name.get(name)
    if (
        row is not None
        and row.index == 13687 + 495 * (int(match[1]) - 1)
        and name in catalog.exact_index_names
        and row.metadata.get("rpt_storage") == "volatile"
        and row.metadata.get("allow_parameterization") == "true"
        and row.metadata.get("struct_ref") == slot
        and "Heizung_HeizkreisX_Betriebsstatus" in row.metadata.get("type_chain", ())
        and ordinal_options(row) == dict(enumerate(BX_PLUS_HEATING_REASON_LABELS))
    ):
        return row
    return None


def bx_plus_runtime_temperature(catalog, parent):
    """Four exact runtime proxy families and their independent C/F children."""
    if not catalog.matches(0x7112, BX_PLUS_CHANGESET):
        return None
    match = re.fullmatch(
        r"(Heizung_Heizkreis([1-7]))_(TVorlaufSoll|Kuehlung_Taupunkt_Wert)", parent
    )
    if match:
        root = match[1]
        base, label, ranges = (
            (13811, "effective_flow_target", ((-999.9, 999.9), (-999.9, 999.9)))
            if match[3] == "TVorlaufSoll"
            else (14102, "actual_dew_point", ((-40, 40), (-40, 104)))
        )
        index = base + 495 * (int(match[2]) - 1)
    elif match := re.fullmatch(
        r"(Heizung_RelaisAnforderung([12]))_Status_SollTemperatur", parent
    ):
        root, index, label, ranges = (
            match[1],
            10731 + 221 * (int(match[2]) - 1),
            "effective_demand_target",
            ((10, 90), (50, 194)),
        )
    elif parent == "Heizung_Estrichtrocknung_TVorlaufSoll":
        root, index, label = (
            "Heizung_Estrichtrocknung",
            17206,
            "effective_drying_target",
        )
        ranges = ((10, 40), (50, 104))
    else:
        return None
    definition = catalog.by_name.get(parent)
    if (
        definition is None
        or definition.index != index
        or definition.index in catalog.sensitive_indices
        or definition.metadata.get("rpt_storage") != "abstract"
        or definition.metadata.get("struct_ref") != root
        or "TemperatureProxy" not in definition.metadata.get("type_chain", ())
        or not any(
            ref.get("menu") == "Status_" + root
            for ref in definition.metadata.get("menu_refs", ())
        )
    ):
        return None
    children = []
    for ordinal, unit in enumerate(("°C", "°F")):
        selector, child = catalog.preference_variant(definition, ordinal)
        if (
            selector is None
            or selector.name != "TemperatureHysteresisSelector"
            or selector.index != 60
            or child is None
            or child.index != index + ordinal + 1
            or child.name not in catalog.zero_hash_names
            or child.metadata.get("rpt_storage") != "volatile"
            or child.metadata.get("unit", "").strip() != unit
            or child.metadata.get("storeFactor") != "0.1"
            or {
                v.get("value")
                for v in child.metadata.get("value_text", ())
                if v.get("label") == "-"
            }
            != {"999.9", "-999.9"}
        ):
            return None
        bounds = (child.metadata.get("minimum"), child.metadata.get("maximum"))
        try:
            bounds = tuple(float(v) for v in bounds)
        except (TypeError, ValueError):
            return None
        if ranges is not None and bounds != ranges[ordinal]:
            return None
        if not -999.9 <= bounds[0] <= bounds[1] <= 999.9:
            return None
        children.append((child, bounds))
    return label, tuple(children)


BX_PLUS_SD_STATUS = {
    "KeineKarte": (18226, "sd_card_absent"),
    "KarteVorhanden": (18227, "sd_card_present"),
    "Schreibfehler": (18228, "sd_card_write_error"),
    "KarteUnbekannt": (18229, "sd_card_unrecognized"),
    "KarteUnformatiert": (18230, "sd_card_unformatted"),
    "KarteVoll": (18231, "sd_card_full"),
    "KarteSchreibgeschuetzt": (18232, "sd_card_write_protected"),
    "Restzeit": (18233, "sd_card_remaining_days"),
}


def bx_plus_sd_status_definitions(catalog):
    """Whitelisted controller storage observations; never eject or reset."""
    if not catalog.matches(0x7112, BX_PLUS_CHANGESET):
        return {}
    rows = {}
    for suffix, (index, label) in BX_PLUS_SD_STATUS.items():
        name = "SDKarte_Status_" + suffix
        row = catalog.by_name.get(name)
        if (
            row is None
            or row.index != index
            or name not in catalog.exact_index_names
            or name not in catalog.zero_hash_names
            or row.metadata.get("rpt_storage") != "volatile"
            or row.metadata.get("struct_ref") is not None
        ):
            continue
        chain = row.metadata.get("type_chain", ())
        if suffix == "Restzeit":
            if (
                "Number" not in chain
                or row.metadata.get("unit", "").strip() != "d"
                or row.metadata.get("minimum") != "-1"
                or row.metadata.get("maximum") != "9999"
                or not any(
                    v.get("value") == "-1" and v.get("label") == "--"
                    for v in row.metadata.get("value_text", ())
                )
            ):
                continue
        elif "Boolean" not in chain or [
            v.get("label") for v in row.metadata.get("value_text", ())
        ] != ["Nein", "Ja"]:
            continue
        rows[name] = (row, label)
    return rows


# Exact native incident message classes. These are stored controller
# message flags, not inferred physical faults or acknowledgement commands.
BX_PLUS_MESSAGE_CLASSES = {
    "Unterbrechung": (6384, "message_sensor_interruption"),
    "Kurzschluss": (6395, "message_sensor_short_circuit"),
    "dTZuHoch": (6406, "message_excessive_differential"),
    "Nachtzirkulation": (6416, "message_night_circulation"),
    "VlRlVertauscht": (6425, "message_reversed_flow_return"),
    "Ueberdruck": (6435, "message_high_pressure"),
    "Minderdruck": (6445, "message_low_pressure"),
    "Neustarts": (6455, "message_restarts"),
    "SpeicherMaximal": (6466, "message_store_maximum"),
    "Datenspeicher": (6482, "message_data_storage"),
    "Echtzeituhr": (6492, "message_real_time_clock"),
    "Volumenstromueberwachung": (6501, "message_flow_monitoring"),
}


def bx_plus_message_definition(catalog, name):
    """Review only the exact Boolean present/new-message words."""
    if not catalog.matches(0x7112, BX_PLUS_CHANGESET):
        return None
    match = re.fullmatch(
        r"(Solar_Funktionskontrolle_([^_]+)_Basis)_(MeldungVorhanden|NeueMeldungVorhanden)",
        name,
    )
    if not match or match[2] not in BX_PLUS_MESSAGE_CLASSES:
        return None
    base, label = BX_PLUS_MESSAGE_CLASSES[match[2]]
    new = match[3] == "NeueMeldungVorhanden"
    row = catalog.by_name.get(name)
    if (
        row is None
        or row.index != base + (3 if new else 0)
        or name not in catalog.exact_index_names
        or name not in catalog.zero_hash_names
        or row.index in catalog.sensitive_indices
        or row.metadata.get("rpt_storage") != "volatile"
        or row.metadata.get("struct_ref") != match[1]
        or row.metadata.get("type_chain", ())[-1:] != ["Boolean"]
        or [v.get("label") for v in row.metadata.get("value_text", ())]
        != ["Nein", "Ja"]
    ):
        return None
    return row, label + ("_new" if new else "")


def bx_plus_message_definitions(catalog):
    """Bounded, existing controller owner; no acknowledgement or reset fields."""
    rows = {}
    for kind in BX_PLUS_MESSAGE_CLASSES:
        for suffix in ("MeldungVorhanden", "NeueMeldungVorhanden"):
            name = f"Solar_Funktionskontrolle_{kind}_Basis_{suffix}"
            if definition := bx_plus_message_definition(catalog, name):
                rows[name] = definition
    return rows


def bx_plus_selector_runtime_read(catalog, name, index):
    """Use only the exact pinned zero-hash read cohort, not a generic scan."""
    if BX_PLUS_ZERO_HASH_SELECTOR_INDICES.get(name) != index:
        if name in BX_PLUS_SPECIALIZED_MEASUREMENTS:
            contract = bx_plus_specialized_input_contract(catalog, name)
            return contract is not None and contract[0].index == index
        if name.startswith(("Relais_", "Ausgang_")) and name.endswith("_Wert"):
            row = bx_plus_output_measurement_definition(catalog, name)
            return row is not None and row.index == index
        if name.startswith("Solar_Funktionskontrolle_"):
            message = bx_plus_message_definition(catalog, name)
            return message is not None and message[0].index == index
        if name.startswith("SDKarte_Status_"):
            row, _ = bx_plus_sd_status_definitions(catalog).get(name, (None, None))
            return row is not None and row.index == index
        if name.endswith(("_C", "_F")):
            runtime = bx_plus_runtime_temperature(catalog, name[:-2])
            if runtime is not None:
                return any(
                    child.name == name and child.index == index
                    for child, _ in runtime[1]
                )
        return (
            name.endswith("_Status")
            and (
                row := bx_plus_function_status_definition(
                    catalog, name.removesuffix("_Status")
                )
            )
            is not None
            and row.index == index
        ) or bx_plus_demand_status_read(catalog, name, index)
    return (
        catalog.matches(0x7112, BX_PLUS_CHANGESET)
        and name in catalog.zero_hash_names
        and name in catalog.exact_index_names
        and catalog.by_name[name].index == index
        and index not in catalog.sensitive_indices
    )


def _heating_native_read_conditions(slot, type_value, name, catalog):
    """Reviewed heating properties and configured timer roles, not editor guards."""
    if catalog is None:
        return None
    suffix = name.removeprefix(slot + "_")
    definition = catalog.by_name.get(name)
    if definition is None or definition.index in catalog.sensitive_indices:
        return None

    def dep(field, index, allowed=(1,), known_values=None):
        return Dependency(slot + "_" + field, index + offset, allowed, known_values)

    def exact_condition(field, index, storage, native_type, root):
        row = catalog.by_name.get(field)
        return (
            row is not None
            and row.index == index
            and field in catalog.exact_index_names
            and index not in catalog.sensitive_indices
            and row.metadata.get("rpt_storage") == storage
            and row.metadata.get("struct_ref") == root
            and native_type in row.metadata.get("type_chain", ())
        )

    def preference(index, conditions=(), *, menu=None):
        root = definition.metadata.get("struct_ref")
        if (
            definition.index == index + offset
            and isinstance(root, str)
            and (root == slot or root.startswith(slot + "_"))
            and catalog.function_preference_fields.get(slot, {}).get(name) == definition
            and (
                menu is None
                or any(
                    row.get("menu") == menu
                    for row in definition.metadata.get("menu_refs", ())
                )
            )
        ):
            return conditions
        return None

    def reference(index, conditions, *, menu=None):
        if (
            definition.index == index + offset
            and name in catalog.exact_index_names
            and (
                menu is None
                or any(
                    row.get("menu") == menu
                    for row in definition.metadata.get("menu_refs", ())
                )
            )
        ):
            return conditions
        return None

    optional = re.fullmatch(r"Heizung_Wf([1-9]|1[0-6])", slot)
    if optional:
        offset = 151 * (int(optional[1]) - 1)
        if type_value == 1:
            kind = "ThDesinfektion"
            menu = slot + "_" + kind
            groups = {
                "OUrlaubAus": (11281, ()),
                "OBetriebsartenschalterAus": (11287, ()),
                kind + "_dtUeberwachung": (11347, ()),
                kind + "_dtDauer": (11348, ()),
                kind + "_OAbbruch": (11349, ()),
                kind + "_dtAbbruch": (11350, (dep(kind + "_OAbbruch", 11349),)),
                kind + "_OStartzeit": (11351, ()),
                kind + "_tStartzeit": (11352, (dep(kind + "_OStartzeit", 11351),)),
                kind + "_OUmwaelzung": (11353, ()),
                kind + "_TUeberwachung": (11366, ()),
                kind + "_dTEin": (11369, ()),
                kind + "_dTAus": (11372, ()),
            }
            references = {
                "Aktiviert_SensorSchalter_Nr": (
                    11275,
                    (dep("Aktiviert_Modus", 11273, (2,), (0, 1, 2)),),
                ),
                "Sensor1_Nr": (11290, ()),
                "NhRelais1_Nr": (11337, ()),
                "Relais2_Nr": (11329, (dep(kind + "_OUmwaelzung", 11353),)),
                "SensorBetriebsartenschalter1_Nr": (
                    11307,
                    (dep("OBetriebsartenschalterAus", 11287),),
                ),
            }
            if suffix in references:
                index, conditions = references[suffix]
                return reference(index, conditions, menu=menu)
        elif type_value == 2:
            kind = "ThBwErwaermung"
            pump = dep(kind + "_OLadepumpe", 11375)
            overrun = dep(kind + "_ONachlaufzeit", 11376)
            mode = dep(kind + "_Modus", 11378, (0, 1), (0, 1))
            groups = {
                "OUrlaubAus": (11281, ()),
                "OFeststoffkesselAus": (11285, ()),
                "OSchaltuhr": (11288, ()),
                "OBetriebsartenschalterAus": (11287, ()),
                kind + "_OLadepumpe": (11375, ()),
                kind + "_ONachlaufzeit": (11376, (pump,)),
                kind + "_Nachlaufzeit": (11377, (pump, overrun)),
                kind + "_Modus": (11378, ()),
                kind + "_TEin": (11379, (mode,)),
                kind + "_TAus": (11382, (mode,)),
                kind + "_OManuelleAufheizung": (11387, ()),
            }
            if suffix == "SchaltuhrNr":
                return reference(11346, (dep("OSchaltuhr", 11288),))
            if suffix == "FeststoffkesselMaske":
                return reference(11286, (dep("OFeststoffkesselAus", 11285),))
        elif type_value == 3:
            kind = "BwVorerwaermung"
            differential = dep(kind + "_ODifferenz", 11398)
            groups = {
                kind + "_OVentil": (11388, ()),
                kind + "_TMax": (11389, ()),
                kind + "_Startdrehzahl": (11392, ()),
                kind + "_Schrittweite": (11393, ()),
                kind + "_dTMax": (11394, ()),
                kind + "_dtVerzoegerung": (11397, ()),
                kind + "_ODifferenz": (11398, ()),
                kind + "_dTEin": (11399, (differential,)),
                kind + "_dTAus": (11402, (differential,)),
            }
        elif type_value == 4:
            kind = "Zirkulation"
            thermal = dep(kind + "_Variante", 11405, (0, 2), (0, 1, 2, 3, 4))
            demand = dep(kind + "_Variante", 11405, (3, 4), (0, 1, 2, 3, 4))
            groups = {
                kind + "_Variante": (11405, ()),
                kind + "_dtLaufzeit": (11406, (demand,)),
                kind + "_dtPausenzeit": (11407, (demand,)),
                kind + "_TEin": (11408, (thermal,)),
                kind + "_TAus": (11411, (thermal,)),
                kind + "_dtVerzoegerung": (11414, (demand,)),
            }
            if suffix == "SchaltuhrNr":
                return reference(
                    11346, (dep(kind + "_Variante", 11405, (1, 2, 4), (0, 1, 2, 3, 4)),)
                )
        else:
            return None
        if suffix in groups:
            index, conditions = groups[suffix]
            return preference(index, conditions, menu=slot + "_" + kind)
        return None

    circuit = re.fullmatch(r"Heizung_Heizkreis([1-7])", slot)
    if circuit and type_value == 1:
        number = int(circuit[1])
        offset = 495 * (number - 1)
        heating = (dep("System", 13697, (0, 2), (0, 1, 2)),)
        cooling = (dep("System", 13697, (1, 2), (0, 1, 2)),)
        independent = (dep("Kopplung", 14039, (0,), (0, 1)),) if number != 1 else ()
        regulation = (*heating, dep("Heizsystem", 13978, (1, 2, 3)))
        timer = (
            *heating,
            *independent,
            dep("Heizsystem", 13978, (1, 2, 3, 5)),
            dep("OSchaltuhr", 13703),
        )
        limit = (*heating, dep("OHeizgrenze", 13739))
        day_night = (*limit, dep("Heizgrenze", 13740, (1,), (0, 1)))
        supplementary = (*heating, dep("ONachheizung", 13705))
        thermostat = (
            *supplementary,
            dep("Nachheizung_Modus", 13706, (0, 1), (0, 1, 2)),
        )
        cooling_timer = (*cooling, dep("Kuehlung_OTimer", 14098))
        energy = (*heating, dep("OEnergiesparbetrieb", 14158))
        frost = (*heating, dep("OFrostschutz", 13722))
        excess = (*heating, dep("OUeberwaermeabfuhr", 14144))
        remote = (dep("OFernzugriff", 14044),)
        external = (*cooling, dep("Kuehlung_Modus", 14066, (1, 2), (0, 1, 2)))
        dew_switch = (
            *cooling,
            dep("Kuehlung_Taupunkt_Modus", 14101, (1,), (0, 1, 2)),
        )
        dew_humidity = (
            *cooling,
            dep("Kuehlung_Taupunkt_Modus", 14101, (2,), (0, 1, 2)),
        )
        dew_emergency = (*dew_humidity, dep("Kuehlung_Taupunkt_ONotAus", 14127))
        # Sampled native status targets are not editable setpoints.
        if suffix == "TVorlaufSoll":
            return preference(13811, menu="Status_" + slot)
        if suffix == "Kuehlung_Taupunkt_Wert":
            return preference(14102, dew_humidity, menu="Status_" + slot)
        if suffix == "Brennerstarts":
            relay = slot + "_Relais6_Nr"
            index = 14003 + offset
            if (
                catalog.matches(0x7112, BX_PLUS_CHANGESET)
                and bx_plus_conditional_status_kind(definition) == "history"
                and exact_condition(
                    relay, index, "preferences", "AktorNr", slot + "_Relais6"
                )
            ):
                # Native mask reads the exact relay-reference byte, not its
                # physical state. The declared 0..100 domain is independent.
                return preference(
                    14032,
                    (
                        Dependency(
                            relay, index, tuple(range(1, 101)), tuple(range(101))
                        ),
                    ),
                    menu="Status_" + slot,
                )
            return None
        additional = {
            "OSchornsteinfeger": (13721, heating, slot),
            "OFrostschutz": (13722, heating, slot),
            "Frostschutz_Sensor": (13723, frost, slot),
            "Frostschutz_dtLaufzeit": (13724, frost, slot),
            "TFrostschutzAussen": (
                13753,
                (*frost, dep("Frostschutz_Sensor", 13723, (1,), (0, 1))),
                slot,
            ),
            "TFrostschutzVorlauf": (
                13756,
                (*frost, dep("Frostschutz_Sensor", 13723, (0,), (0, 1))),
                slot,
            ),
            "TFrostschutzVorlaufSoll": (13759, frost, slot),
            "OFernzugriff": (14044, (), slot),
            "Fernzugriff_Modus": (14045, remote, slot + "_Fernzugriff"),
            "OUeberwaermeabfuhr": (14144, heating, slot),
            "Ueberwaermeabfuhr_TEin": (14149, excess, slot + "_Ueberwaermeabfuhr"),
            "Ueberwaermeabfuhr_TAus": (14152, excess, slot + "_Ueberwaermeabfuhr"),
            "Ueberwaermeabfuhr_TVorlaufSoll": (
                14155,
                excess,
                slot + "_Ueberwaermeabfuhr",
            ),
            "Kuehlung_ExtSchalter_Invertiert": (14071, external, slot),
            "Kuehlung_Taupunkt_Modus": (14101, cooling, slot),
            "Kuehlung_Taupunkt_dTErhoehung": (14124, dew_humidity, slot),
            "Kuehlung_Taupunkt_ONotAus": (14127, dew_humidity, slot),
            "Kuehlung_Taupunkt_NotAus_Feuchte": (14128, dew_emergency, slot),
            "Kuehlung_Taupunkt_NotAus_Hysterese": (14129, dew_emergency, slot),
            "Kuehlung_TVorlaufMin": (
                14092,
                (*cooling, dep("Kuehlung_Kuehlsystem", 14075, (0, 1), (0, 1))),
                slot + "_Kuehlung_Kuehlsystem",
            ),
            "Kuehlung_TVorlaufMax": (
                14095,
                (*cooling, dep("Kuehlung_Kuehlsystem", 14075, (1,), (0, 1))),
                slot + "_Kuehlung_Kuehlsystem",
            ),
            "Heizkurve": (
                13698,
                (*heating, dep("Heizsystem", 13978, (1, 5), (0, 1, 2, 3, 4, 5))),
                slot + "_Heizsystem",
            ),
            "MischerIntervall": (13719, heating, slot + "_Heizsystem"),
            "Mischer_dTEin": (14168, heating, slot + "_Heizsystem"),
            "Mischer_dTAus": (14171, heating, slot + "_Heizsystem"),
            "Nachheizung_Aktiviert_Modus": (
                13708,
                supplementary,
                slot + "_Nachheizung",
            ),
            "RTH_HKaus": (14041, heating, slot + "_Raumthermostate"),
        }
        references = {
            "Ueberwaermeabfuhr_Sensor1_Nr": (
                14146,
                excess,
                slot + "_Ueberwaermeabfuhr",
            ),
            "Kuehlung_Taupunkt_SensorSchalter1_Nr": (14106, dew_switch, slot),
            "Kuehlung_Taupunkt_Relais1_Nr": (14117, dew_switch, slot),
            "Kuehlung_Taupunkt_SensorLuftfeuchtigkeit1_Nr": (
                14110,
                dew_humidity,
                slot,
            ),
            "Kuehlung_Taupunkt_NotAus_Relais1_Nr": (14131, dew_emergency, slot),
            "Relais5_Nr": (13788, thermostat, slot + "_Nachheizung"),
        }
        if suffix in additional:
            index, conditions, menu = additional[suffix]
            return preference(index, conditions, menu=menu)
        if suffix in references:
            index, conditions, menu = references[suffix]
            return reference(index, conditions, menu=menu)
        groups = {
            "System": (13697, ()),
            "OSchaltuhr": (
                13703,
                (*heating, *independent, dep("Heizsystem", 13978, (1, 2, 3, 5))),
            ),
            "ModusSchaltuhr": (13704, timer),
            "ONachheizung": (13705, heating),
            "Nachheizung_Modus": (13706, supplementary),
            "Nachheizung_OFruehstart": (13714, thermostat),
            "Nachheizung_tFruehstart": (
                13715,
                (*thermostat, dep("Nachheizung_OFruehstart", 13714)),
            ),
            "Nachheizung_OBlockierung": (13716, thermostat),
            "Nachheizung_tBlockierung": (
                13717,
                (*thermostat, dep("Nachheizung_OBlockierung", 13716)),
            ),
            "OBwVorrang": (13725, heating),
            "Nachheizung_OFeststoffkesselAus": (14037, supplementary),
            "dTTageskorrektur": (13727, regulation),
            "dTNachtkorrektur": (
                13730,
                (*regulation, *timer, dep("ModusSchaltuhr", 13704, (0,), (0, 1))),
            ),
            "TVorlaufMax": (13733, heating),
            "OHeizgrenze": (13739, heating),
            "Heizgrenze": (13740, limit),
            "TSommerTag": (13741, (*limit, dep("Heizgrenze", 13740, (0, 1), (0, 1)))),
            "TSommerNacht": (13744, day_night),
            "tSommerTagEin": (13700, day_night),
            "tSommerTagAus": (13701, day_night),
            "Nachheizung_dTEin": (13747, thermostat),
            "Nachheizung_dTAus": (13750, thermostat),
            "TVorlaufMin": (13814, heating),
            "Heizsystem": (13978, heating),
            "Heizsystem_Raum_TStart": (
                13991,
                (*heating, dep("Heizsystem", 13978, (4,))),
            ),
            "Betriebsart": (14014, independent),
            "TVorlaufVorgabe": (14022, (*heating, dep("Heizsystem", 13978, (2,)))),
            "Kuehlung_Modus": (14066, cooling),
            "Kuehlung_Aussen_TAussen": (
                14072,
                (*cooling, dep("Kuehlung_Modus", 14066, (0, 2), (0, 1, 2))),
            ),
            "Kuehlung_Kuehlsystem": (14075, cooling),
            "Kuehlung_Kuehlsystem_TVorlauf": (
                14076,
                (*cooling, dep("Kuehlung_Kuehlsystem", 14075, (0,), (0, 1))),
            ),
            "Kuehlung_OTimer": (14098, cooling),
            "Kuehlung_Timer_tEin": (14099, cooling_timer),
            "Kuehlung_Timer_tAus": (14100, cooling_timer),
            "OEnergiesparbetrieb": (14158, heating),
            "Energiesparbetrieb_dTAus": (14163, energy),
            "Energiesparbetrieb_dtPause": (14166, energy),
            "Energiesparbetrieb_dtLaufzeit": (14167, energy),
            "Heizsystem_Raumeinfluss_Faktor": (
                14174,
                (*heating, dep("Heizsystem", 13978, (5,))),
            ),
            "Heizsystem_Raumeinfluss_Abweichung": (
                14175,
                (*heating, dep("Heizsystem", 13978, (4, 5))),
            ),
            "OUrlaub": (14176, independent),
        }
        for field, index in (
            ("TAussen1", 13979),
            ("TVorlauf1", 13982),
            ("TAussen2", 13985),
            ("TVorlauf2", 13988),
        ):
            groups["Heizsystem_Gerade_" + field] = (
                index,
                (*heating, dep("Heizsystem", 13978, (3,))),
            )
        for field, index in (
            ("TAussen1", 14080),
            ("TVorlauf1", 14083),
            ("TAussen2", 14086),
            ("TVorlauf2", 14089),
        ):
            groups["Kuehlung_Kuehlsystem_" + field] = (
                index,
                (*cooling, dep("Kuehlung_Kuehlsystem", 14075, (1,), (0, 1))),
            )
        if suffix == "SchaltuhrNr":
            return reference(13817, timer)
        if suffix == "Nachheizung_FeststoffkesselMaske":
            return reference(
                14038,
                (*supplementary, dep("Nachheizung_OFeststoffkesselAus", 14037)),
            )
        if suffix in groups:
            index, conditions = groups[suffix]
            return preference(index, conditions)
        room = re.fullmatch(r"Raumthermostat([1-5])_(.+)", suffix)
        if room:
            prefix = "Raumthermostat" + room[1] + "_"
            base = 13819 + 32 * (int(room[1]) - 1)
            installed = (*heating, dep(prefix + "Option", base))
            sensor = (*installed, dep(prefix + "Typ", base + 4, (0,), (0, 1)))
            switch = (*installed, dep(prefix + "Typ", base + 4, (1,), (0, 1)))
            scheduled = (*sensor, dep(prefix + "OSchaltuhr", base + 2))
            if room[2] == "Sensor1_Nr":
                return reference(base + 15, sensor)
            if room[2] == "SensorSchalter1_Nr":
                return reference(base + 19, switch)
            if room[2] == "SchaltuhrNr":
                return reference(base + 30, scheduled)
            if room[2] == "Relais1_Nr":
                return reference(base + 23, installed, menu=slot + "_Raumthermostate")
            room_fields = {
                "Option": (base, heating),
                "Aktiviert": (base + 1, installed),
                "OSchaltuhr": (base + 2, sensor),
                "Typ": (base + 4, installed),
                "TRaum": (base + 5, sensor),
                "dTRaum": (base + 8, sensor),
                "dTAbsenkung": (base + 11, scheduled),
            }
            if room[2] in room_fields:
                index, conditions = room_fields[room[2]]
                return preference(index, conditions)
        return None

    demand = re.fullmatch(r"Heizung_RelaisAnforderung([12])", slot)
    if demand and type_value == 1:
        offset = 221 * (int(demand[1]) - 1)
        output = (dep("OAusgang1", 10744),)
        relay = (dep("ORelais1", 10734),)
        feedback = (*output, dep("Ausgang_OVorlauf", 10773))
        if suffix == "Status_SollTemperatur":
            status = slot + "_Status"
            output_name = slot + "_OAusgang1"
            if (
                bx_plus_conditional_status_kind(definition) == "status"
                and bx_plus_demand_status_read(catalog, status, 10726 + offset)
                and exact_condition(
                    output_name, 10744 + offset, "preferences", "Boolean", slot
                )
            ):
                # Native composite mask is Aktiv (status 10) AND the
                # exact stored analogue-output enable bit (not activity mode).
                return preference(
                    10731,
                    (dep("Status", 10726, (10,), tuple(range(11))), *output),
                    menu="Status_" + slot,
                )
            return None
        boiler_min = (*relay, dep("OKesselschutzMin", 10783))
        boiler_max = (*relay, dep("OKesselschutzMax", 10787))
        boiler = (
            *relay,
            AnyDependencies(
                (
                    (dep("OKesselschutzMin", 10783),),
                    (dep("OKesselschutzMax", 10787),),
                )
            ),
        )
        protection = {
            "OKesselschutzMin": (10783, relay, slot + "_Relais1"),
            "KesselschutzMin_TMin": (10784, boiler_min, slot + "_Relais1"),
            "OKesselschutzMax": (10787, relay, slot + "_Relais1"),
            "KesselschutzMax_TMax": (10788, boiler_max, slot + "_Relais1"),
            "Kesselschutz_dTMinMax": (10791, boiler, slot + "_Relais1"),
            "Ausgang_Temperatur1": (10754, output, slot + "_Ausgang1"),
            "Ausgang_Spannung1": (10757, output, slot + "_Ausgang1"),
            "Ausgang_Temperatur2": (10758, output, slot + "_Ausgang1"),
            "Ausgang_Spannung2": (10761, output, slot + "_Ausgang1"),
            "Ausgang_ODauerSpannung": (10762, output, slot + "_Ausgang1"),
            "Ausgang_DauerSpannung": (
                10763,
                (*output, dep("Ausgang_ODauerSpannung", 10762)),
                slot + "_Ausgang1",
            ),
            "Ausgang_TMin": (10764, output, slot + "_Ausgang1"),
            "Ausgang_TMax": (10767, output, slot + "_Ausgang1"),
            "Handbetrieb": (10800, (), slot),
        }
        if suffix in protection:
            index, conditions, menu = protection[suffix]
            return preference(index, conditions, menu=menu)
        if suffix == "Kesselschutz_Sensor1_Nr":
            return reference(10795, boiler, menu=slot + "_Relais1")
        groups = {
            "ORelais1": (10734, ()),
            "OAusgang1": (10744, ()),
            "Ausgang_dTSollVorlauf": (10770, output),
            "Ausgang_OVorlauf": (10773, output),
            "Ausgang_Vorlauf_dTHysterese": (10778, feedback),
            "Ausgang_Vorlauf_dVKorrektur": (10781, feedback),
            "Ausgang_Vorlauf_dtIntervall": (10782, feedback),
            "OMindestlaufzeit": (10798, ()),
            "Mindestlaufzeit_tMin": (10799, (dep("OMindestlaufzeit", 10798),)),
        }
        if suffix in groups:
            index, conditions = groups[suffix]
            return preference(index, conditions)
    pump = re.fullmatch(r"Heizung_RelaisPumpe([12])", slot)
    if pump and type_value == 2:
        offset = 29 * (int(pump[1]) - 1)
        if suffix == "Handbetrieb":
            return preference(11192, menu=slot)
        for phase, index in (("Anlauf", 11178), ("Nachlauf", 11183)):
            if suffix == phase + "_Modus":
                return preference(index)
            if suffix == phase + "_T" + phase:
                return preference(
                    index + 1, (dep(phase + "_Modus", index, (1,), (0, 1, 2)),)
                )
            if suffix == phase + "_dt" + phase:
                return preference(
                    index + 4, (dep(phase + "_Modus", index, (2,), (0, 1, 2)),)
                )
    valve = re.fullmatch(r"Heizung_RelaisVentil([12])", slot)
    if valve and type_value == 3:
        offset = 21 * (int(valve[1]) - 1)
        if suffix == "Relais1_Nr":
            return reference(11234, ())
        if suffix == "Handbetrieb":
            return preference(11242, menu=slot)
    return None


def bx_plus_reference_conditions(slot, type_value, name, *, catalog=None):
    """Exact read-only role and property applicability, independent of editors."""
    if not isinstance(name, str) or not name.startswith(slot + "_"):
        return None
    # These are configured controller-wide references, not proof of
    # a running screed program or the computed pump menu-availability flag.
    global_references = {
        "Heizung_Estrichtrocknung": (
            "HeizkreisMaske",
            17216,
            "HeizkreisEstrichtrocknungMaske",
            "Heizung_Estrichtrocknung",
            (),
        ),
        "Anlage_WTUmwaelzpumpe_Relais": (
            "Nr",
            10614,
            "AktorNr",
            "Anlage_WTUmwaelzpumpe",
            (RangeDependency("Anlage_WTUmwaelzpumpe_Relais_Nr", 10614, 1, 100),),
        ),
    }
    if slot in global_references:
        suffix, index, native_type, menu, conditions = global_references[slot]
        definition = catalog.by_name.get(name) if catalog is not None else None
        if (
            name == slot + "_" + suffix
            and definition is not None
            and definition.index == index
            and name in catalog.exact_index_names
            and index not in catalog.sensitive_indices
            and definition.metadata.get("struct_ref") == slot
            and definition.metadata.get("rpt_storage") == "preferences"
            and native_type in definition.metadata.get("type_chain", ())
            and any(
                ref.get("menu") == menu
                for ref in definition.metadata.get("menu_refs", ())
            )
        ):
            return conditions
        return None
    solar = _solar_native_read_conditions(slot, type_value, name, catalog)
    if solar is not None:
        return solar
    heating = _heating_native_read_conditions(slot, type_value, name, catalog)
    if heating is not None:
        return heating
    suffix = name.removeprefix(slot + "_")
    meter = re.fullmatch(r"Wmz([1-7])", slot)
    if meter:
        offset = (int(meter[1]) - 1) * 133
        if type_value in (1, 2) and suffix == "Aktiviert_SensorSchalter_Nr":
            return (Dependency(slot + "_Aktiviert_Modus", 17263 + offset, (2,)),)
        # Native stored meter histories use the exact selected meter type,
        # independently of active operation, live telemetry and writer gates.
        # The current configured Type has already selected this role context.
        if catalog is not None and type_value in (1, 2):
            history = {
                1: {
                    **{
                        f"Wert{period}_Wh": 17279 + 4 * number
                        for number, period in enumerate(
                            (
                                "",
                                "Heute",
                                "Gestern",
                                "Woche",
                                "Vorwoche",
                                "Monat",
                                "Vormonat",
                                "Jahr",
                                "Vorjahr",
                            )
                        )
                    },
                    **{
                        f"Volumen{period}_L": 17315 + 3 * number
                        for number, period in enumerate(
                            (
                                "",
                                "Heute",
                                "Gestern",
                                "Woche",
                                "Vorwoche",
                                "Monat",
                                "Vormonat",
                                "Jahr",
                                "Vorjahr",
                            )
                        )
                    },
                },
                2: {
                    f"Impulszaehler_Zaehlerstand{period}": 17386 + number
                    for number, period in enumerate(
                        ("", "Heute", "Woche", "Monat", "Jahr")
                    )
                },
            }[type_value]
            definition = catalog.menu_preference_fields.get(name)
            if (
                suffix in history
                and definition is not None
                and definition.index == history[suffix] + offset
                and definition.metadata.get("rpt_storage") == "persistent"
                and any(
                    (
                        row.get("menu")
                        in ("Datenlogger_CSV_MX", "Datenlogger_CSV_BX_Plus")
                        and row.get("mask") == slot + "_Wmz_Vorhanden"
                        if type_value == 1
                        else row.get("menu") == "Status_" + slot + "_Impulszaehler"
                    )
                    for row in definition.metadata.get("menu_refs", ())
                )
            ):
                return ()
        if type_value == 1:
            if suffix in ("Sensor1_Nr", "Sensor2_Nr"):
                return ()
            if suffix == "Sensor3_Nr":
                return (
                    Dependency(slot + "_OVolumenstromSensor", 17270 + offset, (1,)),
                )
            flow = Dependency(slot + "_OVolumenstromSensor", 17270 + offset, (1,))
            if suffix == "Bezugsrelais1_Nr":
                return (
                    AnyDependencies(
                        (
                            (Dependency(flow.name, flow.index, (0,)),),
                            (
                                flow,
                                Dependency(
                                    slot + "_OBezugsrelais1", 17371 + offset, (1,)
                                ),
                            ),
                        )
                    ),
                )
            # Exact selected HQM preference menu; no dependency on editor
            # admission or configured function activation.
            properties = {
                "OVolumenstromSensor": (17270, ()),
                "OBezugsrelais1": (17371, (flow,)),
                "Durchfluss": (17347, (Dependency(flow.name, flow.index, (0,)),)),
                "FrostschutzArt": (17271, ()),
                "FrostschutzGehalt": (
                    17272,
                    (Dependency(slot + "_FrostschutzArt", 17271 + offset, (1, 2)),),
                ),
                "OAlternativAnzeige": (17273, ()),
                "AlternativAnzeigeEinheit": (
                    17274,
                    (Dependency(slot + "_OAlternativAnzeige", 17273 + offset, (1,)),),
                ),
                "AlternativAnzeigeFaktor": (
                    17275,
                    (Dependency(slot + "_OAlternativAnzeige", 17273 + offset, (1,)),),
                ),
            }
            if suffix in properties and catalog is not None:
                index, conditions = properties[suffix]
                definition = catalog.menu_preference_fields.get(name)
                if (
                    definition is not None
                    and definition.index == index + offset
                    and any(
                        row.get("menu") == slot
                        for row in definition.metadata.get("menu_refs", ())
                    )
                ):
                    return conditions
        elif type_value == 2 and suffix == "Impulszaehler_Sensor1_Nr":
            return ()
        return None
    # The existing topology inventory establishes installed collector/store
    # identities independently of a writable property.
    if re.fullmatch(r"Solar_(?:Kol[1-3]|Sp[1-5])", slot):
        if suffix == "Sensor1_Nr":
            return ()
        if slot.startswith("Solar_Sp") and suffix == "Aktiviert_SensorSchalter_Nr":
            offset = (int(slot[-1]) - 1) * 36
            return (Dependency(slot + "_Aktiviert_Modus", 3604 + offset, (2,)),)
        return None
    generic_solar = re.fullmatch(r"Solar_Wf([1-9]|1[0-6])", slot)
    if generic_solar and type_value in (6, 7):
        offset = (int(generic_solar[1]) - 1) * 120
        if suffix == "Aktiviert_SensorSchalter_Nr":
            return (Dependency(slot + "_Aktiviert_Modus", 4415 + offset, (2,)),)
        if suffix == "Relais1_Nr":
            return ()
    # Dedicated solar instances are selected by their exact native alias,
    # never by the generic registry slot number.
    dedicated = re.fullmatch(r"Solar_Wf([1-9][0-9]*)_([A-Za-z]+)", slot)
    if (
        dedicated
        and suffix == "Aktiviert_SensorSchalter_Nr"
        and catalog is not None
        and bx_plus_function_alias("solar_optional", dedicated[2], int(dedicated[1]))
        == slot
        and (activity := catalog.function_activity_field(slot)) is not None
        and (reference := catalog.function_reference_fields.get(slot, {}).get(name))
        is not None
        and reference[0] == "sensor_reference"
    ):
        return (Dependency(activity.name, activity.index, (2,)),)
    bypass = re.fullmatch(r"Solar_Wf([1-3])_Bypass", slot)
    exchanger = re.fullmatch(r"Solar_Wf([1-5])_ExtWT", slot)
    if bypass:
        if suffix in ("Sensor1_Nr", "Relais1_Nr"):
            return ()
        if suffix == "Aktiviert_SensorSchalter_Nr":
            return (
                Dependency(
                    slot + "_Aktiviert_Modus",
                    3888 + (int(bypass[1]) - 1) * 31,
                    (2,),
                ),
            )
    elif exchanger:
        if suffix in ("Sensor1_Nr", "Relais1_Nr"):
            return ()
        if suffix == "Sensor2_Nr":
            return (
                Dependency(
                    slot + "_OZieltemperatur",
                    4091 + (int(exchanger[1]) - 1) * 49,
                    (1,),
                ),
            )
    elif slot in ("Solar_Wf1_CsBypass", "Solar_Wf1_Zieltemperatur"):
        sensor, activity = (
            ("SensorEinstrahlung_Nr", 3981)
            if slot.endswith("_CsBypass")
            else ("Sensor1_Nr", 4335)
        )
        if suffix == sensor:
            return ()
        if suffix == "Aktiviert_SensorSchalter_Nr":
            return (Dependency(slot + "_Aktiviert_Modus", activity, (2,)),)
    if slot == "Solar_Wf1_DrainBack" and suffix == "Aktiviert_SensorSchalter_Nr":
        return (Dependency(slot + "_Aktiviert_Modus", 4384, (2,)),)
    tube = re.fullmatch(r"Solar_Wf([1-3])_Roehrenkollektor", slot)
    if tube and suffix == "Aktiviert_SensorSchalter_Nr":
        return (
            Dependency(
                slot + "_Aktiviert_Modus",
                3834 + (int(tube[1]) - 1) * 18,
                (2,),
            ),
        )
    circuit = re.fullmatch(r"Heizung_Heizkreis([1-7])", slot)
    if circuit and type_value == 1:
        offset = (int(circuit[1]) - 1) * 495
        system = slot + "_System"
        heating_mode = Dependency(system, 13697 + offset, (0, 2))
        cooling_mode = Dependency(system, 13697 + offset, (1, 2))
        if suffix == "Aktiviert_SensorSchalter_Nr":
            return (Dependency(slot + "_Aktiviert_Modus", 13689 + offset, (2,)),)
        if suffix == "Sensor1_Nr":
            return ()
        if suffix == "Sensor2_Nr":
            # Independent weather-led regulation, summer cutoff and
            # cooling curve/trigger can each require the same outdoor input.
            return (
                AnyDependencies(
                    (
                        (
                            heating_mode,
                            Dependency(slot + "_Heizsystem", 13978 + offset, (1, 3, 5)),
                        ),
                        (
                            heating_mode,
                            Dependency(slot + "_OHeizgrenze", 13739 + offset, (1,)),
                        ),
                        (
                            heating_mode,
                            Dependency(slot + "_OFrostschutz", 13722 + offset, (1,)),
                            Dependency(
                                slot + "_Frostschutz_Sensor",
                                13723 + offset,
                                (1,),
                                (0, 1),
                            ),
                        ),
                        (
                            cooling_mode,
                            Dependency(
                                slot + "_Kuehlung_Modus", 14066 + offset, (0, 2)
                            ),
                        ),
                        (
                            cooling_mode,
                            Dependency(
                                slot + "_Kuehlung_Kuehlsystem", 14075 + offset, (1,)
                            ),
                        ),
                    )
                ),
            )
        if suffix == "Kuehlung_ExtSchalter_Sensor1_Nr":
            return (
                cooling_mode,
                Dependency(slot + "_Kuehlung_Modus", 14066 + offset, (1, 2)),
            )
        if suffix == "Relais1_Nr":
            return (heating_mode,)
        if suffix in ("Relais2_Nr", "Relais3_Nr"):
            # A mixer is optional. Reuse the installed circuit's existing
            # distinct actor-pair contract, not a guess from a nonzero word.
            outputs = {
                slot + "_Relais1_Nr": 13764 + offset,
                slot + "_Relais2_Nr": 13772 + offset,
                slot + "_Relais3_Nr": 13780 + offset,
            }
            first, second, third = tuple(outputs)
            return (
                heating_mode,
                *(
                    RangeDependency(name, index, 1, 100)
                    for name, index in outputs.items()
                ),
                *(
                    PeerComparison(left, outputs[left], right, outputs[right], "ne")
                    for left, right in (
                        (first, second),
                        (first, third),
                        (second, third),
                    )
                ),
            )
        if suffix == "Kuehlung_Relais1_Nr":
            return (cooling_mode,)
        if suffix in ("Sensor4_Nr", "Sensor5_Nr"):
            return (
                heating_mode,
                Dependency(slot + "_ONachheizung", 13705 + offset, (1,)),
                Dependency(
                    slot + "_Nachheizung_Modus",
                    13706 + offset,
                    (0, 1) if suffix == "Sensor4_Nr" else (1,),
                ),
            )
        if suffix == "Nachheizung_Aktiviert_SensorSchalter_Nr":
            return (
                heating_mode,
                Dependency(slot + "_ONachheizung", 13705 + offset, (1,)),
                Dependency(slot + "_Nachheizung_Aktiviert_Modus", 13708 + offset, (2,)),
            )
        if suffix == "Relais6_Nr":
            return (
                heating_mode,
                Dependency(slot + "_ONachheizung", 13705 + offset, (1,)),
            )
        if suffix == "Energiesparbetrieb_Sensor1_Nr":
            return (
                heating_mode,
                Dependency(slot + "_OEnergiesparbetrieb", 14158 + offset, (1,)),
            )
        if suffix in ("Fernzugriff_SensorBAS_Nr", "Fernzugriff_SensorFV_Nr"):
            return (
                Dependency(slot + "_OFernzugriff", 14044 + offset, (1,)),
                Dependency(
                    slot + "_Fernzugriff_Modus",
                    14045 + offset,
                    (0,) if suffix == "Fernzugriff_SensorBAS_Nr" else (1,),
                ),
            )
        # Exact room relationships are owned by the reviewed read contract above.
        return None
    pump = re.fullmatch(r"Heizung_RelaisPumpe([12])", slot)
    if pump and type_value == 2:
        offset = (int(pump[1]) - 1) * 29
        if suffix == "Relais1_Nr":
            return ()
        if suffix == "AnlaufNachlauf_Sensor1_Nr":
            return (
                AnyDependencies(
                    (
                        (Dependency(slot + "_Anlauf_Modus", 11178 + offset, (1,)),),
                        (Dependency(slot + "_Nachlauf_Modus", 11183 + offset, (1,)),),
                    )
                ),
            )
    demand = re.fullmatch(r"Heizung_RelaisAnforderung([12])", slot)
    if demand and type_value == 1:
        offset = (int(demand[1]) - 1) * 221
        if suffix in ("Relais1_Nr", "ARelais1_Nr"):
            return (Dependency(slot + "_ORelais1", 10734 + offset, (1,)),)
        if suffix in ("Ausgang1_Nr", "AAusgang1_Nr"):
            return (Dependency(slot + "_OAusgang1", 10744 + offset, (1,)),)
        if suffix == "Ausgang_Vorlauf_Sensor1_Nr":
            return (
                Dependency(slot + "_OAusgang1", 10744 + offset, (1,)),
                Dependency(slot + "_Ausgang_OVorlauf", 10773 + offset, (1,)),
            )
    heating = re.fullmatch(r"Heizung_Wf([1-9]|1[0-6])", slot)
    if heating:
        offset = (int(heating[1]) - 1) * 151
        if type_value in (2, 3, 4) and suffix == "Aktiviert_SensorSchalter_Nr":
            return (Dependency(slot + "_Aktiviert_Modus", 11273 + offset, (2,)),)
        if type_value == 2:
            if suffix in ("Sensor1_Nr", "NhRelais1_Nr"):
                return ()
            if suffix == "Sensor2_Nr":
                return (
                    Dependency(slot + "_ThBwErwaermung_Modus", 11378 + offset, (1,)),
                )
            if suffix == "Relais2_Nr":
                return (
                    Dependency(
                        slot + "_ThBwErwaermung_OLadepumpe", 11375 + offset, (1,)
                    ),
                )
            if suffix == "SensorBetriebsartenschalter1_Nr":
                return (
                    Dependency(
                        slot + "_OBetriebsartenschalterAus", 11287 + offset, (1,)
                    ),
                )
            if suffix == "SensorSchalter1_Nr":
                return (
                    Dependency(
                        slot + "_ThBwErwaermung_OManuelleAufheizung",
                        11387 + offset,
                        (1,),
                    ),
                )
        elif type_value == 3:
            if suffix in ("Sensor1_Nr", "SensorDurchfluss1_Nr", "Relais1_Nr"):
                return ()
            if suffix in ("Sensor2_Nr", "Sensor3_Nr"):
                return (
                    Dependency(
                        slot + "_BwVorerwaermung_ODifferenz", 11398 + offset, (1,)
                    ),
                )
            if suffix == "Relais2_Nr":
                return (
                    Dependency(slot + "_BwVorerwaermung_OVentil", 11388 + offset, (1,)),
                )
        elif type_value == 4:
            if suffix == "Relais1_Nr":
                return ()
            # Exact RPT variant contract, also used by native activity and timer.
            modes = {"Sensor1_Nr": (0, 2), "SensorSchalter1_Nr": (3, 4)}
            if suffix in modes:
                return (
                    Dependency(
                        slot + "_Zirkulation_Variante", 11405 + offset, modes[suffix]
                    ),
                )
        return None
    match = re.fullmatch(r"Anlage_Wf([1-9]|1[0-6])", slot)
    if not match:
        return None
    offset = (int(match[1]) - 1) * 251
    properties = _arrangement_read_property_conditions(
        slot, type_value, name, offset, catalog
    )
    if properties is not None:
        return properties
    if suffix == "Aktiviert_SensorSchalter_Nr":
        return (Dependency(slot + "_Aktiviert_Modus", 6566 + offset, (2,)),)
    if type_value in (1, 2, 3, 4, 5, 6, 8, 9, 10, 11) and suffix == "Relais1_Nr":
        # These installed native functions require a primary actor in the
        # existing activity/setting contracts, independently of editable
        # properties and whether physical output proof has arrived.
        return ()
    if type_value in (2, 11) and suffix == "Relais2_Nr":
        return ()
    if type_value == 6 and suffix in ("Relais2_Nr", "Relais3_Nr", "Sensor4_Nr"):
        # The original menu groups both mixer actors and the fourth sensor
        # below OMischer, separately from target-temperature Sensor3.
        return (Dependency(slot + "_Feststoffkessel_OMischer", 6685 + offset, (1,)),)
    if type_value in (3, 5, 9) and suffix == "SchaltuhrNr":
        return (Dependency(slot + "_OSchaltuhr", 6574 + offset, (1,)),)
    if type_value == 11 and suffix == "RLBeimischung_HeizkreisInternMaske":
        definition = catalog.by_name.get(name) if catalog is not None else None
        if (
            definition is not None
            and definition.index == 6783 + offset
            and name in catalog.exact_index_names
            and "HeizkreisMaske" in definition.metadata.get("type_chain", ())
        ):
            return (
                Dependency(
                    slot + "_RLBeimischung_OHeizkreisIntern", 6782 + offset, (1,)
                ),
            )
    if type_value in (1, 12) and suffix == "Bezugsrelais1_Nr":
        return ()
    if type_value == 12 and suffix == "Volumenstromueberwachung_Sensor1_Nr":
        return ()
    if type_value == 9:
        prefix = slot + "_Funktionsblock_"
        if re.fullmatch(r"Funktionsblock_Bezugsrelais[1-5]_Nr", suffix):
            return (Dependency(prefix + "OBezugsrelais", 6735 + offset, (1,)),)
        flags = {
            "Sensor1_Nr": ("OThermostat1", 6705),
            "Sensor2_Nr": ("OThermostat2", 6706),
            "Sensor3_Nr": ("ODifferenz", 6704),
            "Sensor4_Nr": ("ODifferenz", 6704),
            "SensorVolumenstrom1_Nr": ("OVolumenstrom", 6747),
        }
        if suffix in flags:
            flag, index = flags[suffix]
            return (Dependency(prefix + flag, index + offset, (1,)),)
    elif type_value in (3, 5, 6, 8, 11):
        if suffix in ("Sensor1_Nr", "Sensor2_Nr"):
            return ()
        if suffix == "Sensor3_Nr":
            if type_value == 6:
                return (
                    Dependency(
                        slot + "_Feststoffkessel_OZieltemperatur", 6681 + offset, (1,)
                    ),
                )
            if type_value == 8:
                return (
                    Dependency(
                        slot + "_Ruecklaufanhebung_OSommerAus", 6694 + offset, (1,)
                    ),
                )
            if type_value == 11:
                return ()
    elif type_value == 2 and suffix == "Sensor1_Nr":
        return ()
    return None


def bx_plus_consumed_output_reference(slot, function, name, definition):
    """Output consumers do not own an actor or a physical command."""
    if definition is None:
        return False
    chain = definition.metadata.get("type_chain", ())
    meter = re.fullmatch(r"Wmz([1-7])", slot)
    if meter and function.get("family") == "heat_meter":
        return (
            function.get("type_value") == 1
            and name == slot + "_Bezugsrelais1_Nr"
            and definition.index == 17373 + (int(meter[1]) - 1) * 133
            and "RelaisAllNr" in chain
        )
    solar = re.fullmatch(r"Solar_Wf([1-9]|1[0-6])", slot)
    if solar and function.get("family") == "solar_optional":
        role = {
            11: ("Bezugsaktor1_Nr", 4457, "RelaisOderAusgangAlleNr", "Zwillingspumpe"),
            13: ("Bezugsrelais1_Nr", 4452, "RelaisAllNr", "Volumenstromueberwachung"),
        }.get(function.get("type_value"))
        if role:
            field, index, native_type, menu = role
            return (
                name == slot + "_" + field
                and definition.index == index + 120 * (int(solar[1]) - 1)
                and native_type in chain
                and any(
                    row.get("menu") == slot + "_" + menu
                    for row in definition.metadata.get("menu_refs", ())
                )
            )
    arrangement = re.fullmatch(r"Anlage_Wf([1-9]|1[0-6])", slot)
    return bool(
        arrangement
        and function.get("family") == "arrangement"
        and function.get("type_value") == 12
        and name == slot + "_Bezugsrelais1_Nr"
        and definition.index == 6616 + (int(arrangement[1]) - 1) * 251
        and "RelaisOderAusgangAlleNr" in chain
        and any(
            row.get("menu") == slot + "_Volumenstromueberwachung"
            for row in definition.metadata.get("menu_refs", ())
        )
    )


def bx_plus_function_property_name(name):
    """Short native property names; the exact slot remains the identity."""
    match = re.fullmatch(r"Anlage_Wf(?:[1-9]|1[0-6])_(.+)", name or "")
    if match is None:
        return {}
    suffix = match[1]
    thermostat = re.fullmatch(
        r"Funktionsblock_(OThermostat([12])|TTh([12])(Ein|Aus))", suffix
    )
    placeholders = {}
    if thermostat:
        number = thermostat[2] or thermostat[3]
        placeholders = {"thermostat": "A" if number == "1" else "B"}
        if thermostat[2]:
            kind, key, label = (
                "switch",
                "function_thermostat_enabled",
                "Thermostat {thermostat} enabled",
            )
        elif thermostat[4] == "Ein":
            kind, key, label = (
                "number",
                "function_thermostat_on",
                "Thermostat {thermostat} switch-on temperature",
            )
        else:
            kind, key, label = (
                "number",
                "function_thermostat_off",
                "Thermostat {thermostat} switch-off temperature",
            )
    else:
        property_name = {
            "Aktiviert_Modus": ("select", "function_activity", "Activity"),
            "Funktionsblock_ODifferenz": (
                "switch",
                "function_differential_enabled",
                "Differential enabled",
            ),
            "Funktionsblock_dTEin": (
                "number",
                "function_differential_on",
                "Switch-on differential",
            ),
            "Funktionsblock_dTAus": (
                "number",
                "function_differential_off",
                "Switch-off differential",
            ),
            "Funktionsblock_dTSoll": (
                "number",
                "function_differential_target",
                "Target differential",
            ),
            "Funktionsblock_Anstieg": ("number", "function_rise", "Rise"),
            "Funktionsblock_OVolumenstrom": (
                "switch",
                "function_flow_enabled",
                "Flow condition enabled",
            ),
            "Funktionsblock_OBezugsrelais": (
                "switch",
                "function_reference_enabled",
                "Reference logic enabled",
            ),
            "Funktionsblock_Bezugsrelais_Modus": (
                "select",
                "function_reference_mode",
                "Reference logic",
            ),
            "Funktionsblock_OMindestausschaltzeit": (
                "switch",
                "function_restart_enabled",
                "Restart delay enabled",
            ),
            "Funktionsblock_dtMindestausschaltzeit": (
                "number",
                "function_restart_delay",
                "Restart delay",
            ),
            "Parallelrelais_ONachlauf": (
                "switch",
                "function_overrun_enabled",
                "Overrun enabled",
            ),
            "Parallelrelais_dtNachlauf": (
                "number",
                "function_overrun",
                "Overrun",
            ),
            "Parallelrelais_OVerzoegerung": (
                "switch",
                "function_delay_enabled",
                "Delay enabled",
            ),
            "Parallelrelais_dtVerzoegerung": ("number", "function_delay", "Delay"),
        }.get(suffix)
        if property_name is None:
            return {}
        kind, key, label = property_name
    return {
        "translation_kind": kind,
        "translation_key": key,
        "translation_placeholders": placeholders,
        "label": label.format(**placeholders),
    }


def bx_plus_function_presentation(slot, function, name):
    """Native RPT groups for verified roles, never runtime predicate truth."""
    if function is None:
        role = {
            "Solar_VorlaufSensor_Nr": "function_solar_flow_sensor",
            "Solar_RuecklaufSensor_Nr": "function_solar_return_sensor",
            "Solar_Urlaubsfunktion_Ueberwaermeabfuhr_Relais1_Nr": "function_holiday_excess_output",
            "Solar_Urlaubsfunktion_Ueberwaermeabfuhr_Sensor1_Nr": "function_holiday_excess_sensor",
            "Solar_Funktionskontrolle_SpeicherMaximal_SpeicherMaske": "function_maximum_store_selection",
            "Heizung_Estrichtrocknung_HeizkreisMaske": "function_screed_circuits",
            "Anlage_WTUmwaelzpumpe_Relais_Nr": "function_heat_exchanger_pump",
        }.get(name)
        return {"function_role": role} if role else {}
    if (
        not isinstance(slot, str)
        or not isinstance(name, str)
        or function.get("status") != "configured"
        or function.get("identity_conflict")
    ):
        return {}
    root = next(
        (
            root
            for root in (function.get("native_alias"), slot)
            if root and name.startswith(root + "_")
        ),
        None,
    )
    if root is None:
        return {}
    suffix = name.removeprefix(root + "_")
    kind = function.get("type")
    group = role = None
    if suffix in ("Aktiviert_Modus", "Aktiviert_SensorSchalter_Nr"):
        group = "function_activation"
        if suffix.endswith("_Nr"):
            role = "function_external_switch"
    elif function.get("family") == "arrangement":
        prefix = kind + "_" if kind else ""
        property_name = suffix.removeprefix(prefix) if prefix else suffix
        if kind == "Funktionsblock":
            for number in (1, 2):
                if suffix == f"Sensor{number}_Nr" or (
                    suffix.startswith(prefix)
                    and property_name
                    in (
                        f"OThermostat{number}",
                        f"TTh{number}Ein",
                        f"TTh{number}Aus",
                    )
                ):
                    group = (
                        "function_thermostat_a"
                        if number == 1
                        else "function_thermostat_b"
                    )
                    if suffix == f"Sensor{number}_Nr":
                        role = "function_thermostat_sensor"
            if suffix in ("Sensor3_Nr", "Sensor4_Nr"):
                group = "function_differential"
                role = (
                    "function_differential_source"
                    if suffix == "Sensor3_Nr"
                    else "function_differential_sink"
                )
            elif suffix == "Relais1_Nr":
                role = "function_assigned_output"
            elif suffix.startswith(prefix) and property_name in (
                "ODifferenz",
                "dTEin",
                "dTAus",
                "dTSoll",
                "Anstieg",
            ):
                group = "function_differential"
            elif suffix == "SensorVolumenstrom1_Nr" or (
                suffix.startswith(prefix)
                and property_name
                in ("OVolumenstrom", "VolumenstromEin", "VolumenstromAus")
            ):
                group = "function_flow"
                if suffix == "SensorVolumenstrom1_Nr":
                    role = "function_flow"
            elif suffix.startswith(prefix) and (
                property_name in ("OBezugsrelais", "Bezugsrelais_Modus")
                or re.fullmatch(r"Bezugsrelais[1-5]_Nr", property_name)
            ):
                group = "function_reference_logic"
                if property_name.endswith("_Nr"):
                    role = "function_reference_relay"
            elif suffix.startswith(prefix) and property_name in (
                "OMindestausschaltzeit",
                "dtMindestausschaltzeit",
            ):
                group = "function_timing"
        elif kind == "Parallelrelais":
            if suffix == "Relais1_Nr":
                role = "function_assigned_output"
            elif suffix == "Bezugsrelais1_Nr" or (
                suffix.startswith(prefix)
                and property_name
                in ("ONachlauf", "dtNachlauf", "OVerzoegerung", "dtVerzoegerung")
            ):
                group = "function_reference_logic"
                if suffix == "Bezugsrelais1_Nr":
                    role = "function_reference_relay"
        elif kind in ("Fehlerrelais", "Strahlungsschalter"):
            if suffix == "Relais1_Nr":
                role = "function_assigned_output"
        elif kind == "Volumenstromueberwachung":
            if suffix == "Volumenstromueberwachung_Sensor1_Nr":
                group, role = "function_flow", "function_flow"
            elif suffix == "Bezugsrelais1_Nr":
                group, role = "function_reference_logic", "function_reference_relay"
            elif property_name == "Ueberwachungszeit":
                group = "function_timing"
        elif kind == "Mischer":
            if suffix in ("Relais1_Nr", "Relais2_Nr"):
                group, role = "function_mixer", "function_assigned_output"
            elif suffix == "Sensor1_Nr":
                group, role = "function_target", "function_target_sensor"
            elif suffix.startswith(prefix) and property_name == "TZiel":
                group = "function_target"
            elif suffix.startswith(prefix):
                group = "function_mixer"
        elif kind == "Boilerladung":
            if suffix == "Relais1_Nr":
                role = "function_pump"
            elif suffix in ("Sensor1_Nr", "Sensor2_Nr"):
                group = "function_thermostat_1"
                role = f"function_sensor_{suffix[6]}"
            elif suffix.startswith(prefix) and property_name in (
                "TBoilerEin",
                "TBoilerAus",
            ):
                group = "function_thermostat_1"
        elif kind in ("Ruecklaufanhebung", "RLBeimischung"):
            if kind == "RLBeimischung" and suffix in ("Relais1_Nr", "Relais2_Nr"):
                group, role = "function_mixer", "function_assigned_output"
            elif kind == "Ruecklaufanhebung" and suffix == "Relais1_Nr":
                role = "function_assigned_output"
            elif suffix in ("Sensor1_Nr", "Sensor2_Nr"):
                group, role = "function_differential", f"function_sensor_{suffix[6]}"
            elif suffix == "Sensor3_Nr":
                group, role = "function_target", "function_sensor_3"
            elif suffix.startswith(prefix):
                if property_name in (
                    "OSommerAus",
                    "TSommerAus",
                    "TMax_Kesselruecklauf",
                ):
                    group = "function_target"
                elif property_name.startswith(("Mischer", "Justier", "OHeizkreis")):
                    group = "function_mixer"
                elif property_name in ("dTEin", "dTAus", "dTSoll"):
                    group = "function_differential"
        elif kind in ("Feststoffkessel", "Waermeaustausch"):
            if suffix in ("Sensor1_Nr", "Sensor2_Nr"):
                group = "function_differential"
                role = (
                    "function_heat_source"
                    if suffix == "Sensor1_Nr"
                    else "function_heat_sink"
                )
            elif suffix == "Relais1_Nr":
                role = "function_pump"
            elif suffix.startswith(prefix) and property_name in (
                "dTEin",
                "dTAus",
                "dTSoll",
                "TMin",
                "TMax",
                "Anstieg",
                "HMinMax",
            ):
                group = "function_differential"
            elif kind == "Feststoffkessel":
                if suffix in ("Relais2_Nr", "Relais3_Nr"):
                    group, role = "function_mixer", "function_assigned_output"
                elif suffix == "Sensor3_Nr":
                    group, role = "function_target", "function_target_sensor"
                elif suffix == "Sensor4_Nr":
                    group, role = "function_mixer", "function_sensor_4"
                elif suffix.startswith(prefix) and property_name in (
                    "OZieltemperatur",
                    "Zieltemperatur_TZiel",
                ):
                    group = "function_target"
                elif suffix.startswith(prefix) and (
                    property_name == "OMischer" or property_name.startswith("Mischer_")
                ):
                    group = "function_mixer"
    elif function.get("family") == "heating_circuit":
        if suffix == "Relais1_Nr":
            role = "function_pump"
        elif suffix in ("Relais2_Nr", "Relais3_Nr"):
            group, role = "function_mixer", "function_assigned_output"
        elif suffix == "Relais6_Nr":
            group, role = "function_differential", "function_assigned_output"
        elif suffix == "MischerIntervall":
            group = "function_mixer"
        elif suffix == "Sensor1_Nr":
            group, role = "function_target", "function_sensor_1"
        elif suffix == "Sensor2_Nr":
            group, role = "function_conditions", "function_sensor_2"
        elif suffix in (
            "Heizkurve",
            "Heizsystem",
            "OHeizgrenze",
            "Heizgrenze",
            "TSommerTag",
            "TSommerNacht",
        ):
            group = "function_conditions"
        elif suffix in ("TVorlaufMin", "TVorlaufMax", "TVorlaufVorgabe"):
            group = "function_target"
        elif room := re.fullmatch(r"Raumthermostat([1-5])_(.+)", suffix):
            number, prop = room.groups()
            if prop in ("Sensor1_Nr", "SensorSchalter1_Nr"):
                group = f"function_thermostat_{number}"
                role = (
                    "function_sensor_1"
                    if prop == "Sensor1_Nr"
                    else "function_thermostat_switch"
                )
            elif prop == "Relais1_Nr":
                group, role = (
                    f"function_thermostat_{number}",
                    "function_assigned_output",
                )
            elif prop in ("Option", "Aktiviert", "Typ", "OSchaltuhr") or re.fullmatch(
                r"(?:TRaum|dTRaum|dTAbsenkung)(?:_[CFKR])?", prop
            ):
                group = f"function_thermostat_{number}"
        elif suffix.startswith("Fernzugriff_") or suffix == "OFernzugriff":
            if suffix == "Fernzugriff_SensorBAS_Nr":
                group, role = "function_conditions", "function_sensor_1"
            elif suffix == "Fernzugriff_SensorFV_Nr":
                group, role = "function_conditions", "function_target_sensor"
            elif not suffix.endswith("_Nr"):
                group = "function_conditions"
        elif suffix.startswith("Kuehlung_"):
            if suffix == "Kuehlung_Taupunkt_SensorSchalter1_Nr":
                group, role = "function_conditions", "function_external_switch"
            elif suffix == "Kuehlung_Taupunkt_SensorLuftfeuchtigkeit1_Nr":
                group, role = "function_conditions", "function_sensor_1"
            elif suffix in (
                "Kuehlung_Taupunkt_Relais1_Nr",
                "Kuehlung_Taupunkt_NotAus_Relais1_Nr",
            ):
                group, role = "function_conditions", "function_assigned_output"
            elif suffix == "Kuehlung_ExtSchalter_Sensor1_Nr":
                group, role = "function_conditions", "function_external_switch"
            elif suffix == "Kuehlung_Relais1_Nr":
                group, role = "function_conditions", "function_assigned_output"
            elif not suffix.endswith("_Nr"):
                group = "function_conditions"
        elif suffix == "Relais5_Nr":
            group, role = "function_differential", "function_pump"
        elif suffix == "Ueberwaermeabfuhr_Sensor1_Nr":
            group, role = "function_conditions", "function_sensor_1"
        elif suffix in ("Sensor4_Nr", "Sensor5_Nr"):
            group = "function_differential"
            role = (
                "function_sensor_1" if suffix == "Sensor4_Nr" else "function_sensor_2"
            )
        elif suffix == "Nachheizung_Aktiviert_SensorSchalter_Nr":
            group, role = "function_differential", "function_external_switch"
        elif suffix.startswith("Nachheizung_") and not suffix.endswith("_Nr"):
            group = "function_differential"
        elif suffix == "Energiesparbetrieb_Sensor1_Nr":
            group, role = "function_timing", "function_target_sensor"
        elif suffix == "OEnergiesparbetrieb" or suffix.startswith(
            "Energiesparbetrieb_"
        ):
            group = "function_timing"
    elif function.get("family") == "heating_shared":
        if kind == "heating_pump" and suffix == "Relais1_Nr":
            role = "function_pump"
        elif kind == "heating_demand" and suffix in ("ARelais1_Nr", "AAusgang1_Nr"):
            role = "function_assigned_output"
        elif suffix in ("AnlaufNachlauf_Sensor1_Nr", "Ausgang_Vorlauf_Sensor1_Nr"):
            group, role = "function_target", "function_sensor_1"
        elif suffix.startswith(("Anlauf_", "Nachlauf_", "Ausgang_Vorlauf_")):
            group = "function_target"
    elif function.get("family") == "heating_optional":
        prefix = kind + "_" if kind else ""
        property_name = suffix.removeprefix(prefix) if prefix else suffix
        if kind == "ThDesinfektion":
            if suffix == "NhRelais1_Nr":
                role = "function_assigned_output"
            elif suffix == "Relais2_Nr":
                role = "function_pump"
            elif suffix == "Sensor1_Nr":
                group, role = "function_thermostat_1", "function_sensor_1"
            elif suffix == "SensorBetriebsartenschalter1_Nr":
                group, role = "function_conditions", "function_operating_switch"
            elif property_name in ("TUeberwachung", "dTEin", "dTAus"):
                group = "function_thermostat_1"
            elif property_name in (
                "dtUeberwachung",
                "dtDauer",
                "OAbbruch",
                "dtAbbruch",
                "OStartzeit",
                "tStartzeit",
            ):
                group = "function_timing"
        elif kind == "ThBwErwaermung":
            if suffix == "NhRelais1_Nr":
                role = "function_assigned_output"
            elif suffix == "Relais2_Nr":
                role = "function_pump"
            elif suffix in ("Sensor1_Nr", "Sensor2_Nr"):
                group, role = "function_thermostat_1", f"function_sensor_{suffix[6]}"
            elif suffix == "SensorBetriebsartenschalter1_Nr":
                group, role = "function_conditions", "function_operating_switch"
            elif suffix == "SensorSchalter1_Nr":
                group, role = "function_conditions", "function_manual_heat_input"
            elif suffix in (
                "OBetriebsartenschalterAus",
                prefix + "OManuelleAufheizung",
            ):
                group = "function_conditions"
            elif suffix.startswith(prefix) and property_name in (
                "Modus",
                "TEin",
                "TAus",
            ):
                group = "function_thermostat_1"
        elif kind == "BwVorerwaermung":
            if suffix == "Relais1_Nr":
                role = "function_pump"
            elif suffix == "Relais2_Nr":
                role = "function_assigned_output"
            elif suffix in ("Sensor2_Nr", "Sensor3_Nr"):
                group, role = "function_differential", f"function_sensor_{suffix[6]}"
            elif suffix.startswith(prefix) and property_name in (
                "ODifferenz",
                "dTEin",
                "dTAus",
            ):
                group = "function_differential"
            elif suffix == "SensorDurchfluss1_Nr":
                group, role = "function_flow", "function_flow"
            elif suffix == "Sensor1_Nr":
                group, role = "function_target", "function_sensor_1"
            elif suffix.startswith(prefix) and property_name in ("TMax", "dTMax"):
                group = "function_target"
        elif kind == "Zirkulation":
            if suffix == "Relais1_Nr":
                role = "function_pump"
            elif suffix == "Sensor1_Nr":
                group, role = "function_thermostat_1", "function_sensor_1"
            elif suffix.startswith(prefix) and property_name in ("TEin", "TAus"):
                group = "function_thermostat_1"
            elif suffix == "SensorSchalter1_Nr":
                group, role = "function_timing", "function_external_switch"
            elif suffix.startswith(prefix) and property_name in (
                "dtLaufzeit",
                "dtPausenzeit",
                "dtVerzoegerung",
            ):
                group = "function_timing"
    elif function.get("family") == "solar_collector":
        if suffix == "Sensor1_Nr":
            group, role = "function_conditions", "function_sensor_1"
        elif suffix in ("Omin", "Tmin"):
            group = "function_conditions"
    elif function.get("family") == "solar_store":
        if suffix == "Sensor1_Nr":
            group, role = "function_target", "function_sensor_1"
        elif suffix in ("Tsoll", "Tmax", "Hmax"):
            group = "function_target"
        elif suffix in ("dTein", "dTaus", "dTsoll", "Anstieg"):
            group = "function_differential"
        elif suffix in ("tMin", "MinDrehzahl"):
            group = "function_timing"
    elif (
        function.get("family") == "solar_optional"
        and kind in ("NhUnterdrueckung", "Parallelrelais")
        and suffix == "Relais1_Nr"
    ):
        role = "function_assigned_output"
    elif function.get("family") == "solar_optional" and kind in (
        "Zwillingspumpe",
        "Ueberwaerme",
        "Volumenstromueberwachung",
        "Druckueberwachung",
    ):
        if suffix == "Relais1_Nr":
            role = "function_assigned_output"
        elif suffix in ("Bezugsaktor1_Nr", "Bezugsrelais1_Nr"):
            group, role = "function_reference_logic", "function_reference_relay"
        elif suffix.endswith("Volumenstromueberwachung_Sensor1_Nr"):
            group, role = "function_flow", "function_flow"
        elif suffix == "Druckueberwachung_Sensor1_Nr":
            group, role = "function_conditions", "function_sensor_1"
    elif function.get("family") == "solar_optional" and root == function.get(
        "native_alias"
    ):
        if kind in ("Bypass", "ExtWT"):
            if suffix == "Relais1_Nr":
                role = (
                    "function_pump" if kind == "ExtWT" else "function_assigned_output"
                )
            elif suffix == "Sensor1_Nr":
                group, role = "function_differential", "function_sensor_1"
            elif suffix in ("dTein", "dTaus"):
                group = "function_differential"
            elif kind == "ExtWT" and suffix == "Sensor2_Nr":
                group, role = "function_target", "function_sensor_2"
            elif kind == "ExtWT" and suffix in (
                "OZieltemperatur",
                "ZieltemperaturSekundaer",
                "dTAnstieg",
            ):
                group = "function_target"
        elif kind == "CsBypass":
            if suffix == "SensorEinstrahlung_Nr":
                group, role = "function_conditions", "function_sensor_1"
            elif suffix == "Einstrahlung":
                group = "function_conditions"
            elif suffix == "Verzoegerung":
                group = "function_timing"
        elif kind == "Zieltemperatur":
            if suffix == "Sensor1_Nr":
                group, role = "function_target", "function_sensor_1"
            elif suffix in ("Zieltemperatur", "Anstieg"):
                group = "function_target"
        elif root == "Solar_Wf1_DrainBack":
            if suffix == "Relais1_Nr":
                role = "function_pump"
            elif suffix in (
                "Befuellzeit",
                "Erholungszeit",
                "Initialisierungszeit",
                "ODrainImpuls",
                "DrainImpuls_Verzoegerung",
                "DrainImpuls_Dauer",
            ):
                group = "function_timing"
    elif function.get("family") == "heat_meter":
        if suffix in ("OVolumenstromSensor", "Durchfluss"):
            group = "function_meter_inputs"
        elif suffix in (
            "FrostschutzArt",
            "FrostschutzGehalt",
            "OAlternativAnzeige",
            "AlternativAnzeigeEinheit",
            "AlternativAnzeigeFaktor",
        ):
            group = "function_conditions"
        elif sensor := re.fullmatch(r"Sensor([1-3])_Nr", suffix):
            group, role = "function_meter_inputs", f"function_sensor_{sensor[1]}"
        elif suffix == "Impulszaehler_Sensor1_Nr":
            group, role = "function_meter_inputs", "function_sensor_1"
        elif re.fullmatch(r"O?Bezugsrelais1(?:_Nr)?", suffix):
            group = "function_reference_logic"
            if suffix == "Bezugsrelais1_Nr":
                role = "function_reference_relay"
    # Other supported native functions keep their exact type-specific
    # condition fields together. Do not invent a more specific sensor role.
    if group is None:
        sensor = re.fullmatch(r"Sensor([1-4])_Nr", suffix)
        if sensor:
            group, role = "function_conditions", f"function_sensor_{sensor[1]}"
        elif not suffix.endswith("_Nr") and (
            (kind and suffix.startswith(kind + "_"))
            or root == function.get("native_alias")
        ):
            group = "function_conditions"
    return (
        {
            **({"function_group": group} if group else {}),
            **({"function_role": role} if role else {}),
            **bx_plus_function_property_name(name),
            **(
                {"label": label}
                if function.get("family") == "heat_meter"
                and (
                    label := {
                        "OVolumenstromSensor": "meter_measured_flow",
                        "Durchfluss": "meter_fixed_flow",
                        "FrostschutzArt": "meter_medium",
                        "FrostschutzGehalt": "meter_concentration",
                        "OAlternativAnzeige": "meter_alternative_display",
                        "AlternativAnzeigeEinheit": "meter_display_unit",
                        "AlternativAnzeigeFaktor": "meter_display_factor",
                        "OBezugsrelais1": "meter_reference_enabled",
                    }.get(suffix)
                )
                else {}
            ),
        }
        if group or role
        else {}
    )


def bx_plus_function_alias(family, kind, number):
    """Dedicated solar instance identity, separate from its registry position."""
    # The native Type enum calls this Drainback; its dedicated XML
    # structure uses DrainBack. Preserve the observed type and map only
    # the storage identity here, for discovery, projection and invalidation.
    if kind == "Drainback":
        kind = "DrainBack"
    limits = {
        "Roehrenkollektor": 3,
        "Bypass": 3,
        "CsBypass": 1,
        "Zieltemperatur": 1,
        "Frostschutz": 3,
        "ExtWT": 5,
        "Bereitschaft": 1,
        "DrainBack": 1,
    }
    if (
        family == "solar_optional"
        and type(number) is int
        and 1 <= number <= limits.get(kind, 0)
    ):
        return f"Solar_Wf{number}_{kind}"
    return None


def bx_plus_additional_function_inventory(catalog, observed):
    """Native topology, shared heating and weekly slots, independent of editors."""

    def exact(name, index):
        definition = catalog.by_name.get(name)
        return (
            definition
            if definition is not None
            and definition.index == index
            and name in catalog.exact_index_names
            and index not in catalog.sensitive_indices
            else None
        )

    def read(name, index):
        definition = exact(name, index)
        return observed(definition) if definition is not None else None

    result = {}
    system = read("Solar_SystemId", 3416)
    # The native topology table also contains ID 1 (no topology).
    # It is valid read-only evidence, never an operational write contract.
    if type(system) is not int or (system != 1 and system not in BX_PLUS_SOLAR_SYSTEMS):
        system = None
    for family, kind, count, base, stride in (
        ("Solar_Kol", "collector", 3, 3536, 14),
        ("Solar_Sp", "store", 5, 3576, 36),
    ):
        for slot in range(1, count + 1):
            root = f"{family}{slot}"
            sensor = root + "_Sensor1_Nr"
            index = base + stride * (slot - 1)
            if exact(sensor, index) is None:
                continue
            reference = read(sensor, index)
            installed = (
                None
                if system is None
                else slot <= (system // (10000 if kind == "collector" else 100)) % 100
            )
            mode = (
                read(root + "_Aktiviert_Modus", 3604 + stride * (slot - 1))
                if kind == "store"
                else None
            )
            result[root] = {
                "slot": slot,
                "family": "solar_" + kind,
                "type": kind,
                "status": (
                    "unknown"
                    if installed is None
                    else "configured"
                    if installed
                    else "unused"
                ),
                "number": slot if installed else None,
                # Collectors are allocated by the observed solar topology.
                # Unlike stores, they have no independent activation mode.
                "activity_applicable": kind == "store",
                "activity_mode": (
                    {0: "disabled", 1: "enabled", 2: "switch_controlled"}.get(mode)
                    if installed
                    else None
                ),
                "primary_reference": (
                    reference
                    if installed and type(reference) is int and 0 <= reference <= 65
                    else None
                ),
            }
    # Group 4 native registry classes 1–3 have two instances each.
    # Their activity flag adds/removes the registration, unlike ordinary
    # three-state function activity. See research §§4.42–4.44.
    for family, kind, base, stride, native_type in (
        ("Anforderung", "heating_demand", 10724, 221, 1),
        ("Pumpe", "heating_pump", 11166, 29, 2),
        ("Ventil", "heating_valve", 11224, 21, 3),
    ):
        for slot in (1, 2):
            root = f"Heizung_Relais{family}{slot}"
            index = base + stride * (slot - 1)
            selector = root + "_Type"
            activity = root + "_Aktiviert_Modus"
            if exact(selector, index) is None or exact(activity, index + 3) is None:
                continue
            raw_type = read(selector, index)
            mode = read(activity, index + 3)
            configured = raw_type == native_type and mode == 1
            unused = raw_type in (0, native_type) and mode == 0
            result[root] = {
                "slot": slot,
                "family": "heating_shared",
                "type": kind if raw_type == native_type else None,
                "type_index": index,
                "type_value": raw_type,
                "status": (
                    "configured" if configured else "unused" if unused else "unknown"
                ),
                "number": slot if configured else None,
                "activity_mode": (
                    "enabled" if configured else "disabled" if unused else None
                ),
            }
    for slot in range(1, 51):
        root = f"Wsu{slot}"
        allocation, _ = WeeklyProgram.layout(slot)
        allocated, initialized = allocation.items()
        if exact(*allocated) is None or exact(*initialized) is None:
            continue
        present, ready = read(*allocated), read(*initialized)
        result[root] = {
            "slot": slot,
            "family": "weekly",
            "type": "weekly_program",
            "status": (
                "configured"
                if present == 1
                else "unused"
                if present == 0
                else "unknown"
            ),
            "number": slot if present == 1 else None,
            "activity_mode": None,
            "initialized": bool(ready) if present == 1 and ready in (0, 1) else None,
        }
    return result


def weekly_settings_for(definitions):
    """Only bind schedules against the full exact native ownership layout."""
    for owner in WEEKLY_OWNERS:
        for name, index in owner.expected.items():
            definition = definitions.get(name)
            if (
                definition is None
                or definition.index != index
                or definition.excluded
                or is_sensitive(definition)
            ):
                return ()
        if "WochenschaltuhrNr" not in definitions[owner.name].metadata.get(
            "type_chain", ()
        ):
            return ()
    result = []
    for slot in range(1, 51):
        root = f"Wsu{slot}"
        index = 18401 + 13 * slot
        for offset, (day, label) in enumerate(
            (
                ("Mo", "Monday"),
                ("Di", "Tuesday"),
                ("Mi", "Wednesday"),
                ("Do", "Thursday"),
                ("Fr", "Friday"),
                ("Sa", "Saturday"),
                ("So", "Sunday"),
            )
        ):
            setting = Setting(
                f"{root}_Schaltuhr_Woche_Tag{day}_Daten",
                index + 5 + offset,
                f"Weekly program {slot} {label}",
                "text",
                True,
                installed_by=Dependency(root + "_Belegt", index, (1,)),
                dependencies=(
                    Dependency(
                        root + "_Schaltuhr_Woche_Initialisiert", index + 4, (1,)
                    ),
                ),
                weekly_slot=slot,
            )
            try:
                result.append(bind_setting(setting, definitions))
            except CatalogError:
                continue
    return tuple(result)


# All currently independently corroborated basic-menu settings that resolve
# on the reference controller. Expand the profile from evidence, not by
# treating every readable parameter as writable. Schema, topology, counters,
# clocks/date, safety and dependent thermal parameters are not granted by
# these contracts. The generic writer below is not limited to this group.
BX_PLUS_SETTINGS = (
    Setting("Display_Invertiert", 18260, "Invert controller display", "switch", True),
    Setting(
        "AutoSommerWinterzeit", 56, "Automatic daylight saving time", "switch", True
    ),
    Setting(
        "TemperatureHysteresisSelector",
        60,
        "Display temperature unit",
        "select",
        True,
        (("°C", 0), ("°F", 1)),
    ),
    Setting(
        "FlowSelector",
        61,
        "Display flow unit",
        "select",
        True,
        (("Litre", 0), ("Gallon", 1)),
    ),
    Setting(
        "PressureSelector",
        62,
        "Display pressure unit",
        "select",
        True,
        (("bar", 0), ("psi", 1)),
    ),
    Setting(
        "EnergySelector",
        63,
        "Display energy unit",
        "select",
        True,
        (("kWh", 0), ("MBTU", 1)),
    ),
)


# Only change logging preferences on a positively observed usable SD card.
# The native controller owns logging, storage and any actual file operations.
_SD_CARD_PRESENT = Dependency("SDKarte_Status_KarteVorhanden", 18227, (1,))
_SD_CARD_USABLE = (
    Dependency("SDKarte_Status_Schreibfehler", 18228, (0,)),
    Dependency("SDKarte_Status_KarteUnbekannt", 18229, (0,)),
    Dependency("SDKarte_Status_KarteUnformatiert", 18230, (0,)),
    Dependency("SDKarte_Status_KarteVoll", 18231, (0,)),
    Dependency("SDKarte_Status_KarteSchreibgeschuetzt", 18232, (0,)),
)
BX_PLUS_LOGGING_SETTINGS = (
    Setting(
        "SDKarte_Logging_Intervall",
        18234,
        "SD card logging interval",
        "number",
        True,
        limits=("1", "1200", "1", "1"),
        unit="s",
        installed_by=_SD_CARD_PRESENT,
        dependencies=_SD_CARD_USABLE,
    ),
    Setting(
        "SDKarte_Logging_Methode",
        18235,
        "SD card logging method",
        "select",
        True,
        options=(("Linear", 0), ("Cyclic (overwrite oldest)", 1)),
        installed_by=_SD_CARD_PRESENT,
        dependencies=_SD_CARD_USABLE,
    ),
)


# RESOL BX Plus manual (firmware 2.03, Arrangement / Mixer, interval
# 1..20 s), exact RPT 2.08 layout and MIT optimizer's Mischer type rule.
# Generate the same contract for every firmware slot, not per-site settings.
# The actual vendor archive test checks every target, selector and ordinal.
# A historical Type observation only reduces polling; live Type and activity
# are mandatory before registration and before each write.
BX_PLUS_MIXER_SETTINGS = tuple(
    Setting(
        f"Anlage_Wf{number}_Mischer_dtIntervall",
        6625 + offset,
        f"Arrangement function {number} mixer interval",
        "number",
        True,
        limits=("1", "20", "1", "1"),
        unit="s",
        dependencies=(
            Dependency(f"Anlage_Wf{number}_Aktiviert_Modus", 6566 + offset, (1,)),
        ),
        installed_by=Dependency(f"Anlage_Wf{number}_Type", 6559 + offset, (2,)),
    )
    for number in range(1, 17)
    for offset in ((number - 1) * 251,)
)


# BX Plus manual from firmware 2.03, HQM alternative unit/Unit/Factor:
# boolean, four exact RPT enum ordinals and 7-decimal conversion factor.
# The vendor factor uses a special type (not generic Number), with quant=1
# raw unit and store/display factor 1e-7. Verify all slots against exact
# 2.08 metadata in CI. Never change meter assignment, counter or fluid.
# RESOL VSF 20240922 (blob 4b3058e2): BX Plus HQM #n = 0x7130 + n.
# Field evidence in issues #8/#10 corroborates Wmz1 / HQM #1.
def _hqm_display_settings(number):
    prefix = f"Wmz{number}"
    offset = (number - 1) * 133
    installed = Dependency(f"{prefix}_Type", 17260 + offset, (1,))
    active = Dependency(f"{prefix}_Aktiviert_Modus", 17263 + offset, (1,))
    enabled = Dependency(f"{prefix}_OAlternativAnzeige", 17273 + offset, (1,))
    unit = Dependency(
        f"{prefix}_AlternativAnzeigeEinheit", 17274 + offset, (0, 1, 2, 3)
    )
    factor = RangeDependency(
        f"{prefix}_AlternativAnzeigeFaktor", 17275 + offset, 1, 1000000000
    )
    return (
        Setting(
            enabled.name,
            enabled.index,
            f"HQM {number} alternative display",
            "switch",
            True,
            dependencies=(active, unit, factor),
            installed_by=installed,
            owner_address=0x7130 + number,
        ),
        Setting(
            unit.name,
            unit.index,
            f"HQM {number} alternative display unit",
            "select",
            True,
            (("CO2", 0), ("Oil", 1), ("Gas", 2), ("Coal", 3)),
            dependencies=(active, enabled, factor),
            installed_by=installed,
            owner_address=0x7130 + number,
        ),
        Setting(
            factor.name,
            factor.index,
            f"HQM {number} alternative display conversion factor",
            "number",
            True,
            limits=("0.0000001", "100", "0.0000001", "0.0000001"),
            dependencies=(active, enabled, unit),
            installed_by=installed,
            owner_address=0x7130 + number,
        ),
    )


BX_PLUS_HQM_SETTINGS = tuple(
    setting for number in range(1, 8) for setting in _hqm_display_settings(number)
)


# Heating curve is available only in the two documented heating-system modes
# (Kennlinie and Raumeinfluss), not merely when a circuit exists.
BX_PLUS_HEATING_SETTINGS = tuple(
    Setting(
        f"Heizung_Heizkreis{number}_Heizkurve",
        13698 + offset,
        f"Heating circuit {number} heating curve",
        "number",
        True,
        limits=("0.3", "3", "0.1", "0.1"),
        dependencies=(
            Dependency(
                f"Heizung_Heizkreis{number}_Aktiviert_Modus", 13689 + offset, (1,)
            ),
            Dependency(f"Heizung_Heizkreis{number}_Heizsystem", 13978 + offset, (1, 5)),
        ),
        installed_by=Dependency(
            f"Heizung_Heizkreis{number}_Type", 13684 + offset, (1,)
        ),
    )
    for number in range(1, 8)
    for offset in ((number - 1) * 495,)
)


# BX Plus firmware 2.03 manual, Output submenu, p. 16: relative pump
# minimum and maximum are 20..100% when speed control is enabled.
# 2.08 exact RPT establishes names, indices and native speed flags.
# This is adjustment of the already-enabled native output, not an inferred
# pump assignment. Explicit contrary role evidence still blocks adjustment.
# Keep output assignment, signal type, protection and manual mode unchanged.
PUMP_ROLES = (
    (2, "Kollektorpumpe"),
    (4, "Primaerpumpe"),
    (5, "Sekundaerpumpe"),
    (6, "Speicherpumpe"),
    (9, "BypassPumpe"),
    (11, "ExtWTPrimaerpumpe"),
    (12, "ExtWTSekundaerpumpe"),
    (16, "Zwillingspumpe"),
    (24, "AnlageWaermeaustausch"),
    (25, "AnlageFeststoffkessel"),
    (34, "HeizungThDesinfektionUmwaelzpumpe"),
    (36, "HeizungThBwErwaermungLadepumpe"),
    (37, "HeizungBwVorerwaermungPumpe"),
    (39, "HeizungHeizkreisPumpe"),
    (44, "HeizungHeizkreisNachheizungLadepumpe"),
    (64, "AnlageWTUmwaelzpumpe"),
    (67, "HeizungRelaisPumpe"),
)


def _pump_settings(prefix, address, first_mode_index):
    for number in range(1, 6):
        name = f"{prefix}_R{number}"
        mode_index = first_mode_index + 14 * (number - 1)
        installed = Dependency(
            f"{name}_AktorFunktion",
            mode_index - 6,
            tuple(raw for raw, _ in PUMP_ROLES),
        )
        speed = Dependency(f"{name}_ODrehzahl", mode_index - 4, (1,))
        automatic = Dependency(f"{name}_Handbetrieb", mode_index, (2,))
        for label, suffix, index, other_suffix, other_index, operation in (
            (
                "minimum",
                "MinDrehzahl",
                mode_index - 3,
                "MaxDrehzahl",
                mode_index - 2,
                "le",
            ),
            (
                "maximum",
                "MaxDrehzahl",
                mode_index - 2,
                "MinDrehzahl",
                mode_index - 3,
                "ge",
            ),
        ):
            other = f"{name}_{other_suffix}"
            yield Setting(
                f"{name}_{suffix}",
                index,
                f"Relay {number} pump {label} speed",
                "number",
                True,
                limits=("20", "100", "1", "1"),
                unit="%",
                dependencies=(
                    speed,
                    automatic,
                    RangeDependency(other, other_index, 20, 100),
                ),
                owner_address=address,
                relative_constraints=(
                    RelativeConstraint(other, other_index, operation),
                ),
                optional_role=installed,
                owner_relay=number,
            )


BX_PLUS_PUMP_SETTINGS = tuple(
    setting
    for prefix, address, index in (
        ("Relais_Regler", 0x7112, 1977),
        ("Relais_Modul1", 0x6651, 2173),
        ("Relais_Modul2", 0x6652, 2243),
    )
    for setting in _pump_settings(prefix, address, index)
)


# Documented adjustable differential parameters (RESOL BX Plus manual,
# Arrangement: heat exchange, solid fuel boiler, return preheating;
# exact RPT 2.08 bounds supersede earlier printed firmware ranges).
# The MIT BaseConfigurationOptimizer identifies the compound parent as
# adjustable. Require independently resolved parent AND selected child,
# matching live values, exact installed type, active function and ordering.
# Operational source/sink thresholds are separate from protection limits.
# Keep certified protection, topology and output reassignment read-only.
# Two selector variants use the same logical entity ID and parent index.
DIFFERENTIAL_FAMILIES = (
    (
        "Waermeaustausch",
        5,
        6639,
        ("1", "30", "0.5"),
        ("0.5", "29.5", "0.5"),
        ("1.5", "40", "0.5"),
    ),
    (
        "Feststoffkessel",
        6,
        6663,
        ("2", "30", "1"),
        ("1", "29", "1"),
        ("3", "40", "1"),
    ),
    (
        "Ruecklaufanhebung",
        8,
        6695,
        ("2", "30", "0.5"),
        ("1", "29", "0.5"),
        None,
    ),
    (
        "Funktionsblock",
        9,
        6707,
        ("1", "50", "0.5"),
        ("0.5", "49.5", "0.5"),
        ("2", "100", "1"),
    ),
)


def _differential_settings():
    for slot in range(1, 17):
        offset = (slot - 1) * 251
        root = f"Anlage_Wf{slot}"
        for kind, ordinal, start, on, off, target in DIFFERENTIAL_FAMILIES:
            prefix = f"{root}_{kind}"
            installed = Dependency(f"{root}_Type", 6559 + offset, (ordinal,))
            active = Dependency(f"{root}_Aktiviert_Modus", 6566 + offset, (1, 2))
            extra = (
                (Dependency(f"{prefix}_ODifferenz", 6704 + offset, (1,)),)
                if ordinal == 9
                else ()
            )
            entries = tuple(
                (f"{prefix}_{suffix}", start + offset + delta, limits, label)
                for suffix, delta, limits, label in (
                    ("dTEin", 0, on, "switch-on differential"),
                    ("dTAus", 3, off, "switch-off differential"),
                    ("dTSoll", 6, target, "target differential"),
                )
                if limits is not None
            )
            for selector, suffix, unit, multiplier in (
                (0, "_K", "K", 1),
                (1, "_R", "°R", 2),
            ):
                mirrors = tuple(
                    (name, index, name + suffix, index + selector + 1)
                    for name, index, _, _ in entries
                )
                for position, (name, index, bounds, label) in enumerate(entries):
                    constraints = []
                    for other_position, (other, other_index, _, _) in enumerate(
                        entries
                    ):
                        if position == other_position:
                            continue
                        # on > off; target > on and off.
                        rank = (1, 0, 2)
                        constraints.append(
                            RelativeConstraint(
                                other,
                                other_index,
                                "gt" if rank[position] > rank[other_position] else "lt",
                            )
                        )
                    limits = tuple(
                        str(Decimal(bound) * multiplier) for bound in bounds
                    ) + ("0.1",)
                    yield Setting(
                        name,
                        index,
                        f"Arrangement function {slot} {kind} {label}",
                        "number",
                        True,
                        limits=limits,
                        unit=unit,
                        dependencies=(
                            active,
                            *extra,
                            Dependency(
                                "TemperatureHysteresisSelector", 60, (selector,)
                            ),
                        ),
                        relative_constraints=tuple(constraints),
                        installed_by=installed,
                        compound_mirrors=mirrors,
                        peer_limits=tuple(
                            (
                                other,
                                tuple(str(Decimal(v) * multiplier) for v in bounds)
                                + ("0.1",),
                            )
                            for other, _, bounds, _ in entries
                            if other != name
                        ),
                    )


BX_PLUS_DIFFERENTIAL_SETTINGS = tuple(_differential_settings())


def _transfer_temperature_settings():
    """Native operational thresholds, rise and enabled target temperature.

    BX Plus manual 2.03, pp. 17 and 57–58: source minimum and sink maximum
    refer to different sensors; they are not a same-sensor ordered pair.
    Exact 2.08 menu and selected aliases establish encoding. No topology
    changes, boiler-protection overrides or option activation are exposed.
    """
    for slot in range(1, 17):
        offset = (slot - 1) * 251
        root = f"Anlage_Wf{slot}"
        for family, ordinal, maximum, minimum, rise, c_low, f_low in (
            ("Waermeaustausch", 5, 6651, 6654, 6660, "10", "50"),
            ("Feststoffkessel", 6, 6672, 6675, 6678, "4", "40"),
        ):
            prefix = f"{root}_{family}"
            installed = Dependency(f"{root}_Type", 6559 + offset, (ordinal,))
            activity = Dependency(f"{root}_Aktiviert_Modus", 6566 + offset, (1, 2))
            entries = [
                ("TMin", minimum, "source minimum temperature", c_low, f_low),
                ("TMax", maximum, "sink maximum temperature", c_low, f_low),
            ]
            if ordinal == 6:
                entries.append(
                    ("Zieltemperatur_TZiel", 6682, "target temperature", "30", "86")
                )
            if ordinal == 5:
                name = f"{prefix}_HMinMax"
                index = 6657 + offset
                for selector, suffix, unit, bounds in (
                    (0, "_K", "K", ("0.5", "10", "0.5", "0.1")),
                    (1, "_R", "°R", ("1", "20", "1", "0.1")),
                ):
                    yield Setting(
                        name,
                        index,
                        f"Arrangement function {slot} heat exchange hysteresis",
                        "number",
                        True,
                        limits=bounds,
                        unit=unit,
                        dependencies=(
                            activity,
                            Dependency(
                                "TemperatureHysteresisSelector", 60, (selector,)
                            ),
                            RangeDependency(f"{root}_Sensor1_Nr", 6576 + offset, 1, 65),
                            RangeDependency(f"{root}_Sensor2_Nr", 6580 + offset, 1, 65),
                            RangeDependency(
                                f"{root}_Relais1_Nr", 6592 + offset, 1, 100
                            ),
                        ),
                        installed_by=installed,
                        compound_mirrors=(
                            (name, index, name + suffix, index + selector + 1),
                        ),
                    )
            for selector, suffix, unit, low, step in (
                (0, "_C", "°C", 0, "1"),
                (1, "_F", "°F", 1, "2"),
            ):
                selected = Dependency("TemperatureHysteresisSelector", 60, (selector,))
                for name, index, label, c_min, f_min in entries:
                    name = f"{prefix}_{name}"
                    index += offset
                    target = name.endswith("_TZiel")
                    extra = (
                        (Dependency(f"{prefix}_OZieltemperatur", 6681 + offset, (1,)),)
                        if target
                        else ()
                    )
                    upper = ("85", "186") if target else ("95", "204")
                    yield Setting(
                        name,
                        index,
                        f"Arrangement function {slot} {family} {label}",
                        "number",
                        True,
                        limits=((c_min, f_min)[low], upper[low], step, "0.1"),
                        unit=unit,
                        dependencies=(activity, selected, *extra),
                        installed_by=installed,
                        compound_mirrors=(
                            (name, index, name + suffix, index + selector + 1),
                        ),
                    )
                name = f"{prefix}_Anstieg"
                index = rise + offset
                bounds = (
                    ("1", "20", "0.5", "0.1")
                    if selector == 0
                    else ("2", "40", "1", "0.1")
                )
                yield Setting(
                    name,
                    index,
                    f"Arrangement function {slot} {family} modulation rise",
                    "number",
                    True,
                    limits=bounds,
                    unit="K" if selector == 0 else "°R",
                    dependencies=(activity, selected),
                    installed_by=installed,
                    compound_mirrors=(
                        (
                            name,
                            index,
                            name + ("_K" if selector == 0 else "_R"),
                            index + selector + 1,
                        ),
                    ),
                )


BX_PLUS_TRANSFER_SETTINGS = tuple(_transfer_temperature_settings())


def _solid_fuel_mixer_settings():
    """Adjust an already-configured mixer without changing topology."""
    for slot in range(1, 17):
        offset = (slot - 1) * 251
        root = f"Anlage_Wf{slot}"
        prefix = f"{root}_Feststoffkessel"
        installed = Dependency(f"{root}_Type", 6559 + offset, (6,))
        deps = (
            Dependency(f"{root}_Aktiviert_Modus", 6566 + offset, (1, 2)),
            Dependency(f"{prefix}_OMischer", 6685 + offset, (1,)),
        )
        yield Setting(
            f"{prefix}_Mischer_dtIntervall",
            6692 + offset,
            f"Arrangement function {slot} solid fuel mixer interval",
            "number",
            True,
            limits=("1", "20", "1", "1"),
            unit="s",
            dependencies=deps,
            installed_by=installed,
        )
        # Open and close use their own differential thresholds; read the
        # selected alias and require the exact firmware engineering bounds.
        for selector, suffix, unit, opened, closed in (
            (0, "_K", "K", ("0.5", "30", "0.5"), ("0", "29.5", "0.5")),
            (1, "_R", "°R", ("1", "60", "1"), ("1", "59", "1")),
        ):
            for name, index, bounds, label in (
                ("dTAuf", 6686, opened, "open"),
                ("dTZu", 6689, closed, "close"),
            ):
                name = f"{prefix}_Mischer_{name}"
                index += offset
                yield Setting(
                    name,
                    index,
                    f"Arrangement function {slot} solid fuel mixer {label} differential",
                    "number",
                    True,
                    limits=(*bounds, "0.1"),
                    unit=unit,
                    dependencies=(
                        *deps,
                        Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                    ),
                    installed_by=installed,
                    compound_mirrors=(
                        (name, index, name + suffix, index + selector + 1),
                    ),
                )


BX_PLUS_SOLID_FUEL_MIXER_SETTINGS = tuple(_solid_fuel_mixer_settings())


def _thermostat_settings():
    """Existing function-block thermostats; preserve heating/cooling direction."""
    for slot in range(1, 17):
        offset = (slot - 1) * 251
        root = f"Anlage_Wf{slot}"
        prefix = f"{root}_Funktionsblock"
        installed = Dependency(f"{root}_Type", 6559 + offset, (9,))
        active = Dependency(f"{root}_Aktiviert_Modus", 6566 + offset, (1, 2))
        for thermostat in (1, 2):
            start = 6716 + offset + (thermostat - 1) * 6
            enabled = Dependency(
                f"{prefix}_OThermostat{thermostat}", 6704 + offset + thermostat, (1,)
            )
            on = f"{prefix}_TTh{thermostat}Ein"
            off = f"{prefix}_TTh{thermostat}Aus"
            for selector, suffix, unit, limits in (
                (0, "_C", "°C", ("-40", "250", "1", "0.1")),
                (1, "_F", "°F", ("-40", "482", "2", "0.1")),
            ):
                mirrors = (
                    (on, start, on + suffix, start + selector + 1),
                    (off, start + 3, off + suffix, start + selector + 4),
                )
                for name, index, other, other_index, label in (
                    (on, start, off, start + 3, "on"),
                    (off, start + 3, on, start, "off"),
                ):
                    yield Setting(
                        name,
                        index,
                        f"Function block {slot} thermostat {thermostat} {label}",
                        "number",
                        True,
                        limits=limits,
                        unit=unit,
                        dependencies=(
                            active,
                            enabled,
                            Dependency(
                                "TemperatureHysteresisSelector", 60, (selector,)
                            ),
                        ),
                        relative_constraints=(
                            RelativeConstraint(other, other_index, "preserve_order"),
                        ),
                        installed_by=installed,
                        compound_mirrors=mirrors,
                        peer_limits=((other, limits),),
                    )


BX_PLUS_THERMOSTAT_SETTINGS = tuple(_thermostat_settings())


def _timing_settings():
    """Native durations from documented adjustment channels, not raw timers.

    Shared weekly schedule blobs are intentionally not treated as durations.
    Keep topology, enable flags, safety timing and manual heating unchanged.
    """
    for slot in range(1, 17):
        ao = (slot - 1) * 251
        ho = (slot - 1) * 151
        so = (slot - 1) * 120
        arrangement = f"Anlage_Wf{slot}"
        heating = f"Heizung_Wf{slot}"
        solar = f"Solar_Wf{slot}"
        for suffix, index, flag, flag_index, label in (
            ("dtNachlauf", 6622, "ONachlauf", 6621, "overrun"),
            ("dtVerzoegerung", 6624, "OVerzoegerung", 6623, "delay"),
        ):
            yield Setting(
                f"{arrangement}_Parallelrelais_{suffix}",
                index + ao,
                f"Arrangement function {slot} parallel relay {label}",
                "number",
                True,
                limits=("1", "30", "1", "1"),
                unit="min",
                dependencies=(
                    Dependency(f"{arrangement}_Aktiviert_Modus", 6566 + ao, (1, 2)),
                    Dependency(
                        f"{arrangement}_Parallelrelais_{flag}", flag_index + ao, (1,)
                    ),
                    ActorReferences(
                        arrangement + "_Relais1_Nr",
                        6592 + ao,
                        ((arrangement + "_Bezugsrelais1_Nr", 6616 + ao),),
                    ),
                ),
                installed_by=Dependency(f"{arrangement}_Type", 6559 + ao, (1,)),
            )
        yield Setting(
            f"{arrangement}_Funktionsblock_OMindestausschaltzeit",
            6743 + ao,
            f"Arrangement function {slot} restart delay enabled",
            "switch",
            True,
            installed_by=Dependency(f"{arrangement}_Type", 6559 + ao, (9,)),
            dependencies=(
                AnyDependencies(
                    (
                        (
                            Dependency(
                                f"{arrangement}_Aktiviert_Modus", 6566 + ao, (1,)
                            ),
                        ),
                        (
                            Dependency(
                                f"{arrangement}_Aktiviert_Modus", 6566 + ao, (2,)
                            ),
                            RangeDependency(
                                f"{arrangement}_Aktiviert_SensorSchalter_Nr",
                                6568 + ao,
                                1,
                                65,
                            ),
                        ),
                    )
                ),
                RangeDependency(f"{arrangement}_Relais1_Nr", 6592 + ao, 1, 100),
            ),
            requested_conditions=(
                RequestedCondition(
                    1,
                    (
                        RangeDependency(
                            f"{arrangement}_Funktionsblock_dtMindestausschaltzeit",
                            6744 + ao,
                            1,
                            1439,
                        ),
                    ),
                ),
            ),
        )
        yield Setting(
            f"{arrangement}_Funktionsblock_dtMindestausschaltzeit",
            6744 + ao,
            f"Arrangement function {slot} restart delay",
            "number",
            True,
            limits=("1", "1439", "1", "1"),
            unit="min",
            installed_by=Dependency(f"{arrangement}_Type", 6559 + ao, (9,)),
            dependencies=(
                Dependency(f"{arrangement}_Aktiviert_Modus", 6566 + ao, (1, 2)),
                Dependency(
                    f"{arrangement}_Funktionsblock_OMindestausschaltzeit",
                    6743 + ao,
                    (1,),
                ),
                RangeDependency(f"{arrangement}_Relais1_Nr", 6592 + ao, 1, 100),
            ),
        )
        # The optional overrun is a separate Boolean preference of the
        # installed DHW function, not a command to start the loading pump.
        yield Setting(
            f"{heating}_ThBwErwaermung_ONachlaufzeit",
            11376 + ho,
            f"Heating function {slot} DHW loading pump overrun enabled",
            "switch",
            True,
            installed_by=Dependency(f"{heating}_Type", 11266 + ho, (2,)),
            dependencies=(
                Dependency(f"{heating}_ThBwErwaermung_OLadepumpe", 11375 + ho, (1,)),
                RangeDependency(f"{heating}_Relais2_Nr", 11329 + ho, 1, 100),
                RangeDependency(f"{heating}_NhRelais1_Nr", 11337 + ho, 1, 100),
                RangeDependency(f"{heating}_Sensor1_Nr", 11290 + ho, 1, 65),
                AnyDependencies(
                    (
                        (Dependency(f"{heating}_Aktiviert_Modus", 11273 + ho, (1,)),),
                        (
                            Dependency(f"{heating}_Aktiviert_Modus", 11273 + ho, (2,)),
                            RangeDependency(
                                f"{heating}_Aktiviert_SensorSchalter_Nr",
                                11275 + ho,
                                1,
                                65,
                            ),
                        ),
                    )
                ),
                AnyDependencies(
                    (
                        (
                            Dependency(
                                f"{heating}_ThBwErwaermung_Modus", 11378 + ho, (0,)
                            ),
                        ),
                        (
                            Dependency(
                                f"{heating}_ThBwErwaermung_Modus", 11378 + ho, (1,)
                            ),
                            RangeDependency(f"{heating}_Sensor2_Nr", 11294 + ho, 1, 65),
                        ),
                    )
                ),
            ),
            requested_conditions=(
                RequestedCondition(
                    1,
                    (
                        RangeDependency(
                            f"{heating}_ThBwErwaermung_Nachlaufzeit", 11377 + ho, 1, 10
                        ),
                    ),
                ),
            ),
        )
        yield Setting(
            f"{heating}_ThBwErwaermung_Nachlaufzeit",
            11377 + ho,
            f"Heating function {slot} DHW loading pump overrun",
            "number",
            True,
            limits=("1", "10", "1", "1"),
            unit="min",
            dependencies=(
                Dependency(f"{heating}_Aktiviert_Modus", 11273 + ho, (1, 2)),
                Dependency(f"{heating}_ThBwErwaermung_OLadepumpe", 11375 + ho, (1,)),
                Dependency(f"{heating}_ThBwErwaermung_ONachlaufzeit", 11376 + ho, (1,)),
            ),
            installed_by=Dependency(f"{heating}_Type", 11266 + ho, (2,)),
        )
        for suffix, index, bounds, unit, label in (
            ("dtLaufzeit", 11406, ("60", "900", "15", "1"), "s", "runtime"),
            ("dtPausenzeit", 11407, ("10", "60", "1", "1"), "min", "break time"),
            ("dtVerzoegerung", 11414, ("0", "3", "1", "1"), "s", "demand delay"),
        ):
            yield Setting(
                f"{heating}_Zirkulation_{suffix}",
                index + ho,
                f"Heating function {slot} circulation {label}",
                "number",
                True,
                limits=bounds,
                unit=unit,
                dependencies=(
                    Dependency(f"{heating}_Aktiviert_Modus", 11273 + ho, (1, 2)),
                    Dependency(f"{heating}_Zirkulation_Variante", 11405 + ho, (3, 4)),
                ),
                installed_by=Dependency(f"{heating}_Type", 11266 + ho, (4,)),
            )
        yield Setting(
            f"{solar}_Zwillingspumpe_Laufzeit",
            4465 + so,
            f"Solar function {slot} twin pump runtime",
            "number",
            True,
            limits=("1", "48", "1", "1"),
            unit="h",
            dependencies=(Dependency(f"{solar}_Aktiviert_Modus", 4415 + so, (1, 2)),),
            installed_by=Dependency(f"{solar}_Type", 4409 + so, (11,)),
        )


def _function_block_thermal_groups(root, offset, selector):
    """Reuse the exact thermostat/differential predicate contracts."""
    prefix = root + "_Funktionsblock"
    temperature_alias, diff_alias, factor = (
        ("_C", "_K", 1) if selector == 0 else ("_F", "_R", 2)
    )
    sensors = tuple(
        RangeDependency(f"{root}_Sensor{n}_Nr", 6576 + offset + 4 * (n - 1), 1, 65)
        for n in range(1, 5)
    )
    for n in (1, 2):
        index = 6716 + offset + (n - 1) * 6
        on, off = f"{prefix}_TTh{n}Ein", f"{prefix}_TTh{n}Aus"
        high = 2500 if selector == 0 else 4820
        yield (
            f"OThermostat{n}",
            6704 + offset + n,
            f"thermostat {n}",
            (sensors[n - 1],),
            (
                (on, index, temperature_alias, -400, high, 10 * factor),
                (off, index + 3, temperature_alias, -400, high, 10 * factor),
            ),
            (PeerComparison(on, index, off, index + 3, "ne"),),
        )
    on, off, target, rise = (
        prefix + "_dTEin",
        prefix + "_dTAus",
        prefix + "_dTSoll",
        prefix + "_Anstieg",
    )
    yield (
        "ODifferenz",
        6704 + offset,
        "differential",
        sensors[2:],
        (
            (on, 6707 + offset, diff_alias, 10 * factor, 500 * factor, 5 * factor),
            (off, 6710 + offset, diff_alias, 5 * factor, 495 * factor, 5 * factor),
            (
                target,
                6713 + offset,
                diff_alias,
                20 * factor,
                1000 * factor,
                10 * factor,
            ),
            (rise, 6732 + offset, diff_alias, 5 * factor, 200 * factor, 5 * factor),
        ),
        (
            PeerComparison(on, 6707 + offset, off, 6710 + offset, "gt"),
            PeerComparison(target, 6713 + offset, on, 6707 + offset, "gt"),
        ),
    )


def _function_block_predicates(root, offset):
    """The existing native AND conditions; restart delay is not a predicate."""
    prefix = root + "_Funktionsblock"
    thermal = {}
    for unit in (0, 1):
        for (
            suffix,
            index,
            _,
            inputs,
            companions,
            comparisons,
        ) in _function_block_thermal_groups(root, offset, unit):
            thermal.setdefault((prefix + "_" + suffix, index), []).append(
                (
                    Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                    *inputs,
                    *(
                        raw_steps(name, idx, lo, hi, step)
                        for name, idx, _, lo, hi, step in companions
                    ),
                    *(
                        PeerComparison(name, idx, name + alias, idx + unit + 1, "eq")
                        for name, idx, alias, _, _, _ in companions
                    ),
                    *comparisons,
                )
            )
    for (name, index), groups in thermal.items():
        yield Dependency(name, index, (1,)), AnyDependencies(tuple(groups))
    yield (
        Dependency(root + "_OSchaltuhr", 6574 + offset, (1,)),
        WeeklyProgram(root + "_SchaltuhrNr", 6620 + offset, True),
    )
    yield (
        Dependency(prefix + "_OBezugsrelais", 6735 + offset, (1,)),
        Dependency(prefix + "_Bezugsrelais_Modus", 6736 + offset, (0, 1, 2, 3)),
        ActorReferences(
            root + "_Relais1_Nr",
            6592 + offset,
            tuple(
                (f"{prefix}_Bezugsrelais{n}_Nr", 6736 + offset + n) for n in range(1, 6)
            ),
        ),
    )
    on, off = prefix + "_VolumenstromEin", prefix + "_VolumenstromAus"
    oi, ai = 6748 + offset, 6751 + offset
    yield (
        Dependency(prefix + "_OVolumenstrom", 6747 + offset, (1,)),
        RangeDependency(root + "_SensorVolumenstrom1_Nr", 6804 + offset, 1, 65),
        AnyDependencies(
            tuple(
                (
                    Dependency("FlowSelector", 61, (unit,)),
                    raw_steps(on, oi, lo, hi, 1),
                    raw_steps(off, ai, alo, ahi, 1),
                    PeerComparison(on, oi, on + alias, oi + unit + 1, "eq"),
                    PeerComparison(off, ai, off + alias, ai + unit + 1, "eq"),
                    PeerComparison(on, oi, off, ai, "gt"),
                )
                for unit, alias, lo, hi, alo, ahi in (
                    (0, "_LpMin", 10, 9990, 5, 9985),
                    (1, "_GpMin", 3, 2639, 1, 2638),
                )
            )
        ),
    )


def _remaining_function_block_predicates(root, offset, excluded=None):
    return AnyDependencies(
        tuple(
            group
            for group in _function_block_predicates(root, offset)
            if group[0].name != excluded
        )
    )


def _enabled_activity_option(flag, requirements):
    """Validate a positively enabled native option; missing flags are unknown."""
    return AnyDependencies(((replace(flag, allowed=(0,)),), (flag, *requirements)))


def _reference_settings():
    """Native reference-dependent options, never the assignments themselves."""
    for slot in range(1, 17):
        ao = (slot - 1) * 251
        root = f"Anlage_Wf{slot}"
        active = AnyDependencies(
            (
                (Dependency(root + "_Aktiviert_Modus", 6566 + ao, (1,)),),
                (
                    Dependency(root + "_Aktiviert_Modus", 6566 + ao, (2,)),
                    RangeDependency(
                        root + "_Aktiviert_SensorSchalter_Nr", 6568 + ao, 1, 65
                    ),
                ),
            )
        )
        parallel = ActorReferences(
            root + "_Relais1_Nr",
            6592 + ao,
            ((root + "_Bezugsrelais1_Nr", 6616 + ao),),
        )
        for suffix, index, duration, label in (
            ("ONachlauf", 6621, "dtNachlauf", "overrun"),
            ("OVerzoegerung", 6623, "dtVerzoegerung", "delay"),
        ):
            prefix = root + "_Parallelrelais"
            yield Setting(
                prefix + "_" + suffix,
                index + ao,
                f"Arrangement function {slot} parallel relay {label} enabled",
                "switch",
                True,
                installed_by=Dependency(root + "_Type", 6559 + ao, (1,)),
                dependencies=(active, parallel),
                requested_conditions=(
                    RequestedCondition(
                        1,
                        (
                            RangeDependency(
                                prefix + "_" + duration, index + ao + 1, 1, 30
                            ),
                        ),
                    ),
                ),
            )
        prefix = root + "_Funktionsblock"
        references = ActorReferences(
            root + "_Relais1_Nr",
            6592 + ao,
            tuple(
                (f"{prefix}_Bezugsrelais{number}_Nr", 6736 + ao + number)
                for number in range(1, 6)
            ),
        )
        installed = Dependency(root + "_Type", 6559 + ao, (9,))
        flag = Dependency(prefix + "_OBezugsrelais", 6735 + ao, (1,))
        mode = Dependency(prefix + "_Bezugsrelais_Modus", 6736 + ao, (0, 1, 2, 3))
        yield Setting(
            flag.name,
            flag.index,
            f"Arrangement function {slot} reference logic enabled",
            "switch",
            True,
            installed_by=installed,
            dependencies=(active, references),
            requested_conditions=(
                RequestedCondition(1, (mode,)),
                RequestedCondition(
                    0,
                    (
                        replace(flag, allowed=(0,)),
                        _remaining_function_block_predicates(root, ao, flag.name),
                    ),
                ),
            ),
        )
        yield Setting(
            mode.name,
            mode.index,
            f"Arrangement function {slot} reference logic",
            "select",
            True,
            options=(("OR", 0), ("AND", 1), ("NOR", 2), ("NAND", 3)),
            installed_by=installed,
            dependencies=(active, references, flag),
        )


BX_PLUS_REFERENCE_SETTINGS = tuple(_reference_settings())


BX_PLUS_TIMING_SETTINGS = tuple(_timing_settings())


def _loading_temperature_settings():
    """Documented store-zone and DHW thermostat pairs for all firmware slots.

    The 2.03 manual describes the adjustable on/off temperature channels;
    exact 2.08 RPT reference positions, ordinal dependencies and independent
    Celsius/Fahrenheit limits are checked for every slot in the archive test.
    This changes neither the installed function nor its output assignment.
    """
    for slot in range(1, 17):
        for (
            family,
            kind,
            type_index,
            activity_index,
            on,
            on_index,
            off,
            off_index,
            extra,
        ) in (
            (
                f"Anlage_Wf{slot}",
                3,
                6559 + (slot - 1) * 251,
                6566 + (slot - 1) * 251,
                f"Anlage_Wf{slot}_Boilerladung_TBoilerEin",
                6632 + (slot - 1) * 251,
                f"Anlage_Wf{slot}_Boilerladung_TBoilerAus",
                6635 + (slot - 1) * 251,
                (),
            ),
            (
                f"Heizung_Wf{slot}",
                2,
                11266 + (slot - 1) * 151,
                11273 + (slot - 1) * 151,
                f"Heizung_Wf{slot}_ThBwErwaermung_TEin",
                11379 + (slot - 1) * 151,
                f"Heizung_Wf{slot}_ThBwErwaermung_TAus",
                11382 + (slot - 1) * 151,
                (
                    Dependency(
                        f"Heizung_Wf{slot}_ThBwErwaermung_Modus",
                        11378 + (slot - 1) * 151,
                        (0, 1),
                    ),
                ),
            ),
        ):
            installed = Dependency(f"{family}_Type", type_index, (kind,))
            activity = Dependency(f"{family}_Aktiviert_Modus", activity_index, (1, 2))
            label_family = (
                "Arrangement function"
                if family.startswith("Anlage_")
                else "Heating function"
            )
            for selector, suffix, unit, low, high in (
                (0, "_C", "°C", ("0", "94", "1", "0.1"), ("1", "95", "1", "0.1")),
                (1, "_F", "°F", ("32", "202", "2", "0.1"), ("34", "204", "2", "0.1")),
            ):
                mirrors = (
                    (on, on_index, on + suffix, on_index + selector + 1),
                    (off, off_index, off + suffix, off_index + selector + 1),
                )
                for (
                    name,
                    index,
                    other,
                    other_index,
                    limits,
                    other_limits,
                    operation,
                ) in (
                    (on, on_index, off, off_index, low, high, "lt"),
                    (off, off_index, on, on_index, high, low, "gt"),
                ):
                    yield Setting(
                        name,
                        index,
                        f"{label_family} {slot} loading {'on' if operation == 'lt' else 'off'} temperature",
                        "number",
                        True,
                        limits=limits,
                        unit=unit,
                        dependencies=(
                            activity,
                            *extra,
                            Dependency(
                                "TemperatureHysteresisSelector", 60, (selector,)
                            ),
                        ),
                        installed_by=installed,
                        relative_constraints=(
                            RelativeConstraint(other, other_index, operation),
                        ),
                        compound_mirrors=mirrors,
                        peer_limits=((other, other_limits),),
                    )


BX_PLUS_LOADING_SETTINGS = tuple(_loading_temperature_settings())


def _operating_pair(
    on,
    on_index,
    off,
    off_index,
    label,
    installed,
    dependencies,
    variants,
    *,
    rising,
    unit_selector=("TemperatureHysteresisSelector", 60),
):
    """Reuse a single selected-unit, ordered operating-pair contract."""
    for selector, alias, unit, on_limits, off_limits in variants:
        mirrors = (
            (on, on_index, on + alias, on_index + selector + 1),
            (off, off_index, off + alias, off_index + selector + 1),
        )
        for name, index, other, other_index, limits, peer, direction in (
            (on, on_index, off, off_index, on_limits, off_limits, rising),
            (off, off_index, on, on_index, off_limits, on_limits, not rising),
        ):
            yield Setting(
                name,
                index,
                f"{label} {'on' if name == on else 'off'}",
                "number",
                True,
                limits=limits,
                unit=unit,
                installed_by=installed,
                dependencies=(
                    *dependencies,
                    Dependency(*unit_selector, (selector,)),
                ),
                relative_constraints=(
                    RelativeConstraint(other, other_index, "gt" if direction else "lt"),
                ),
                compound_mirrors=mirrors,
                peer_limits=((other, peer),),
            )


def _additional_operating_settings():
    """Adjust documented, installed functions; preserve output and safety options."""
    pump = "Anlage_WTUmwaelzpumpe"
    pump_installed = RangeDependency(f"{pump}_Relais_Nr", 10614, 1, 100)
    pump_active = Dependency(f"{pump}_Aktiviert_Modus", 10607, (1, 2))
    for suffix, index, limits, unit, label, extra in (
        ("SollDrehzahl", 10646, ("20", "100", "1", "1"), "%", "speed", ()),
        (
            "Nachlaufzeit",
            10648,
            ("0", "60", "1", "1"),
            "s",
            "overrun",
            (Dependency(f"{pump}_ONachlauf", 10647, (1,)),),
        ),
        (
            "RuhemodusDauer",
            10651,
            ("0.5", "24", "0.5", "0.1"),
            "h",
            "idle duration",
            (Dependency(f"{pump}_ORuhemodus", 10650, (1,)),),
        ),
    ):
        yield Setting(
            f"{pump}_{suffix}",
            index,
            f"Heat exchanger circulation pump {label}",
            "number",
            True,
            limits=limits,
            unit=unit,
            installed_by=pump_installed,
            dependencies=(pump_active, *extra),
        )
    for slot in range(1, 17):
        ao = (slot - 1) * 251
        ho = (slot - 1) * 151
        arrangement = f"Anlage_Wf{slot}"
        heating = f"Heizung_Wf{slot}"
        active = Dependency(f"{arrangement}_Aktiviert_Modus", 6566 + ao, (1, 2))
        # The ordinary arrangement mixer target is independent of
        # protective maximum boiler return temperature (Type 11).
        name = f"{arrangement}_Mischer_TZiel"
        index = 6629 + ao
        for selector, alias, unit, limits in (
            (0, "_C", "°C", ("0", "130", "1", "0.1")),
            (1, "_F", "°F", ("32", "266", "2", "0.1")),
        ):
            yield Setting(
                name,
                index,
                f"Arrangement function {slot} mixer target temperature",
                "number",
                True,
                limits=limits,
                unit=unit,
                installed_by=Dependency(f"{arrangement}_Type", 6559 + ao, (2,)),
                dependencies=(
                    active,
                    RangeDependency(f"{arrangement}_Sensor1_Nr", 6576 + ao, 1, 65),
                    RangeDependency(f"{arrangement}_Relais1_Nr", 6592 + ao, 1, 100),
                    RangeDependency(f"{arrangement}_Relais2_Nr", 6600 + ao, 1, 100),
                    Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                ),
                compound_mirrors=((name, index, name + alias, index + selector + 1),),
            )
        # BX Plus manual pp. 60-61: return mixing uses three temperature
        # sensors and two mixer outputs. The operating thresholds are
        # independent of automatic adjustment time and boiler maximum.
        prefix = f"{arrangement}_RLBeimischung"
        installed = Dependency(f"{arrangement}_Type", 6559 + ao, (11,))
        mixing_deps = (
            active,
            RangeDependency(f"{arrangement}_Sensor1_Nr", 6576 + ao, 1, 65),
            RangeDependency(f"{arrangement}_Sensor2_Nr", 6580 + ao, 1, 65),
            RangeDependency(f"{arrangement}_Sensor3_Nr", 6584 + ao, 1, 65),
            RangeDependency(f"{arrangement}_Relais1_Nr", 6592 + ao, 1, 100),
            RangeDependency(f"{arrangement}_Relais2_Nr", 6600 + ao, 1, 100),
        )
        yield from _operating_pair(
            f"{prefix}_dTEin",
            6759 + ao,
            f"{prefix}_dTAus",
            6762 + ao,
            f"Arrangement function {slot} return mixing differential",
            installed,
            mixing_deps,
            (
                (
                    0,
                    "_K",
                    "K",
                    ("1", "25", "0.5", "0.1"),
                    ("0.5", "24", "0.5", "0.1"),
                ),
                (1, "_R", "°R", ("2", "50", "1", "0.1"), ("1", "48", "1", "0.1")),
            ),
            rising=True,
        )
        name = f"{prefix}_dTSoll"
        index = 6765 + ao
        for selector, alias, unit, limits in (
            (0, "_K", "K", ("-20", "25", "1", "0.1")),
            (1, "_R", "°R", ("-40", "50", "2", "0.1")),
        ):
            yield Setting(
                name,
                index,
                f"Arrangement function {slot} return mixing target differential",
                "number",
                True,
                limits=limits,
                unit=unit,
                installed_by=installed,
                dependencies=(
                    *mixing_deps,
                    Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                ),
                compound_mirrors=((name, index, name + alias, index + selector + 1),),
            )
        for suffix, index, limits, label in (
            ("Mischerlaufzeit", 6771, ("10", "600", "1", "1"), "mixer runtime"),
            ("Mischerstellzeit", 6772, ("1", "20", "1", "1"), "mixer interval"),
        ):
            yield Setting(
                f"{prefix}_{suffix}",
                index + ao,
                f"Arrangement function {slot} return mixing {label}",
                "number",
                True,
                limits=limits,
                unit="s",
                installed_by=installed,
                dependencies=mixing_deps,
            )
        prefix = f"{arrangement}_Funktionsblock"
        name = f"{prefix}_Anstieg"
        index = 6732 + ao
        for selector, alias, unit, limits in (
            (0, "_K", "K", ("0.5", "20", "0.5", "0.1")),
            (1, "_R", "°R", ("1", "40", "1", "0.1")),
        ):
            yield Setting(
                name,
                index,
                f"Arrangement function {slot} function block rise",
                "number",
                True,
                limits=limits,
                unit=unit,
                installed_by=Dependency(f"{arrangement}_Type", 6559 + ao, (9,)),
                dependencies=(
                    active,
                    Dependency(f"{prefix}_ODifferenz", 6704 + ao, (1,)),
                    Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                ),
                compound_mirrors=((name, index, name + alias, index + selector + 1),),
            )
        irradiation = Dependency(f"{arrangement}_Type", 6559 + ao, (10,))
        for suffix, index, bounds, unit, label in (
            ("Einstrahlung", 6756, ("50", "1000", "10", "1"), "W/m²", "threshold"),
            ("dtDauer", 6757, ("0", "30", "1", "1"), "min", "duration"),
        ):
            yield Setting(
                f"{arrangement}_Strahlungsschalter_{suffix}",
                index + ao,
                f"Arrangement function {slot} irradiation {label}",
                "number",
                True,
                limits=bounds,
                unit=unit,
                dependencies=(active,),
                installed_by=irradiation,
            )
        prefix = f"{arrangement}_Ruecklaufanhebung"
        name = f"{prefix}_TSommerAus"
        index = 6701 + ao
        for selector, alias, unit, limits in (
            (0, "_C", "°C", ("10", "60", "1", "0.1")),
            (1, "_F", "°F", ("50", "140", "2", "0.1")),
        ):
            yield Setting(
                name,
                index,
                f"Arrangement function {slot} summer switch-off temperature",
                "number",
                True,
                limits=limits,
                unit=unit,
                dependencies=(
                    active,
                    Dependency(f"{prefix}_OSommerAus", 6694 + ao, (1,)),
                    Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                ),
                installed_by=Dependency(f"{arrangement}_Type", 6559 + ao, (8,)),
                compound_mirrors=((name, index, name + alias, index + selector + 1),),
            )
        active = Dependency(f"{heating}_Aktiviert_Modus", 11273 + ho, (1, 2))
        prefix = f"{heating}_Zirkulation"
        yield from _operating_pair(
            f"{prefix}_TEin",
            11408 + ho,
            f"{prefix}_TAus",
            11411 + ho,
            f"Heating function {slot} circulation temperature",
            Dependency(f"{heating}_Type", 11266 + ho, (4,)),
            (
                active,
                Dependency(f"{prefix}_Variante", 11405 + ho, (0, 2)),
            ),
            (
                (0, "_C", "°C", ("10", "59", "1", "0.1"), ("11", "60", "1", "0.1")),
                (1, "_F", "°F", ("50", "138", "2", "0.1"), ("52", "140", "2", "0.1")),
            ),
            rising=False,
        )
        prefix = f"{heating}_BwVorerwaermung"
        installed = Dependency(f"{heating}_Type", 11266 + ho, (3,))
        yield from _operating_pair(
            f"{prefix}_dTEin",
            11399 + ho,
            f"{prefix}_dTAus",
            11402 + ho,
            f"Heating function {slot} DHW preheat differential",
            installed,
            (active, Dependency(f"{prefix}_ODifferenz", 11398 + ho, (1,))),
            (
                (
                    0,
                    "_K",
                    "K",
                    ("1", "50", "0.5", "0.1"),
                    ("0.5", "49.5", "0.5", "0.1"),
                ),
                (1, "_R", "°R", ("2", "100", "1", "0.1"), ("1", "99", "1", "0.1")),
            ),
            rising=True,
        )
        for suffix, index, bounds, unit, label in (
            ("Startdrehzahl", 11392, ("20", "100", "1", "1"), "%", "start speed"),
            ("Schrittweite", 11393, ("1", "100", "1", "1"), "%", "speed step"),
            ("dtVerzoegerung", 11397, ("1", "10", "1", "1"), "s", "delay"),
        ):
            yield Setting(
                f"{prefix}_{suffix}",
                index + ho,
                f"Heating function {slot} DHW preheat {label}",
                "number",
                True,
                limits=bounds,
                unit=unit,
                dependencies=(active,),
                installed_by=installed,
            )


BX_PLUS_ADDITIONAL_OPERATING_SETTINGS = tuple(_additional_operating_settings())


def _installed_activity(root, index, switch_index):
    """Native enabled or switch-controlled activity with the assigned input."""
    return AnyDependencies(
        (
            (Dependency(root + "_Aktiviert_Modus", index, (1,)),),
            (
                Dependency(root + "_Aktiviert_Modus", index, (2,)),
                RangeDependency(
                    root + "_Aktiviert_SensorSchalter_Nr", switch_index, 1, 65
                ),
            ),
        )
    )


def _installed_program_options():
    """Existing user options, separate from function installation and protection."""
    pump = "Anlage_WTUmwaelzpumpe"
    for suffix, index, label, companion in (
        (
            "ONachlauf",
            10647,
            "run-on",
            raw_steps(pump + "_Nachlaufzeit", 10648, 0, 60, 1),
        ),
        (
            "ORuhemodus",
            10650,
            "idle mode",
            raw_steps(pump + "_RuhemodusDauer", 10651, 5, 240, 5),
        ),
    ):
        yield Setting(
            pump + "_" + suffix,
            index,
            f"Heat exchanger circulation pump {label} enabled",
            "switch",
            True,
            installed_by=RangeDependency(pump + "_Relais_Nr", 10614, 1, 100),
            dependencies=(_installed_activity(pump, 10607, 10609),),
            requested_conditions=(RequestedCondition(1, (companion,)),),
        )

    for slot in range(1, 17):
        offset = (slot - 1) * 251
        root = f"Anlage_Wf{slot}"
        prefix = root + "_Ruecklaufanhebung"
        target = prefix + "_TSommerAus"
        index = 6701 + offset
        for selector, alias, lo, hi, step in (
            (0, "_C", 100, 600, 10),
            (1, "_F", 500, 1400, 20),
        ):
            yield Setting(
                prefix + "_OSommerAus",
                6694 + offset,
                f"Arrangement function {slot} summer cut-off enabled",
                "switch",
                True,
                installed_by=Dependency(root + "_Type", 6559 + offset, (8,)),
                dependencies=(
                    _installed_activity(root, 6566 + offset, 6568 + offset),
                    RangeDependency(root + "_Relais1_Nr", 6592 + offset, 1, 100),
                    RangeDependency(root + "_Sensor1_Nr", 6576 + offset, 1, 65),
                    RangeDependency(root + "_Sensor2_Nr", 6580 + offset, 1, 65),
                    RangeDependency(root + "_Sensor3_Nr", 6584 + offset, 1, 65),
                    Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                ),
                compound_mirrors=(
                    (target, index, target + alias, index + selector + 1),
                ),
                requested_conditions=(
                    RequestedCondition(1, (raw_steps(target, index, lo, hi, step),)),
                ),
            )

    for circuit in range(1, 8):
        offset = (circuit - 1) * 495
        root = f"Heizung_Heizkreis{circuit}"
        installed = Dependency(root + "_Type", 13684 + offset, (1,))
        activity = _installed_activity(root, 13689 + offset, 13691 + offset)
        heating = Dependency(root + "_System", 13697 + offset, (0, 2))
        base = (
            activity,
            heating,
            RangeDependency(root + "_Relais1_Nr", 13764 + offset, 1, 100),
            RangeDependency(root + "_Sensor1_Nr", 13796 + offset, 1, 65),
        )
        summer = (
            *base,
            RangeDependency(root + "_Sensor2_Nr", 13800 + offset, 1, 65),
        )
        mode = root + "_Heizgrenze"
        mode_index = 13740 + offset
        flag = root + "_OHeizgrenze"
        flag_index = 13739 + offset
        for selector, alias, low, high, step in (
            (0, "_C", 0, 400, 10),
            (1, "_F", 320, 1040, 20),
        ):
            selected = Dependency("TemperatureHysteresisSelector", 60, (selector,))
            day = root + "_TSommerTag"
            night = root + "_TSommerNacht"
            day_index = 13741 + offset
            night_index = 13744 + offset
            day_mirror = (day, day_index, day + alias, day_index + selector + 1)
            night_mirror = (
                night,
                night_index,
                night + alias,
                night_index + selector + 1,
            )
            day_valid = raw_steps(day, day_index, low, high, step)
            night_valid = raw_steps(night, night_index, low, high, step)
            clock = tuple(
                raw_steps(root + "_" + suffix, index + offset, 0, 1425, 15)
                for suffix, index in (
                    ("tSommerTagEin", 13700),
                    ("tSommerTagAus", 13701),
                )
            )
            for current_mode in (0, 1):
                companions = (
                    (day_valid, night_valid, *clock) if current_mode else (day_valid,)
                )
                mirrors = (day_mirror, night_mirror) if current_mode else (day_mirror,)
                yield Setting(
                    flag,
                    flag_index,
                    f"Heating circuit {circuit} summer cut-off enabled",
                    "switch",
                    True,
                    installed_by=installed,
                    dependencies=(
                        *summer,
                        selected,
                        Dependency(mode, mode_index, (current_mode,)),
                    ),
                    compound_mirrors=mirrors,
                    requested_conditions=tuple(
                        RequestedCondition(1, (dep,)) for dep in companions
                    ),
                )
            yield Setting(
                mode,
                mode_index,
                f"Heating circuit {circuit} summer cut-off mode",
                "select",
                True,
                options=(("Day", 0), ("Day/Night", 1)),
                installed_by=installed,
                dependencies=(*summer, selected, Dependency(flag, flag_index, (1,))),
                compound_mirrors=(day_mirror, night_mirror),
                requested_conditions=(
                    RequestedCondition(0, (day_valid,)),
                    *(
                        RequestedCondition(1, (dep,))
                        for dep in (day_valid, night_valid, *clock)
                    ),
                ),
            )
        energy = root + "_Energiesparbetrieb"
        target = energy + "_dTAus"
        index = 14163 + offset
        for selector, alias, lo, hi, step in (
            (0, "_K", 10, 490, 10),
            (1, "_R", 20, 980, 20),
        ):
            yield Setting(
                root + "_OEnergiesparbetrieb",
                14158 + offset,
                f"Heating circuit {circuit} energy saving enabled",
                "switch",
                True,
                installed_by=installed,
                dependencies=(
                    *base,
                    RangeDependency(energy + "_Sensor1_Nr", 14160 + offset, 1, 65),
                    Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                ),
                compound_mirrors=(
                    (target, index, target + alias, index + selector + 1),
                ),
                requested_conditions=tuple(
                    RequestedCondition(1, (dep,))
                    for dep in (
                        raw_steps(target, index, lo, hi, step),
                        RangeDependency(energy + "_dtPause", 14166 + offset, 0, 60),
                        RangeDependency(energy + "_dtLaufzeit", 14167 + offset, 0, 60),
                    )
                ),
            )
        coupling = (
            (Dependency(root + "_Kopplung", 14039 + offset, (0,)),)
            if circuit != 1
            else ()
        )
        yield Setting(
            root + "_OUrlaub",
            14176 + offset,
            (
                "Heating circuit 1 automatic holiday participation (including coupled circuits)"
                if circuit == 1
                else f"Heating circuit {circuit} automatic holiday participation"
            ),
            "switch",
            True,
            installed_by=installed,
            dependencies=(
                activity,
                *coupling,
                Dependency("InbetriebnahmeAbgeschlossen", 68, (1,)),
                RangeDependency("Urlaubsfunktion_Tage", 19063, 0, 200),
                RangeDependency(root + "_Betriebsart", 14014 + offset, 0, 5),
            ),
        )

    for slot in range(1, 6):
        offset = (slot - 1) * 49
        root = f"Solar_Wf{slot}_ExtWT"
        target = root + "_ZieltemperaturSekundaer"
        rise = root + "_dTAnstieg"
        target_index = 4109 + offset
        rise_index = 4121 + offset
        for selector, alias, hysteresis, lo, hi, step, rlo, rhi, rstep in (
            (0, "_C", "_K", 150, 950, 10, 10, 300, 10),
            (1, "_F", "_R", 600, 2040, 20, 20, 600, 20),
        ):
            yield Setting(
                root + "_OZieltemperatur",
                4091 + offset,
                f"Solar exchanger {slot} target temperature enabled",
                "switch",
                True,
                installed_by=RangeDependency(
                    root + "_Sensor1_Nr", 4094 + offset, 1, 65
                ),
                dependencies=(
                    RangeDependency("Solar_Relais1_Nr", 3452, 1, 100),
                    SolarSelection(root + "_SpeicherMaske", 4089 + offset, stores=True),
                    RangeDependency(root + "_Relais1_Nr", 4102 + offset, 1, 100),
                    RangeDependency(root + "_Sensor2_Nr", 4098 + offset, 1, 65),
                    Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                ),
                compound_mirrors=(
                    (
                        target,
                        target_index,
                        target + alias,
                        target_index + selector + 1,
                    ),
                    (rise, rise_index, rise + hysteresis, rise_index + selector + 1),
                ),
                requested_conditions=(
                    RequestedCondition(
                        1, (raw_steps(target, target_index, lo, hi, step),)
                    ),
                    RequestedCondition(
                        1, (raw_steps(rise, rise_index, rlo, rhi, rstep),)
                    ),
                ),
            )


BX_PLUS_PROGRAM_OPTIONS = tuple(_installed_program_options())


def _thermal_option_settings():
    """Native installed thermal predicates, with valid companion settings."""
    for slot in range(1, 17):
        ao = (slot - 1) * 251
        ho = (slot - 1) * 151
        arrangement = f"Anlage_Wf{slot}"
        root = arrangement + "_Funktionsblock"
        heating = f"Heizung_Wf{slot}"
        arrangement_activity = _installed_activity(arrangement, 6566 + ao, 6568 + ao)
        output = RangeDependency(arrangement + "_Relais1_Nr", 6592 + ao, 1, 100)
        sensors = tuple(
            RangeDependency(
                f"{arrangement}_Sensor{sensor}_Nr",
                6576 + ao + 4 * (sensor - 1),
                1,
                65,
            )
            for sensor in range(1, 5)
        )
        for selector, temperature_alias, diff_alias, factor in (
            (0, "_C", "_K", 1),
            (1, "_F", "_R", 2),
        ):
            selected = Dependency("TemperatureHysteresisSelector", 60, (selector,))
            thermal_groups = _function_block_thermal_groups(arrangement, ao, selector)
            for suffix, index, label, inputs, companions, relations in thermal_groups:
                remaining = _remaining_function_block_predicates(
                    arrangement, ao, root + "_" + suffix
                )
                yield Setting(
                    root + "_" + suffix,
                    index,
                    f"Function block {slot} {label} enabled",
                    "switch",
                    True,
                    installed_by=Dependency(arrangement + "_Type", 6559 + ao, (9,)),
                    dependencies=(arrangement_activity, output, *inputs, selected),
                    compound_mirrors=tuple(
                        (name, idx, name + alias, idx + selector + 1)
                        for name, idx, alias, _, _, _ in companions
                    ),
                    requested_conditions=(
                        *(
                            RequestedCondition(1, (raw_steps(name, idx, lo, hi, step),))
                            for name, idx, _, lo, hi, step in companions
                        ),
                        *(RequestedCondition(1, (rule,)) for rule in relations),
                        RequestedCondition(
                            0,
                            (Dependency(root + "_" + suffix, index, (0,)), remaining),
                        ),
                    ),
                )

            prefix = arrangement + "_Feststoffkessel"
            target = prefix + "_Zieltemperatur_TZiel"
            index = 6682 + ao
            minimum, maximum = (300, 850) if selector == 0 else (860, 1860)
            yield Setting(
                prefix + "_OZieltemperatur",
                6681 + ao,
                f"Arrangement function {slot} solid fuel target temperature enabled",
                "switch",
                True,
                installed_by=Dependency(arrangement + "_Type", 6559 + ao, (6,)),
                dependencies=(arrangement_activity, output, *sensors[:3], selected),
                compound_mirrors=(
                    (target, index, target + temperature_alias, index + selector + 1),
                ),
                requested_conditions=(
                    RequestedCondition(
                        1, (raw_steps(target, index, minimum, maximum, 10 * factor),)
                    ),
                ),
            )

            prefix = heating + "_BwVorerwaermung"
            on, off = prefix + "_dTEin", prefix + "_dTAus"
            on_index, off_index = 11399 + ho, 11402 + ho
            yield Setting(
                prefix + "_ODifferenz",
                11398 + ho,
                f"Heating function {slot} DHW preheat differential enabled",
                "switch",
                True,
                installed_by=Dependency(heating + "_Type", 11266 + ho, (3,)),
                dependencies=(
                    _installed_activity(heating, 11273 + ho, 11275 + ho),
                    RangeDependency(heating + "_Relais1_Nr", 11321 + ho, 1, 100),
                    RangeDependency(heating + "_Sensor1_Nr", 11290 + ho, 1, 65),
                    RangeDependency(heating + "_Sensor2_Nr", 11294 + ho, 1, 65),
                    RangeDependency(heating + "_Sensor3_Nr", 11298 + ho, 1, 65),
                    RangeDependency(
                        heating + "_SensorDurchfluss1_Nr", 11315 + ho, 1, 65
                    ),
                    selected,
                ),
                compound_mirrors=(
                    (on, on_index, on + diff_alias, on_index + selector + 1),
                    (off, off_index, off + diff_alias, off_index + selector + 1),
                ),
                requested_conditions=(
                    RequestedCondition(
                        1,
                        (
                            raw_steps(
                                on, on_index, 10 * factor, 500 * factor, 5 * factor
                            ),
                        ),
                    ),
                    RequestedCondition(
                        1,
                        (
                            raw_steps(
                                off, off_index, 5 * factor, 495 * factor, 5 * factor
                            ),
                        ),
                    ),
                    RequestedCondition(
                        1, (PeerComparison(on, on_index, off, off_index, "gt"),)
                    ),
                ),
            )


BX_PLUS_THERMAL_OPTIONS = tuple(_thermal_option_settings())


def _weekly_timer_options():
    """Installed timer flags reuse native owner layout and allocation evidence."""
    for owner in WEEKLY_OWNERS:
        installed, *conditions = owner.conditions
        flag = next(dep for dep in conditions if dep.name.endswith("_OSchaltuhr"))
        context = tuple(dep for dep in conditions if dep != flag)
        root = owner.name.removesuffix("_SchaltuhrNr")
        reference = WeeklyProgram(owner.name, owner.index)
        enable = RequestedCondition(1, (replace(reference, require_days=True),))
        label = root.replace("_", " ") + " weekly timer enabled"
        if root.startswith("Anlage_Wf"):
            slot = int(root.removeprefix("Anlage_Wf"))
            ao = (slot - 1) * 251
            activity = _installed_activity(root, 6566 + ao, 6568 + ao)
            output = RangeDependency(root + "_Relais1_Nr", 6592 + ao, 1, 100)
            common = (activity, output, reference)
            yield Setting(
                flag.name,
                flag.index,
                label,
                "switch",
                True,
                installed_by=Dependency(installed.name, installed.index, (3, 5)),
                dependencies=(
                    *common,
                    RangeDependency(root + "_Sensor1_Nr", 6576 + ao, 1, 65),
                    RangeDependency(root + "_Sensor2_Nr", 6580 + ao, 1, 65),
                ),
                requested_conditions=(enable,),
            )
            for unit in (0, 1):
                selected = Dependency("TemperatureHysteresisSelector", 60, (unit,))
                yield Setting(
                    flag.name,
                    flag.index,
                    label,
                    "switch",
                    True,
                    installed_by=Dependency(installed.name, installed.index, (9,)),
                    dependencies=(*common, selected),
                    requested_conditions=(
                        enable,
                        RequestedCondition(
                            0,
                            (
                                Dependency(flag.name, flag.index, (0,)),
                                _remaining_function_block_predicates(
                                    root, ao, flag.name
                                ),
                            ),
                        ),
                    ),
                )
        elif root.startswith("Heizung_Wf"):
            slot = int(root.removeprefix("Heizung_Wf"))
            ho = (slot - 1) * 151
            yield Setting(
                flag.name,
                flag.index,
                label,
                "switch",
                True,
                installed_by=installed,
                dependencies=(
                    _installed_activity(root, 11273 + ho, 11275 + ho),
                    RangeDependency(root + "_NhRelais1_Nr", 11337 + ho, 1, 100),
                    RangeDependency(root + "_Sensor1_Nr", 11290 + ho, 1, 65),
                    AnyDependencies(
                        (
                            (
                                Dependency(
                                    root + "_ThBwErwaermung_Modus", 11378 + ho, (0,)
                                ),
                            ),
                            (
                                Dependency(
                                    root + "_ThBwErwaermung_Modus", 11378 + ho, (1,)
                                ),
                                RangeDependency(
                                    root + "_Sensor2_Nr", 11294 + ho, 1, 65
                                ),
                            ),
                        )
                    ),
                    reference,
                ),
                requested_conditions=(enable,),
            )
        else:
            circuit = int(root.split("_")[1].removeprefix("Heizkreis"))
            offset = (circuit - 1) * 495
            circuit_root = f"Heizung_Heizkreis{circuit}"
            yield Setting(
                flag.name,
                flag.index,
                label,
                "switch",
                True,
                installed_by=installed,
                dependencies=(
                    *context,
                    _installed_activity(circuit_root, 13689 + offset, 13691 + offset),
                    Dependency(circuit_root + "_System", 13697 + offset, (0, 2)),
                    reference,
                ),
                requested_conditions=(enable,),
            )


BX_PLUS_WEEKLY_TIMER_OPTIONS = tuple(_weekly_timer_options())


def _coordination_options():
    """Existing operational heating, cooling and solar suppression preferences."""

    def solar_options(installed, common, flag, target_flag, mask, label):
        selection = SolarSelection(mask[0], mask[1], stores=True)
        targets = tuple(replace(selection, target_unit=unit) for unit in (0, 1))
        solar = (
            RangeDependency("Solar_Kol1_Sensor1_Nr", 3536, 1, 65),
            RangeDependency("Solar_Relais1_Nr", 3452, 1, 100),
            selection,
        )
        # An already configured Tset condition must be valid before Solar off
        # can be enabled; the user can also choose ordinary solar suppression.
        yield Setting(
            flag[0],
            flag[1],
            label + " solar off enabled",
            "switch",
            True,
            installed_by=installed,
            dependencies=(*common, *solar),
            requested_conditions=(
                RequestedCondition(
                    1,
                    (
                        Dependency(target_flag[0], target_flag[1], (0,)),
                        AnyDependencies(
                            tuple(
                                (
                                    Dependency(target_flag[0], target_flag[1], (1,)),
                                    target,
                                )
                                for target in targets
                            )
                        ),
                    ),
                ),
            ),
        )
        yield Setting(
            target_flag[0],
            target_flag[1],
            label + " solar off set-temperature condition",
            "switch",
            True,
            installed_by=installed,
            dependencies=(
                *common,
                *solar,
                Dependency(flag[0], flag[1], (1,)),
            ),
            requested_conditions=(RequestedCondition(1, targets),),
        )

    for slot in range(1, 17):
        ho = (slot - 1) * 151
        root = f"Heizung_Wf{slot}"
        installed = Dependency(root + "_Type", 11266 + ho, (2,))
        common = (
            _installed_activity(root, 11273 + ho, 11275 + ho),
            RangeDependency(root + "_NhRelais1_Nr", 11337 + ho, 1, 100),
            RangeDependency(root + "_Sensor1_Nr", 11290 + ho, 1, 65),
            AnyDependencies(
                (
                    (Dependency(root + "_ThBwErwaermung_Modus", 11378 + ho, (0,)),),
                    (
                        Dependency(root + "_ThBwErwaermung_Modus", 11378 + ho, (1,)),
                        RangeDependency(root + "_Sensor2_Nr", 11294 + ho, 1, 65),
                    ),
                )
            ),
        )
        yield Setting(
            root + "_OUrlaubAus",
            11281 + ho,
            f"Heating function {slot} DHW off during holiday",
            "switch",
            True,
            installed_by=installed,
            dependencies=(
                *common,
                Dependency("InbetriebnahmeAbgeschlossen", 68, (1,)),
                RangeDependency("Urlaubsfunktion_Tage", 19063, 0, 200),
            ),
        )
        yield from solar_options(
            installed,
            common,
            (root + "_OSolarAus", 11282 + ho),
            (root + "_SolarAus_OTSoll", 11284 + ho),
            (root + "_SolarAus_SpeicherMaske", 11283 + ho),
            f"Heating function {slot} DHW",
        )
        so = (slot - 1) * 120
        root = f"Solar_Wf{slot}"
        selection = SolarSelection(
            root + "_NhUnterdrueckung_SpeicherMaske", 4461 + so, stores=True
        )
        yield Setting(
            root + "_NhUnterdrueckung_OSpSoll",
            4462 + so,
            f"Solar function {slot} backup suppression set-temperature condition",
            "switch",
            True,
            installed_by=Dependency(root + "_Type", 4409 + so, (6,)),
            dependencies=(
                _installed_activity(root, 4415 + so, 4417 + so),
                RangeDependency(root + "_Relais1_Nr", 4436 + so, 1, 100),
                RangeDependency("Solar_Kol1_Sensor1_Nr", 3536, 1, 65),
                RangeDependency("Solar_Relais1_Nr", 3452, 1, 100),
                selection,
            ),
            requested_conditions=(
                RequestedCondition(
                    1, tuple(replace(selection, target_unit=unit) for unit in (0, 1))
                ),
            ),
        )

    for circuit in range(1, 8):
        offset = (circuit - 1) * 495
        root = f"Heizung_Heizkreis{circuit}"
        prefix = root + "_Nachheizung"
        installed = Dependency(root + "_Type", 13684 + offset, (1,))
        activity = _installed_activity(root, 13689 + offset, 13691 + offset)
        common = (
            activity,
            Dependency(root + "_System", 13697 + offset, (0, 2)),
            Dependency(root + "_ONachheizung", 13705 + offset, (1,)),
            _installed_activity(prefix, 13708 + offset, 13710 + offset),
            RangeDependency(root + "_Relais6_Nr", 14003 + offset, 1, 100),
        )
        thermal = AnyDependencies(
            (
                (
                    Dependency(prefix + "_Modus", 13706 + offset, (0,)),
                    RangeDependency(root + "_Sensor4_Nr", 13804 + offset, 1, 65),
                ),
                (
                    Dependency(prefix + "_Modus", 13706 + offset, (1,)),
                    RangeDependency(root + "_Sensor4_Nr", 13804 + offset, 1, 65),
                    RangeDependency(root + "_Sensor5_Nr", 13808 + offset, 1, 65),
                ),
            )
        )
        for suffix, index, companion, companion_index, label in (
            ("OFruehstart", 13714, "tFruehstart", 13715, "start optimization"),
            ("OBlockierung", 13716, "tBlockierung", 13717, "stop optimization"),
        ):
            yield Setting(
                prefix + "_" + suffix,
                index + offset,
                f"Heating circuit {circuit} {label} enabled",
                "switch",
                True,
                installed_by=installed,
                dependencies=(*common, thermal),
                requested_conditions=(
                    RequestedCondition(
                        1,
                        (
                            RangeDependency(
                                prefix + "_" + companion,
                                companion_index + offset,
                                0,
                                300,
                            ),
                        ),
                    ),
                ),
            )
        yield from solar_options(
            installed,
            (
                *common,
                AnyDependencies(
                    (
                        *thermal.groups,
                        (Dependency(prefix + "_Modus", 13706 + offset, (2,)),),
                    )
                ),
            ),
            (prefix + "_OSolarAus", 14141 + offset),
            (prefix + "_SolarAus_OTSoll", 14143 + offset),
            (prefix + "_SolarAus_SpeicherMaske", 14142 + offset),
            f"Heating circuit {circuit} supplementary heating",
        )
        cooling = root + "_Kuehlung"
        yield Setting(
            cooling + "_OTimer",
            14098 + offset,
            f"Heating circuit {circuit} cooling daily timer enabled",
            "switch",
            True,
            installed_by=installed,
            dependencies=(
                activity,
                Dependency(root + "_System", 13697 + offset, (1, 2)),
                RangeDependency(cooling + "_Relais1_Nr", 14059 + offset, 1, 100),
            ),
            requested_conditions=tuple(
                RequestedCondition(
                    1,
                    (
                        raw_steps(
                            cooling + "_Timer_" + suffix, index + offset, 0, 1425, 15
                        ),
                    ),
                )
                for suffix, index in (("tEin", 14099), ("tAus", 14100))
            ),
        )


BX_PLUS_COORDINATION_OPTIONS = tuple(_coordination_options())


def _operating_mode_options():
    """Installed mode choices and options backed by assigned external inputs."""
    for slot in range(1, 17):
        offset = (slot - 1) * 151
        root = f"Heizung_Wf{slot}"
        installed = Dependency(root + "_Type", 11266 + offset, (2,))
        prefix = root + "_ThBwErwaermung"
        mode, mi = prefix + "_Modus", 11378 + offset
        secondary = RangeDependency(root + "_Sensor2_Nr", 11294 + offset, 1, 65)
        base = (
            _installed_activity(root, 11273 + offset, 11275 + offset),
            RangeDependency(root + "_NhRelais1_Nr", 11337 + offset, 1, 100),
            RangeDependency(root + "_Sensor1_Nr", 11290 + offset, 1, 65),
            AnyDependencies(
                (
                    (Dependency(prefix + "_OLadepumpe", 11375 + offset, (0,)),),
                    (
                        Dependency(prefix + "_OLadepumpe", 11375 + offset, (1,)),
                        RangeDependency(root + "_Relais2_Nr", 11329 + offset, 1, 100),
                    ),
                )
            ),
        )
        on, off = prefix + "_TEin", prefix + "_TAus"
        oi, ai = 11379 + offset, 11382 + offset
        for unit, alias, low, high, step in (
            (0, "_C", 0, 950, 10),
            (1, "_F", 320, 2040, 20),
        ):
            yield Setting(
                mode,
                mi,
                f"Heating function {slot} DHW heating mode",
                "select",
                True,
                options=(("Thermostat", 0), ("Zone", 1)),
                installed_by=installed,
                dependencies=(
                    *base,
                    Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                    raw_steps(on, oi, low, high - step, step),
                    raw_steps(off, ai, low + step, high, step),
                    AnyDependencies(((PeerComparison(off, ai, on, oi, "gt"),),)),
                ),
                compound_mirrors=(
                    (on, oi, on + alias, oi + unit + 1),
                    (off, ai, off + alias, ai + unit + 1),
                ),
                requested_conditions=(RequestedCondition(1, (secondary,)),),
            )
        for name, index, label, input_name, input_index in (
            (
                root + "_OBetriebsartenschalterAus",
                11287,
                "operating mode switch off option",
                root + "_SensorBetriebsartenschalter1_Nr",
                11307,
            ),
            (
                prefix + "_OManuelleAufheizung",
                11387,
                "manual heating input option",
                root + "_SensorSchalter1_Nr",
                11311,
            ),
        ):
            yield Setting(
                name,
                index + offset,
                f"Heating function {slot} {label}",
                "switch",
                True,
                installed_by=installed,
                dependencies=(
                    *base,
                    AnyDependencies(
                        (
                            (Dependency(mode, mi, (0,)),),
                            (Dependency(mode, mi, (1,)), secondary),
                        )
                    ),
                    RangeDependency(input_name, input_index + offset, 1, 65),
                ),
            )

    for circuit in range(1, 8):
        offset = (circuit - 1) * 495
        root = f"Heizung_Heizkreis{circuit}"
        installed = Dependency(root + "_Type", 13684 + offset, (1,))
        active = _installed_activity(root, 13689 + offset, 13691 + offset)
        flow = RangeDependency(root + "_Sensor1_Nr", 13796 + offset, 1, 65)
        outdoor = RangeDependency(root + "_Sensor2_Nr", 13800 + offset, 1, 65)
        pump = RangeDependency(root + "_Relais1_Nr", 13764 + offset, 1, 100)
        reference = WeeklyProgram(root + "_SchaltuhrNr", 13817 + offset)
        correction = root + "_dTNachtkorrektur"
        ci = 13730 + offset
        coupling = (
            (Dependency(root + "_Kopplung", 14039 + offset, (0,)),)
            if circuit != 1
            else ()
        )
        for unit, alias, factor in ((0, "_K", 1), (1, "_R", 2)):
            yield Setting(
                root + "_ModusSchaltuhr",
                13704 + offset,
                f"Heating circuit {circuit} weekly timer mode",
                "select",
                True,
                options=(("Day/Night", 0), ("Day/Off", 1)),
                installed_by=installed,
                dependencies=(
                    active,
                    flow,
                    pump,
                    *coupling,
                    Dependency(root + "_System", 13697 + offset, (0, 2)),
                    Dependency(root + "_Heizsystem", 13978 + offset, (1, 2, 3, 5)),
                    Dependency(root + "_OSchaltuhr", 13703 + offset, (1,)),
                    Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                    reference,
                ),
                requested_conditions=(
                    RequestedCondition(0, (replace(reference, require_days=True),)),
                    RequestedCondition(1, (replace(reference, require_days=True),)),
                    RequestedCondition(
                        0,
                        (
                            raw_steps(
                                correction, ci, -200 * factor, 300 * factor, 10 * factor
                            ),
                        ),
                    ),
                    RequestedCondition(
                        0,
                        (
                            PeerComparison(
                                correction, ci, correction + alias, ci + unit + 1, "eq"
                            ),
                        ),
                    ),
                ),
            )
        cooling = root + "_Kuehlung"
        threshold = cooling + "_Aussen_TAussen"
        ti = 14072 + offset
        outside = AnyDependencies(
            tuple(
                (
                    outdoor,
                    Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                    raw_steps(threshold, ti, lo, hi, step),
                    PeerComparison(
                        threshold, ti, threshold + alias, ti + unit + 1, "eq"
                    ),
                )
                for unit, alias, lo, hi, step in (
                    (0, "_C", 200, 400, 10),
                    (1, "_F", 680, 1040, 20),
                )
            )
        )
        external = RangeDependency(
            cooling + "_ExtSchalter_Sensor1_Nr", 14068 + offset, 1, 65
        )
        yield Setting(
            cooling + "_Modus",
            14066 + offset,
            f"Heating circuit {circuit} cooling trigger",
            "select",
            True,
            options=(("Outdoor", 0), ("External switch", 1), ("Both", 2)),
            installed_by=installed,
            dependencies=(
                active,
                flow,
                Dependency(root + "_System", 13697 + offset, (1, 2)),
                RangeDependency(cooling + "_Relais1_Nr", 14059 + offset, 1, 100),
            ),
            requested_conditions=(
                RequestedCondition(0, (outside,)),
                RequestedCondition(1, (external,)),
                RequestedCondition(2, (outside,)),
                RequestedCondition(2, (external,)),
            ),
        )

    for slot in range(1, 4):
        offset = (slot - 1) * 14
        root = f"Solar_Kol{slot}"
        target, ti = root + "_Tmin", 3539 + offset
        systems = tuple(sorted(s for s in BX_PLUS_SOLAR_SYSTEMS if s // 10000 >= slot))
        for unit, alias, lo, hi, step in (
            (0, "_C", 100, 900, 10),
            (1, "_F", 500, 1940, 20),
        ):
            yield Setting(
                root + "_Omin",
                3533 + offset,
                f"Solar collector {slot} minimum temperature enabled",
                "switch",
                True,
                installed_by=RangeDependency(
                    root + "_Sensor1_Nr", 3536 + offset, 1, 65
                ),
                dependencies=(
                    Dependency("Solar_SystemId", 3416, systems),
                    RangeDependency("Solar_Relais1_Nr", 3452, 1, 100),
                    Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                ),
                compound_mirrors=((target, ti, target + alias, ti + unit + 1),),
                requested_conditions=(
                    RequestedCondition(1, (raw_steps(target, ti, lo, hi, step),)),
                ),
            )


BX_PLUS_OPERATING_MODE_OPTIONS = tuple(_operating_mode_options())


def _unit_value(name, index, selector, alias, low, high, step):
    """Selected-unit preference evidence without changing its native value."""
    return (
        raw_steps(name, index, low, high, step),
        PeerComparison(name, index, name + alias, index + selector + 1, "eq"),
    )


def _room_sensor_groups(root, base):
    """Complete sensor-type room setup, including its optional weekly program."""
    groups = []
    for unit, ta, da, low, high, step, factor in (
        (0, "_C", "_K", 100, 300, 10, 1),
        (1, "_F", "_R", 500, 860, 20, 2),
    ):
        sensor = (
            Dependency(root + "_Typ", base + 4, (0,)),
            RangeDependency(root + "_Sensor1_Nr", base + 15, 1, 65),
            Dependency("TemperatureHysteresisSelector", 60, (unit,)),
            *_unit_value(root + "_TRaum", base + 5, unit, ta, low, high, step),
            *_unit_value(
                root + "_dTRaum", base + 8, unit, da, 5 * factor, 200 * factor, factor
            ),
        )
        groups.extend(
            (
                (*sensor, Dependency(root + "_OSchaltuhr", base + 2, (0,))),
                (
                    *sensor,
                    Dependency(root + "_OSchaltuhr", base + 2, (1,)),
                    WeeklyProgram(root + "_SchaltuhrNr", base + 30, True),
                    *_unit_value(
                        root + "_dTAbsenkung",
                        base + 11,
                        unit,
                        da,
                        10 * factor,
                        200 * factor,
                        10 * factor,
                    ),
                ),
            )
        )
    return tuple(groups)


def _room_thermal_controls():
    """Documented RTH, pump and thermal regulation controls of installed functions."""
    for circuit in range(1, 8):
        offset = (circuit - 1) * 495
        root = f"Heizung_Heizkreis{circuit}"
        installed = Dependency(root + "_Type", 13684 + offset, (1,))
        common = (
            _installed_activity(root, 13689 + offset, 13691 + offset),
            Dependency(root + "_System", 13697 + offset, (0, 2)),
            RangeDependency(root + "_Relais1_Nr", 13764 + offset, 1, 100),
        )
        rooms = []
        for room in range(1, 6):
            prefix = f"{root}_Raumthermostat{room}"
            base = 13819 + offset + (room - 1) * 32
            sensor = _room_sensor_groups(prefix, base)
            switch = (
                Dependency(prefix + "_Typ", base + 4, (1,)),
                RangeDependency(prefix + "_SensorSchalter1_Nr", base + 19, 1, 65),
            )
            rooms.append((prefix, base, sensor, switch))
        for prefix, base, sensor, switch in rooms:
            mode = prefix + "_Aktiviert"
            # RTH's two documented operating states are distinct from the
            # generic ActivityMode storage enumeration. No input assignment
            # exists for a separate activity switch in the room structure.
            remaining_sensor = AnyDependencies(
                tuple(
                    (
                        Dependency(other + "_Option", oi, (1,)),
                        Dependency(other + "_Aktiviert", oi + 1, (1,)),
                        *group,
                    )
                    for other, oi, other_sensor, _ in rooms
                    if other != prefix
                    for group in other_sensor
                )
            )
            yield Setting(
                mode,
                base + 1,
                f"{prefix.replace('_', ' ')} temporary activation",
                "select",
                True,
                options=(("Deactivated", 0), ("Activated", 1)),
                native_options=(0, 1, 2),
                installed_by=installed,
                dependencies=(
                    *common,
                    Dependency(prefix + "_Option", base, (1,)),
                    AnyDependencies(
                        (
                            (
                                Dependency(prefix + "_Typ", base + 4, (0,)),
                                RangeDependency(
                                    prefix + "_Sensor1_Nr", base + 15, 1, 65
                                ),
                            ),
                            switch,
                        )
                    ),
                ),
                requested_conditions=(
                    RequestedCondition(1, (AnyDependencies((*sensor, switch)),)),
                    RequestedCondition(
                        0,
                        (
                            Dependency(mode, base + 1, (0,)),
                            Dependency(root + "_Heizsystem", 13978 + offset, (1, 2, 3)),
                            Dependency(prefix + "_Typ", base + 4, (1,)),
                            remaining_sensor,
                        ),
                    ),
                ),
            )
        active_rooms = AnyDependencies(
            tuple(
                (
                    Dependency(prefix + "_Option", base, (1,)),
                    Dependency(prefix + "_Aktiviert", base + 1, (1,)),
                    *group,
                )
                for prefix, base, sensor, switch in rooms
                for group in (*sensor, switch)
            )
        )
        yield Setting(
            root + "_RTH_HKaus",
            14041 + offset,
            f"Heating circuit {circuit} room thermostat heating-off option",
            "switch",
            True,
            installed_by=installed,
            dependencies=common,
            requested_conditions=(RequestedCondition(1, (active_rooms,)),),
        )
        prefix = root + "_Nachheizung"
        mi = 13706 + offset
        on, off = prefix + "_dTEin", prefix + "_dTAus"
        oi, ai = 13747 + offset, 13750 + offset
        thermal = AnyDependencies(
            tuple(
                (
                    RangeDependency(root + "_Sensor4_Nr", 13804 + offset, 1, 65),
                    Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                    *_unit_value(
                        on, oi, unit, alias, -150 * factor, 445 * factor, 5 * factor
                    ),
                    *_unit_value(
                        off, ai, unit, alias, -145 * factor, 450 * factor, 5 * factor
                    ),
                    PeerComparison(off, ai, on, oi, "gt"),
                )
                for unit, alias, factor in ((0, "_K", 1), (1, "_R", 2))
            )
        )
        yield Setting(
            prefix + "_Modus",
            mi,
            f"Heating circuit {circuit} supplementary heating mode",
            "select",
            True,
            options=(("Thermostat", 0), ("Zone", 1), ("On/Off", 2)),
            installed_by=installed,
            dependencies=(
                *common,
                Dependency(root + "_ONachheizung", 13705 + offset, (1,)),
                _installed_activity(prefix, 13708 + offset, 13710 + offset),
                RangeDependency(root + "_Relais6_Nr", 14003 + offset, 1, 100),
            ),
            requested_conditions=(
                RequestedCondition(0, (thermal,)),
                RequestedCondition(1, (thermal,)),
                RequestedCondition(
                    1, (RangeDependency(root + "_Sensor5_Nr", 13808 + offset, 1, 65),)
                ),
            ),
        )

    for slot in (1, 2):
        offset = (slot - 1) * 29
        root = f"Heizung_RelaisPumpe{slot}"
        installed = Dependency(root + "_Type", 11166 + offset, (2,))
        for phase, mode, ti, duration in (
            ("Anlauf", 11178, 11179, 11182),
            ("Nachlauf", 11183, 11184, 11187),
        ):
            target = f"{root}_{phase}_T{phase}"
            thermal = AnyDependencies(
                tuple(
                    (
                        Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                        *_unit_value(target, ti + offset, unit, alias, lo, hi, step),
                        RangeDependency(
                            root + "_AnlaufNachlauf_Sensor1_Nr", 11189 + offset, 1, 65
                        ),
                    )
                    for unit, alias, lo, hi, step in (
                        (0, "_C", 100, 900, 10),
                        (1, "_F", 500, 1940, 20),
                    )
                )
            )
            yield Setting(
                f"{root}_{phase}_Modus",
                mode + offset,
                f"Heating pump {slot} {phase} mode",
                "select",
                True,
                options=(("None", 0), ("Temperature", 1), ("Time", 2)),
                installed_by=installed,
                dependencies=(
                    Dependency(root + "_Aktiviert_Modus", 11169 + offset, (1,)),
                    RangeDependency(root + "_Relais1_Nr", 11171 + offset, 1, 100),
                ),
                requested_conditions=(
                    RequestedCondition(1, (thermal,)),
                    RequestedCondition(
                        2,
                        (
                            RangeDependency(
                                f"{root}_{phase}_dt{phase}", duration + offset, 0, 300
                            ),
                        ),
                    ),
                ),
            )

    for slot in range(1, 17):
        offset = (slot - 1) * 151
        root = f"Heizung_Wf{slot}"
        prefix = root + "_BwVorerwaermung"
        common = (
            _installed_activity(root, 11273 + offset, 11275 + offset),
            RangeDependency(root + "_Relais1_Nr", 11321 + offset, 1, 100),
            RangeDependency(root + "_Sensor1_Nr", 11290 + offset, 1, 65),
            RangeDependency(root + "_SensorDurchfluss1_Nr", 11315 + offset, 1, 65),
            AnyDependencies(
                (
                    (Dependency(prefix + "_OVentil", 11388 + offset, (0,)),),
                    (
                        Dependency(prefix + "_OVentil", 11388 + offset, (1,)),
                        RangeDependency(root + "_Relais2_Nr", 11329 + offset, 1, 100),
                    ),
                )
            ),
            AnyDependencies(
                (
                    (Dependency(prefix + "_ODifferenz", 11398 + offset, (0,)),),
                    (
                        Dependency(prefix + "_ODifferenz", 11398 + offset, (1,)),
                        RangeDependency(root + "_Sensor2_Nr", 11294 + offset, 1, 65),
                        RangeDependency(root + "_Sensor3_Nr", 11298 + offset, 1, 65),
                    ),
                )
            ),
        )
        for suffix, index, label, variants in (
            (
                "TMax",
                11389,
                "temperature target",
                (
                    (0, "_C", "°C", ("20", "90", "1", "0.1")),
                    (1, "_F", "°F", ("68", "194", "2", "0.1")),
                ),
            ),
            (
                "dTMax",
                11394,
                "speed-regulation hysteresis",
                (
                    (0, "_K", "K", ("0.5", "10", "0.5", "0.1")),
                    (1, "_R", "°R", ("1", "20", "1", "0.1")),
                ),
            ),
        ):
            name = prefix + "_" + suffix
            for selector, alias, unit, limits in variants:
                yield Setting(
                    name,
                    index + offset,
                    f"Heating function {slot} DHW preheat {label}",
                    "number",
                    True,
                    limits=limits,
                    unit=unit,
                    installed_by=Dependency(root + "_Type", 11266 + offset, (3,)),
                    dependencies=(
                        *common,
                        Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                    ),
                    compound_mirrors=(
                        (
                            name,
                            index + offset,
                            name + alias,
                            index + offset + selector + 1,
                        ),
                    ),
                )


BX_PLUS_ROOM_THERMAL_CONTROLS = tuple(_room_thermal_controls())


def _activity_setting(root, index, installed, requirements):
    """Ordinary native activity, never allocation or direct actor control."""
    ready = AnyDependencies((requirements,))
    return Setting(
        root + "_Aktiviert_Modus",
        index,
        root.replace("_", " ") + " activity",
        "select",
        True,
        options=(("Deactivated", 0), ("Activated", 1), ("External switch", 2)),
        installed_by=installed,
        requested_conditions=(
            RequestedCondition(1, (ready,)),
            RequestedCondition(2, (ready,)),
            RequestedCondition(
                2,
                (
                    RangeDependency(
                        root + "_Aktiviert_SensorSchalter_Nr", index + 2, 1, 65
                    ),
                ),
            ),
        ),
    )


def _configured_timer(root, flag, reference):
    return AnyDependencies(
        (
            (Dependency(root + "_OSchaltuhr", flag, (0,)),),
            (
                Dependency(root + "_OSchaltuhr", flag, (1,)),
                WeeklyProgram(root + "_SchaltuhrNr", reference, True),
            ),
        )
    )


def _activity_thermal(root, rows, ordered=()):
    """Validate the already configured native selected-unit companions."""
    return AnyDependencies(
        tuple(
            (
                Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                *(
                    dep
                    for suffix, index, c, f, delta in rows
                    for dep in _unit_value(
                        root + "_" + suffix,
                        index,
                        unit,
                        ("_K", "_R")[unit] if delta else ("_C", "_F")[unit],
                        *(c if unit == 0 else f),
                    )
                ),
                *(
                    PeerComparison(root + "_" + high, hi, root + "_" + low, lo, "gt")
                    for high, hi, low, lo in ordered
                ),
            )
            for unit in (0, 1)
        )
    )


def _installed_function_activity():
    """Expand the shared native activity evaluator across evidenced contexts."""
    for slot in range(1, 17):
        ao = (slot - 1) * 251
        root = f"Anlage_Wf{slot}"
        sensor = RangeDependency(root + "_Sensor1_Nr", 6576 + ao, 1, 65)
        secondary = RangeDependency(root + "_Sensor2_Nr", 6580 + ao, 1, 65)
        output = RangeDependency(root + "_Relais1_Nr", 6592 + ao, 1, 100)
        timer = _configured_timer(root, 6574 + ao, 6620 + ao)
        parallel = root + "_Parallelrelais"
        yield _activity_setting(
            root,
            6566 + ao,
            Dependency(root + "_Type", 6559 + ao, (1,)),
            (
                ActorReferences(
                    root + "_Relais1_Nr",
                    6592 + ao,
                    ((root + "_Bezugsrelais1_Nr", 6616 + ao),),
                ),
                *(
                    AnyDependencies(
                        (
                            (Dependency(parallel + flag, index + ao, (0,)),),
                            (
                                Dependency(parallel + flag, index + ao, (1,)),
                                RangeDependency(
                                    parallel + duration, index + 1 + ao, 1, 30
                                ),
                            ),
                        )
                    )
                    for flag, duration, index in (
                        ("_ONachlauf", "_dtNachlauf", 6621),
                        ("_OVerzoegerung", "_dtVerzoegerung", 6623),
                    )
                ),
            ),
        )
        # These are variants of the same installed activity parameter,
        # not allocation, manual relay overrides or new semantic identities.
        solid = root + "_Feststoffkessel"
        yield _activity_setting(
            root,
            6566 + ao,
            Dependency(root + "_Type", 6559 + ao, (6,)),
            (
                sensor,
                secondary,
                output,
                _activity_thermal(
                    solid,
                    (
                        ("dTEin", 6663 + ao, (20, 300, 10), (40, 600, 20), True),
                        ("dTAus", 6666 + ao, (10, 290, 10), (20, 580, 20), True),
                        ("dTSoll", 6669 + ao, (30, 400, 10), (60, 800, 20), True),
                        ("TMax", 6672 + ao, (40, 950, 10), (400, 2040, 20), False),
                        ("TMin", 6675 + ao, (40, 950, 10), (400, 2040, 20), False),
                        ("Anstieg", 6678 + ao, (10, 200, 5), (20, 400, 10), True),
                    ),
                    (
                        ("dTEin", 6663 + ao, "dTAus", 6666 + ao),
                        ("dTSoll", 6669 + ao, "dTEin", 6663 + ao),
                    ),
                ),
                _enabled_activity_option(
                    Dependency(solid + "_OZieltemperatur", 6681 + ao, (1,)),
                    (
                        RangeDependency(root + "_Sensor3_Nr", 6584 + ao, 1, 65),
                        _activity_thermal(
                            solid,
                            (
                                (
                                    "Zieltemperatur_TZiel",
                                    6682 + ao,
                                    (300, 850, 10),
                                    (860, 1860, 20),
                                    False,
                                ),
                            ),
                        ),
                    ),
                ),
                _enabled_activity_option(
                    Dependency(solid + "_OMischer", 6685 + ao, (1,)),
                    (
                        RangeDependency(root + "_Sensor4_Nr", 6588 + ao, 1, 65),
                        RangeDependency(root + "_Relais2_Nr", 6600 + ao, 1, 100),
                        RangeDependency(root + "_Relais3_Nr", 6608 + ao, 1, 100),
                        *(
                            PeerComparison(root + a, i + ao, root + b, j + ao, "ne")
                            for a, i, b, j in (
                                ("_Relais1_Nr", 6592, "_Relais2_Nr", 6600),
                                ("_Relais1_Nr", 6592, "_Relais3_Nr", 6608),
                                ("_Relais2_Nr", 6600, "_Relais3_Nr", 6608),
                            )
                        ),
                        _activity_thermal(
                            solid,
                            (
                                (
                                    "Mischer_dTAuf",
                                    6686 + ao,
                                    (5, 300, 5),
                                    (10, 600, 10),
                                    True,
                                ),
                                (
                                    "Mischer_dTZu",
                                    6689 + ao,
                                    (0, 295, 5),
                                    (10, 590, 10),
                                    True,
                                ),
                            ),
                        ),
                        RangeDependency(
                            solid + "_Mischer_dtIntervall", 6692 + ao, 1, 20
                        ),
                    ),
                ),
            ),
        )
        block = root + "_Funktionsblock"
        predicates = tuple(_function_block_predicates(root, ao))
        yield _activity_setting(
            root,
            6566 + ao,
            Dependency(root + "_Type", 6559 + ao, (9,)),
            (
                output,
                *(
                    _enabled_activity_option(flag, requirements)
                    for flag, *requirements in predicates
                ),
                AnyDependencies(predicates),
                _enabled_activity_option(
                    Dependency(block + "_OMindestausschaltzeit", 6743 + ao, (1,)),
                    (
                        RangeDependency(
                            block + "_dtMindestausschaltzeit", 6744 + ao, 1, 1439
                        ),
                    ),
                ),
            ),
        )
        preheat = root + "_Ruecklaufanhebung"
        mixing = root + "_RLBeimischung"
        for kind, extra in (
            (
                8,
                (
                    secondary,
                    _activity_thermal(
                        preheat,
                        (
                            ("dTEin", 6695 + ao, (20, 300, 5), (40, 600, 10), True),
                            ("dTAus", 6698 + ao, (10, 290, 5), (20, 580, 10), True),
                        ),
                        (("dTEin", 6695 + ao, "dTAus", 6698 + ao),),
                    ),
                    AnyDependencies(
                        (
                            (Dependency(preheat + "_OSommerAus", 6694 + ao, (0,)),),
                            (
                                Dependency(preheat + "_OSommerAus", 6694 + ao, (1,)),
                                RangeDependency(root + "_Sensor3_Nr", 6584 + ao, 1, 65),
                                _activity_thermal(
                                    preheat,
                                    (
                                        (
                                            "TSommerAus",
                                            6701 + ao,
                                            (100, 600, 10),
                                            (500, 1400, 20),
                                            False,
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            (
                11,
                (
                    secondary,
                    RangeDependency(root + "_Sensor3_Nr", 6584 + ao, 1, 65),
                    RangeDependency(root + "_Relais2_Nr", 6600 + ao, 1, 100),
                    PeerComparison(
                        root + "_Relais1_Nr",
                        6592 + ao,
                        root + "_Relais2_Nr",
                        6600 + ao,
                        "ne",
                    ),
                    RangeDependency(mixing + "_Mischerstellzeit", 6772 + ao, 1, 20),
                    _activity_thermal(
                        mixing,
                        (
                            ("dTEin", 6759 + ao, (10, 250, 5), (20, 500, 10), True),
                            ("dTAus", 6762 + ao, (5, 240, 5), (10, 480, 10), True),
                            (
                                "dTSoll",
                                6765 + ao,
                                (-200, 250, 10),
                                (-400, 500, 20),
                                True,
                            ),
                            (
                                "TMax_Kesselruecklauf",
                                6768 + ao,
                                (100, 800, 10),
                                (500, 1760, 20),
                                False,
                            ),
                        ),
                        (("dTEin", 6759 + ao, "dTAus", 6762 + ao),),
                    ),
                    AnyDependencies(
                        (
                            (
                                Dependency(
                                    mixing + "_OHeizkreisIntern", 6782 + ao, (0,)
                                ),
                                RangeDependency(
                                    mixing + "_Mischerlaufzeit", 6771 + ao, 10, 600
                                ),
                                raw_steps(
                                    mixing + "_Justierzeit", 6773 + ao, 0, 1380, 60
                                ),
                            ),
                            (
                                Dependency(
                                    mixing + "_OHeizkreisIntern", 6782 + ao, (1,)
                                ),
                                FunctionSelection(
                                    mixing + "_HeizkreisInternMaske",
                                    6783 + ao,
                                    heating=True,
                                ),
                            ),
                        )
                    ),
                ),
            ),
            (
                2,
                (
                    RangeDependency(root + "_Relais2_Nr", 6600 + ao, 1, 100),
                    PeerComparison(
                        root + "_Relais1_Nr",
                        6592 + ao,
                        root + "_Relais2_Nr",
                        6600 + ao,
                        "ne",
                    ),
                    RangeDependency(root + "_Mischer_dtIntervall", 6625 + ao, 1, 20),
                    _activity_thermal(
                        root + "_Mischer",
                        (("TZiel", 6629 + ao, (0, 1300, 10), (320, 2660, 20), False),),
                    ),
                ),
            ),
            (
                3,
                (
                    secondary,
                    timer,
                    _activity_thermal(
                        root + "_Boilerladung",
                        (
                            (
                                "TBoilerEin",
                                6632 + ao,
                                (0, 940, 10),
                                (320, 2020, 20),
                                False,
                            ),
                            (
                                "TBoilerAus",
                                6635 + ao,
                                (10, 950, 10),
                                (340, 2040, 20),
                                False,
                            ),
                        ),
                        (("TBoilerAus", 6635 + ao, "TBoilerEin", 6632 + ao),),
                    ),
                ),
            ),
            (
                5,
                (
                    secondary,
                    timer,
                    _activity_thermal(
                        root + "_Waermeaustausch",
                        (
                            ("dTEin", 6639 + ao, (10, 300, 5), (20, 600, 10), True),
                            ("dTAus", 6642 + ao, (5, 295, 5), (10, 590, 10), True),
                            ("dTSoll", 6645 + ao, (15, 400, 5), (30, 800, 10), True),
                            ("TMax", 6651 + ao, (100, 950, 10), (500, 2040, 20), False),
                            ("TMin", 6654 + ao, (100, 950, 10), (500, 2040, 20), False),
                            ("HMinMax", 6657 + ao, (5, 100, 5), (10, 200, 10), True),
                        ),
                        (
                            ("dTEin", 6639 + ao, "dTAus", 6642 + ao),
                            ("dTSoll", 6645 + ao, "dTEin", 6639 + ao),
                        ),
                    ),
                ),
            ),
        ):
            yield _activity_setting(
                root,
                6566 + ao,
                Dependency(root + "_Type", 6559 + ao, (kind,)),
                (sensor, output, *extra),
            )

        ho = (slot - 1) * 151
        root = f"Heizung_Wf{slot}"
        sensor = RangeDependency(root + "_Sensor1_Nr", 11290 + ho, 1, 65)
        secondary = RangeDependency(root + "_Sensor2_Nr", 11294 + ho, 1, 65)
        output = RangeDependency(root + "_Relais1_Nr", 11321 + ho, 1, 100)
        optional_output = RangeDependency(root + "_Relais2_Nr", 11329 + ho, 1, 100)
        prefix = root + "_ThBwErwaermung"
        yield _activity_setting(
            root,
            11273 + ho,
            Dependency(root + "_Type", 11266 + ho, (2,)),
            (
                sensor,
                RangeDependency(root + "_NhRelais1_Nr", 11337 + ho, 1, 100),
                AnyDependencies(
                    (
                        (Dependency(prefix + "_Modus", 11378 + ho, (0,)),),
                        (Dependency(prefix + "_Modus", 11378 + ho, (1,)), secondary),
                    )
                ),
                AnyDependencies(
                    (
                        (Dependency(prefix + "_OLadepumpe", 11375 + ho, (0,)),),
                        (
                            Dependency(prefix + "_OLadepumpe", 11375 + ho, (1,)),
                            optional_output,
                        ),
                    )
                ),
                _configured_timer(root, 11288 + ho, 11346 + ho),
                _activity_thermal(
                    prefix,
                    (
                        ("TEin", 11379 + ho, (0, 940, 10), (320, 2020, 20), False),
                        ("TAus", 11382 + ho, (10, 950, 10), (340, 2040, 20), False),
                    ),
                    (("TAus", 11382 + ho, "TEin", 11379 + ho),),
                ),
            ),
        )
        prefix = root + "_BwVorerwaermung"
        yield _activity_setting(
            root,
            11273 + ho,
            Dependency(root + "_Type", 11266 + ho, (3,)),
            (
                sensor,
                output,
                RangeDependency(root + "_SensorDurchfluss1_Nr", 11315 + ho, 1, 65),
                AnyDependencies(
                    (
                        (Dependency(prefix + "_OVentil", 11388 + ho, (0,)),),
                        (
                            Dependency(prefix + "_OVentil", 11388 + ho, (1,)),
                            optional_output,
                        ),
                    )
                ),
                AnyDependencies(
                    (
                        (Dependency(prefix + "_ODifferenz", 11398 + ho, (0,)),),
                        (
                            Dependency(prefix + "_ODifferenz", 11398 + ho, (1,)),
                            secondary,
                            RangeDependency(root + "_Sensor3_Nr", 11298 + ho, 1, 65),
                            _activity_thermal(
                                prefix,
                                (
                                    (
                                        "dTEin",
                                        11399 + ho,
                                        (10, 500, 5),
                                        (20, 1000, 10),
                                        True,
                                    ),
                                    (
                                        "dTAus",
                                        11402 + ho,
                                        (5, 495, 5),
                                        (10, 990, 10),
                                        True,
                                    ),
                                ),
                                (("dTEin", 11399 + ho, "dTAus", 11402 + ho),),
                            ),
                        ),
                    )
                ),
                _activity_thermal(
                    prefix,
                    (
                        ("TMax", 11389 + ho, (200, 900, 10), (680, 1940, 20), False),
                        ("dTMax", 11394 + ho, (5, 100, 5), (10, 200, 10), True),
                    ),
                ),
            ),
        )
        prefix = root + "_Zirkulation"
        variant = prefix + "_Variante"
        thermal = (
            sensor,
            _activity_thermal(
                prefix,
                (
                    ("TEin", 11408 + ho, (100, 590, 10), (500, 1380, 20), False),
                    ("TAus", 11411 + ho, (110, 600, 10), (520, 1400, 20), False),
                ),
                (("TAus", 11411 + ho, "TEin", 11408 + ho),),
            ),
        )
        timer = (WeeklyProgram(root + "_SchaltuhrNr", 11346 + ho, True),)
        demand = (
            RangeDependency(root + "_SensorSchalter1_Nr", 11311 + ho, 1, 65),
            raw_steps(prefix + "_dtLaufzeit", 11406 + ho, 60, 900, 15),
            raw_steps(prefix + "_dtPausenzeit", 11407 + ho, 10, 60, 1),
            raw_steps(prefix + "_dtVerzoegerung", 11414 + ho, 0, 3, 1),
        )
        # Native Type 4 derives the applicable predicates from its variant,
        # not from the separate DHW timer flag. Preserve the installed variant.
        circulation = _activity_setting(
            root,
            11273 + ho,
            Dependency(root + "_Type", 11266 + ho, (4,)),
            (
                output,
                AnyDependencies(
                    tuple(
                        (Dependency(variant, 11405 + ho, (mode,)), *requirements)
                        for mode, requirements in enumerate(
                            (thermal, timer, thermal + timer, demand, demand + timer)
                        )
                    )
                ),
            ),
        )
        yield replace(
            circulation,
            dependencies=(Dependency(variant, 11405 + ho, (0, 1, 2, 3, 4)),),
        )

        so = (slot - 1) * 120
        root = f"Solar_Wf{slot}"
        for kind, name, index in (
            (6, "NhUnterdrueckung", 4461),
            (7, "Parallelrelais", 4464),
        ):
            yield _activity_setting(
                root,
                4415 + so,
                Dependency(root + "_Type", 4409 + so, (kind,)),
                (
                    RangeDependency(root + "_Relais1_Nr", 4436 + so, 1, 100),
                    RangeDependency("Solar_Relais1_Nr", 3452, 1, 100),
                    RangeDependency("Solar_Kol1_Sensor1_Nr", 3536, 1, 65),
                    SolarSelection(
                        root + "_" + name + "_SpeicherMaske", index + so, stores=True
                    ),
                ),
            )

    for slot in range(1, 8):
        offset = (slot - 1) * 133
        root = f"Wmz{slot}"
        # The controller owns activity even when the telemetry meter vanishes.
        measured = _activity_setting(
            root,
            17263 + offset,
            Dependency(root + "_Type", 17260 + offset, (1,)),
            (
                RangeDependency(root + "_Sensor1_Nr", 17359 + offset, 1, 65),
                RangeDependency(root + "_Sensor2_Nr", 17363 + offset, 1, 65),
                RangeDependency(root + "_Sensor3_Nr", 17367 + offset, 1, 65),
            ),
        )
        yield replace(
            measured,
            dependencies=(
                Dependency(root + "_OVolumenstromSensor", 17270 + offset, (1,)),
                Dependency(root + "_OBezugsrelais1", 17371 + offset, (0,)),
            ),
        )
        yield _activity_setting(
            root,
            17263 + offset,
            Dependency(root + "_Type", 17260 + offset, (2,)),
            (
                RangeDependency(
                    root + "_Impulszaehler_Sensor1_Nr", 17379 + offset, 1, 65
                ),
            ),
        )


def _dedicated_solar_activity():
    """Activity of assigned native solar functions, never install or reassign."""
    topology = Dependency("Solar_SystemId", 3416, tuple(sorted(BX_PLUS_SOLAR_SYSTEMS)))
    output = RangeDependency("Solar_Relais1_Nr", 3452, 1, 100)
    for slot in range(1, 4):
        offset = (slot - 1) * 18
        root = f"Solar_Wf{slot}_Roehrenkollektor"
        mask = root + "_KollektorMaske"
        setting = _activity_setting(
            root,
            3834 + offset,
            RangeDependency(mask, 3839 + offset, 1, 7),
            (
                output,
                raw_steps(root + "_tBeginn", 3840 + offset, 0, 1410, 30),
                raw_steps(root + "_tEnde", 3841 + offset, 0, 1410, 30),
                PeerComparison(
                    root + "_tEnde",
                    3841 + offset,
                    root + "_tBeginn",
                    3840 + offset,
                    "gt",
                ),
                raw_steps(root + "_Laufzeit", 3842 + offset, 5, 600, 5),
                RangeDependency(root + "_Pausezeit", 3843 + offset, 1, 60),
            ),
        )
        yield replace(setting, dependencies=(SolarSelection(mask, 3839 + offset),))

        offset = (slot - 1) * 31
        root = f"Solar_Wf{slot}_Bypass"
        setting = _activity_setting(
            root,
            3888 + offset,
            RangeDependency(root + "_Sensor1_Nr", 3896 + offset, 1, 65),
            (
                output,
                RangeDependency(root + "_Relais1_Nr", 3900 + offset, 1, 100),
                Dependency(root + "_Variante", 3894 + offset, (0, 1)),
                _activity_thermal(
                    root,
                    (
                        ("dTein", 3908 + offset, (10, 200, 5), (20, 400, 10), True),
                        ("dTaus", 3911 + offset, (5, 195, 5), (10, 390, 10), True),
                    ),
                    (("dTein", 3908 + offset, "dTaus", 3911 + offset),),
                ),
            ),
        )
        yield replace(
            setting,
            dependencies=(SolarSelection(root + "_KollektorMaske", 3893 + offset),),
        )

    root = "Solar_Wf1_CsBypass"
    setting = _activity_setting(
        root,
        3981,
        RangeDependency(root + "_SensorEinstrahlung_Nr", 3988, 1, 65),
        (
            output,
            raw_steps(root + "_Einstrahlung", 3991, 100, 500, 50),
            RangeDependency(root + "_Verzoegerung", 3992, 10, 300),
        ),
    )
    yield replace(
        setting, dependencies=(SolarSelection(root + "_KollektorMaske", 3986),)
    )

    root = "Solar_Wf1_Zieltemperatur"
    setting = _activity_setting(
        root,
        4335,
        RangeDependency(root + "_Sensor1_Nr", 4341, 1, 65),
        (
            output,
            RangeDependency("Solar_Kol1_Sensor1_Nr", 3536, 1, 65),
            RangeDependency("Solar_Sp1_Sensor1_Nr", 3576, 1, 65),
            _installed_activity("Solar_Sp1", 3604, 3606),
            _activity_thermal(
                root,
                (
                    ("Zieltemperatur", 4344, (200, 1100, 10), (680, 2300, 20), False),
                    ("Anstieg", 4347, (10, 200, 5), (20, 400, 10), True),
                ),
            ),
        ),
    )
    yield replace(setting, dependencies=(topology,))


def _solar_program_installed(kind):
    """The dedicated instance must exist in the native optional registry."""
    return AnyDependencies(
        tuple(
            (
                Dependency(f"Solar_Wf{slot}_Type", 4409 + 120 * (slot - 1), (kind,)),
                Dependency(f"Solar_Wf{slot}_Nr", 4410 + 120 * (slot - 1), (1,)),
            )
            for slot in range(1, 17)
        )
    )


def _solar_store_present(slot):
    return AnyDependencies(
        (
            (
                Dependency(
                    "Solar_SystemId",
                    3416,
                    tuple(
                        sorted(
                            system
                            for system in BX_PLUS_SOLAR_SYSTEMS
                            if (system // 100) % 100 >= slot
                        )
                    ),
                ),
                RangeDependency(
                    f"Solar_Sp{slot}_Sensor1_Nr", 3576 + 36 * (slot - 1), 1, 65
                ),
            ),
        )
    )


def _remaining_operating_settings():
    """Installed solar cooling, drainback and supplementary heat programs."""
    collector = RangeDependency("Solar_Kol1_Sensor1_Nr", 3536, 1, 65)
    solar_output = RangeDependency("Solar_Relais1_Nr", 3452, 1, 100)
    store = AnyDependencies(tuple((_solar_store_present(n),) for n in range(1, 5)))
    base = (solar_output, store)
    # Exact native expert duration: a stored pump-start preference, not a
    # manual actuation. Require the installed actor and an active solar store.
    yield Setting(
        "Solar_Losreissimpuls",
        3438,
        "Solar pump startup pulse duration",
        "number",
        True,
        limits=("10", "300", "1", "1"),
        unit="s",
        installed_by=collector,
        dependencies=(
            ActorReferences("Solar_Relais1_Nr", 3452, ()),
            AnyDependencies(
                tuple(
                    (
                        _solar_store_present(n),
                        _installed_activity(
                            f"Solar_Sp{n}", 3604 + 36 * (n - 1), 3606 + 36 * (n - 1)
                        ),
                    )
                    for n in range(1, 5)
                )
            ),
        ),
    )
    for slot in range(1, 5):
        root = f"Solar_Sp{slot}"
        off = 36 * (slot - 1)
        thermal = _activity_thermal(
            root,
            (
                ("dTein", 3579 + off, (10, 200, 5), (20, 400, 10), True),
                ("dTaus", 3582 + off, (5, 195, 5), (10, 390, 10), True),
                ("dTsoll", 3585 + off, (15, 300, 5), (30, 600, 10), True),
                ("Tsoll", 3588 + off, (40, 950, 10), (400, 2040, 20), False),
                ("Tmax", 3591 + off, (40, 950, 10), (400, 2040, 20), False),
                ("Hmax", 3594 + off, (1, 100, 1), (2, 200, 2), True),
                ("Anstieg", 3597 + off, (10, 200, 5), (20, 400, 10), True),
            ),
            (
                ("dTein", 3579 + off, "dTaus", 3582 + off),
                ("dTsoll", 3585 + off, "dTein", 3579 + off),
            ),
        )
        yield replace(
            _activity_setting(
                root,
                3604 + off,
                RangeDependency(root + "_Sensor1_Nr", 3576 + off, 1, 65),
                (
                    thermal,
                    PeerComparison(
                        root + "_Tmax", 3591 + off, root + "_Tsoll", 3588 + off, "ge"
                    ),
                    RangeDependency(root + "_tMin", 3601 + off, 0, 300),
                    RangeDependency(root + "_MinDrehzahl", 3602 + off, 20, 100),
                ),
            ),
            dependencies=(collector, solar_output, _solar_store_present(slot)),
        )

    # Loading mode changes no topology; the sequence settings must already exist.
    active_pair = AnyDependencies(
        tuple(
            (
                _solar_store_present(first),
                _solar_store_present(second),
                _installed_activity(
                    f"Solar_Sp{first}", 3604 + 36 * (first - 1), 3606 + 36 * (first - 1)
                ),
                _installed_activity(
                    f"Solar_Sp{second}",
                    3604 + 36 * (second - 1),
                    3606 + 36 * (second - 1),
                ),
            )
            for first in range(1, 4)
            for second in range(first + 1, 5)
        )
    )
    yield Setting(
        "Solar_Beladungstyp",
        3417,
        "Solar loading mode",
        "select",
        True,
        options=(("Pendulum", 0), ("Successive", 1)),
        installed_by=collector,
        dependencies=(solar_output, active_pair),
        requested_conditions=(
            RequestedCondition(
                0,
                (
                    AnyDependencies(
                        (
                            (
                                RangeDependency("Solar_Pendelpause", 3418, 1, 5),
                                RangeDependency("Solar_Umwaelzzeit", 3419, 1, 60),
                                AnyDependencies(
                                    (
                                        (
                                            Dependency(
                                                "Solar_OPausendrehzahl", 3420, (0,)
                                            ),
                                        ),
                                        (
                                            Dependency(
                                                "Solar_OPausendrehzahl", 3420, (1,)
                                            ),
                                            RangeDependency(
                                                "Solar_Pausendrehzahl", 3421, 20, 100
                                            ),
                                        ),
                                    )
                                ),
                            ),
                        )
                    ),
                ),
            ),
        ),
    )

    for holiday in (False, True):
        root = "Solar_Urlaubsfunktion" if holiday else "Solar_Wf1_Bereitschaft"
        label_root = "Solar holiday" if holiday else "Solar standby"
        mode, mi = (root + "_Kuehlung", 6329) if holiday else (root + "_Variante", 4363)
        flag, fi = (
            (root + "_Speicherkuehlung_Aktiviert", 6338)
            if holiday
            else (root + "_OSpeicherkuehlung", 4364)
        )
        on, oi = (
            (root + "_Speicherkuehlung_dTEin", 6339)
            if holiday
            else (root + "_dTEin", 4373)
        )
        off, ai = (
            (root + "_Speicherkuehlung_dTAus", 6342)
            if holiday
            else (root + "_dTAus", 4376)
        )
        tmax, ti = (
            (root + "_Kollektorkuehlung_TKolMax", 6330)
            if holiday
            else (root + "_TKolMax", 4370)
        )
        priority = 6333 if holiday else 4365
        deps = base if holiday else (*base, _solar_program_installed(8))
        pair = AnyDependencies(
            tuple(
                (
                    Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                    *_unit_value(
                        on, oi, unit, alias, 10 * factor, 300 * factor, 5 * factor
                    ),
                    *_unit_value(
                        off, ai, unit, alias, 5 * factor, 295 * factor, 5 * factor
                    ),
                    PeerComparison(on, oi, off, ai, "gt"),
                )
                for unit, alias, factor in ((0, "_K", 1), (1, "_R", 2))
            )
        )
        # Validate selected-unit values separately from the current mode,
        # so a transition can validate its destination before changing mode.
        maximum = AnyDependencies(
            tuple(
                (
                    Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                    *_unit_value(tmax, ti, unit, alias, lo, hi, step),
                    *_unit_value("Solar_Kol1_Tnot", 3542, unit, alias, elo, ehi, estep),
                )
                for unit, alias, lo, hi, step, elo, ehi, estep in (
                    (0, "_C", 700, 1900, 10, 800, 2000, 10),
                    (1, "_F", 1580, 3740, 20, 1760, 3920, 20),
                )
            )
        )
        valid_maximum = AnyDependencies(
            tuple(
                (
                    maximum,
                    Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                    PeerComparison(tmax, ti, "Solar_Kol1_Tnot", 3542, "le", margin),
                )
                for unit, margin in ((0, 100), (1, 180))
            )
        )
        priorities = AnyDependencies(
            tuple(
                (
                    Dependency(
                        "Solar_SystemId",
                        3416,
                        tuple(
                            sorted(
                                system
                                for system in BX_PLUS_SOLAR_SYSTEMS
                                if (system // 100) % 100 == count
                            )
                        ),
                    ),
                    *(
                        AnyDependencies(
                            (
                                (
                                    Dependency(
                                        f"{root}_Vorrang{slot}",
                                        priority + slot - 1,
                                        (0,),
                                    ),
                                ),
                                *(
                                    (
                                        Dependency(
                                            f"{root}_Vorrang{slot}",
                                            priority + slot - 1,
                                            (n,),
                                        ),
                                        _solar_store_present(n),
                                    )
                                    for n in range(1, count + 1)
                                ),
                            )
                        )
                        for slot in range(1, count + 1)
                    ),
                )
                for count in range(1, 5)
            )
        )
        targets = (
            AnyDependencies(
                tuple(
                    (
                        Dependency(
                            "Solar_SystemId",
                            3416,
                            tuple(
                                sorted(
                                    system
                                    for system in BX_PLUS_SOLAR_SYSTEMS
                                    if (system // 100) % 100 == count
                                )
                            ),
                        ),
                        Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                        *(
                            dep
                            for slot in range(1, count + 1)
                            for dep in _unit_value(
                                f"{root}_TSp{slot}Max",
                                6345 + 3 * (slot - 1),
                                unit,
                                alias,
                                lo,
                                hi,
                                step,
                            )
                        ),
                    )
                    for count in range(1, 5)
                    for unit, alias, lo, hi, step in (
                        (0, "_C", 40, 950, 10),
                        (1, "_F", 400, 2040, 20),
                    )
                )
            )
            if holiday
            else None
        )
        store_cooling_ready = AnyDependencies(
            ((pair, *((targets,) if targets else ())),)
        )
        cooling_ready = AnyDependencies(
            (
                (Dependency(flag, fi, (0,)),),
                (Dependency(flag, fi, (1,)), store_cooling_ready),
            )
        )
        if holiday:
            yield Setting(
                mode,
                mi,
                "Solar holiday cooling mode",
                "select",
                True,
                options=(
                    ("Disabled", 0),
                    ("System cooling", 1),
                    ("Collector cooling", 2),
                ),
                installed_by=collector,
                dependencies=deps,
                requested_conditions=(
                    RequestedCondition(
                        1, (AnyDependencies(((priorities, cooling_ready),)),)
                    ),
                    RequestedCondition(
                        2,
                        (
                            AnyDependencies(
                                ((priorities, cooling_ready, valid_maximum),)
                            ),
                        ),
                    ),
                ),
            )
        else:
            yield replace(
                _activity_setting(
                    root,
                    4358,
                    collector,
                    (
                        cooling_ready,
                        AnyDependencies(
                            (
                                (Dependency(mode, mi, (0,)),),
                                (Dependency(mode, mi, (1,)), priorities),
                                (Dependency(mode, mi, (2,)), priorities, valid_maximum),
                            )
                        ),
                    ),
                ),
                dependencies=deps,
            )
        yield Setting(
            flag,
            fi,
            f"{label_root} store cooling",
            "switch",
            True,
            installed_by=collector,
            dependencies=deps,
            requested_conditions=(RequestedCondition(1, (store_cooling_ready,)),),
        )
        yield from _operating_pair(
            on,
            oi,
            off,
            ai,
            f"{label_root} store cooling differential",
            collector,
            (*deps, Dependency(flag, fi, (1,))),
            (
                (
                    0,
                    "_K",
                    "K",
                    ("1", "30", "0.5", "0.1"),
                    ("0.5", "29.5", "0.5", "0.1"),
                ),
                (1, "_R", "°R", ("2", "60", "1", "0.1"), ("1", "59", "1", "0.1")),
            ),
            rising=True,
        )
        for unit, alias, u, limits, margin in (
            (0, "_C", "°C", ("70", "190", "1", "0.1"), 100),
            (1, "_F", "°F", ("158", "374", "2", "0.1"), 180),
        ):
            yield Setting(
                tmax,
                ti,
                f"{label_root} collector cooling limit",
                "number",
                True,
                limits=limits,
                unit=u,
                installed_by=collector,
                dependencies=(
                    *deps,
                    maximum,
                    Dependency(mode, mi, (2,)),
                    Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                ),
                relative_constraints=(
                    RelativeConstraint("Solar_Kol1_Tnot", 3542, "le", margin),
                ),
                compound_mirrors=((tmax, ti, tmax + alias, ti + unit + 1),),
            )
            if holiday:
                for slot in range(1, 5):
                    target, index = f"{root}_TSp{slot}Max", 6345 + 3 * (slot - 1)
                    yield Setting(
                        target,
                        index,
                        f"Holiday store {slot} maximum",
                        "number",
                        True,
                        limits=("4", "95", "1", "0.1")
                        if unit == 0
                        else ("40", "204", "2", "0.1"),
                        unit=u,
                        installed_by=collector,
                        dependencies=(
                            *deps,
                            _solar_store_present(slot),
                            Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                        ),
                        compound_mirrors=(
                            (target, index, target + alias, index + unit + 1),
                        ),
                    )
        for slot in range(1, 5):
            yield Setting(
                f"{root}_Vorrang{slot}",
                priority + slot - 1,
                f"{label_root} cooling priority {slot}",
                "number",
                True,
                limits=("0", "5", "1", "1"),
                installed_by=collector,
                dependencies=(
                    *deps,
                    _solar_store_present(slot),
                    Dependency(mode, mi, (0, 1, 2)),
                ),
                relative_constraints=(
                    RelativeConstraint(
                        "Solar_SystemId", 3416, "solar_cooling_priority"
                    ),
                ),
                requested_conditions=tuple(
                    RequestedCondition(n, (_solar_store_present(n),))
                    for n in range(1, 5)
                ),
            )

    root = "Solar_Wf1_DrainBack"
    deps = (*base, _solar_program_installed(10))
    times = (
        ("Befuellzeit", 4389, "min", ("1", "30", "1", "1"), (1, 30, 1)),
        ("Erholungszeit", 4390, "min", ("1", "15", "0.5", "0.1"), (10, 150, 5)),
        ("Initialisierungszeit", 4391, "s", ("1", "100", "1", "1"), (1, 100, 1)),
        ("DrainImpuls_Verzoegerung", 4394, "min", ("1", "30", "1", "1"), (1, 30, 1)),
        ("DrainImpuls_Dauer", 4395, "s", ("1", "60", "1", "1"), (1, 60, 1)),
    )
    pulse = tuple(
        raw_steps(root + "_" + suffix, index, *bounds)
        for suffix, index, _, _, bounds in times[3:]
    )
    pulse_flag = root + "_ODrainImpuls"
    yield replace(
        _activity_setting(
            root,
            4384,
            collector,
            (
                *(
                    raw_steps(root + "_" + suffix, index, *bounds)
                    for suffix, index, _, _, bounds in times[:3]
                ),
                AnyDependencies(
                    (
                        (Dependency(pulse_flag, 4393, (0,)),),
                        (Dependency(pulse_flag, 4393, (1,)), *pulse),
                    )
                ),
                AnyDependencies(
                    (
                        (Dependency(root + "_OBooster", 4392, (0,)),),
                        (
                            Dependency(root + "_OBooster", 4392, (1,)),
                            RangeDependency(root + "_Relais1_Nr", 4397, 1, 100),
                        ),
                    )
                ),
            ),
        ),
        dependencies=deps,
    )
    active = _installed_activity(root, 4384, 4386)
    yield Setting(
        pulse_flag,
        4393,
        "Drainback drain pulse enabled",
        "switch",
        True,
        installed_by=collector,
        dependencies=(*deps, active),
        requested_conditions=(RequestedCondition(1, (AnyDependencies((pulse,)),)),),
    )
    for suffix, index, unit, limits, _ in times:
        yield Setting(
            root + "_" + suffix,
            index,
            f"Drainback {suffix}",
            "number",
            True,
            limits=limits,
            unit=unit,
            installed_by=collector,
            dependencies=(
                *deps,
                active,
                *((Dependency(pulse_flag, 4393, (1,)),) if index >= 4394 else ()),
            ),
        )

    for circuit in range(1, 8):
        root = f"Heizung_Heizkreis{circuit}"
        off = 495 * (circuit - 1)
        installed = Dependency(root + "_Type", 13684 + off, (1,))
        deps = (
            _installed_activity(root, 13689 + off, 13691 + off),
            Dependency(root + "_System", 13697 + off, (0, 2)),
            RangeDependency(root + "_Relais1_Nr", 13764 + off, 1, 100),
            RangeDependency(root + "_Sensor1_Nr", 13796 + off, 1, 65),
        )
        dhw = AnyDependencies(
            tuple(
                (
                    Dependency(f"Heizung_Wf{n}_Type", 11266 + 151 * (n - 1), (2,)),
                    RangeDependency(
                        f"Heizung_Wf{n}_NhRelais1_Nr", 11337 + 151 * (n - 1), 1, 100
                    ),
                    RangeDependency(
                        f"Heizung_Wf{n}_Sensor1_Nr", 11290 + 151 * (n - 1), 1, 65
                    ),
                )
                for n in range(1, 17)
            )
        )
        yield Setting(
            root + "_OBwVorrang",
            13725 + off,
            f"Heating circuit {circuit} DHW priority",
            "switch",
            True,
            installed_by=installed,
            dependencies=deps,
            requested_conditions=(RequestedCondition(1, (dhw,)),),
        )
        prefix = root + "_Nachheizung"
        thermal = AnyDependencies(
            tuple(
                (
                    RangeDependency(root + "_Sensor4_Nr", 13804 + off, 1, 65),
                    Dependency("TemperatureHysteresisSelector", 60, (unit,)),
                    *_unit_value(
                        prefix + "_dTEin",
                        13747 + off,
                        unit,
                        alias,
                        -150 * factor,
                        445 * factor,
                        5 * factor,
                    ),
                    *_unit_value(
                        prefix + "_dTAus",
                        13750 + off,
                        unit,
                        alias,
                        -145 * factor,
                        450 * factor,
                        5 * factor,
                    ),
                    PeerComparison(
                        prefix + "_dTAus",
                        13750 + off,
                        prefix + "_dTEin",
                        13747 + off,
                        "gt",
                    ),
                )
                for unit, alias, factor in ((0, "_K", 1), (1, "_R", 2))
            )
        )
        yield replace(
            _activity_setting(
                prefix,
                13708 + off,
                installed,
                (
                    RangeDependency(root + "_Relais6_Nr", 14003 + off, 1, 100),
                    AnyDependencies(
                        (
                            (Dependency(prefix + "_Modus", 13706 + off, (0,)), thermal),
                            (
                                Dependency(prefix + "_Modus", 13706 + off, (1,)),
                                thermal,
                                RangeDependency(
                                    root + "_Sensor5_Nr", 13808 + off, 1, 65
                                ),
                            ),
                            (Dependency(prefix + "_Modus", 13706 + off, (2,)),),
                        )
                    ),
                ),
            ),
            dependencies=(*deps, Dependency(root + "_ONachheizung", 13705 + off, (1,))),
        )


def _heating_circuit_activity():
    """Change the activity of an existing circuit, not its registration."""
    for circuit in range(1, 8):
        root = f"Heizung_Heizkreis{circuit}"
        off = 495 * (circuit - 1)
        pump = RangeDependency(root + "_Relais1_Nr", 13764 + off, 1, 100)
        flow = RangeDependency(root + "_Sensor1_Nr", 13796 + off, 1, 65)
        outdoor = RangeDependency(root + "_Sensor2_Nr", 13800 + off, 1, 65)
        mixer = AnyDependencies(
            (
                (
                    Dependency(root + "_Relais2_Nr", 13772 + off, (0,)),
                    Dependency(root + "_Relais3_Nr", 13780 + off, (0,)),
                ),
                (
                    RangeDependency(root + "_Relais2_Nr", 13772 + off, 1, 100),
                    RangeDependency(root + "_Relais3_Nr", 13780 + off, 1, 100),
                    PeerComparison(
                        root + "_Relais2_Nr",
                        13772 + off,
                        root + "_Relais3_Nr",
                        13780 + off,
                        "ne",
                    ),
                    PeerComparison(
                        root + "_Relais1_Nr",
                        13764 + off,
                        root + "_Relais2_Nr",
                        13772 + off,
                        "ne",
                    ),
                    PeerComparison(
                        root + "_Relais1_Nr",
                        13764 + off,
                        root + "_Relais3_Nr",
                        13780 + off,
                        "ne",
                    ),
                ),
            )
        )
        room = AnyDependencies(
            tuple(
                (
                    Dependency(prefix + "_Option", base, (1,)),
                    Dependency(prefix + "_Aktiviert", base + 1, (1,)),
                    *group,
                )
                for n in range(1, 6)
                for prefix, base in (
                    (root + f"_Raumthermostat{n}", 13819 + off + 32 * (n - 1)),
                )
                for group in _room_sensor_groups(prefix, base)
            )
        )
        heat = AnyDependencies(
            (
                (Dependency(root + "_Heizsystem", 13978 + off, (1, 3)), outdoor),
                (Dependency(root + "_Heizsystem", 13978 + off, (2,)),),
                (Dependency(root + "_Heizsystem", 13978 + off, (4,)), room),
                (Dependency(root + "_Heizsystem", 13978 + off, (5,)), room, outdoor),
            )
        )
        cool = AnyDependencies(
            (
                (Dependency(root + "_Kuehlung_Modus", 14066 + off, (0,)), outdoor),
                (
                    Dependency(root + "_Kuehlung_Modus", 14066 + off, (1,)),
                    RangeDependency(
                        root + "_Kuehlung_ExtSchalter_Sensor1_Nr", 14068 + off, 1, 65
                    ),
                ),
                (
                    Dependency(root + "_Kuehlung_Modus", 14066 + off, (2,)),
                    outdoor,
                    RangeDependency(
                        root + "_Kuehlung_ExtSchalter_Sensor1_Nr", 14068 + off, 1, 65
                    ),
                ),
            )
        )
        yield _activity_setting(
            root,
            13689 + off,
            Dependency(root + "_Type", 13684 + off, (1,)),
            (
                pump,
                flow,
                mixer,
                _configured_timer(root, 13703 + off, 13817 + off),
                AnyDependencies(
                    (
                        (Dependency(root + "_System", 13697 + off, (0,)), heat),
                        (
                            Dependency(root + "_System", 13697 + off, (1,)),
                            cool,
                            RangeDependency(
                                root + "_Kuehlung_Relais1_Nr", 14059 + off, 1, 100
                            ),
                        ),
                        (
                            Dependency(root + "_System", 13697 + off, (2,)),
                            heat,
                            cool,
                            RangeDependency(
                                root + "_Kuehlung_Relais1_Nr", 14059 + off, 1, 100
                            ),
                        ),
                    )
                ),
            ),
        )


@dataclass(frozen=True)
class AssignedOutputRole:
    """Positive native physical output registration, not an inferred default."""

    name: str
    index: int

    def matches(self, values):
        return ActorReferences.assigned_role(values.get(self.name))


def _manual_output_settings():
    """Native volatile overrides; preserve the existing VBus write owner."""
    options = (("Off", 0), ("Auto", 2), ("On", 4))
    for slot in range(1, 3):
        off = 221 * (slot - 1)
        root = f"Heizung_RelaisAnforderung{slot}"
        relay = ActorReferences(
            root + "_ARelais1_Nr",
            10737 + off,
            (),
            ("relay", root + "_Relais1_Nr", 10735 + off),
        )
        analog = ActorReferences(
            root + "_AAusgang1_Nr",
            10747 + off,
            (),
            ("analog", root + "_Ausgang1_Nr", 10745 + off),
        )
        yield Setting(
            root + "_Handbetrieb",
            10800 + off,
            f"Heating demand {slot} manual mode",
            "select",
            False,
            options=options,
            native_options=(0, 1, 2, 3, 4),
            installed_by=Dependency(root + "_Type", 10724 + off, (1,)),
            dependencies=(
                Dependency(root + "_Aktiviert_Modus", 10727 + off, (1,)),
                AnyDependencies(
                    (
                        (
                            Dependency(root + "_ORelais1", 10734 + off, (1,)),
                            Dependency(root + "_OAusgang1", 10744 + off, (0,)),
                            relay,
                        ),
                        (
                            Dependency(root + "_ORelais1", 10734 + off, (0,)),
                            Dependency(root + "_OAusgang1", 10744 + off, (1,)),
                            analog,
                        ),
                        (
                            Dependency(root + "_ORelais1", 10734 + off, (1,)),
                            Dependency(root + "_OAusgang1", 10744 + off, (1,)),
                            relay,
                            analog,
                        ),
                    )
                ),
            ),
        )
        for family, base, stride, kind, actor, manual in (
            ("Pumpe", 11166, 29, 2, 11171, 11192),
            ("Ventil", 11224, 21, 3, 11234, 11242),
        ):
            off = stride * (slot - 1)
            root = f"Heizung_Relais{family}{slot}"
            yield Setting(
                root + "_Handbetrieb",
                manual + off,
                f"Heating {family} {slot} manual mode",
                "select",
                False,
                options=options,
                native_options=(0, 1, 2, 3, 4),
                installed_by=Dependency(root + "_Type", base + off, (kind,)),
                dependencies=(
                    Dependency(root + "_Aktiviert_Modus", base + 3 + off, (1,)),
                    ActorReferences(root + "_Relais1_Nr", actor + off, ()),
                ),
            )
    for n in range(1, 5):
        root = f"Ausgang_Regler_A{n}"
        off = 15 * (n - 1)
        speed = AnyDependencies(
            (
                (
                    Dependency(root + "_ODrehzahl", 2606 + off, (1,)),
                    RangeDependency(root + "_MinDrehzahl", 2607 + off, 0, 100),
                    RangeDependency(root + "_MaxDrehzahl", 2608 + off, 0, 100),
                    PeerComparison(
                        root + "_MaxDrehzahl",
                        2608 + off,
                        root + "_MinDrehzahl",
                        2607 + off,
                        "ge",
                    ),
                ),
            )
        )
        yield Setting(
            root + "_Handbetrieb",
            2612 + off,
            f"Analog output {n} manual mode",
            "select",
            False,
            options=(("Off", 0), ("Min", 1), ("Auto", 2), ("Max", 3), ("On", 4)),
            installed_by=AssignedOutputRole(root + "_AktorFunktion", 2602 + off),
            requested_conditions=(
                RequestedCondition(1, (speed,)),
                RequestedCondition(3, (speed,)),
            ),
        )


_remaining = tuple(_remaining_operating_settings())
BX_PLUS_REMAINING_OPERATING_SETTINGS = (
    *(
        setting
        for setting in _remaining
        if not setting.name.endswith("_Aktiviert_Modus")
    ),
    *_manual_output_settings(),
)

BX_PLUS_ACTIVITY_SETTINGS = (
    *_installed_function_activity(),
    *_dedicated_solar_activity(),
    *_heating_circuit_activity(),
    *(setting for setting in _remaining if setting.name.endswith("_Aktiviert_Modus")),
)


def _native_coordination_settings():
    """Existing function interlocks and flow thresholds, without registration changes."""
    for slot in range(1, 17):
        ho = (slot - 1) * 151
        root = f"Heizung_Wf{slot}"
        mode = root + "_ThBwErwaermung_Modus"
        yield Setting(
            root + "_OFeststoffkesselAus",
            11285 + ho,
            f"Heating function {slot} solid fuel suppression",
            "switch",
            True,
            installed_by=Dependency(root + "_Type", 11266 + ho, (2,)),
            dependencies=(
                _installed_activity(root, 11273 + ho, 11275 + ho),
                RangeDependency(root + "_NhRelais1_Nr", 11337 + ho, 1, 100),
                RangeDependency(root + "_Sensor1_Nr", 11290 + ho, 1, 65),
                AnyDependencies(
                    (
                        (Dependency(mode, 11378 + ho, (0,)),),
                        (
                            Dependency(mode, 11378 + ho, (1,)),
                            RangeDependency(root + "_Sensor2_Nr", 11294 + ho, 1, 65),
                        ),
                    )
                ),
            ),
            requested_conditions=(
                RequestedCondition(
                    1, (FunctionSelection(root + "_FeststoffkesselMaske", 11286 + ho),)
                ),
            ),
        )
        ao = (slot - 1) * 251
        root = f"Anlage_Wf{slot}"
        prefix = root + "_RLBeimischung"
        selection = FunctionSelection(
            prefix + "_HeizkreisInternMaske", 6783 + ao, heating=True
        )
        mixer = (
            _installed_activity(root, 6566 + ao, 6568 + ao),
            *(
                RangeDependency(root + f"_Sensor{n}_Nr", 6576 + ao + 4 * (n - 1), 1, 65)
                for n in range(1, 4)
            ),
            RangeDependency(root + "_Relais1_Nr", 6592 + ao, 1, 100),
            RangeDependency(root + "_Relais2_Nr", 6600 + ao, 1, 100),
            AnyDependencies(
                (
                    (
                        PeerComparison(
                            root + "_Relais1_Nr",
                            6592 + ao,
                            root + "_Relais2_Nr",
                            6600 + ao,
                            "ne",
                        ),
                    ),
                )
            ),
            RangeDependency(prefix + "_Mischerstellzeit", 6772 + ao, 1, 20),
            _activity_thermal(
                prefix,
                (
                    ("dTEin", 6759 + ao, (10, 250, 5), (20, 500, 10), True),
                    ("dTAus", 6762 + ao, (5, 240, 5), (10, 480, 10), True),
                    ("dTSoll", 6765 + ao, (-200, 250, 10), (-400, 500, 20), True),
                    (
                        "TMax_Kesselruecklauf",
                        6768 + ao,
                        (100, 800, 10),
                        (500, 1760, 20),
                        False,
                    ),
                ),
                (("dTEin", 6759 + ao, "dTAus", 6762 + ao),),
            ),
        )
        yield Setting(
            prefix + "_OHeizkreisIntern",
            6782 + ao,
            f"Arrangement function {slot} internal heating circuit return mixing",
            "switch",
            True,
            installed_by=Dependency(root + "_Type", 6559 + ao, (11,)),
            dependencies=mixer,
            requested_conditions=(
                RequestedCondition(1, (selection,)),
                RequestedCondition(
                    0,
                    (
                        AnyDependencies(
                            (
                                (
                                    RangeDependency(
                                        prefix + "_Mischerlaufzeit", 6771 + ao, 10, 600
                                    ),
                                    raw_steps(
                                        prefix + "_Justierzeit", 6773 + ao, 0, 1380, 60
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
        prefix = root + "_Funktionsblock"
        yield from _operating_pair(
            prefix + "_VolumenstromEin",
            6748 + ao,
            prefix + "_VolumenstromAus",
            6751 + ao,
            f"Arrangement function {slot} flow predicate",
            Dependency(root + "_Type", 6559 + ao, (9,)),
            (
                _installed_activity(root, 6566 + ao, 6568 + ao),
                Dependency(prefix + "_OVolumenstrom", 6747 + ao, (1,)),
                RangeDependency(root + "_SensorVolumenstrom1_Nr", 6804 + ao, 1, 65),
                RangeDependency(root + "_Relais1_Nr", 6592 + ao, 1, 100),
            ),
            (
                (
                    0,
                    "_LpMin",
                    "L/min",
                    ("1.0", "999.0", "0.1", "0.1"),
                    ("0.5", "998.5", "0.1", "0.1"),
                ),
                (
                    1,
                    "_GpMin",
                    "gal/min",
                    ("0.3", "263.9", "0.1", "0.1"),
                    ("0.1", "263.8", "0.1", "0.1"),
                ),
            ),
            rising=True,
            unit_selector=("FlowSelector", 61),
        )
    for circuit in range(1, 8):
        off = (circuit - 1) * 495
        root = f"Heizung_Heizkreis{circuit}"
        prefix = root + "_Nachheizung"
        yield Setting(
            prefix + "_OFeststoffkesselAus",
            14037 + off,
            f"Heating circuit {circuit} solid fuel suppression",
            "switch",
            True,
            installed_by=Dependency(root + "_Type", 13684 + off, (1,)),
            dependencies=(
                _installed_activity(root, 13689 + off, 13691 + off),
                Dependency(root + "_System", 13697 + off, (0, 2)),
                Dependency(root + "_ONachheizung", 13705 + off, (1,)),
                _installed_activity(prefix, 13708 + off, 13710 + off),
                RangeDependency(root + "_Relais6_Nr", 14003 + off, 1, 100),
                AnyDependencies(
                    (
                        (
                            Dependency(prefix + "_Modus", 13706 + off, (0,)),
                            RangeDependency(root + "_Sensor4_Nr", 13804 + off, 1, 65),
                        ),
                        (
                            Dependency(prefix + "_Modus", 13706 + off, (1,)),
                            RangeDependency(root + "_Sensor4_Nr", 13804 + off, 1, 65),
                            RangeDependency(root + "_Sensor5_Nr", 13808 + off, 1, 65),
                        ),
                        (Dependency(prefix + "_Modus", 13706 + off, (2,)),),
                    )
                ),
            ),
            requested_conditions=(
                RequestedCondition(
                    1,
                    (FunctionSelection(prefix + "_FeststoffkesselMaske", 14038 + off),),
                ),
            ),
        )


BX_PLUS_COORDINATION_OPTIONS += tuple(_native_coordination_settings())


def _heating_operating_settings():
    """Documented operating controls; existing flow protection is read-only.

    BX Plus manual from firmware 2.07: constant flow setpoint is bounded
    by configured flow limits; energy saving needs an assigned return
    sensor. Exact 2.08 catalogue validates every slot and selected unit.
    """
    for slot in range(1, 3):
        offset = (slot - 1) * 221
        root = f"Heizung_RelaisAnforderung{slot}"
        common = (
            Dependency(f"{root}_Aktiviert_Modus", 10727 + offset, (1,)),
            Dependency(f"{root}_OMindestlaufzeit", 10798 + offset, (1,)),
        )
        demand_outputs = (
            (
                Dependency(f"{root}_ORelais1", 10734 + offset, (1,)),
                RangeDependency(f"{root}_Relais1_Nr", 10735 + offset, 1, 45),
            ),
            (
                Dependency(f"{root}_ORelais1", 10734 + offset, (0,)),
                Dependency(f"{root}_OAusgang1", 10744 + offset, (1,)),
                RangeDependency(f"{root}_Ausgang1_Nr", 10745 + offset, 1, 4),
            ),
        )
        # The runtime reads the flag separately from the duration; changing
        # it does not change the configured relay or analogue assignment.
        yield Setting(
            f"{root}_OMindestlaufzeit",
            10798 + offset,
            f"Heating demand {slot} minimum runtime enabled",
            "switch",
            True,
            installed_by=Dependency(f"{root}_Type", 10724 + offset, (1,)),
            dependencies=(common[0], AnyDependencies(demand_outputs)),
            requested_conditions=(
                RequestedCondition(
                    1,
                    (
                        raw_steps(
                            f"{root}_Mindestlaufzeit_tMin", 10799 + offset, 0, 120, 5
                        ),
                    ),
                ),
            ),
        )
        # Mutually exclusive variants: relay demand or analogue-only
        # demand. Never create two entities for the same parameter.
        for output in demand_outputs:
            yield Setting(
                f"{root}_Mindestlaufzeit_tMin",
                10799 + offset,
                f"Heating demand {slot} minimum runtime",
                "number",
                True,
                limits=("0", "120", "5", "1"),
                unit="min",
                installed_by=Dependency(f"{root}_Type", 10724 + offset, (1,)),
                dependencies=(*common, *output),
            )
        # Ordinary flow correction of an already installed analogue
        # heating demand. Leave the device voltage/temperature calibration,
        # fixed voltage and protection limits to commissioning.
        installed = Dependency(f"{root}_Type", 10724 + offset, (1,))
        output = (
            Dependency(f"{root}_Aktiviert_Modus", 10727 + offset, (1,)),
            Dependency(f"{root}_OAusgang1", 10744 + offset, (1,)),
            RangeDependency(f"{root}_Ausgang1_Nr", 10745 + offset, 1, 4),
        )
        feedback = (
            *output,
            Dependency(f"{root}_Ausgang_OVorlauf", 10773 + offset, (1,)),
            RangeDependency(
                f"{root}_Ausgang_Vorlauf_Sensor1_Nr", 10775 + offset, 1, 65
            ),
        )
        for suffix, index, label, k, r, deps in (
            (
                "dTSollVorlauf",
                10770,
                "flow target offset",
                ("0", "20", "1", "0.1"),
                ("0", "40", "2", "0.1"),
                output,
            ),
            (
                "Vorlauf_dTHysterese",
                10778,
                "flow correction hysteresis",
                ("0.5", "20", "0.5", "0.1"),
                ("1", "40", "1", "0.1"),
                feedback,
            ),
        ):
            name = f"{root}_Ausgang_{suffix}"
            index += offset
            for selector, alias, unit, limits in (
                (0, "_K", "K", k),
                (1, "_R", "°R", r),
            ):
                yield Setting(
                    name,
                    index,
                    f"Heating demand {slot} {label}",
                    "number",
                    True,
                    limits=limits,
                    unit=unit,
                    installed_by=installed,
                    dependencies=(
                        *deps,
                        Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                    ),
                    compound_mirrors=(
                        (name, index, name + alias, index + selector + 1),
                    ),
                )
        for suffix, index, label, limits, unit in (
            ("dVKorrektur", 10781, "voltage correction", ("0", "1", "0.1", "0.1"), "V"),
            ("dtIntervall", 10782, "correction interval", ("10", "600", "5", "1"), "s"),
        ):
            yield Setting(
                f"{root}_Ausgang_Vorlauf_{suffix}",
                index + offset,
                f"Heating demand {slot} {label}",
                "number",
                True,
                limits=limits,
                unit=unit,
                installed_by=installed,
                dependencies=feedback,
            )
    for slot in range(1, 3):
        offset = (slot - 1) * 29
        root = f"Heizung_RelaisPumpe{slot}"
        installed = Dependency(f"{root}_Type", 11166 + offset, (2,))
        common = (
            Dependency(f"{root}_Aktiviert_Modus", 11169 + offset, (1,)),
            RangeDependency(f"{root}_Relais1_Nr", 11171 + offset, 1, 100),
        )
        for phase, mode, temperature, duration, label in (
            ("Anlauf", 11178, 11179, 11182, "start"),
            ("Nachlauf", 11183, 11184, 11187, "overrun"),
        ):
            yield Setting(
                f"{root}_{phase}_dt{phase}",
                duration + offset,
                f"Heating pump {slot} {label} duration",
                "number",
                True,
                limits=("0", "300", "1", "1"),
                unit="s",
                installed_by=installed,
                dependencies=(
                    *common,
                    Dependency(f"{root}_{phase}_Modus", mode + offset, (2,)),
                ),
            )
            name = f"{root}_{phase}_T{phase}"
            index = temperature + offset
            for selector, alias, unit, limits in (
                (0, "_C", "°C", ("10", "90", "1", "0.1")),
                (1, "_F", "°F", ("50", "194", "2", "0.1")),
            ):
                yield Setting(
                    name,
                    index,
                    f"Heating pump {slot} {label} temperature",
                    "number",
                    True,
                    limits=limits,
                    unit=unit,
                    installed_by=installed,
                    dependencies=(
                        *common,
                        Dependency(f"{root}_{phase}_Modus", mode + offset, (1,)),
                        RangeDependency(
                            f"{root}_AnlaufNachlauf_Sensor1_Nr", 11189 + offset, 1, 65
                        ),
                        Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                    ),
                    compound_mirrors=(
                        (name, index, name + alias, index + selector + 1),
                    ),
                )
    for circuit in range(1, 8):
        offset = (circuit - 1) * 495
        root = f"Heizung_Heizkreis{circuit}"
        installed = Dependency(f"{root}_Type", 13684 + offset, (1,))
        active = Dependency(f"{root}_Aktiviert_Modus", 13689 + offset, (1, 2))
        heating = Dependency(f"{root}_System", 13697 + offset, (0, 2))
        constant = Dependency(f"{root}_Heizsystem", 13978 + offset, (2,))
        flow = RangeDependency(f"{root}_Sensor1_Nr", 13796 + offset, 1, 65)
        outdoor = RangeDependency(f"{root}_Sensor2_Nr", 13800 + offset, 1, 65)
        mode_name = f"{root}_Heizsystem"
        mode_index = 13978 + offset
        rooms = AnyDependencies(
            tuple(
                (
                    Dependency(f"{room}_Option", 13819 + delta, (1,)),
                    Dependency(f"{room}_Aktiviert", 13820 + delta, (1,)),
                    Dependency(f"{room}_Typ", 13823 + delta, (0,)),
                    RangeDependency(f"{room}_Sensor1_Nr", 13834 + delta, 1, 65),
                )
                for n in range(1, 6)
                for room, delta in (
                    (f"{root}_Raumthermostat{n}", offset + 32 * (n - 1)),
                )
            )
        )
        # The native interpolator handles either endpoint order, including
        # identical outdoor points (first flow target fallback).
        for suffix, index, label, celsius, fahrenheit, dependencies in (
            (
                "Gerade_TAussen1",
                13979,
                "linear outdoor point 1",
                ("-20", "20"),
                ("-4", "68"),
                (Dependency(mode_name, mode_index, (3,)), outdoor),
            ),
            (
                "Gerade_TVorlauf1",
                13982,
                "linear flow point 1",
                ("20", "90"),
                ("68", "194"),
                (Dependency(mode_name, mode_index, (3,)), outdoor),
            ),
            (
                "Gerade_TAussen2",
                13985,
                "linear outdoor point 2",
                ("-20", "20"),
                ("-4", "68"),
                (Dependency(mode_name, mode_index, (3,)), outdoor),
            ),
            (
                "Gerade_TVorlauf2",
                13988,
                "linear flow point 2",
                ("20", "90"),
                ("68", "194"),
                (Dependency(mode_name, mode_index, (3,)), outdoor),
            ),
            (
                "Raum_TStart",
                13991,
                "room control initial flow temperature",
                ("20", "60"),
                ("68", "140"),
                (Dependency(mode_name, mode_index, (4,)), rooms),
            ),
        ):
            name = f"{root}_Heizsystem_{suffix}"
            index += offset
            for selector, alias, unit, bounds, step in (
                (0, "_C", "°C", celsius, "1"),
                (1, "_F", "°F", fahrenheit, "2"),
            ):
                yield Setting(
                    name,
                    index,
                    f"Heating circuit {circuit} {label}",
                    "number",
                    True,
                    limits=(*bounds, step, "0.1"),
                    unit=unit,
                    installed_by=installed,
                    dependencies=(
                        active,
                        heating,
                        flow,
                        *dependencies,
                        Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                    ),
                    compound_mirrors=(
                        (name, index, name + alias, index + selector + 1),
                    ),
                )
        yield Setting(
            f"{root}_Heizsystem_Raumeinfluss_Faktor",
            14174 + offset,
            f"Heating circuit {circuit} room influence factor",
            "number",
            True,
            limits=("1", "9", "1", "1"),
            installed_by=installed,
            dependencies=(
                active,
                heating,
                flow,
                outdoor,
                rooms,
                Dependency(mode_name, mode_index, (5,)),
            ),
        )
        yield Setting(
            f"{root}_Heizsystem_Raumeinfluss_Abweichung",
            14175 + offset,
            f"Heating circuit {circuit} room deviation aggregation",
            "select",
            True,
            options=(("Minimum", 1), ("Average", 2), ("Maximum", 3)),
            limits=("1", "3", "1", "1"),
            installed_by=installed,
            dependencies=(
                active,
                heating,
                flow,
                rooms,
                AnyDependencies(
                    (
                        (Dependency(mode_name, mode_index, (4,)),),
                        (Dependency(mode_name, mode_index, (5,)), outdoor),
                    )
                ),
            ),
        )
        mixer = (
            active,
            heating,
            RangeDependency(f"{root}_Sensor1_Nr", 13796 + offset, 1, 65),
            RangeDependency(f"{root}_Relais2_Nr", 13772 + offset, 1, 100),
            RangeDependency(f"{root}_Relais3_Nr", 13780 + offset, 1, 100),
        )
        yield Setting(
            f"{root}_MischerIntervall",
            13719 + offset,
            f"Heating circuit {circuit} mixer interval",
            "number",
            True,
            limits=("1", "20", "1", "1"),
            unit="s",
            installed_by=installed,
            dependencies=mixer,
        )
        # Native pair callbacks require a larger separation than the
        # selected-unit editing increment (0.5 K or 1 degree Rankine).
        for setting in _operating_pair(
            f"{root}_Mischer_dTEin",
            14168 + offset,
            f"{root}_Mischer_dTAus",
            14171 + offset,
            f"Heating circuit {circuit} mixer hysteresis",
            installed,
            mixer,
            (
                (
                    0,
                    "_K",
                    "K",
                    ("0.5", "5", "0.1", "0.1"),
                    ("0", "4.5", "0.1", "0.1"),
                ),
                (
                    1,
                    "_R",
                    "°R",
                    ("1", "10", "0.2", "0.1"),
                    ("0", "9", "0.2", "0.1"),
                ),
            ),
            rising=True,
        ):
            peer = setting.relative_constraints[0]
            yield replace(
                setting,
                relative_constraints=(
                    replace(
                        peer,
                        operation="ge" if peer.operation == "gt" else "le",
                        margin=5 if setting.unit == "K" else 10,
                    ),
                ),
            )
        prefix = f"{root}_Nachheizung"
        # The zone mode uses two sensors; the thermostat mode uses only
        # sensor 4. Mutually exclusive variants preserve the same native ID.
        for mode in (0, 1):
            supplementary = (
                active,
                heating,
                Dependency(f"{root}_ONachheizung", 13705 + offset, (1,)),
                Dependency(f"{prefix}_Modus", 13706 + offset, (mode,)),
                Dependency(f"{prefix}_Aktiviert_Modus", 13708 + offset, (1, 2)),
                RangeDependency(f"{root}_Relais6_Nr", 14003 + offset, 1, 100),
                RangeDependency(f"{root}_Sensor4_Nr", 13804 + offset, 1, 65),
                *(
                    (RangeDependency(f"{root}_Sensor5_Nr", 13808 + offset, 1, 65),)
                    if mode == 1
                    else ()
                ),
            )
            yield from _operating_pair(
                f"{prefix}_dTEin",
                13747 + offset,
                f"{prefix}_dTAus",
                13750 + offset,
                f"Heating circuit {circuit} supplementary heating differential",
                installed,
                supplementary,
                (
                    (
                        0,
                        "_K",
                        "K",
                        ("-15", "44.5", "0.5", "0.1"),
                        ("-14.5", "45", "0.5", "0.1"),
                    ),
                    (
                        1,
                        "_R",
                        "°R",
                        ("-30", "89", "1", "0.1"),
                        ("-29", "90", "1", "0.1"),
                    ),
                ),
                rising=False,
            )
            for suffix, index, flag, flag_index, label in (
                ("tFruehstart", 13715, "OFruehstart", 13714, "early start"),
                ("tBlockierung", 13717, "OBlockierung", 13716, "blocking"),
            ):
                yield Setting(
                    f"{prefix}_{suffix}",
                    index + offset,
                    f"Heating circuit {circuit} supplementary heating {label}",
                    "number",
                    True,
                    limits=("0", "300", "1", "1"),
                    unit="min",
                    installed_by=installed,
                    dependencies=(
                        *supplementary,
                        Dependency(f"{prefix}_{flag}", flag_index + offset, (1,)),
                    ),
                )
        cooling = f"{root}_Kuehlung"
        cooling_common = (
            active,
            Dependency(f"{root}_System", 13697 + offset, (1, 2)),
            RangeDependency(f"{cooling}_Relais1_Nr", 14059 + offset, 1, 100),
        )
        # The native menu distinguishes the cooling demand trigger from
        # the selected constant/linear flow-temperature representation.
        # Preserve the configured protective limits and dew-point controls.
        for suffix, index, label, celsius, fahrenheit, extra in (
            (
                "Aussen_TAussen",
                14072,
                "outdoor cooling threshold",
                ("20", "40"),
                ("68", "104"),
                (
                    outdoor,
                    Dependency(f"{cooling}_Modus", 14066 + offset, (0, 2)),
                ),
            ),
            (
                "Kuehlsystem_TVorlauf",
                14076,
                "constant cooling flow target",
                ("5", "25"),
                ("40", "76"),
                (flow, Dependency(f"{cooling}_Kuehlsystem", 14075 + offset, (0,))),
            ),
            (
                "Kuehlsystem_TAussen1",
                14080,
                "linear cooling outdoor point 1",
                ("15", "45"),
                ("60", "114"),
                (
                    flow,
                    outdoor,
                    Dependency(f"{cooling}_Kuehlsystem", 14075 + offset, (1,)),
                ),
            ),
            (
                "Kuehlsystem_TVorlauf1",
                14083,
                "linear cooling flow point 1",
                ("5", "25"),
                ("40", "76"),
                (
                    flow,
                    outdoor,
                    Dependency(f"{cooling}_Kuehlsystem", 14075 + offset, (1,)),
                ),
            ),
            (
                "Kuehlsystem_TAussen2",
                14086,
                "linear cooling outdoor point 2",
                ("15", "45"),
                ("60", "114"),
                (
                    flow,
                    outdoor,
                    Dependency(f"{cooling}_Kuehlsystem", 14075 + offset, (1,)),
                ),
            ),
            (
                "Kuehlsystem_TVorlauf2",
                14089,
                "linear cooling flow point 2",
                ("5", "25"),
                ("40", "76"),
                (
                    flow,
                    outdoor,
                    Dependency(f"{cooling}_Kuehlsystem", 14075 + offset, (1,)),
                ),
            ),
        ):
            name = f"{cooling}_{suffix}"
            index += offset
            for selector, alias, unit, bounds, step in (
                (0, "_C", "°C", celsius, "1"),
                (1, "_F", "°F", fahrenheit, "2"),
            ):
                yield Setting(
                    name,
                    index,
                    f"Heating circuit {circuit} {label}",
                    "number",
                    True,
                    limits=(*bounds, step, "0.1"),
                    unit=unit,
                    installed_by=installed,
                    dependencies=(
                        *cooling_common,
                        *extra,
                        Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                    ),
                    compound_mirrors=(
                        (name, index, name + alias, index + selector + 1),
                    ),
                )
        for suffix, index, label in (
            ("tEin", 14099, "start"),
            ("tAus", 14100, "end"),
        ):
            yield Setting(
                f"{root}_Kuehlung_Timer_{suffix}",
                index + offset,
                f"Heating circuit {circuit} cooling timer {label}",
                "number",
                True,
                limits=("0", "1425", "15", "1"),
                unit="min",
                installed_by=installed,
                dependencies=(
                    active,
                    Dependency(f"{root}_System", 13697 + offset, (1, 2)),
                    Dependency(f"{root}_Kuehlung_OTimer", 14098 + offset, (1,)),
                    RangeDependency(
                        f"{root}_Kuehlung_Relais1_Nr", 14059 + offset, 1, 100
                    ),
                ),
            )
        minimum = f"{root}_TVorlaufMin"
        maximum = f"{root}_TVorlaufMax"
        target = f"{root}_TVorlaufVorgabe"
        indices = (13814 + offset, 13733 + offset, 14022 + offset)
        for selector, alias, unit, limits, low, high in (
            (
                0,
                "_C",
                "°C",
                ("10", "90", "1", "0.1"),
                ("20", "89", "1", "0.1"),
                ("21", "90", "1", "0.1"),
            ),
            (
                1,
                "_F",
                "°F",
                ("50", "194", "2", "0.1"),
                ("68", "192", "2", "0.1"),
                ("70", "194", "2", "0.1"),
            ),
        ):
            yield Setting(
                target,
                indices[2],
                f"Heating circuit {circuit} constant flow setpoint",
                "number",
                True,
                limits=limits,
                unit=unit,
                installed_by=installed,
                dependencies=(
                    active,
                    heating,
                    constant,
                    Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                ),
                relative_constraints=(
                    RelativeConstraint(minimum, indices[0], "ge"),
                    RelativeConstraint(maximum, indices[1], "le"),
                ),
                compound_mirrors=tuple(
                    (name, index, name + alias, index + selector + 1)
                    for name, index in zip(
                        (minimum, maximum, target), indices, strict=True
                    )
                ),
                peer_limits=((minimum, low), (maximum, high)),
            )
        prefix = f"{root}_Energiesparbetrieb"
        deps = (
            active,
            heating,
            Dependency(f"{root}_OEnergiesparbetrieb", 14158 + offset, (1,)),
            RangeDependency(f"{prefix}_Sensor1_Nr", 14160 + offset, 1, 65),
        )
        name = f"{prefix}_dTAus"
        index = 14163 + offset
        for selector, alias, unit, limits in (
            (0, "_K", "K", ("1", "49", "1", "0.1")),
            (1, "_R", "°R", ("2", "98", "2", "0.1")),
        ):
            yield Setting(
                name,
                index,
                f"Heating circuit {circuit} energy saving off differential",
                "number",
                True,
                limits=limits,
                unit=unit,
                installed_by=installed,
                dependencies=(
                    *deps,
                    Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                ),
                compound_mirrors=((name, index, name + alias, index + selector + 1),),
            )
        for suffix, index, label in (
            ("dtPause", 14166, "pause"),
            ("dtLaufzeit", 14167, "runtime"),
        ):
            yield Setting(
                f"{prefix}_{suffix}",
                index + offset,
                f"Heating circuit {circuit} energy saving {label}",
                "number",
                True,
                limits=("0", "60", "1", "1"),
                unit="min",
                installed_by=installed,
                dependencies=deps,
            )


BX_PLUS_HEATING_OPERATING_SETTINGS = tuple(_heating_operating_settings())


def _solar_store_settings():
    """Native store adjustments, not a guessed SystemId-to-topology mapping.

    The exact firmware has a volatile assigned store sensor, first collector
    sensor and solar output reference. Require all three live, plus the
    native store's active mode. Defaults for uninstalled stores are readable
    but never establish applicability. Emergency limits remain read-only.
    """
    for slot in range(1, 6):
        offset = (slot - 1) * 36
        root = f"Solar_Sp{slot}"
        installed = RangeDependency(f"{root}_Sensor1_Nr", 3576 + offset, 1, 65)
        deps = (
            RangeDependency("Solar_Kol1_Sensor1_Nr", 3536, 1, 65),
            RangeDependency("Solar_Relais1_Nr", 3452, 1, 100),
            Dependency(f"{root}_Aktiviert_Modus", 3604 + offset, (1, 2)),
        )
        # Native priority maximum is the actual number of stores, not the
        # static five-slot catalogue limit. BX Plus has no five-store system.
        if slot <= 4:
            systems = tuple(
                sorted(
                    s for s in BX_PLUS_SOLAR_SYSTEMS if (s // 100) % 100 >= max(2, slot)
                )
            )
            yield Setting(
                f"{root}_Vorrang",
                3600 + offset,
                f"Solar store {slot} loading priority",
                "number",
                True,
                limits=("1", "5", "1", "1"),
                dependencies=(*deps, Dependency("Solar_SystemId", 3416, systems)),
                installed_by=installed,
                relative_constraints=(
                    RelativeConstraint("Solar_SystemId", 3416, "solar_store_priority"),
                ),
            )
        for selector, alias, unit, multiplier in (
            (0, "_K", "K", 1),
            (1, "_R", "°R", 2),
        ):
            entries = (
                ("dTein", 3579, ("1", "20", "0.5"), "on differential"),
                ("dTaus", 3582, ("0.5", "19.5", "0.5"), "off differential"),
                ("dTsoll", 3585, ("1.5", "30", "0.5"), "target differential"),
            )
            rows = tuple(
                (
                    f"{root}_{name}",
                    index + offset,
                    tuple(str(Decimal(value) * multiplier) for value in bounds)
                    + ("0.1",),
                    label,
                )
                for name, index, bounds, label in entries
            )
            mirrors = tuple(
                (name, index, name + alias, index + selector + 1)
                for name, index, _, _ in rows
            )
            rank = (1, 0, 2)
            for position, (name, index, limits, label) in enumerate(rows):
                others = tuple(
                    (other_position, other, other_index, bounds)
                    for other_position, (other, other_index, bounds, _) in enumerate(
                        rows
                    )
                    if other_position != position
                )
                yield Setting(
                    name,
                    index,
                    f"Solar store {slot} {label}",
                    "number",
                    True,
                    limits=limits,
                    unit=unit,
                    dependencies=(
                        *deps,
                        Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                    ),
                    installed_by=installed,
                    relative_constraints=tuple(
                        RelativeConstraint(
                            other,
                            other_index,
                            "gt" if rank[position] > rank[i] else "lt",
                        )
                        for i, other, other_index, _ in others
                    ),
                    compound_mirrors=mirrors,
                    peer_limits=tuple(
                        (other, bounds) for _, other, _, bounds in others
                    ),
                )
            for suffix, index, bounds, label in (
                ("Anstieg", 3597, ("1", "20", "0.5"), "rise"),
                ("Hmax", 3594, ("0.1", "10", "0.1"), "store hysteresis"),
            ):
                name = f"{root}_{suffix}"
                index += offset
                yield Setting(
                    name,
                    index,
                    f"Solar store {slot} {label}",
                    "number",
                    True,
                    limits=tuple(str(Decimal(value) * multiplier) for value in bounds)
                    + ("0.1",),
                    unit=unit,
                    dependencies=(
                        *deps,
                        Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                    ),
                    installed_by=installed,
                    compound_mirrors=(
                        (name, index, name + alias, index + selector + 1),
                    ),
                )
        for selector, alias, unit, limits in (
            (0, "_C", "°C", ("4", "95", "1", "0.1")),
            (1, "_F", "°F", ("40", "204", "2", "0.1")),
        ):
            target = f"{root}_Tsoll"
            maximum = f"{root}_Tmax"
            ti, mi = 3588 + offset, 3591 + offset
            mirrors = (
                (target, ti, target + alias, ti + selector + 1),
                (maximum, mi, maximum + alias, mi + selector + 1),
            )
            for name, index, other, other_index, direction, label in (
                (target, ti, maximum, mi, "le", "target temperature"),
                (maximum, mi, target, ti, "ge", "maximum temperature"),
            ):
                yield Setting(
                    name,
                    index,
                    f"Solar store {slot} {label}",
                    "number",
                    True,
                    limits=limits,
                    unit=unit,
                    dependencies=(
                        *deps,
                        Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                    ),
                    installed_by=installed,
                    relative_constraints=(
                        RelativeConstraint(other, other_index, direction),
                    ),
                    compound_mirrors=mirrors,
                    peer_limits=((other, limits),),
                )
        for suffix, index, bounds, unit, label in (
            ("tMin", 3601, ("0", "300", "1", "1"), "s", "minimum runtime"),
            ("MinDrehzahl", 3602, ("20", "100", "1", "1"), "%", "minimum speed"),
        ):
            yield Setting(
                f"{root}_{suffix}",
                index + offset,
                f"Solar store {slot} {label}",
                "number",
                True,
                limits=bounds,
                unit=unit,
                dependencies=deps,
                installed_by=installed,
            )


BX_PLUS_SOLAR_STORE_SETTINGS = tuple(_solar_store_settings())


def _solar_collector_settings():
    """The adjustable operational collector minimum, not emergency shutdown."""
    for slot in range(1, 4):
        offset = (slot - 1) * 14
        root = f"Solar_Kol{slot}"
        installed = RangeDependency(f"{root}_Sensor1_Nr", 3536 + offset, 1, 65)
        name = f"{root}_Tmin"
        index = 3539 + offset
        for selector, alias, unit, limits in (
            (0, "_C", "°C", ("10", "90", "1", "0.1")),
            (1, "_F", "°F", ("50", "194", "2", "0.1")),
        ):
            yield Setting(
                name,
                index,
                f"Solar collector {slot} minimum temperature",
                "number",
                True,
                limits=limits,
                unit=unit,
                installed_by=installed,
                dependencies=(
                    RangeDependency("Solar_Relais1_Nr", 3452, 1, 100),
                    Dependency(f"{root}_Omin", 3533 + offset, (1,)),
                    Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                ),
                compound_mirrors=((name, index, name + alias, index + selector + 1),),
            )


BX_PLUS_SOLAR_COLLECTOR_SETTINGS = tuple(_solar_collector_settings())


def _solar_loading_logic_settings():
    """Operational loading timing only; do not change the hydraulic scheme.

    The BX Plus manual describes sequence control for multi-store systems.
    Require native store/collector/output assignments and the selected loading
    mode, not the numeric digits of SystemId. Adjust optional values only
    while the corresponding native option is enabled.
    """
    installed = RangeDependency("Solar_Kol1_Sensor1_Nr", 3536, 1, 65)
    base = (
        RangeDependency("Solar_Relais1_Nr", 3452, 1, 100),
        RangeDependency("Solar_Sp1_Sensor1_Nr", 3576, 1, 65),
        Dependency("Solar_Sp1_Aktiviert_Modus", 3604, (1, 2)),
    )
    sequence = (
        *base,
        RangeDependency("Solar_Sp2_Sensor1_Nr", 3612, 1, 65),
        Dependency("Solar_Sp2_Aktiviert_Modus", 3640, (1, 2)),
        Dependency("Solar_Beladungstyp", 3417, (0,)),
    )
    for name, index, label, limits, unit, deps in (
        (
            "Pendelpause",
            3418,
            "loading break",
            ("1", "5", "1", "1"),
            "min",
            sequence,
        ),
        (
            "Umwaelzzeit",
            3419,
            "circulation time",
            ("1", "60", "1", "1"),
            "min",
            sequence,
        ),
        (
            "Pausendrehzahl",
            3421,
            "loading break speed",
            ("20", "100", "1", "1"),
            "%",
            (*sequence, Dependency("Solar_OPausendrehzahl", 3420, (1,))),
        ),
        (
            "Pumpenverzoegerung",
            3423,
            "pump delay",
            ("5", "600", "5", "1"),
            "s",
            (*base, Dependency("Solar_OPumpenverzoegerung", 3422, (1,))),
        ),
    ):
        yield Setting(
            f"Solar_{name}",
            index,
            f"Solar {label}",
            "number",
            True,
            limits=limits,
            unit=unit,
            installed_by=installed,
            dependencies=deps,
        )

    # Native option bits are ordinary persisted preferences, not assignments.
    # Reuse the corresponding Number's conditions and validate the stored
    # companion before enabling it; disabling leaves its configured value.
    for name, index, label, deps, companion in (
        (
            "Solar_OPausendrehzahl",
            3420,
            "Solar loading break speed enabled",
            sequence,
            RangeDependency("Solar_Pausendrehzahl", 3421, 20, 100),
        ),
        (
            "Solar_OPumpenverzoegerung",
            3422,
            "Solar pump delay enabled",
            base,
            Dependency("Solar_Pumpenverzoegerung", 3423, tuple(range(5, 601, 5))),
        ),
    ):
        systems = tuple(
            sorted(
                system
                for system in BX_PLUS_SOLAR_SYSTEMS
                if name != "Solar_OPausendrehzahl" or (system // 100) % 100 >= 2
            )
        )
        yield Setting(
            name,
            index,
            label,
            "switch",
            True,
            installed_by=installed,
            dependencies=(*deps, Dependency("Solar_SystemId", 3416, systems)),
            requested_conditions=(RequestedCondition(1, (companion,)),),
        )

    # Native volatile eligibility bit, not a guessed relay/topology mapping.
    # At least two actually active and assigned stores in the selected native
    # system must be present, including systems where store 1 is disabled.
    pairs = AnyDependencies(
        tuple(
            (
                Dependency(
                    "Solar_SystemId",
                    3416,
                    tuple(
                        sorted(
                            system
                            for system in BX_PLUS_SOLAR_SYSTEMS
                            if (system // 100) % 100 >= second
                        )
                    ),
                ),
                *(
                    dep
                    for slot in (first, second)
                    for dep in (
                        RangeDependency(
                            f"Solar_Sp{slot}_Sensor1_Nr", 3576 + 36 * (slot - 1), 1, 65
                        ),
                        Dependency(
                            f"Solar_Sp{slot}_Aktiviert_Modus",
                            3604 + 36 * (slot - 1),
                            (1, 2),
                        ),
                    )
                ),
            )
            for first in range(1, 4)
            for second in range(first + 1, 5)
        )
    )
    name = "Solar_Spreizladung_dTDifferenz"
    for selector, alias, unit, limits in (
        (0, "_K", "K", ("20", "90", "1", "0.1")),
        (1, "_R", "°R", ("40", "180", "2", "0.1")),
    ):
        yield Setting(
            name,
            3425,
            "Solar spread loading temperature differential",
            "number",
            True,
            limits=limits,
            unit=unit,
            installed_by=installed,
            dependencies=(
                RangeDependency("Solar_Relais1_Nr", 3452, 1, 100),
                Dependency("Solar_ParallelbeladungMoeglich", 3439, (1,)),
                Dependency("Solar_OSpreizladung", 3424, (1,)),
                pairs,
                Dependency("TemperatureHysteresisSelector", 60, (selector,)),
            ),
            compound_mirrors=((name, 3425, name + alias, 3426 + selector),),
        )

        # The option itself has stable identity across the selected unit.
        # The companion uses the same exact native parent/child contract.
        minimum, maximum, step = (200, 900, 10) if selector == 0 else (400, 1800, 20)
        yield Setting(
            "Solar_OSpreizladung",
            3424,
            "Solar spread loading enabled",
            "switch",
            True,
            installed_by=installed,
            dependencies=(
                RangeDependency("Solar_Relais1_Nr", 3452, 1, 100),
                Dependency("Solar_ParallelbeladungMoeglich", 3439, (1,)),
                pairs,
                Dependency("TemperatureHysteresisSelector", 60, (selector,)),
            ),
            compound_mirrors=((name, 3425, name + alias, 3426 + selector),),
            requested_conditions=(
                RequestedCondition(
                    1,
                    (Dependency(name, 3425, tuple(range(minimum, maximum + 1, step))),),
                ),
            ),
        )


BX_PLUS_SOLAR_LOADING_LOGIC_SETTINGS = tuple(_solar_loading_logic_settings())


def _solar_dedicated_settings():
    """Ordinary adjustments for independently assigned native solar functions."""
    output = RangeDependency("Solar_Relais1_Nr", 3452, 1, 100)

    def collector_conditions(name, index, mask):
        return (
            output,
            Dependency(name, index, (mask,)),
            *(
                RangeDependency(
                    f"Solar_Kol{slot}_Sensor1_Nr", 3536 + 14 * (slot - 1), 1, 65
                )
                for slot in range(1, 4)
                if mask & (1 << (slot - 1))
            ),
        )

    # The native mask is a read-only selection. Each mutually exclusive
    # contract requires every selected collector, not just a default bit.
    for slot in range(1, 4):
        offset = (slot - 1) * 31
        root = f"Solar_Wf{slot}_Bypass"
        installed = RangeDependency(f"{root}_Sensor1_Nr", 3896 + offset, 1, 65)
        for mask in range(1, 8):
            yield from _operating_pair(
                f"{root}_dTein",
                3908 + offset,
                f"{root}_dTaus",
                3911 + offset,
                f"Solar bypass {slot} differential",
                installed,
                (
                    Dependency(f"{root}_Aktiviert_Modus", 3888 + offset, (1, 2)),
                    Dependency(f"{root}_Variante", 3894 + offset, (0, 1)),
                    RangeDependency(f"{root}_Relais1_Nr", 3900 + offset, 1, 100),
                    *collector_conditions(
                        f"{root}_KollektorMaske", 3893 + offset, mask
                    ),
                ),
                (
                    (
                        0,
                        "_K",
                        "K",
                        ("1", "20", "0.5", "0.1"),
                        ("0.5", "19.5", "0.5", "0.1"),
                    ),
                    (1, "_R", "°R", ("2", "40", "1", "0.1"), ("1", "39", "1", "0.1")),
                ),
                rising=True,
            )
    root = "Solar_Wf1_CsBypass"
    installed = RangeDependency(f"{root}_SensorEinstrahlung_Nr", 3988, 1, 65)
    for mask in range(1, 8):
        for suffix, index, limits, unit, label in (
            ("Einstrahlung", 3991, ("100", "500", "50", "1"), "W/m²", "irradiation"),
            ("Verzoegerung", 3992, ("10", "300", "1", "1"), "s", "delay"),
        ):
            yield Setting(
                f"{root}_{suffix}",
                index,
                f"Solar CS bypass {label}",
                "number",
                True,
                limits=limits,
                unit=unit,
                installed_by=installed,
                dependencies=(
                    Dependency(f"{root}_Aktiviert_Modus", 3981, (1, 2)),
                    *collector_conditions(f"{root}_KollektorMaske", 3986, mask),
                ),
            )
    root = "Solar_Wf1_Zieltemperatur"
    installed = RangeDependency(f"{root}_Sensor1_Nr", 4341, 1, 65)
    deps = (
        output,
        RangeDependency("Solar_Kol1_Sensor1_Nr", 3536, 1, 65),
        RangeDependency("Solar_Sp1_Sensor1_Nr", 3576, 1, 65),
        Dependency("Solar_Sp1_Aktiviert_Modus", 3604, (1, 2)),
        Dependency(f"{root}_Aktiviert_Modus", 4335, (1, 2)),
    )
    for suffix, index, label, variants in (
        (
            "Zieltemperatur",
            4344,
            "target temperature",
            (
                (0, "_C", "°C", ("20", "110", "1", "0.1")),
                (1, "_F", "°F", ("68", "230", "2", "0.1")),
            ),
        ),
        (
            "Anstieg",
            4347,
            "rise",
            (
                (0, "_K", "K", ("1", "20", "0.5", "0.1")),
                (1, "_R", "°R", ("2", "40", "1", "0.1")),
            ),
        ),
    ):
        name = f"{root}_{suffix}"
        for selector, alias, unit, limits in variants:
            yield Setting(
                name,
                index,
                f"Solar {label}",
                "number",
                True,
                limits=limits,
                unit=unit,
                installed_by=installed,
                dependencies=(
                    *deps,
                    Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                ),
                compound_mirrors=((name, index, name + alias, index + selector + 1),),
            )


def _solar_tube_exchanger_settings():
    """Native operational parameters, with topology and assignment checks."""
    output = RangeDependency("Solar_Relais1_Nr", 3452, 1, 100)
    clock = ("0", "1410", "30", "1")
    for slot in range(1, 4):
        offset = (slot - 1) * 18
        root = f"Solar_Wf{slot}_Roehrenkollektor"
        mask = root + "_KollektorMaske"
        installed = RangeDependency(mask, 3839 + offset, 1, 7)
        deps = (
            output,
            SolarSelection(mask, 3839 + offset),
            Dependency(root + "_Aktiviert_Modus", 3834 + offset, (1, 2)),
        )
        for suffix, index, other, other_index, relation in (
            ("tBeginn", 3840, "tEnde", 3841, "le"),
            ("tEnde", 3841, "tBeginn", 3840, "ge"),
        ):
            yield Setting(
                root + "_" + suffix,
                index + offset,
                f"Solar tube collector {slot} {'start' if suffix == 'tBeginn' else 'end'}",
                "number",
                True,
                limits=clock,
                unit="min",
                installed_by=installed,
                dependencies=deps,
                relative_constraints=(
                    RelativeConstraint(
                        root + "_" + other, other_index + offset, relation, 30
                    ),
                ),
                peer_limits=((root + "_" + other, clock),),
            )
        for suffix, index, bounds, unit, label in (
            ("Laufzeit", 3842, ("5", "600", "5", "1"), "s", "runtime"),
            ("Pausezeit", 3843, ("1", "60", "1", "1"), "min", "pause"),
        ):
            yield Setting(
                root + "_" + suffix,
                index + offset,
                f"Solar tube collector {slot} {label}",
                "number",
                True,
                limits=bounds,
                unit=unit,
                installed_by=installed,
                dependencies=deps,
            )
    for slot in range(1, 6):
        offset = (slot - 1) * 49
        root = f"Solar_Wf{slot}_ExtWT"
        installed = RangeDependency(root + "_Sensor1_Nr", 4094 + offset, 1, 65)
        deps = (
            output,
            SolarSelection(root + "_SpeicherMaske", 4089 + offset, stores=True),
            RangeDependency(root + "_Relais1_Nr", 4102 + offset, 1, 100),
        )
        for suffix, index, bounds, label in (
            ("Nachlaufzeit", 4090, ("0", "15", "1", "1"), "run-on"),
            ("Mindestlaufzeit", 4092, ("1", "15", "1", "1"), "minimum runtime"),
        ):
            yield Setting(
                root + "_" + suffix,
                index + offset,
                f"Solar exchanger {slot} {label}",
                "number",
                True,
                limits=bounds,
                unit="min",
                installed_by=installed,
                dependencies=deps,
            )
        yield from _operating_pair(
            root + "_dTein",
            4112 + offset,
            root + "_dTaus",
            4115 + offset,
            f"Solar exchanger {slot} differential",
            installed,
            deps,
            (
                (
                    0,
                    "_K",
                    "K",
                    ("1", "20", "0.5", "0.1"),
                    ("0.5", "19.5", "0.5", "0.1"),
                ),
                (1, "_R", "°R", ("2", "40", "1", "0.1"), ("1", "39", "1", "0.1")),
            ),
            rising=True,
        )
        for suffix, index, label, variants in (
            (
                "ZieltemperaturSekundaer",
                4109,
                "target",
                (
                    (0, "_C", "°C", ("15", "95", "1", "0.1")),
                    (1, "_F", "°F", ("60", "204", "2", "0.1")),
                ),
            ),
            (
                "dTAnstieg",
                4121,
                "rise",
                (
                    (0, "_K", "K", ("1", "30", "1", "0.1")),
                    (1, "_R", "°R", ("2", "60", "2", "0.1")),
                ),
            ),
        ):
            name = root + "_" + suffix
            for selector, alias, unit, limits in variants:
                yield Setting(
                    name,
                    index + offset,
                    f"Solar exchanger {slot} {label}",
                    "number",
                    True,
                    limits=limits,
                    unit=unit,
                    installed_by=installed,
                    dependencies=(
                        *deps,
                        Dependency(root + "_OZieltemperatur", 4091 + offset, (1,)),
                        RangeDependency(root + "_Sensor2_Nr", 4098 + offset, 1, 65),
                        Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                    ),
                    compound_mirrors=(
                        (
                            name,
                            index + offset,
                            name + alias,
                            index + offset + selector + 1,
                        ),
                    ),
                )


BX_PLUS_SOLAR_DEDICATED_SETTINGS = (
    *tuple(_solar_dedicated_settings()),
    *tuple(_solar_tube_exchanger_settings()),
)


def _heating_comfort_settings():
    """Native heating comfort corrections and sensor-based room thermostats.

    BX Plus manual heating circuit adjustment channels: day/night correction,
    room setpoint and hysteresis. Keep flow safety limits and topology intact.
    All indices, selector options and bounds are checked against exact RPT.
    """
    # The native holiday shortcut is available after commissioning and
    # edits a controller-wide day counter, not an individual circuit.
    yield Setting(
        "Urlaubsfunktion_Tage",
        19063,
        "Controller-wide holiday remaining days",
        "number",
        True,
        limits=("0", "200", "1", "1"),
        unit="d",
        dependencies=(Dependency("InbetriebnahmeAbgeschlossen", 68, (1,)),),
    )
    for circuit in range(1, 8):
        offset = (circuit - 1) * 495
        root = f"Heizung_Heizkreis{circuit}"
        installed = Dependency(f"{root}_Type", 13684 + offset, (1,))
        active = Dependency(f"{root}_Aktiviert_Modus", 13689 + offset, (1, 2))
        heating = Dependency(f"{root}_System", 13697 + offset, (0, 2))
        regulation = Dependency(f"{root}_Heizsystem", 13978 + offset, (1, 2, 3))
        # Native status menus reference circuit 1 for coupled followers.
        # This is the configured preference, never a forced runtime status.
        coupling = (
            (Dependency(f"{root}_Kopplung", 14039 + offset, (0,)),)
            if circuit != 1
            else ()
        )
        yield Setting(
            f"{root}_Betriebsart",
            14014 + offset,
            (
                "Heating circuit 1 configured mode (including coupled circuits)"
                if circuit == 1
                else f"Heating circuit {circuit} configured mode"
            ),
            "select",
            True,
            options=(
                ("Auto", 0),
                ("Day", 1),
                ("Night", 2),
                ("Summer", 3),
                ("Holiday", 4),
                ("Off", 5),
            ),
            installed_by=installed,
            dependencies=(active, *coupling),
            requested_conditions=(
                RequestedCondition(
                    4, (RangeDependency("Urlaubsfunktion_Tage", 19063, 1, 200),)
                ),
                RequestedCondition(
                    0,
                    (
                        Dependency(f"{root}_OUrlaub", 14176 + offset, (0,)),
                        Dependency("Urlaubsfunktion_Tage", 19063, (0,)),
                    ),
                ),
            ),
        )
        for suffix, index, low, high, label, extra in (
            ("dTTageskorrektur", 13727, -5, 45, "day correction", ()),
            (
                "dTNachtkorrektur",
                13730,
                -20,
                30,
                "night correction",
                (
                    Dependency(f"{root}_OSchaltuhr", 13703 + offset, (1,)),
                    Dependency(f"{root}_ModusSchaltuhr", 13704 + offset, (0,)),
                ),
            ),
        ):
            name = f"{root}_{suffix}"
            index += offset
            for selector, alias, unit, factor in (
                (0, "_K", "K", 1),
                (1, "_R", "°R", 2),
            ):
                yield Setting(
                    name,
                    index,
                    f"Heating circuit {circuit} {label}",
                    "number",
                    True,
                    limits=(str(low * factor), str(high * factor), str(factor), "0.1"),
                    unit=unit,
                    dependencies=(
                        active,
                        heating,
                        regulation,
                        *extra,
                        Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                    ),
                    installed_by=installed,
                    compound_mirrors=(
                        (name, index, name + alias, index + selector + 1),
                    ),
                )
        limit_conditions = (
            active,
            heating,
            Dependency(f"{root}_OHeizgrenze", 13739 + offset, (1,)),
            RangeDependency(f"{root}_Sensor2_Nr", 13800 + offset, 1, 65),
        )
        for suffix, index, label, modes in (
            ("TSommerTag", 13741, "day heating cut-off", (0, 1)),
            ("TSommerNacht", 13744, "night heating cut-off", (1,)),
        ):
            name = f"{root}_{suffix}"
            index += offset
            for selector, alias, unit, limits in (
                (0, "_C", "°C", ("0", "40", "1", "0.1")),
                (1, "_F", "°F", ("32", "104", "2", "0.1")),
            ):
                yield Setting(
                    name,
                    index,
                    f"Heating circuit {circuit} {label}",
                    "number",
                    True,
                    limits=limits,
                    unit=unit,
                    installed_by=installed,
                    dependencies=(
                        *limit_conditions,
                        Dependency(f"{root}_Heizgrenze", 13740 + offset, modes),
                        Dependency("TemperatureHysteresisSelector", 60, (selector,)),
                    ),
                    compound_mirrors=(
                        (name, index, name + alias, index + selector + 1),
                    ),
                )
        for suffix, index, label in (
            ("tSommerTagEin", 13700, "heating limit day period start"),
            ("tSommerTagAus", 13701, "heating limit day period end"),
        ):
            yield Setting(
                f"{root}_{suffix}",
                index + offset,
                f"Heating circuit {circuit} {label}",
                "number",
                True,
                limits=("0", "1425", "15", "1"),
                unit="min",
                installed_by=installed,
                dependencies=(
                    *limit_conditions,
                    Dependency(f"{root}_Heizgrenze", 13740 + offset, (1,)),
                ),
            )
        for thermostat in range(1, 6):
            prefix = f"{root}_Raumthermostat{thermostat}"
            base = 13819 + offset + (thermostat - 1) * 32
            conditions = (
                active,
                heating,
                Dependency(f"{prefix}_Option", base, (1,)),
                Dependency(f"{prefix}_Aktiviert", base + 1, (1, 2)),
                Dependency(f"{prefix}_Typ", base + 4, (0,)),
                RangeDependency(f"{prefix}_Sensor1_Nr", base + 15, 1, 65),
            )
            for suffix, delta, label, variants in (
                (
                    "TRaum",
                    5,
                    "room setpoint",
                    (
                        ("_C", "°C", ("10", "30", "1", "0.1")),
                        ("_F", "°F", ("50", "86", "2", "0.1")),
                    ),
                ),
                (
                    "dTRaum",
                    8,
                    "room hysteresis",
                    (
                        ("_K", "K", ("0.5", "20", "0.1", "0.1")),
                        ("_R", "°R", ("1", "40", "0.2", "0.1")),
                    ),
                ),
                (
                    "dTAbsenkung",
                    11,
                    "room setback",
                    (
                        ("_K", "K", ("1", "20", "1", "0.1")),
                        ("_R", "°R", ("2", "40", "2", "0.1")),
                    ),
                ),
            ):
                name = f"{prefix}_{suffix}"
                index = base + delta
                for selector, (alias, unit, limits) in enumerate(variants):
                    yield Setting(
                        name,
                        index,
                        f"Heating circuit {circuit} thermostat {thermostat} {label}",
                        "number",
                        True,
                        limits=limits,
                        unit=unit,
                        dependencies=(
                            *conditions,
                            *(
                                (Dependency(f"{prefix}_OSchaltuhr", base + 2, (1,)),)
                                if suffix == "dTAbsenkung"
                                else ()
                            ),
                            Dependency(
                                "TemperatureHysteresisSelector", 60, (selector,)
                            ),
                        ),
                        installed_by=installed,
                        compound_mirrors=(
                            (name, index, name + alias, index + selector + 1),
                        ),
                    )


BX_PLUS_HEATING_COMFORT_SETTINGS = tuple(_heating_comfort_settings())


SETTINGS = (
    *BX_PLUS_SETTINGS,
    *BX_PLUS_LOGGING_SETTINGS,
    *BX_PLUS_MIXER_SETTINGS,
    *BX_PLUS_HQM_SETTINGS,
    *BX_PLUS_HEATING_SETTINGS,
    *BX_PLUS_HEATING_COMFORT_SETTINGS,
    *BX_PLUS_HEATING_OPERATING_SETTINGS,
    *BX_PLUS_PUMP_SETTINGS,
    *BX_PLUS_PROGRAM_OPTIONS,
    *BX_PLUS_THERMAL_OPTIONS,
    *BX_PLUS_WEEKLY_TIMER_OPTIONS,
    *BX_PLUS_COORDINATION_OPTIONS,
    *BX_PLUS_OPERATING_MODE_OPTIONS,
    *BX_PLUS_ROOM_THERMAL_CONTROLS,
    *BX_PLUS_ACTIVITY_SETTINGS,
    *BX_PLUS_REMAINING_OPERATING_SETTINGS,
    *BX_PLUS_REFERENCE_SETTINGS,
    *BX_PLUS_DIFFERENTIAL_SETTINGS,
    *BX_PLUS_TRANSFER_SETTINGS,
    *BX_PLUS_SOLID_FUEL_MIXER_SETTINGS,
    *BX_PLUS_ADDITIONAL_OPERATING_SETTINGS,
    *BX_PLUS_SOLAR_STORE_SETTINGS,
    *BX_PLUS_SOLAR_COLLECTOR_SETTINGS,
    *BX_PLUS_SOLAR_DEDICATED_SETTINGS,
    *BX_PLUS_SOLAR_LOADING_LOGIC_SETTINGS,
    *BX_PLUS_THERMOSTAT_SETTINGS,
    *BX_PLUS_TIMING_SETTINGS,
    *BX_PLUS_LOADING_SETTINGS,
)
