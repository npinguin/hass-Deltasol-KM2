"""Exact BX Plus native SET codec and read-only capture comparison.

Only the independently verified MX2 storage v3 layout is supported. A valid
file is not proof of a current physical backup or write authority.
"""

from dataclasses import dataclass

from .catalog import BX_PLUS_CHANGESET, CatalogError, is_sensitive
from .vbus import parameter_hash

PAGE_SIZE = 512
PAGE_HEADER = bytes.fromhex("0000010003005cc1")
MAX_SET_SIZE = 4 * 1024 * 1024


class BackupError(ValueError):
    """Invalid or unsupported native backup, without sensitive error details."""


def _argument(page, offset, major):
    if offset >= len(page) or page[offset] >> 5 != major:
        raise BackupError("Invalid SET value")
    size = page[offset] & 31
    offset += 1
    if size < 24:
        return size, offset
    width = {24: 1, 25: 2, 26: 4}.get(size)
    if width is None or offset + width > len(page):
        raise BackupError("Unsupported SET value")
    value = int.from_bytes(page[offset : offset + width], "big")
    minimum = {1: 24, 2: 256, 4: 65536}[width]
    if value < minimum:
        raise BackupError("Noncanonical SET value")
    return value, offset + width


def parse_set(data):
    """Read checked native pages; reject duplicate keys and truncated records."""
    if (
        not isinstance(data, bytes)
        or not data
        or len(data) > MAX_SET_SIZE
        or len(data) % PAGE_SIZE
    ):
        raise BackupError("Invalid SET length")
    records = {}
    for start in range(0, len(data), PAGE_SIZE):
        page = data[start : start + PAGE_SIZE]
        if page[:8] != PAGE_HEADER or page[8] != 0xBF:
            raise BackupError("Unsupported SET header")
        offset = 9
        count = 0
        while offset < PAGE_SIZE and page[offset] != 0xFF:
            if page[offset] != 0x1A or offset + 5 >= PAGE_SIZE:
                raise BackupError("Invalid SET key")
            key = int.from_bytes(page[offset + 1 : offset + 5], "big")
            if not 0 < key <= 0x7FFFFFFF or key in records:
                raise BackupError("Duplicate or invalid SET key")
            offset += 5
            major = page[offset] >> 5
            if major not in (0, 1, 2):
                raise BackupError("Unsupported SET value")
            value, offset = _argument(page, offset, major)
            if major == 2:
                if not value or offset + value >= PAGE_SIZE:
                    raise BackupError("Truncated SET blob")
                value, offset = page[offset : offset + value], offset + value
            elif major == 1:
                value = -1 - value
            records[key] = value
            count += 1
        if (
            not count
            or offset == PAGE_SIZE
            or any(byte != 0xFF for byte in page[offset:])
        ):
            raise BackupError("Invalid SET page padding")
    return records


def _encode_argument(major, value):
    if type(value) is not int or not 0 <= value <= 0xFFFFFFFF:
        raise BackupError("Invalid SET integer")
    if value < 24:
        return bytes([(major << 5) | value])
    width = 1 if value <= 255 else 2 if value <= 65535 else 4
    return bytes([(major << 5) | {1: 24, 2: 25, 4: 26}[width]]) + value.to_bytes(
        width, "big"
    )


def encode_set(records):
    """Serialize in caller-supplied native index order, without default filling."""
    if not records:
        raise BackupError("Empty SET")
    pages = []
    page = bytearray(PAGE_HEADER + b"\xbf")
    for key, value in records.items():
        if type(key) is not int or not 0 < key <= 0x7FFFFFFF:
            raise BackupError("Invalid SET key")
        entry = b"\x1a" + key.to_bytes(4, "big")
        if type(value) is int:
            entry += _encode_argument(
                0 if value >= 0 else 1, value if value >= 0 else -1 - value
            )
        elif isinstance(value, bytes) and value:
            entry += _encode_argument(2, len(value)) + value
        else:
            raise BackupError("Invalid SET value")
        if len(entry) > PAGE_SIZE - 10:
            raise BackupError("Oversized SET record")
        if len(page) + len(entry) >= PAGE_SIZE:
            pages.append(bytes(page).ljust(PAGE_SIZE, b"\xff"))
            page = bytearray(PAGE_HEADER + b"\xbf")
        page.extend(entry)
    pages.append(bytes(page).ljust(PAGE_SIZE, b"\xff"))
    if len(pages) * PAGE_SIZE > MAX_SET_SIZE:
        raise BackupError("Oversized SET")
    return b"".join(pages)


@dataclass(frozen=True)
class StorageRecord:
    """A pinned storage record, not a read/write permission."""

    name: str
    index: int
    size: int | None
    protected: bool = False


