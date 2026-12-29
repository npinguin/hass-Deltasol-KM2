"""Read the exact locally supplied RPT catalogue without executing vendor code."""

import hashlib
import io
import os
import re
import struct
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from functools import cached_property, lru_cache
from pathlib import Path
from types import MappingProxyType
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

from .vbus import Packet, parameter_hash

BX_PLUS_SHA256 = "1bcc59cac3d4176c68de255fced3b95840bada06db33b0bdae0cddb007a9f079"
BX_PLUS_MENU = "BXPLUS_2.08/BXPlus_208-Menu.xml"
BX_PLUS_CHANGESET = 0x2734DABC
# Exact BX Plus 2.08 descriptor selects MX2Filter. These native families
# depend on Solar_SystemId, not the generic optional-function type.
SOLAR_DEDICATED = re.compile(
    r"^(Solar_Wf([1-9][0-9]*)_(Roehrenkollektor|Bypass|CsBypass|"
    r"Frostschutz|ExtWT|Zieltemperatur|Bereitschaft|DrainBack))(?:_|$)"
)
MAX_ARCHIVE = 32 * 1024 * 1024
MAX_XML = 64 * 1024 * 1024
VBUS_SPECIFICATION_SHA256 = (
    "5895a28248adc88c099a562d2754f61c0dac5c3106f3cfc53c76351b367a8cbe"
)
VBUS_SPECIFICATION_SIZE = 647548
VBUS_SPECIFICATION_DATECODE = 20240922
VBUS_SPECIFICATION_URL = (
    "https://raw.githubusercontent.com/danielwippermann/resol-vbus/"
    "ca988669c4bdb4f264f1432075523e77c6740d84/src/vbus_specification.vsf"
)
SENSITIVE = re.compile(
    r"passw|kennwort|pin(code)?|secret|credential|auth|token|api.?key|"
    r"zugangscode|zugriffscode|servicecode|installercode|access.?code|"
    r"bediener.?code|benutzer.?code|operator.?code|freigabe.?code|"
    r"installateur.?code|kundendienst.?code|sicherheits.?code|login|"
    r"serial|seriennummer|macaddr|ipaddr|hostname|email|e.mail|"
    r"telefon|phone|benutzer|username|user.?id|standort|location|"
    r"longitude|latitude|ssid|wlan|wifi|network|netzwerk|adresse|address",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CatalogSource:
    """Versioned catalogue source selected by controller identity and changeset."""

    address: int
    changeset: int
    filename: str
    menu_member: str
    digest: str
    url: str


CATALOG_SOURCES = (
    CatalogSource(
        0x7112,
        BX_PLUS_CHANGESET,
        "BXPLUS_2.08.zip",
        BX_PLUS_MENU,
        BX_PLUS_SHA256,
        "https://www.mastersolar.rs/wp-content/uploads/2021/02/BXPLUS_2.08.zip",
    ),
)


class CatalogError(ValueError):
    """A locally supplied definition is missing or cannot be trusted."""


class CatalogMissing(CatalogError):
    """The exact catalogue is not yet cached."""


class CatalogUnavailable(CatalogError):
    """Temporary catalogue I/O failure, distinct from rejected content."""


@dataclass(frozen=True)
class PacketField:
    """Native wire metadata, not canonical property identity or availability."""

    field_id: str
    unit_code: str | None
    precision: int
    type_id: int
    # Offset, right shift, mask, signed byte, integer weight.
    parts: tuple[tuple[int, int, int, int, int], ...]
    unit_text: str | None = None

    def decode(self, payload):
        """Decode only complete fields; never turn a truncated value into zero."""
        if not self.parts or any(offset >= len(payload) for offset, *_ in self.parts):
            return None
        value = 0
        for offset, shift, mask, signed, factor in self.parts:
            byte = payload[offset]
            if signed and byte >= 128:
                byte -= 256
            if mask != 255:
                byte &= mask
            value += (byte >> shift) * factor
        return value / 10**self.precision if self.precision else value


@dataclass(frozen=True)
class PacketTemplate:
    """One exact native route mask and field definition set."""

    destination: int
    destination_mask: int
    source: int
    source_mask: int
    command: int
    fields: tuple[PacketField, ...]

    def matches(self, packet):
        return (
            packet.destination & self.destination_mask
            == self.destination & self.destination_mask
            and packet.source & self.source_mask == self.source & self.source_mask
            and packet.command == self.command
        )


@dataclass(frozen=True)
class DeviceTemplate:
    """A native VSF device description, never an installed device identity."""

    address: int
    address_mask: int
    peer: int
    peer_mask: int
    name: str

    def matches(self, address, peer):
        return (
            address & self.address_mask == self.address & self.address_mask
            and peer & self.peer_mask == self.peer & self.peer_mask
        )


@dataclass(frozen=True)
class PacketCatalog:
    """Static VBus 1.0 specification; no value cache or HA ownership."""

    templates: tuple[PacketTemplate, ...]
    device_templates: tuple[DeviceTemplate, ...] = ()

    def device_name(self, address, peer):
        """Return label evidence only when the exact mask match is unique."""
        matches = [
            template
            for template in self.device_templates
            if template.matches(address, peer)
        ]
        if len(matches) != 1:
            return ("ambiguous" if matches else "unknown"), None
        return "matched", matches[0].name

    def fields_for(self, packet):
        if not isinstance(packet, Packet):
            return ()
        matches = [template for template in self.templates if template.matches(packet)]
        # Ambiguous routes cannot authorize a semantic mapping.
        return matches[0].fields if len(matches) == 1 else ()

    def decode_fields(self, packet):
        """Keep native unit/type evidence attached to each complete field."""
        return tuple(
            (field, value)
            for field in self.fields_for(packet)
            if (value := field.decode(packet.payload)) is not None
        )

    def decode(self, packet):
        return {field.field_id: value for field, value in self.decode_fields(packet)}


def parse_packet_catalog(data):
    """Read pinned VSF 20240922; do not bundle or execute vendor data.

    Format reference: MIT resol-vbus specification-file.js at
    ca988669c4bdb4f264f1432075523e77c6740d84. The existing semantic mapping
    remains authoritative; field IDs alone do not specify byte encoding.
    """
    if (
        len(data) != VBUS_SPECIFICATION_SIZE
        or hashlib.sha256(data).hexdigest() != VBUS_SPECIFICATION_SHA256
    ):
        raise CatalogError("Unsupported VBus specification digest")
    return _parse_verified_packet_catalog(data)


@lru_cache(maxsize=1)
def _parse_verified_packet_catalog(data):
    def table(count, offset, layout):
        row = struct.Struct(layout)
        end = offset + count * row.size
        if count < 0 or offset < 0 or end > len(data):
            raise CatalogError("Invalid VBus specification table")
        return row.iter_unpack(memoryview(data)[offset:end])

    try:
        checksum_a, checksum_b, length, version, offset = struct.unpack_from(
            "<HHIII", data
        )
        if checksum_a != checksum_b or length != len(data) or version != 1:
            raise CatalogError("Invalid VBus specification header")
        (
            datecode,
            text_count,
            text_offset,
            localized_count,
            localized_offset,
            unit_count,
            unit_offset,
            device_count,
            device_offset,
            packet_count,
            packet_offset,
        ) = struct.unpack_from("<11i", data, offset)
        if datecode != VBUS_SPECIFICATION_DATECODE:
            raise CatalogError("Unsupported VBus specification datecode")
        text_pointers = tuple(row[0] for row in table(text_count, text_offset, "<i"))

        def text(index):
            if not 0 <= index < len(text_pointers):
                raise CatalogError("Invalid VBus specification text index")
            start = text_pointers[index]
            if not 0 <= start < len(data):
                raise CatalogError("Invalid VBus specification text offset")
            return data[start : data.index(b"\x00", start)].decode("utf-8")

        localized = tuple(table(localized_count, localized_offset, "<3i"))
        devices = []
        for address, mask, peer, peer_mask, label in table(
            device_count, device_offset, "<HHHHi"
        ):
            if not 0 <= label < len(localized):
                raise CatalogError("Invalid VBus device label index")
            # English is a display label; never part of a native identity.
            devices.append(
                DeviceTemplate(
                    address, mask, peer, peer_mask, text(localized[label][0])
                )
            )
        units = {
            unit_id: (text(code), text(symbol))
            for unit_id, _, code, symbol in table(unit_count, unit_offset, "<4i")
        }
        templates = []
        for dest, dest_mask, src, src_mask, command, count, start in table(
            packet_count, packet_offset, "<HHHHH2xii"
        ):
            fields = []
            seen = set()
            for field, _, unit, precision, type_id, parts_count, parts_offset in table(
                count, start, "<7i"
            ):
                field_id = text(field)
                parts = tuple(table(parts_count, parts_offset, "<IbBBxq"))
                if (
                    field_id in seen
                    or not 0 <= precision <= 6
                    or not parts
                    or any(
                        byte >= 508
                        or not 0 <= shift <= 7
                        or not mask
                        or signed not in (0, 1)
                        for byte, shift, mask, signed, _ in parts
                    )
                ):
                    raise CatalogError("Invalid VBus specification field")
                seen.add(field_id)
                unit_code, unit_text = units.get(unit, (None, None))
                fields.append(
                    PacketField(
                        field_id, unit_code, precision, type_id, parts, unit_text
                    )
                )
            templates.append(
                PacketTemplate(dest, dest_mask, src, src_mask, command, tuple(fields))
            )
        return PacketCatalog(tuple(templates), tuple(devices))
    except (struct.error, UnicodeError, ValueError) as err:
        if isinstance(err, CatalogError):
            raise
        raise CatalogError("Invalid VBus specification") from err


def load_packet_catalog(path, *, acquire=False):
    """Load pinned metadata; only explicit acquisition can access the network."""
    try:
        with open(path, "rb") as stream:
            data = stream.read(VBUS_SPECIFICATION_SIZE + 1)
    except FileNotFoundError as err:
        if acquire:
            return download_packet_catalog(path)
        raise CatalogMissing("VBus specification not cached") from err
    except OSError as err:
        raise CatalogUnavailable("VBus specification unavailable") from err
    return parse_packet_catalog(data)


def download_packet_catalog(path):
    """Acquire the exact public VSF through the existing verified cache path."""
    return _download_verified_catalog(
        path,
        VBUS_SPECIFICATION_URL,
        VBUS_SPECIFICATION_SIZE,
        parse_packet_catalog,
        "VBus specification",
    )


def source_for(address, changeset):
    """Never select a catalogue by gateway firmware or changeset alone."""
    matches = [
        source
        for source in CATALOG_SOURCES
        if (source.address, source.changeset) == (address, changeset)
    ]
    if len(matches) != 1:
        raise CatalogError("Unsupported controller catalogue")
    return matches[0]


@dataclass(frozen=True)
class Definition:
    """Catalogue metadata, never proof of live availability or write access."""

    name: str
    index: int | None
    storage: str
    type_id: str | None
    metadata: dict
    excluded: str | None = None

    @cached_property
    def sensitive(self):
        """Cache the immutable catalogue classification across owner projections."""
        return self.excluded == "sensitive" or any(
            SENSITIVE.search(str(value))
            for value in (
                self.name,
                self.type_id,
                self.metadata.get("struct_ref"),
                self.metadata.get("compound_ref"),
                *self.metadata.get("type_chain", []),
            )
            if value
        )


def is_sensitive(definition):
    """Shared fail-closed classifier for discovery, export and comparison."""
    return definition.sensitive


@dataclass(frozen=True)
class ProfileBinding:
    """Static contracts of one exact catalogue and native profile."""

    profile: object
    bound: tuple
    rejected: dict
    catalog: object = field(repr=False, compare=False)
    _reference_predicates: dict = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _installation_predicates: dict = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    @cached_property
    def settings_by_name(self):
        index = {}
        for setting in self.bound:
            index.setdefault(setting.name, []).append(setting)
        return MappingProxyType(
            {name: tuple(settings) for name, settings in index.items()}
        )

    @cached_property
    def selector_layout(self):
        return self.profile._selector_layout(self.bound, self.catalog)

    @cached_property
    def capture_hint_selectors(self):
        return self.profile._capture_hint_selectors(self.bound)

    @cached_property
    def native_input_layout(self):
        return MappingProxyType(
            self.profile.native_input_registry(self.catalog)
            if self.profile.native_input_registry
            else {}
        )

    @cached_property
    def hardware_preferences(self):
        return MappingProxyType(
            {
                group: MappingProxyType(fields)
                for group, fields in self.profile._hardware_preference_layout(
                    self.catalog
                ).items()
            }
        )

    @cached_property
    def controller_references(self):
        """Immutable static controller reference index for this exact binding."""
        return MappingProxyType(
            {
                root: MappingProxyType(fields)
                for root, fields in self.profile._controller_reference_contracts(
                    self.catalog
                ).items()
            }
        )

    def reference_predicate(self, catalog, root, type_value, name):
        key = (root, type_value, name)
        if key not in self._reference_predicates:
            result = self.profile.native_reference_conditions(
                root, type_value, name, catalog=catalog
            )
            self._reference_predicates.setdefault(key, result)
        return self._reference_predicates[key]

    def installation_predicate(self, catalog, definition):
        name = definition.name
        if name not in self._installation_predicates:
            result = self.profile.native_installation_preference_conditions(
                catalog, definition
            )
            self._installation_predicates.setdefault(name, result)
        return self._installation_predicates[name]


@dataclass(frozen=True)
class Catalog:
    digest: str
    definitions: tuple[Definition, ...]
    # Set by the verified source adapter, never inferred from a raw parse.
    source: CatalogSource | None = None
    # Static binding results belong to this exact normalized catalogue instance.
    # A replacement catalogue starts empty, even if its source digest is equal.
    _profile_bindings: dict = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _function_menu_layouts: dict = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _preference_variants: dict = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    def bound_profile(self, profile, build):
        """Reuse static contracts, never live observations or write authority."""
        key = id(profile)
        cached = self._profile_bindings.get(key)
        if cached is None:
            bound, rejected = build(self)
            # Retain the profile identity to avoid object-ID reuse. Concurrent
            # first readers may compile twice but publish one complete result.
            cached = self._profile_bindings.setdefault(
                key, ProfileBinding(profile, bound, rejected, self)
            )
        return cached

    def profile_binding(self, profile, build):
        binding = self.bound_profile(profile, build)
        return binding.bound, dict(binding.rejected)

    def bound_selector_layout(self, profile, contracts):
        """Reuse only an already bound complete cohort, not an arbitrary subset."""
        binding = self._profile_bindings.get(id(profile))
        if binding is not None and binding.bound is contracts:
            return binding.selector_layout
        return None

    def matches(self, address, changeset):
        """One compatibility check for all consumers of normalized metadata."""
        return (
            self.source is not None
            and self.source in CATALOG_SOURCES
            and self.digest == self.source.digest
            and (address, changeset) == (self.source.address, self.source.changeset)
        )

    @cached_property
    def by_name(self):
        result = {}
        for definition in self.definitions:
            if definition.name in result and result[definition.name] != definition:
                raise CatalogError("Conflicting parameter definitions")
            result[definition.name] = definition
        return result

    @cached_property
    def sensitive_indices(self):
        return frozenset(
            definition.index
            for definition in self.definitions
            if definition.index is not None and is_sensitive(definition)
        )

    @cached_property
    def exact_index_names(self):
        """Exact static scalar/packed IDs, never cached device observations."""
        counts = Counter(definition.index for definition in self.definitions)
        return frozenset(
            definition.name
            for definition in self.definitions
            if definition.excluded is None
            and not is_sensitive(definition)
            and type(definition.index) is int
            and 0 < definition.index <= 65535
            and counts[definition.index] == 1
            and definition.metadata.get("type_chain")
            and not definition.metadata.get("unresolved_base")
        )

    @cached_property
    def function_selectors(self):
        """One static catalogue index of typed native function slots."""
        result = {}
        for definition in self.definitions:
            if selector := function_selector(definition):
                name, slot, family = selector
                result[name] = (slot, family, definition)
        return result

    @cached_property
    def function_inventory_fields(self):
        """Exact stored Type/Nr/activity fields, not observed installation state."""
        result = {}
        for name, (_, _, selector) in self.function_selectors.items():
            fields = (
                ("type", selector, None),
                ("number", self.by_name.get(name + "_Nr"), "Number"),
                (
                    "activity",
                    self.by_name.get(name + "_Aktiviert_Modus"),
                    "ActivityMode",
                ),
            )
            result[name] = {
                role: definition
                for role, definition, native_type in fields
                if definition is not None
                and definition.name in self.exact_index_names
                and definition.index not in self.sensitive_indices
                and definition.metadata.get("rpt_storage") == "preferences"
                and (
                    native_type is None
                    or native_type in definition.metadata.get("type_chain", ())
                )
            }
        return result

    def function_activity_field(self, slot):
        """Exact dedicated activity, not the generic registration-slot mode."""
        definition = self.by_name.get(slot + "_Aktiviert_Modus")
        if (
            definition is not None
            and definition.name in self.exact_index_names
            and definition.index not in self.sensitive_indices
            and definition.metadata.get("rpt_storage") == "preferences"
            and "ActivityMode" in definition.metadata.get("type_chain", ())
        ):
            return definition
        return None

    @cached_property
    def function_reference_fields(self):
        """Exact stored native reference fields; not applicability or wiring."""
        result = {}
        roots = self.function_selectors
        for name, definition in self.by_name.items():
            match = SOLAR_DEDICATED.match(name)
            root = match or re.match(r"^(.+?[1-9][0-9]*)_", name)
            if (
                root is None
                or (
                    match is None
                    and root[1] not in roots
                    and not re.fullmatch(
                        r"Solar_(?:Kol[1-3]|Sp[1-5])|"
                        r"Heizung_Relais(?:Anforderung|Pumpe|Ventil)[12]",
                        root[1],
                    )
                )
                or name not in self.exact_index_names
                or definition.index in self.sensitive_indices
                or definition.metadata.get("rpt_storage")
                not in ("preferences", "persistent")
            ):
                continue
            kinds = {
                FUNCTION_REFERENCE_TYPES[native]
                for native in definition.metadata.get("type_chain", ())
                if native in FUNCTION_REFERENCE_TYPES
            }
            # The audited BX Plus terminal Sensor*Nr definitions share
            # one native sensor-ID namespace, not one measurement kind.
            chain = definition.metadata.get("type_chain", ())
            if chain and re.fullmatch(r"Sensor[A-Za-z0-9_]*Nr", chain[-1]):
                kinds.add("sensor_reference")
            if len(kinds) == 1:
                result.setdefault(root[1], {})[name] = (
                    kinds.pop(),
                    definition,
                )
        return result

    def other_function_menus(self, slot, kind):
        """Exact menus exclusively belonging to other known native types."""
        selector = self.function_selectors.get(slot)
        if selector is None or kind is None:
            return set()
        options = set(ordinal_options(selector[2]).values()) - {"Frei"}
        if kind not in options:
            return set()
        return {
            slot
            if option == "Wmz"
            and "WmzX_Type" in selector[2].metadata.get("type_chain", ())
            else f"{slot}_{option}"
            for option in options - {kind}
        }

    def applicable_function_references(self, slot, kind):
        """Exclude only references belonging exclusively to other native types."""
        key = ("references", slot, kind)
        if key in self._function_menu_layouts:
            return dict(self._function_menu_layouts[key])
        fields = self.function_reference_fields.get(slot, {})
        other_menus = self.other_function_menus(slot, kind)
        if not other_menus:
            return fields
        result = {}
        for name, row in fields.items():
            menus = row[1].metadata.get("menu_refs", ())
            # Selected conditional, common and unclassified fields stay eligible.
            # Menu membership is not proof of an applicable physical assignment.
            if menus and all(ref.get("menu") in other_menus for ref in menus):
                continue
            result[name] = row
        return dict(
            self._function_menu_layouts.setdefault(key, MappingProxyType(result))
        )

    @cached_property
    def menu_preference_fields(self):
        """Exact stored scalar or reviewed proxy reads; never write admission."""
        result = {}
        counts = Counter(definition.index for definition in self.definitions)
        for name, definition in self.by_name.items():
            metadata = definition.metadata
            chain = metadata.get("type_chain", ())
            if (
                is_sensitive(definition)
                or definition.index in self.sensitive_indices
                or not metadata.get("menu_refs")
                or metadata.get("compound_ref")
                or metadata.get("size_unverified")
                or metadata.get("size_bytes", 0) > 4
                or any(kind in chain for kind in ("Blob", "String", "Text"))
            ):
                continue
            # struct_ref is membership in the native function, not a
            # declaration that an indexed preference is itself a structure.
            scalar = (
                name in self.exact_index_names
                and metadata.get("rpt_storage") in ("preferences", "persistent")
                and (
                    "Boolean" in chain
                    or "Number" in chain
                    or "Time" in chain
                    or "DayTime" in chain
                    or _hqm_display_factor(definition)
                    or bool(metadata.get("value_text"))
                )
            )
            proxy = (
                (
                    metadata.get("compound_parent_read_candidate") is True
                    or metadata.get("compound_child_read_candidate") is True
                )
                and metadata.get("rpt_storage") == "abstract"
                and type(definition.index) is int
                and 0 < definition.index <= 65535
                and counts[definition.index] == 1
            )
            if scalar or proxy:
                result[name] = definition
        return result

    @cached_property
    def packed_weekly_fields(self):
        """One native Blob shape and allocation layout for capture and live reads."""
        result = {}
        for definition in self.by_name.values():
            match = re.fullmatch(
                r"(Wsu[0-9]+)_Schaltuhr_Woche_Tag(Mo|Di|Mi|Do|Fr|Sa|So)_Daten",
                definition.name,
            )
            metadata = definition.metadata
            if (
                not match
                or definition.name not in self.exact_index_names
                or definition.index in self.sensitive_indices
                or "Blob" not in metadata.get("type_chain", ())
                or metadata.get("size_bytes") != 12
                or metadata.get("size_unverified")
            ):
                continue
            flags = (
                self.by_name.get(f"{match[1]}_Belegt"),
                self.by_name.get(f"{match[1]}_Schaltuhr_Woche_Initialisiert"),
            )
            if all(
                flag is not None
                and flag.name in self.exact_index_names
                and flag.index not in self.sensitive_indices
                and "Boolean" in flag.metadata.get("type_chain", ())
                for flag in flags
            ):
                result[definition.name] = {flag.name: flag.index for flag in flags}
        return result

    @cached_property
    def function_preference_fields(self):
        """Index menu preferences by their native function membership."""
        result = {}
        for name, definition in self.menu_preference_fields.items():
            root = SOLAR_DEDICATED.match(name) or re.match(r"^(.+?[1-9][0-9]*)_", name)
            if root is not None:
                result.setdefault(root[1], {})[name] = definition
        return result

    @cached_property
    def structured_preference_fields(self):
        """Exact menu and direct stored preferences grouped by native structure."""
        result = {}
        candidates = dict(self.menu_preference_fields)
        for name, definition in self.by_name.items():
            metadata = definition.metadata
            if (
                name in self.exact_index_names
                and definition.index not in self.sensitive_indices
                and definition.excluded is None
                and metadata.get("force_use") == "true"
                and metadata.get("rpt_storage") == "preferences"
                and metadata.get("struct_ref")
            ):
                candidates.setdefault(name, definition)
        for name, definition in candidates.items():
            root = definition.metadata.get("struct_ref")
            if root and name.startswith(root + "_"):
                result.setdefault(root, {})[name] = definition
        return result

    @cached_property
    def input_preference_fields(self):
        """Exact native input menu memberships, not installed port authority."""
        result = {}
        for root, fields in self.structured_preference_fields.items():
            match = re.fullmatch(
                r"Sensor[A-Za-z]*_(Regler|Modul[1-5])_(S[1-9][0-9]*)", root
            )
            if match is None:
                continue
            menu = f"EingaengeAusgaenge_Eingaenge_{match[1]}_{match[2]}"
            for name, definition in fields.items():
                # Specialized native offsets have a single technical controller
                # owner, even when another role maps to the same physical port.
                if bx_plus_technical_read_kind(definition):
                    continue
                balance = (
                    root == "Sensor_Regler_S1"
                    and name in (root + "_MinimumWert", root + "_MaximumWert")
                    and any(
                        ref.get("menu") == "Status_MessBilanzwerte_Sensor"
                        and ref.get("menu_type") == "SensorBilanzwerte"
                        for ref in definition.metadata.get("menu_refs", ())
                    )
                )
                if balance or any(
                    ref.get("menu") == menu
                    for ref in definition.metadata.get("menu_refs", ())
                ):
                    result.setdefault((match[1], match[2]), {})[name] = definition
        return result

    @cached_property
    def controller_reference_fields(self):
        """Exact typed references in controller-wide menus, not scalar settings."""
        result = {}
        menus = {
            "Solar_Experte",
            "Solar_Urlaubsfunktion",
            "Solar_Funktionskontrolle",
            "Heizung_Estrichtrocknung",
            "Anlage_WTUmwaelzpumpe",
        }
        for name, definition in self.by_name.items():
            metadata = definition.metadata
            root = metadata.get("struct_ref")
            if (
                not isinstance(root, str)
                or not root.startswith(
                    ("Solar_", "Heizung_Estrichtrocknung", "Anlage_WTUmwaelzpumpe")
                )
                or not name.startswith(root + "_")
                or name not in self.exact_index_names
                or definition.index in self.sensitive_indices
                or metadata.get("rpt_storage") not in ("preferences", "persistent")
                or not any(
                    ref.get("menu") in menus for ref in metadata.get("menu_refs", ())
                )
            ):
                continue
            chain = metadata.get("type_chain", ())
            kinds = {
                FUNCTION_REFERENCE_TYPES[native]
                for native in chain
                if native in FUNCTION_REFERENCE_TYPES
            }
            if "SpeicherMaske" in chain or "HeizkreisEstrichtrocknungMaske" in chain:
                kinds.add("function_reference")
            if len(kinds) == 1:
                result.setdefault(root, {})[name] = (kinds.pop(), definition)
        return result

    @cached_property
    def controller_preference_fields(self):
        """Exact controller-wide menu preferences, including named global structures."""
        result = {}
        # These are actual BX Plus menu/structure pairs, not inferred object
        # instances. Solar topology identity and sensor assignments have
        # separate native owners and are not duplicated as settings here.
        global_menus = {
            "Blockierschutz": ("Grundeinstellungen_Blockierschutz",),
            "Heizung_Estrichtrocknung": ("Heizung_Estrichtrocknung",),
            "Anlage_WTUmwaelzpumpe": ("Anlage_WTUmwaelzpumpe",),
            "Solar": ("Solar_Grundeinstellungen_Ladelogik", "Solar_Experte"),
            "Solar_Urlaubsfunktion": ("Solar_Urlaubsfunktion",),
            **{
                f"Solar_Funktionskontrolle_{kind}_Basis": ("Solar_Funktionskontrolle",)
                for kind in (
                    "dTZuHoch",
                    "Nachtzirkulation",
                    "VlRlVertauscht",
                    "SpeicherMaximal",
                    "Neustarts",
                    "Datenspeicher",
                    "Echtzeituhr",
                )
            },
        }
        for name, definition in self.menu_preference_fields.items():
            if name == "Schema" or name.endswith(("_Nr", "Maske")):
                continue
            if bx_plus_technical_read_kind(definition):
                result[name] = definition
                continue
            if (
                name == "Solar_Funktionskontrolle_Neustarts_Neustarts"
                and definition.index == 6460
                and definition.metadata.get("struct_ref")
                == "Solar_Funktionskontrolle_Neustarts"
                and definition.metadata.get("rpt_storage") == "persistent"
                and any(
                    ref.get("menu") == "Datenlogger_CSV_BX_Plus" and not ref.get("mask")
                    for ref in definition.metadata["menu_refs"]
                )
            ):
                result[name] = definition
                continue
            if (
                name
                in (
                    "Heizung_Estrichtrocknung_Phase",
                    "Heizung_Estrichtrocknung_TVorlaufSoll",
                )
                and definition.metadata.get("struct_ref") == "Heizung_Estrichtrocknung"
                and any(
                    ref.get("menu") == "Status_Heizung_Estrichtrocknung"
                    for ref in definition.metadata["menu_refs"]
                )
            ):
                result[name] = definition
                continue
            root = definition.metadata.get("struct_ref")
            menus = (
                ("Grundeinstellungen", "Inbetriebnahme", "SDKarte", "Status")
                if not root
                else global_menus.get(root, ())
            )
            if (not root or name.startswith(root + "_")) and any(
                ref.get("menu") in menus for ref in definition.metadata["menu_refs"]
            ):
                result[name] = definition
        return result

    def controller_preference_candidates(self, solar_system=None):
        """RPT transfer selection: defer solar-wide reads until its selector is nonzero.

        MX2Filter's gate is not proof of installed topology or menu applicability.
        Keep controller-wide non-solar preferences independent of that selector.
        """
        return {
            name: definition
            for name, definition in self.controller_preference_fields.items()
            if not (definition.metadata.get("struct_ref") or "").startswith("Solar")
            or type(solar_system) is int
            and solar_system != 0
        }

    def preference_variant(self, definition, selected=None):
        """Reuse only the exact static proxy binding, never its live selection."""
        if not (
            definition.metadata.get("compound_parent_read_candidate")
            or definition.metadata.get("compound_child_read_candidate")
        ):
            return None, None
        if (
            self.source is None
            or not self.matches(self.source.address, self.source.changeset)
            or self.by_name.get(definition.name) is not definition
        ):
            return self._resolve_preference_variant(definition, selected)
        # Invalid/unknown selections all return selector evidence without a
        # child. Do not retain arbitrary caller values or foreign definitions.
        ordinal = selected if type(selected) is int and selected in (0, 1) else None
        key = (definition.name, ordinal)
        if key not in self._preference_variants:
            self._preference_variants.setdefault(
                key, self._resolve_preference_variant(definition, ordinal)
            )
        return self._preference_variants[key]

    def _resolve_preference_variant(self, definition, selected=None):
        """Resolve the exact unit selector and selected native proxy child.

        The verified RPT parent/child contract is read-only here. A missing
        selector or ambiguous child never supplies a guessed codec.
        """
        metadata = definition.metadata
        if not (
            metadata.get("compound_parent_read_candidate")
            or metadata.get("compound_child_read_candidate")
        ):
            return None, None
        selector = self.by_name.get(metadata.get("selector_ref"))
        if (
            selector is None
            or selector.name not in self.exact_index_names
            or selector.index in self.sensitive_indices
            or type(definition.index) is not int
            or is_sensitive(definition)
            or definition.index in self.sensitive_indices
        ):
            return None, None
        chain = metadata.get("type_chain", ())
        if selector.name == "TemperatureHysteresisSelector":
            suffixes = (
                ("C", "F")
                if "TemperatureProxy" in chain
                else ("K", "R")
                if "HysteresisProxy" in chain
                else ()
            )
        elif (
            selector.name == "FlowSelector"
            and selector.index == 61
            and "FlowProxy" in chain
        ):
            suffixes = ("LpMin", "GpMin")
        elif (
            selector.name == "PressureSelector"
            and selector.index == 62
            and metadata.get("compound_child_read_candidate") is True
            and "PressureProxy" in chain
        ):
            suffixes = ("Bar", "Psi")
        else:
            suffixes = ()
        if not suffixes or set(ordinal_options(selector)) != {0, 1}:
            return None, None
        if type(selected) is not int or selected not in (0, 1):
            return selector, None
        child = self.by_name.get(f"{definition.name}_{suffixes[selected]}")
        # The same exact selected-child encoding also occurs in the native
        # status menus. Restrict volatile children to the reviewed status
        # cohort; they are sampled observations, never writable preferences.
        status_root = metadata.get("struct_ref")
        status_proxy = (
            isinstance(status_root, str)
            and re.fullmatch(
                r"Heizung_(?:Heizkreis[1-7]_(?:TVorlaufSoll|Kuehlung_Taupunkt_Wert)"
                r"|RelaisAnforderung[12]_Status_SollTemperatur"
                r"|Estrichtrocknung_TVorlaufSoll)"
                r"|Solar_Wf(?:[1-5]_ExtWT|1_Zieltemperatur)_Status_dTZiel",
                definition.name,
            )
            and any(
                ref.get("menu") == "Status_" + status_root
                for ref in metadata.get("menu_refs", ())
            )
        )
        allowed_storage = (
            ("preferences", "persistent", "volatile")
            if status_proxy
            else ("preferences", "persistent")
        )
        if (
            child is None
            or child.name not in self.exact_index_names
            or child.index in self.sensitive_indices
            or child.index != definition.index + 1 + selected
            or child.metadata.get("compound_ref") != definition.name
            or child.metadata.get("struct_ref") != metadata.get("struct_ref")
            or child.metadata.get("rpt_storage") not in allowed_storage
            or "Number" not in child.metadata.get("type_chain", ())
            or (
                selector.name == "PressureSelector"
                and ("PressureBar", "PressurePsi")[selected]
                not in child.metadata.get("type_chain", ())
            )
        ):
            return selector, None
        return selector, child

    def function_preference_candidates(self, slot, kind):
        """Read selected-type menu words, without claiming menu applicability."""
        # The exact catalogue owns this static layout; values and their
        # live applicability remain the existing observation owner's work.
        key = ("preferences", slot, kind)
        if key in self._function_menu_layouts:
            return dict(self._function_menu_layouts[key])
        fields = self.function_preference_fields.get(slot, {})
        selector = self.function_selectors.get(slot)
        if selector is None or kind is None:
            return fields
        options = set(ordinal_options(selector[2]).values()) - {"Frei"}
        if kind not in options:
            return {}
        other = {f"{slot}_{option}" for option in options - {kind}}
        is_meter = "WmzX_Type" in selector[2].metadata.get("type_chain", ())
        other_menus = {
            slot if option == "Wmz" and is_meter else f"{slot}_{option}"
            for option in options - {kind}
        }
        # The exact CSV menus also carry heat-meter-only historical fields.
        # Their Wmz_Vorhanden mask selects the heat meter, not a pulse counter.
        # They do not appear in the ordinary Wmz settings menu.
        other_meter_history = is_meter and kind == "Impulszaehler"
        result = {
            name: definition
            for name, definition in fields.items()
            if not any(name.startswith(prefix + "_") for prefix in other)
            and not all(
                ref.get("menu") in other_menus
                or (
                    other_meter_history
                    and ref.get("menu")
                    in ("Datenlogger_CSV_MX", "Datenlogger_CSV_BX_Plus")
                    and ref.get("mask") == f"{slot}_Wmz_Vorhanden"
                )
                for ref in definition.metadata["menu_refs"]
            )
        }
        return dict(
            self._function_menu_layouts.setdefault(key, MappingProxyType(result))
        )

    @cached_property
    def zero_hash_names(self):
        """BX Plus native table classification, independently checked in tests."""
        if (
            self.source is None
            or not self.matches(self.source.address, self.source.changeset)
            or self.digest != BX_PLUS_SHA256
        ):
            return frozenset()
        return frozenset(
            definition.name
            for definition in self.definitions
            if definition.metadata.get("rpt_storage") == "volatile"
            and definition.metadata.get("allow_parameterization") != "true"
        )

    def verified_index_names(
        self, address, changeset, expected, *, allow_unknown=False, runtime_names=()
    ):
        """Select exact stored or explicitly reviewed zero-hash runtime reads."""
        if self.source is None:
            return frozenset()
        if not self.matches(address, changeset):
            raise CatalogError("Unrecognized controller parameter layout")
        direct = set()
        for name, index in expected.items():
            definition = self.by_name.get(name)
            if index in self.sensitive_indices:
                raise CatalogError("Conflicting configuration parameter layout")
            if definition is None and allow_unknown:
                continue
            if (
                definition is None
                or definition.index != index
                or is_sensitive(definition)
            ):
                raise CatalogError("Conflicting configuration parameter layout")
            storage = definition.metadata.get("rpt_storage", definition.storage)
            if (
                name != "Schema"
                and name in self.exact_index_names
                and (
                    storage in ("preferences", "persistent")
                    or (name in runtime_names and name in self.zero_hash_names)
                )
            ):
                direct.add(name)
        return frozenset(direct)


def _number(text):
    # RPT uses both decimal points and decimal commas, but not thousands
    # separators. Normalize only an unambiguous decimal literal.
    if isinstance(text, str) and re.fullmatch(r"[+-]?[0-9]+,[0-9]+", text):
        text = text.replace(",", ".")
    try:
        number = Decimal(text)
        return number if number.is_finite() else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def _integer(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def _metadata(type_node, types):
    """Resolve exact inheritance; preserve unsupported expressions as metadata."""
    chain = []
    seen = set()
    unresolved = None
    while type_node is not None:
        name = type_node.get("id")
        if name in seen:
            unresolved = name
            break
        seen.add(name)
        chain.append(type_node)
        base = type_node.get("base")
        type_node = types.get(base)
        if base and type_node is None:
            unresolved = base
    result = {}
    declared_sizes = []
    for node in reversed(chain):
        sizes = [child.text for child in node.findall("size")]
        if "size" in node.attrib:
            sizes.append(node.get("size"))
        parsed_sizes = {_integer((size or "").strip()) for size in sizes}
        if len(parsed_sizes) > 1:
            declared_sizes.append(None)
        else:
            declared_sizes.extend(parsed_sizes)
        if node.get("unit") is not None:
            result["unit"] = node.get("unit")
        if node.get("selectorValueRef") is not None:
            selector = node.get("selectorValueRef")
            result["selector_ref"] = selector
            refs = result.setdefault("selector_refs", [])
            if selector not in refs:
                refs.append(selector)
        for tag in (
            "storeFactor",
            "displayFactor",
            "minimum",
            "maximum",
            "step",
            "quant",
            "default",
        ):
            child = node.find(tag)
            if child is not None:
                result[tag] = (child.text or "").strip() or None
                if tag == "quant":
                    result["quant_step"] = child.get("step")
        options = node.findall("valueText")
        if options:
            result["value_text"] = [
                {
                    "value": option.get("value"),
                    "id": option.get("id"),
                    "label": next(
                        (t.text for t in option.findall("text") if t.text), None
                    ),
                }
                for option in options
            ]
    result["type_chain"] = [node.get("id") for node in chain]
    # RPT TypeInfo inherits the maximum declared size. An invalid
    # declaration or unresolved ancestry cannot establish a Blob layout.
    if (
        declared_sizes
        and not unresolved
        and all(type(size) is int and 0 <= size <= 512 for size in declared_sizes)
    ):
        result["size_bytes"] = max(declared_sizes)
    elif declared_sizes:
        result["size_unverified"] = True
    if unresolved:
        result["unresolved_base"] = unresolved
    # Do not infer implicit enumeration ordinals or defaults.
    return result


def bx_plus_untitled_menu_label(name, index):
    """Descriptive labels for exact menu lines without a vendor title.

    These are the reviewed BX Plus 2.08 words, not inferred parameter
    availability or a translation of arbitrary vendor identifiers.
    """
    exact = {
        "SensorGrundfosDigital_Regler_S19_FlowRange": (
            750,
            "Digital input S19 flow range",
        ),
        "SensorGrundfosDigital_Regler_S20_FlowRange": (
            755,
            "Digital input S20 flow range",
        ),
        "Solar_Funktionskontrolle_Unterbrechung_Basis_Aktiviert": (
            6383,
            "Solar open-circuit check",
        ),
        "Solar_Funktionskontrolle_Kurzschluss_Basis_Aktiviert": (
            6394,
            "Solar short-circuit check",
        ),
        "MesseModus_Display": (18220, "Exhibition mode display"),
        "MesseModus_HomeTimeout": (18221, "Exhibition mode home timeout"),
        "MesseModus_Fehlerunterdrueckung": (18222, "Exhibition mode error suppression"),
        "EntwicklerModus_MittelwertbildungAus": (
            18223,
            "Developer mode averaging disabled",
        ),
        "MesseModus_PrototypeScreen": (18224, "Exhibition mode prototype screen"),
    }
    if name in exact and exact[name][0] == index:
        return exact[name][1]
    meter = re.fullmatch(
        r"Wmz([1-7])_Impulszaehler_Zaehlerstand(Heute|Woche|Monat|Jahr)?", name
    )
    if meter:
        periods = ("", "Heute", "Woche", "Monat", "Jahr")
        labels = ("total", "today", "this week", "this month", "this year")
        period = periods.index(meter[2] or "")
        if index == 17386 + 133 * (int(meter[1]) - 1) + period:
            return f"HQM {meter[1]} pulse count — {labels[period]}"
    return None


def parse_menu(xml, digest):
    """Parse data-only RPT menu XML; retain non-readable definitions as evidence."""
    unsafe_xml = re.search(rb"<!\s*(DOCTYPE|ENTITY)", xml, re.IGNORECASE)
    if len(xml) > MAX_XML or unsafe_xml:
        raise CatalogError("Unsafe RPT XML")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as err:
        raise CatalogError("Invalid RPT XML") from err
    types = {node.get("id"): node for node in root.iter("type") if node.get("id")}
    # Preserve menu membership and masks as evidence, not evaluated permissions.
    # A line may be present in several conditional menus.
    menu_refs = {}
    menu_labels = {}
    for menu in root.iter("menu"):
        for line in menu.findall("line"):
            ref = line.get("valueRef")
            if not ref:
                continue
            evidence = {
                key: line.get(key)
                for key in ("mask", "maskVal", "extraRef")
                if line.get(key) is not None
            }
            evidence["menu"] = menu.get("id")
            evidence["menu_type"] = menu.get("type")
            records = menu_refs.setdefault(ref, [])
            if evidence not in records:
                records.append(evidence)
            # RPT braces mark optional display abbreviations. Expand them to
            # the full vendor title; do not treat diagnostic text as a label.
            for title in line.findall("text"):
                if title.get("lang") not in ("ref", "all") or not title.text:
                    continue
                label = " ".join(title.text.replace("{", "").replace("}", "").split())
                if label:
                    labels = menu_labels.setdefault(ref, [])
                    if label not in labels:
                        labels.append(label)
    result = {}
    for node in root.iter("value"):
        name = node.get("id")
        if not name:
            continue
        index = _integer(node.get("index"))
        storage = node.get("storage", "unspecified")
        type_node = node.find("type")
        type_id = type_node.get("id") if type_node is not None else None
        metadata = _metadata(type_node, types)
        metadata["applicability"] = "not_assessed"
        # RPT MenuValue defaults omitted storage to Preferences. Keep the
        # existing declared-storage field for checkpoint/consumer compatibility.
        metadata["rpt_storage"] = node.get("storage", "preferences")
        if name in menu_refs:
            metadata["menu_refs"] = menu_refs[name]
        if name in menu_labels:
            metadata["menu_labels"] = menu_labels[name]
        elif name in menu_refs and digest == BX_PLUS_SHA256:
            label = bx_plus_untitled_menu_label(name, index)
            if label:
                metadata["menu_labels"] = [label]
        if node.get("structValueRef"):
            metadata["struct_ref"] = node.get("structValueRef")
        if node.get("compoundValueRef"):
            metadata["compound_ref"] = node.get("compoundValueRef")
        if node.get("allowParameterization") is not None:
            metadata["allow_parameterization"] = node.get("allowParameterization")
        if node.get("priority"):
            metadata["priority"] = node.get("priority")
        if node.get("forceUse") is not None:
            metadata["force_use"] = node.get("forceUse")
        excluded = None
        if is_sensitive(Definition(name, index, storage, type_id, metadata)):
            excluded = "sensitive"
        elif storage in ("abstract", "struct"):
            excluded = "non_value_definition"
            # The upstream configuration optimizer resolves compound children
            # through their parent. Read only exact temperature proxies, not
            # arbitrary abstract structures, to establish actual wire evidence.
            if (
                storage == "abstract"
                and name.isascii()
                and _integer(node.get("idHash")) == parameter_hash(name)
                and index is not None
                and 0 < index <= 65535
                and (
                    (
                        metadata.get("selector_ref") == "TemperatureHysteresisSelector"
                        and set(metadata.get("type_chain", ()))
                        & {"TemperatureProxy", "HysteresisProxy"}
                    )
                    or (
                        metadata.get("selector_ref") == "FlowSelector"
                        and "FlowProxy" in metadata.get("type_chain", ())
                        and re.fullmatch(
                            r"Anlage_Wf[1-9][0-9]*_Funktionsblock_Volumenstrom(?:Ein|Aus)",
                            name,
                        )
                    )
                )
            ):
                metadata["compound_parent_read_candidate"] = True
            elif (
                storage == "abstract"
                and name.isascii()
                and _integer(node.get("idHash")) == parameter_hash(name)
                and index is not None
                and 0 < index <= 65535
                and (
                    (
                        metadata.get("selector_ref") == "PressureSelector"
                        and "PressureProxy" in metadata.get("type_chain", ())
                        and re.fullmatch(
                            r"Solar_Wf(?:[1-9]|1[0-6])_Druckueberwachung_"
                            r"(?:Ueberdruck|Minderdruck)_p(?:Ein|Aus)",
                            name,
                        )
                    )
                    or (
                        metadata.get("selector_ref") == "FlowSelector"
                        and "FlowProxy" in metadata.get("type_chain", ())
                        and (meter := re.fullmatch(r"Wmz([1-7])_Durchfluss", name))
                        and index == 17347 + (int(meter[1]) - 1) * 133
                    )
                )
            ):
                # RPT transfer and both original SET exports establish the
                # two stored children, not an independently readable parent.
                metadata["compound_child_read_candidate"] = True
        elif not name.isascii() or _integer(node.get("idHash")) != parameter_hash(name):
            excluded = "unverified_identifier"
        elif index is not None and not 0 < index <= 65535:
            excluded = "invalid_reference_index"
        definition = Definition(name, index, storage, type_id, metadata, excluded)
        if name in result and result[name] != definition:
            raise CatalogError("Conflicting RPT parameter definitions")
        result[name] = definition
    if not result:
        raise CatalogError("Empty RPT catalogue")
    # A name hash may collide; never read an ambiguous hash as a particular ID.
    by_hash = {}
    for definition in result.values():
        if definition.name.isascii():
            key = parameter_hash(definition.name)
            by_hash.setdefault(key, []).append(definition.name)
    for names in by_hash.values():
        if len(names) > 1:
            for name in names:
                definition = result[name]
                definition.metadata.pop("compound_parent_read_candidate", None)
                definition.metadata.pop("compound_child_read_candidate", None)
                if definition.excluded is None:
                    result[name] = Definition(
                        name,
                        definition.index,
                        definition.storage,
                        definition.type_id,
                        definition.metadata,
                        "ambiguous_hash",
                    )
    return Catalog(digest, tuple(result.values()))


def _parse_archive(data, source):
    if len(data) > MAX_ARCHIVE or hashlib.sha256(data).hexdigest() != source.digest:
        raise CatalogError("Unsupported RPT archive digest")
    return _parse_verified_archive(data, source)


@lru_cache(maxsize=1)
def _parse_verified_archive(data, source):
    """Reuse only identical validated bytes and their static profile bindings.

    Every local load still reads the file and verifies its pinned digest.
    Missing, altered and invalid archives cannot inherit a cached catalogue.
    No controller observations or access authority belong to this cache.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo(source.menu_member)
            if info.file_size > MAX_XML:
                raise CatalogError("RPT menu exceeds size limit")
            return replace(parse_menu(archive.read(info), source.digest), source=source)
    except (KeyError, zipfile.BadZipFile) as err:
        raise CatalogError("Invalid RPT archive") from err


def load_catalog(path, source=CATALOG_SOURCES[0]):
    """Validate the exact cached archive, never execute vendor binaries."""
    if source not in CATALOG_SOURCES:
        raise CatalogError("Untrusted RPT catalogue source")
    try:
        with open(path, "rb") as stream:
            data = stream.read(MAX_ARCHIVE + 1)
    except FileNotFoundError as err:
        raise CatalogMissing("RPT catalogue not cached") from err
    except OSError as err:
        raise CatalogUnavailable("RPT archive unavailable") from err
    return _parse_archive(data, source)


def download_catalog(path, source):
    """Acquire a pinned public RPT archive locally; no site data is transmitted."""
    if source not in CATALOG_SOURCES:
        raise CatalogError("Untrusted RPT catalogue source")
    return _download_verified_catalog(
        path,
        source.url,
        MAX_ARCHIVE,
        lambda data: _parse_archive(data, source),
        "RPT catalogue",
    )


def _download_verified_catalog(path, url, limit, parse, label):
    """Share verified acquisition and atomic replacement for native catalogues."""
    try:
        with urlopen(url, timeout=15) as response:
            target = urlsplit(response.geturl())
            if target.scheme != "https" or target.netloc != urlsplit(url).netloc:
                raise CatalogError(f"Unexpected {label} redirect")
            data = response.read(limit + 1)
        catalog = parse(data)
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Atomic replacement only after checksum and XML validation.
        with tempfile.NamedTemporaryFile(
            dir=destination.parent, prefix=".catalog-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            except OSError:
                temporary.unlink(missing_ok=True)
                raise
        try:
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        return catalog
    except (OSError, URLError, TimeoutError) as err:
        raise CatalogUnavailable(f"{label} download failed") from err


def explicit_options(definition):
    """Return only unambiguous explicitly numbered enum options."""
    options = definition.metadata.get("value_text", [])
    result = {}
    for item in options:
        value = _integer(item.get("value"))
        label = item.get("label")
        if value is None or not label or value in result or label in result.values():
            return {}
        if not -(2**31) <= value < 2**31:
            return {}
        result[value] = label
    return result


def parameterization_evidence(definition):
    """Classify catalogue hints, not permission, active state or save semantics.

    The MIT resol-vbus base optimizer selects values without a storage class
    or with allowParameterization, then resolves compound selectors. Its older
    BX Plus layout must not be used as a write-address or permission source.
    """
    if definition.excluded or is_sensitive(definition):
        return "excluded"
    if definition.metadata.get("allow_parameterization") == "true":
        return "explicit_parameterization_hint"
    if definition.storage == "unspecified":
        return "optimizer_candidate"
    if definition.storage in ("volatile", "persistent"):
        return "storage_only"
    return "unclassified"


def configuration_evidence(definition, definitions):
    """Classify catalogue structure and proof gaps without granting write access."""
    metadata = definition.metadata
    compound = metadata.get("compound_ref")
    selectors = tuple(
        dict.fromkeys(
            (
                *metadata.get("selector_refs", ()),
                *((metadata["selector_ref"],) if metadata.get("selector_ref") else ()),
            )
        )
    )
    parent = definitions.get(compound) if compound else None
    if parent:
        selectors = tuple(
            dict.fromkeys(
                (
                    *selectors,
                    *parent.metadata.get("selector_refs", ()),
                    *(
                        (parent.metadata["selector_ref"],)
                        if parent.metadata.get("selector_ref")
                        else ()
                    ),
                )
            )
        )
    dependencies = tuple(
        name
        for name in selectors
        if name in definitions and not is_sensitive(definitions[name])
    )
    result = {
        "parameterization_evidence": parameterization_evidence(definition),
        "write_access": "not_verified",
        "applicability": "not_assessed",
        "storage_action": "not_verified",
    }
    if "rpt_storage" in metadata:
        result["rpt_storage"] = metadata["rpt_storage"]
    if definition.excluded:
        result["write_access_reason"] = definition.excluded
    elif "Blob" in metadata.get("type_chain", ()):
        result["write_access_reason"] = "packed_storage_contract_unverified"
    elif compound:
        result["write_access_reason"] = "compound_target_unverified"
        if parent and not is_sensitive(parent):
            result["compound_target"] = compound
    elif selectors:
        result["write_access_reason"] = "selector_contract_unverified"
    elif metadata.get("allow_parameterization") == "true":
        result["write_access_reason"] = "explicit_hint_requires_contract"
    elif definition.storage in ("volatile", "persistent"):
        result["write_access_reason"] = "storage_not_write_permission"
    elif metadata.get("unresolved_base") or not metadata.get("type_chain"):
        result["write_access_reason"] = "type_unverified"
    else:
        result["write_access_reason"] = "no_verified_configuration_contract"
    if dependencies:
        result["selector_dependencies"] = dependencies
    if len(dependencies) != len(selectors):
        result["selector_evidence_incomplete"] = True
    if metadata.get("menu_refs"):
        result["menu_evidence"] = (
            "conditional"
            if any(
                any(key in ref for key in ("mask", "maskVal", "extraRef"))
                for ref in metadata["menu_refs"]
            )
            else "menu_reference"
        )
    return result


# Ordinal interpretation is corroborated for these controller selectors by
# the MIT BaseConfigurationOptimizer and the exact BX Plus 2.08 archive.
# In particular, AktorFunktion is NOT in this list: the live reference values
# may contain encoded function identities rather than plain enum ordinals.
ORDINAL_TYPES = frozenset(
    (
        "Anlage_WfX_Type",
        "Solar_WfX_Type",
        "Heizung_WfX_Type",
        "Heizung_HeizkreisX_Type",
        "WmzX_Type",
        "ActivityMode",
        "Handbetrieb",
        "Anlage_WfX_Struct_Anlage_WfX_Funktionsblock_Vt{0}_Bezugsrelais_Modus",
        "Heizung_HeizkreisX_Heizsystem",
        "Heizung_HeizkreisX_Heizgrenze",
        "Heizung_Heizung_HeizkreisX_Struct_Vt{0}_ModusSchaltuhr",
        "Heizung_Heizung_HeizkreisX_Struct_Vt{0}_Kuehlung_Modus",
        "Heizung_Heizung_HeizkreisX_Struct_Vt{0}_Nachheizung_Modus",
        "Heizung_RelaisPumpeX_AnlaufNachlaufModus",
        "Heizung_WfX_Struct_Heizung_WfX_ThBwErwaermung_Vt{0}_Modus",
        "Heizung_HeizkreisX_Betriebsart",
        "VtTemperatureHysteresisSelector",
        "VtFlowSelector",
        "VtPressureSelector",
        "VtEnergySelector",
        "VtSolar_Beladungstyp",
        "Solar_Solar_Urlaubsfunktion_Vt{0}_Kuehlung",
        "SDKarte_Vt{0}_Logging_Methode",
        "Wmz_WmzX_Struct_Vt{0}_AlternativAnzeigeEinheit",
        "Wmz_WmzX_Struct_Vt{0}_FrostschutzArt",
        # RPT 2.02 TypeInfo enum initialization (bytecode 1100–1203).
        "Sensor_Vt{0}_Type",
        "SensorSchalterWert",
        "WfX_Status",
        "Heizung_HeizkreisX_Betriebsstatus",
        "SensorEinstrahlung_Vt{0}_Type",
        "SensorGrundfosDigital_Vt{0}_Type",
        "SensorGrundfosDigital_Vt{0}_FlowRange",
    )
)


# Identify native slot selectors from exact catalogue semantics. Slot counts
# are discovered from definitions, never copied from an installation.
FUNCTION_SELECTOR_TYPES = {
    "Anlage_WfX_Type": "arrangement",
    "Solar_WfX_Type": "solar_optional",
    "Heizung_WfX_Type": "heating_optional",
    "Heizung_HeizkreisX_Type": "heating_circuit",
    "WmzX_Type": "heat_meter",
}


# These are distinct native number namespaces. A stored reference alone
# never proves an applicable function variant, physical terminal or writer.
FUNCTION_REFERENCE_TYPES = {
    "SensorNr": "sensor_reference",
    "SensorSchalterNr": "sensor_reference",
    "SensorVolumenstromNr": "sensor_reference",
    "SensorDurchflussNr": "sensor_reference",
    "SensorDruckNr": "sensor_reference",
    "SensorEinstrahlungNr": "sensor_reference",
    "SensorBetriebsartenschalterNr": "sensor_reference",
    "SensorLuftfeuchtigkeitNr": "sensor_reference",
    "AktorNr": "actor_reference",
    "RelaisOderAusgangAlleNr": "output_reference",
    "RelaisAllNr": "output_reference",
    "WochenschaltuhrNr": "weekly_reference",
}


def function_selector(definition):
    """Return the firmware-native slot ID and family, not a physical device."""
    if definition.excluded or is_sensitive(definition):
        return None
    match = re.fullmatch(r"(.+?)([1-9][0-9]*)_Type", definition.name)
    families = {
        FUNCTION_SELECTOR_TYPES[t]
        for t in definition.metadata.get("type_chain", ())
        if t in FUNCTION_SELECTOR_TYPES
    }
    if not match or len(families) != 1 or not ordinal_options(definition):
        return None
    return match[1] + match[2], int(match[2]), families.pop()


def ordinal_options(definition):
    """Exact reference ordinals for corroborated selector types only."""
    metadata = definition.metadata
    if not ORDINAL_TYPES.intersection(metadata.get("type_chain", ())):
        return {}
    options = metadata.get("value_text", ())
    if (
        metadata.get("unresolved_base")
        or not options
        or any(item.get("value") is not None for item in options)
    ):
        return {}
    labels = [item.get("id") or item.get("label") for item in options]
    if not all(labels) or len(set(labels)) != len(labels):
        return {}
    return dict(enumerate(labels))


def _known_display_scaling(chain, factor, display):
    return display == factor or (
        factor == Decimal("0.1")
        and display == 1
        and bool(
            {
                "TemperatureCelsius",
                "TemperatureFahrenheit",
                "HysteresisKelvinShort",
                "HysteresisRankineShort",
            }.intersection(chain)
        )
    )


def _time_bound(text):
    """RPT Time metadata uses native base-60 integer bounds."""
    if isinstance(text, str) and (
        match := re.fullmatch(r"([0-9]+):([0-5][0-9])", text)
    ):
        return int(match[1]) * 60 + int(match[2])
    number = _number(text)
    if number is not None and number == number.to_integral_value() and number >= 0:
        return int(number)
    return None


def _hqm_display_factor(definition):
    """Recognize the exact special native scalar without a Number ancestor."""
    match = re.fullmatch(r"Wmz([1-7])_AlternativAnzeigeFaktor", definition.name)
    metadata = definition.metadata
    return bool(
        match
        and definition.index == 17275 + (int(match[1]) - 1) * 133
        and "Wmz_WmzX_Struct_Vt{0}_AlternativAnzeigeFaktor"
        in metadata.get("type_chain", ())
        and not metadata.get("unresolved_base")
        and _number(metadata.get("storeFactor")) == Decimal("0.0000001")
        and _number(metadata.get("displayFactor")) == Decimal("0.0000001")
        and _number(metadata.get("minimum")) == Decimal("0.0000001")
        and _number(metadata.get("maximum")) == 100
    )


def native_time_unit(definition):
    """Time is a base-60 wire format, not a universal minute unit."""
    chain = definition.metadata.get("type_chain", ())
    if "Time" not in chain:
        return None
    if (
        definition.name == "SDKarte_Logging_Intervall"
        and definition.index == 18234
        and "SDKarte_Vt{0}_Logging_Intervall" in chain
    ):
        return "s"
    circulation = re.fullmatch(
        r"Heizung_Wf([1-9]|1[0-6])_Zirkulation_dtLaufzeit", definition.name
    )
    if (
        circulation
        and definition.index == 11406 + (int(circulation[1]) - 1) * 151
        and "Heizung_Heizung_WfX_Struct_Vt{0}_Zirkulation_dtLaufzeit" in chain
    ):
        return "s"
    return "min"


def bx_plus_technical_read_kind(definition):
    """Exact stored technical evidence, not an installed role or action."""
    name = definition.name
    metadata = definition.metadata
    chain = metadata.get("type_chain", ())
    menus = metadata.get("menu_refs", ())
    offset = re.fullmatch(r"Sensor_Regler_S(17|18|19|20)_Offset", name)
    if offset:
        number = int(offset[1])
        root = name.removesuffix("_Offset")
        if (
            definition.index == 228 + 17 * (number - 1)
            and metadata.get("struct_ref") == root
            and metadata.get("rpt_storage") == "abstract"
            and "Sensor_Vt{0}_Offset" in chain
            and "HysteresisProxy" in chain
            and any(
                ref.get("menu") == f"EingaengeAusgaenge_Eingaenge_Regler_S{number}"
                and ref.get("mask") == f"SensorTemperatur_Regler_S{number}_Verfuegbar"
                for ref in menus
            )
        ):
            return "engineering"
        return None
    humidity = re.fullmatch(
        r"SensorLuftfeuchtigkeit_Regler_S(17|18|19|20)_(MaximumWert|MinimumWert)",
        name,
    )
    if humidity:
        root = name.rsplit("_", 1)[0]
        index = 898 + 5 * (int(humidity[1]) - 17)
        if (
            definition.index == index + (humidity[2] == "MinimumWert")
            and metadata.get("struct_ref") == root
            and metadata.get("rpt_storage") == "persistent"
            and f"SensorLuftfeuchtigkeit_Vt{{0}}_{humidity[2]}" in chain
            and "Percent" in chain
            and "Number" in chain
            and any(
                ref.get("menu") == "Status_MessBilanzwerte_" + root
                and not ref.get("mask")
                for ref in menus
            )
        ):
            return "history"
        return None
    flags = {
        "MesseModus_Display": 18220,
        "MesseModus_HomeTimeout": 18221,
        "MesseModus_Fehlerunterdrueckung": 18222,
        "EntwicklerModus_MittelwertbildungAus": 18223,
        "MesseModus_PrototypeScreen": 18224,
    }
    if (
        name in flags
        and definition.index == flags[name]
        and metadata.get("struct_ref") is None
        and metadata.get("rpt_storage") == "persistent"
        and "Boolean" in chain
        and any(
            ref.get("menu") == "Grundeinstellungen_MesseModus"
            and ref.get("mask") == "BooleanNop"
            for ref in menus
        )
    ):
        return "engineering"
    if (
        name == "Produktionstest_Storage_Test"
        and definition.index == 18276
        and metadata.get("struct_ref") == "Produktionstest"
        and metadata.get("rpt_storage") == "preferences"
        and "Produktionstest_Struct_Vt{0}_Storage_Test" in chain
        and "Number" in chain
        and any(
            ref.get("menu") == "Produktionstest"
            and ref.get("menu_type") == "Produktionsmenu"
            for ref in menus
        )
    ):
        return "engineering"
    return None


def bx_plus_other_hardware_menu(definition):
    """Exact MX-only production menu, not a BX Plus measurement owner."""
    match = re.fullmatch(
        r"Sensor_Regler_S(9|10|11|12|14|15|17|18)_Wert", definition.name
    )
    if not match:
        return False
    metadata = definition.metadata
    menus = metadata.get("menu_refs", ())
    chain = metadata.get("type_chain", ())
    return (
        definition.index == 224 + 17 * (int(match[1]) - 1)
        and metadata.get("struct_ref") == definition.name.removesuffix("_Wert")
        and metadata.get("rpt_storage") == "abstract"
        and "Sensor_Vt{0}_Wert" in chain
        and "TemperatureProxy" in chain
        and bool(menus)
        and all(
            ref.get("menu") == "Produktionstest"
            and ref.get("menu_type") == "Produktionsmenu"
            and ref.get("mask") == "Produktionstest_IsHardwareMx"
            for ref in menus
        )
    )


def bx_plus_conditional_status_kind(definition):
    """Exact status evidence whose computed menu applicability is separate."""
    name = definition.name
    metadata = definition.metadata
    chain = metadata.get("type_chain", ())
    root = metadata.get("struct_ref")
    menus = metadata.get("menu_refs", ())
    burner = re.fullmatch(r"Heizung_Heizkreis([1-7])_Brennerstarts", name)
    demand = re.fullmatch(
        r"Heizung_RelaisAnforderung([12])_Status_SollTemperatur", name
    )
    if burner:
        slot = name.removesuffix("_Brennerstarts")
        if (
            root == slot
            and definition.index == 14032 + 495 * (int(burner[1]) - 1)
            and metadata.get("rpt_storage") == "persistent"
            and "Heizung_Heizung_HeizkreisX_Struct_Vt{0}_Brennerstarts" in chain
            and "Number" in chain
            and any(
                ref.get("menu") == "Status_" + slot
                and ref.get("mask") == slot + "_Relais6_Vorhanden"
                and ref.get("extraRef") == name + "Status"
                for ref in menus
            )
        ):
            return "history"
    elif demand:
        slot = name.removesuffix("_Status_SollTemperatur")
        if (
            root == slot
            and definition.index == 10731 + 221 * (int(demand[1]) - 1)
            and metadata.get("rpt_storage") == "abstract"
            and "Heizung_Heizung_RelaisAnforderungX_Struct_Vt{0}_Status_SollTemperatur"
            in chain
            and "TemperatureProxy" in chain
            and any(
                ref.get("menu") == "Status_" + slot
                and ref.get("mask") == f"{slot}_Aktiv,{slot}_OAusgang1Aktiviert"
                for ref in menus
            )
        ):
            return "status"
    return None


def decoded_value(definition, raw):
    """Decode verified numeric scaling, time, booleans and enum mappings."""
    chain = definition.metadata.get("type_chain", [])
    if type(raw) is not int:
        return None
    if "Time" in chain and chain[-1] == "Time":
        # RPT TypeInfo.parseTimeValue uses base 60. The raw integer is
        # preserved; native_time_unit establishes minutes versus seconds.
        metadata = definition.metadata
        minimum = _time_bound(metadata.get("minimum"))
        maximum = _time_bound(metadata.get("maximum"))
        if (
            metadata.get("unresolved_base")
            or metadata.get("value_text")
            or _number(metadata.get("storeFactor", "1")) != 1
            or _number(metadata.get("displayFactor", "1")) != 1
            or minimum is None
            or maximum is None
            or not minimum <= raw <= maximum
            or ("DayTime" in chain and not 0 <= raw < 1440)
        ):
            return None
        return raw
    if "Boolean" in chain:
        return bool(raw) if raw in (0, 1) else None
    if "Handbetrieb" in chain:
        return {0: "Off", 1: "Min", 2: "Auto", 3: "Max", 4: "On"}.get(raw)
    if _hqm_display_factor(definition):
        return (
            float(Decimal(raw) * Decimal("0.0000001"))
            if 1 <= raw <= 1000000000
            else None
        )
    if "Number" not in chain:
        explicit = explicit_options(definition)
        return (explicit or ordinal_options(definition)).get(raw)
    factor = _number(definition.metadata.get("storeFactor", "1"))
    if factor is None or factor <= 0:
        return None
    value = Decimal(raw) * factor
    # Numeric valueText may encode missing values, not enum options. Never
    # present a known sentinel as a physical measurement.
    for item in definition.metadata.get("value_text", []):
        if item.get("label") == "-" and _number(item.get("value")) == value:
            return None
    display = _number(definition.metadata.get("displayFactor", str(factor)))
    # Exact native relay balances are stored as seconds; the original RPT
    # descriptor displays hours. Do not truncate to the display increment.
    if (
        re.fullmatch(r"Relais_Regler_R[1-5]_Betriebssekunden", definition.name)
        and "Relais_Vt{0}_Betriebssekunden" in chain
        and definition.metadata.get("rpt_storage") == "persistent"
        and definition.metadata.get("unit", "").strip() == "h"
        and factor == 1
        and display == 3600
        and _number(definition.metadata.get("quant")) == 3600
        and any(
            ref.get("menu") == "Datenlogger_CSV_BX_Plus"
            for ref in definition.metadata.get("menu_refs", ())
        )
    ):
        return float(value / 3600) if raw >= 0 else None
    # For corroborated temperature-short types the storage factor is the
    # wire-to-engineering conversion; displayFactor only affects display.
    # Keep unrelated or unknown factor differences undecoded.
    # Exact pressure types in the RPT XML declare different storage and
    # display increments. Read the stored engineering value without rounding
    # it to the UI step; this exception does not affect numeric write binding.
    pressure_scaling = (
        "PressureBar" in chain
        and factor == Decimal("0.01")
        and display == Decimal("0.1")
        or "PressurePsi" in chain
        and factor == Decimal("0.1")
        and display == 1
    )
    if not (_known_display_scaling(chain, factor, display) or pressure_scaling):
        return None
    return int(value) if value == value.to_integral_value() else float(value)


def numeric_encoding(definition):
    """Return established static numeric bounds, increment and wire factor.

    The RPT quant field supplies a plain engineering-unit increment when
    no alternate quant step expression exists. A valueText sentinel is
    measurement absence, not an enumerated choice. This function establishes
    encoding only; applicability, permission, storage and dynamic bounds
    are separate requirements.
    """
    metadata = definition.metadata
    chain = metadata.get("type_chain", [])
    if (
        is_sensitive(definition)
        or definition.excluded
        or "Number" not in chain
        or "Boolean" in chain
        or "Handbetrieb" in chain
        or metadata.get("unresolved_base")
        or any(
            item.get("label") != "-" or _number(item.get("value")) is None
            for item in metadata.get("value_text", ())
        )
        or metadata.get("quant_step") is not None
    ):
        raise CatalogError("Numeric encoding not established")
    factor = _number(metadata.get("storeFactor", "1"))
    display = _number(metadata.get("displayFactor", str(factor)))
    minimum = _number(metadata.get("minimum"))
    maximum = _number(metadata.get("maximum"))
    step = _number(metadata.get("step", metadata.get("quant")))
    if (
        factor is None
        or factor <= 0
        or not _known_display_scaling(chain, factor, display)
        or minimum is None
        or maximum is None
        or step is None
        or step <= 0
        or minimum > maximum
        or any(number % factor for number in (minimum, maximum, step))
    ):
        raise CatalogError("Numeric bounds or step not established")
    return minimum, maximum, step, factor


def encode_numeric_value(definition, value):
    """Validate exact static bounds, step and signed wire encoding.

    This is conversion only, not permission to write. Conditional constraints,
    active function, current mapping and storage still require separate proof.
    """
    if isinstance(value, bool):
        raise CatalogError("Numeric encoding not established")
    minimum, maximum, step, factor = numeric_encoding(definition)
    number = _number(str(value))
    if number is None:
        raise CatalogError("Invalid numeric value")
    if any(
        _number(item.get("value")) == number
        for item in definition.metadata.get("value_text", ())
    ):
        raise CatalogError("Numeric sentinel is not an adjustable value")
    if not minimum <= number <= maximum:
        raise CatalogError("Value outside parameter range")
    if (number - minimum) % step:
        raise CatalogError("Value does not match parameter step")
    raw = number / factor
    if raw != raw.to_integral_value() or not -(2**31) <= raw < 2**31:
        raise CatalogError("Value not exactly representable on VBus")
    return int(raw)