def storage_schema(catalog):
    """Exact BX Plus v2.08 preferences plus native Language special record."""
    if not catalog.matches(0x7112, BX_PLUS_CHANGESET):
        raise BackupError("Unsupported backup catalogue")
    rows = [StorageRecord("Language", 54, None)]
    protected_indices = {row.index for row in catalog.definitions if is_sensitive(row)}
    for row in catalog.definitions:
        if row.metadata.get("rpt_storage") != "preferences":
            continue
        if (
            row.excluded not in (None, "sensitive")
            or type(row.index) is not int
            or not 0 < row.index <= 65535
            or not row.name.isascii()
        ):
            raise BackupError("Unverified storage record")
        size = None
        if "Blob" in row.metadata.get("type_chain", ()):
            size = row.metadata.get("size_bytes")
            if (
                size not in (12, 32)
                or row.metadata.get("size_unverified")
                or row.metadata.get("unresolved_base")
            ):
                raise BackupError("Unverified storage blob")
        rows.append(
            StorageRecord(
                row.name,
                row.index,
                size,
                row.index in protected_indices or row.name == "FirmwareSignature",
            )
        )
    rows.sort(key=lambda row: row.index)
    schema = {parameter_hash(row.name): row for row in rows}
    if (
        len(rows) != 7493
        or len(schema) != len(rows)
        or len({row.index for row in rows}) != len(rows)
        or sum(row.size == 12 for row in rows) != 357
        or sum(row.size == 32 for row in rows) != 1
        or not any(row.name == "Bedienercode" and row.protected for row in rows)
    ):
        raise BackupError("Unverified SET storage layout")
    return schema


def validate_records(records, schema):
    """Require every expected record with the exact native storage shape."""
    if records.keys() != schema.keys():
        raise BackupError("Incomplete or incompatible SET layout")
    for key, row in schema.items():
        value = records[key]
        if row.size is None:
            valid = type(value) is int and -(1 << 31) <= value <= 0xFFFFFFFF
        else:
            valid = isinstance(value, bytes) and len(value) == row.size
        if not valid:
            raise BackupError("Incompatible SET value shape")


def complete_set(records, schema):
    """Generate a recovery SET only from complete separately authorized values."""
    validate_records(records, schema)
    return encode_set({key: records[key] for key in schema})


def _capture_record(capture, row):
    observed = capture.results.get(row.name)
    if observed is None:
        return "not_scanned", None, ()
    if observed.status != "read" or observed.index != row.index:
        return (
            observed.status if observed.status != "read" else "layout_mismatch",
            None,
            (),
        )
    if (
        type(observed.value) is not int
        or not -(1 << 31) <= observed.value <= 0xFFFFFFFF
    ):
        return "invalid", None, ()
    if row.size is None:
        return "read", observed.value, (observed.value,)
    words = observed.packed_words or (observed.value,)
    if len(words) > row.size // 4 or words[0] != observed.value:
        return "invalid", None, ()
    words = tuple(
        word
        if type(word) is int and -(1 << 31) <= word <= 0xFFFFFFFF
        else None
        for word in words
    )
    if len(words) != row.size // 4 or None in words:
        return "incomplete_blob", None, words
    value = b"".join((word & 0xFFFFFFFF).to_bytes(4, "little") for word in words)
    return "read", value, words


def backup_report(capture, current, native_data=None):
    """Project actual capture evidence; uploaded native values remain ephemeral.

    A protected record never leaves this function. Comparison is read-only and
    snapshot-scoped, not a statement about simultaneous or live physical state.
    """
    if capture is None:
        raise BackupError("Run configuration discovery first")
    if capture.controller.address != 0x7112 or capture.changeset != BX_PLUS_CHANGESET:
        raise BackupError("Unsupported backup controller")
    try:
        schema = storage_schema(capture.catalog)
    except CatalogError as error:
        raise BackupError("Unsupported backup catalogue") from error
    imported = None
    if native_data is not None:
        imported = parse_set(native_data)
        validate_records(imported, schema)
    rows = {}
    counts = {}
    comparison_counts = {}
    observed_words = 0
    for key, row in schema.items():
        if row.protected:
            counts["protected"] = counts.get("protected", 0) + 1
            continue
        status, value, words = _capture_record(capture, row)
        word_count = sum(word is not None for word in words)
        observed_words += word_count
        counts[status] = counts.get(status, 0) + 1
        item = {"index": row.index, "status": status, "observed_words": word_count}
        if value is not None:
            item["raw_value"] = value.hex() if isinstance(value, bytes) else value
        if row.size:
            item["size_bytes"] = row.size
            item["raw_words"] = list(words)
        if imported is not None:
            before = imported[key]
            if status != "read":
                result = "not_observed"
            elif (
                row.size is None
                and before != value
                and (before & 0xFFFFFFFF) == (value & 0xFFFFFFFF)
            ):
                result = "representation_unverified"
            else:
                result = "equal" if before == value else "changed"
            comparison_counts[result] = comparison_counts.get(result, 0) + 1
            if result == "changed":
                item["reference_raw"] = (
                    before.hex() if isinstance(before, bytes) else before
                )
            item["comparison"] = result
        rows[row.name] = item
    return {
        "format": "resol-configuration-backup-v1",
        "controller_address": "0x7112",
        "changeset": f"{capture.changeset:08X}",
        "catalog_digest": capture.catalog.digest,
        "started_at": capture.started_at,
        "finished_at": capture.finished_at,
        "capture_status": capture.status,
        "identity_status": "confirmed" if current else "historical",
        "value_semantics": "observations_during_capture_not_live_poll",
        "recovery_set_complete": (
            current
            and capture.status == "complete"
            and counts.get("read", 0) == len(schema)
        ),
        "required_records": len(schema),
        "required_words": sum((row.size or 4) // 4 for row in schema.values()),
        "observed_words": observed_words,
        "counts": counts,
        "comparison": (
            {
                "status": "schema_validated",
                "reference_records": len(imported),
                "reference_controller_identity": "not_encoded",
                "counts": comparison_counts,
            }
            if imported is not None
            else None
        ),
        "parameters": rows,
    }
