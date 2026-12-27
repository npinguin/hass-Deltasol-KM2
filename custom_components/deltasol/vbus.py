"""Local VBus 2.0 parameter transport.

Protocol reference: resol-vbus, Daniel Wippermann (MIT), connection.js,
datagram.js and examples/customizer2/src/utils.js. See VBUS-LICENSE.txt.
"""

import socket
import struct
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Condition, Thread
from time import monotonic

SELF_ADDRESS = 0x0020
VBUS_PORT = 7053
CONTROLLER_INACTIVITY_SECONDS = 10
BUS_OFFER_SECONDS = 20
POST_WRITE_OFFER_SECONDS = 60
POST_WRITE_RELEASE_SECONDS = 30
POST_WRITE_READ_RESPONSE_SECONDS = 3.0
OFFER_WINDOW_SECONDS = 0.4
MASTER_CONTACT_SECONDS = 8
READER_SOCKET_TIMEOUT = 0.5
MAX_WIRE_ROUTES = 256
MAX_WIRE_TRACE = 256


# Only fixed, integration-defined messages can leave the integration. Never
# export arbitrary exception text, as HTTP failures may contain credentials.
ERROR_CODES = {
    "VBus gateway rejected connection or credentials": "authentication",
    "Invalid VBus password": "invalid_credentials",
    "VBus connection failed or timed out": "connection",
    "VBus gateway connection failed": "gateway_connection",
    "VBus gateway handshake failed": "gateway_handshake",
    "VBus bus acquisition failed": "bus_acquisition",
    "VBus command send failed": "command_send",
    "VBus parameter response failed": "parameter_response",
    "VBus write outcome uncertain": "write_outcome_uncertain",
    **{
        f"VBus write outcome uncertain: {outcome}": f"write_outcome_{outcome}"
        for outcome in ("previous", "requested", "partial", "unavailable")
    },
    "VBus response timed out": "timeout",
    "VBus connection closed": "connection_closed",
    "VBus release not confirmed": "release_unconfirmed",
    "Controller telemetry is unavailable": "telemetry_unavailable",
    "Controller parameter access is unavailable": "parameter_unavailable",
    "Unrecognized controller parameter layout": "unsupported_layout",
    "Relay options changed; rediscover first": "options_changed",
    "Unrecognized BX Plus parameter layout": "unsupported_layout",
    "Unrecognized BX Plus relay parameter layout": "unsupported_layout",
    "Controller changeset is unknown": "unknown_changeset",
    "Controller changeset changed; rediscover first": "changeset_changed",
    "Controller changeset changed before write": "changeset_changed",
    "Controller changeset changed during write": "changeset_changed",
    "Controller changeset changed during discovery": "changeset_changed",
    "Relay parameter is no longer supported": "unsupported_parameter",
    "Controller refused parameter read": "read_refused",
    "Unsupported current relay mode": "unsupported_mode",
    "Unsupported relay mode": "unsupported_mode",
    "VBus write acknowledgement differs": "acknowledgement_mismatch",
    "VBus write readback differs": "readback_mismatch",
    "VBus bulk transaction rejected": "bulk_transaction_rejected",
    "Controller does not advertise VBus bulk transactions": "bulk_unsupported",
    "VBus bulk transaction rollback unconfirmed": "bulk_rollback_unconfirmed",
    "Relay capability or controller identity changed": "identity_changed",
    "Configuration capability or controller identity changed": "identity_changed",
    "Configuration parameter is no longer supported": "unsupported_parameter",
    "Configuration reconnect readback differs": "readback_mismatch",
    "Invalid configuration value": "invalid_value",
    "Configuration conditional constraint rejected": "constraint_rejected",
    "Controller identity changed during discovery": "identity_changed",
    "capture_cancelled": "capture_cancelled",
    "parameter_error": "parameter_error",
}


class VBusError(Exception):
    """VBus operation failed."""


class VBusGatewayError(VBusError):
    """Fixed command-mode failure without exposing the remote reply."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class VBusTransientError(VBusError):
    """Recoverable transport failure; only read-only callers may retry."""

    def __init__(self, message, phase, *, command=None, index=None):
        super().__init__(message)
        self.phase = phase
        self.command = command
        self.index = index
        self.read_resync = None

    def evidence(self):
        """Fixed protocol context only; never export payloads or credentials."""
        return {
            "phase": self.phase,
            "command": f"0x{self.command:04X}" if self.command is not None else None,
            "reference_index": self.index,
        }


class VBusReadRefused(VBusError):
    """A correlated negative reply, distinct from transport failure."""


@dataclass(frozen=True)
class ParameterObservation:
    """Raw read evidence; metadata and write access are separate concerns."""

    index: int | None
    value: int | None
    status: str
    # Optional raw words from a bounded read of an allocated weekly day.
    # None represents an explicit correlated refusal, never fabricated zero.
    packed_words: tuple[int | None, ...] = ()


def _checked(body):
    """Validate seven-bit bytes including the VBus checksum."""
    return all(byte < 128 for byte in body) and (sum(body) & 127) == 127


def _with_checksum(body):
    """Append the VBus V0 checksum, excluding the sync byte."""
    return body + bytes([127 - (sum(body) & 127)])


def _wire_header(header):
    """Reject unrepresentable wire address or command bytes."""
    if any(byte > 127 for byte in header):
        raise VBusError("Invalid VBus header")
    return header


def _extract_septet(payload):
    """Pack up to seven full-width payload bytes into wire bytes and septet."""
    septet = sum((byte >> 7) << i for i, byte in enumerate(payload))
    return bytes(byte & 127 for byte in payload) + bytes([septet])


def _encode_payload(payload, data_size):
    """Encode complete payload groups with their own checksums."""
    return b"".join(
        _with_checksum(_extract_septet(payload[start : start + data_size]))
        for start in range(0, len(payload), data_size)
    )


def _restore_septet(low, septet):
    """Restore original payload bytes, independently of field semantics."""
    return bytes(byte | (((septet >> i) & 1) << 7) for i, byte in enumerate(low))


def _decode_payload(frame, header_size, data_size):
    """Decode checked payload groups shared by packets and telegrams."""
    payload = bytearray()
    for start in range(header_size, len(frame), data_size + 2):
        row = frame[start : start + data_size + 2]
        if not _checked(row):
            raise VBusError("Invalid VBus payload frame")
        payload.extend(_restore_septet(row[:data_size], row[data_size]))
    return bytes(payload)


@dataclass(frozen=True)
class Datagram:
    """VBus 2.0 parameter datagram."""

    destination: int
    source: int
    command: int
    index: int = 0
    value: int = 0

    def encode(self):
        """Encode with septet and checksum."""
        header = _wire_header(
            struct.pack("<HHBH", self.destination, self.source, 0x20, self.command)
        )
        payload = struct.pack("<Hi", self.index, self.value)
        return b"\xaa" + _with_checksum(header + _extract_septet(payload))

    @classmethod
    def decode(cls, frame):
        """Validate and decode a complete VBus 2.0 datagram."""
        if (
            len(frame) != 16
            or frame[0] != 0xAA
            or frame[5] != 0x20
            or not _checked(frame[1:])
        ):
            raise VBusError("Invalid VBus datagram")
        destination, source, _, command = struct.unpack("<HHBH", frame[1:8])
        payload = _restore_septet(frame[8:14], frame[14])
        index, value = struct.unpack("<Hi", payload)
        return cls(destination, source, command, index, value)


@dataclass(frozen=True)
class Packet:
    """Validated VBus 1.0 broadcast, with restored eight-bit payload bytes."""

    destination: int
    source: int
    command: int
    payload: bytes

    def encode(self):
        """Serialize a packet for offline codec parity; no bus access."""
        count, remainder = divmod(len(self.payload), 4)
        if remainder or count > 127:
            raise VBusError("Invalid VBus packet payload length")
        header = _wire_header(
            struct.pack(
                "<HHBHB", self.destination, self.source, 0x10, self.command, count
            )
        )
        return b"\xaa" + _with_checksum(header) + _encode_payload(self.payload, 4)

    @staticmethod
    def size(header):
        """Return frame size from a complete, validated ten-byte header."""
        if (
            len(header) != 10
            or header[0] != 0xAA
            or header[5] != 0x10
            or not _checked(header[1:])
        ):
            raise VBusError("Invalid VBus packet header")
        return 10 + 6 * header[8]

    @classmethod
    def decode(cls, frame):
        """Validate every frame before restoring its septet-encoded payload."""
        if len(frame) != cls.size(frame[:10]):
            raise VBusError("Invalid VBus packet length")
        destination, source, _, command = struct.unpack("<HHBH", frame[1:8])
        return cls(destination, source, command, _decode_payload(frame, 10, 4))


@dataclass(frozen=True)
class Telegram:
    """Validated VBus 3.x telegram; no implied semantic mapping."""

    destination: int
    source: int
    command: int
    payload: bytes
    protocol: int = 0x30

    def encode(self):
        """Serialize a telegram for offline codec parity; no bus access."""
        if self.protocol not in (0x30, 0x31):
            raise VBusError("Invalid VBus telegram protocol")
        if len(self.payload) != 7 * ((self.command >> 5) & 3):
            raise VBusError("Invalid VBus telegram payload length")
        header = _wire_header(
            struct.pack(
                "<HHBB", self.destination, self.source, self.protocol, self.command
            )
        )
        return b"\xaa" + _with_checksum(header) + _encode_payload(self.payload, 7)

    @staticmethod
    def size(header):
        """Return frame size from a complete, validated eight-byte header."""
        if (
            len(header) != 8
            or header[0] != 0xAA
            or header[5] not in (0x30, 0x31)
            or not _checked(header[1:])
        ):
            raise VBusError("Invalid VBus telegram header")
        return 8 + 9 * ((header[6] >> 5) & 3)

    @classmethod
    def decode(cls, frame):
        """Decode every seven-byte payload group."""
        if len(frame) != cls.size(frame[:8]):
            raise VBusError("Invalid VBus telegram length")
        destination, source, protocol, command = struct.unpack("<HHBB", frame[1:7])
        return cls(destination, source, command, _decode_payload(frame, 8, 7), protocol)


def parameter_hash(name):
    """Calculate the RESOL hash of a known semantic parameter identifier."""
    result = 0
    for byte in name.encode("ascii"):
        result = (33 * result + byte) & 0x7FFFFFFF
    return result


class VBusSession:
    """One authenticated, bounded VBus connection."""

    def __init__(self, connection):
        self.connection = connection
        self.single_release = False
        self.post_write_recovery = False
        self.buffer = bytearray()
        self._received_at = None
        self._frame_started_at = None
        self._origins = []
        self._reader = None
        self._on_activity = None
        self._reader_condition = Condition()
        self._reader_stopping = False
        self._reader_error = None
        self._wait_filter = None
        self._wait_result = None
        self._wait_offers = False
        self._pending_offer = None
        self._wire_trace = deque(maxlen=MAX_WIRE_TRACE)
        self._test_route = None
        self._raw_chunks = deque(maxlen=512)
        self._raw_chunk_evictions = 0
        self._wire_trace_evictions = 0
        self._parser_rejections = {"invalid": 0, "unknown": 0, "resync_bytes": 0}
        # Bounded wire observations, not a second semantic telemetry store.
        # The active waiter never consumes these independent broadcast copies.
        self._broadcast_packets = {}
        self._broadcast_count = 0
        self._broadcast_evictions = 0
        self._sequence = 0
        self._reader_bytes = 0
        self._not_before = None
        self._last_frame_started_at = None
        self._last_frame_received_at = None
        self._read_lookup_cache = None
        self._coalesce_read_checks = False
        self._adjacent_read_changeset = None
        self._verified_read_schema = None
        self._initial_changeset = None
        self._offer_received = None
        self._master_address = None
        self._target_address = None
        self._master_contacted_at = None
        # A retry can leave another reply in flight on this TCP connection.
        # It is not safe to use that reply for a later independent request.
        self._ambiguous_replies = []
        # The existing transport owner may bind a one-attempt admission
        # guard; the wire layer does not depend on coordinator state.
        self.grant_attempt_guard = None
        self.grant_wait_guard = None
        self.grant_entry_guard = None
        self.grant_recovery_guard = None
        self.reset_operation_metrics()

    def reset_operation_metrics(self):
        """Reset per-grant evidence, never carry release proof forward."""
        self.phase_seconds = {}
        self.grant_intervals = []
        self.lookup_requests = 0
        self.read_requests = 0
        self.lookup_cache_hits = 0
        self.release_attempts = 0
        self.release_deadline_misses = 0
        self.release_recoveries = 0
        self.mutation_requests = 0
        self.write_acknowledgements = 0
        self.verified_writes = 0
        self.read_resync_attempts = 0
        self.read_resync_successes = 0
        self.other_live_packets = 0
        self.other_release_offers = 0
        self.release_confirmation = None
        self.release_offer = None
        self.release_failed = False
        self.timing_probe_gap = None
        self.acquisition_stats = None
        self.acquisition_uncertain = False
        self.acquisition_dispatched_at = None
        self.acquisition_censored_interval = None
        self._acquiring = False

    def start_reader(self, on_activity=None):
        """Start the sole reader; optional notification carries no semantic state."""
        if self._reader is not None:
            raise RuntimeError("VBus reader already started")
        self._on_activity = on_activity
        self.connection.settimeout(READER_SOCKET_TIMEOUT)
        self._origins = [self._received_at] * len(self.buffer)
        self._reader = Thread(target=self._read_forever, name="resol-vbus-reader")
        self._reader.start()

    def stop_reader(self):
        """Cancel the reader and wait for it before closing this socket."""
        if self._reader is None:
            return
        with self._reader_condition:
            self._reader_stopping = True
            self._reader_condition.notify_all()
        try:
            self.connection.shutdown(socket.SHUT_RD)
        except OSError:
            pass
        self._reader.join()

    def _read_forever(self):
        """Decode ingress independently of the active transaction thread."""
        condition = self._reader_condition
        try:
            while True:
                with condition:
                    if self._reader_stopping:
                        return
                    previous_count = self._broadcast_count
                    frame = self._extract_live_frame()
                    while frame is not None:
                        self._dispatch_frame(frame)
                        frame = self._extract_live_frame()
                    received = self._broadcast_count != previous_count
                    condition.notify_all()
                # Signal outside the transport condition, once per decoded batch.
                if received and self._on_activity is not None:
                    self._on_activity()
                try:
                    data = self.connection.recv(4096)
                except TimeoutError:
                    # An idle bus is not a broken socket.
                    continue
                received_at = monotonic()
                if not data:
                    raise VBusTransientError("VBus connection closed", "receive")
                with condition:
                    self._capture_chunk("rx", data, received_at)
                    self._received_at = received_at
                    self._reader_bytes += len(data)
                    self.buffer.extend(data)
                    self._origins.extend([received_at] * len(data))
        except (OSError, VBusError) as error:
            with condition:
                self._reader_error = error
                condition.notify_all()
        finally:
            if self._on_activity is not None:
                self._on_activity()

    def _capture_chunk(self, direction, data, at):
        # Only binary DATA-mode traffic in an explicit admin test, never PASS.
        if self._test_route is None or not data:
            return
        if len(self._raw_chunks) == self._raw_chunks.maxlen:
            self._raw_chunk_evictions += 1
        self._raw_chunks.append(
            {"direction": direction, "monotonic": at, "hex": data.hex()}
        )

    def _trace(self, direction, frame, disposition, raw=None):
        """Retain bounded wire metadata, never credentials or parameter values."""
        if len(self._wire_trace) == MAX_WIRE_TRACE:
            self._wire_trace_evictions += 1
        self._wire_trace.append(
            {
                "direction": direction,
                "sequence": self._sequence,
                "monotonic": round(monotonic(), 6),
                "ingress": self._frame_started_at if direction == "rx" else None,
                "receipt": self._received_at if direction == "rx" else None,
                "source": frame.source,
                "destination": frame.destination,
                "protocol": (
                    0x20
                    if isinstance(frame, Datagram)
                    else 0x10
                    if isinstance(frame, Packet)
                    else frame.protocol
                ),
                "command": frame.command,
                "index": frame.index if isinstance(frame, Datagram) else None,
                "disposition": disposition,
            }
        )
        if self._test_route is not None and raw is not None:
            self._wire_trace[-1]["hex"] = raw.hex()
            if isinstance(frame, Datagram):
                self._wire_trace[-1]["value"] = frame.value

    def _match_frame(self, frame, started_at, received_at):
        """Match at ingress under the single receive condition."""
        if self._wait_filter is None or self._wait_result is not None:
            return "idle"
        if self._not_before is not None and (
            started_at is None or started_at < self._not_before
        ):
            return "before_request"
        self._last_frame_started_at = started_at
        self._last_frame_received_at = received_at
        if not self._wait_filter(frame):
            return "unmatched"
        self._wait_result = frame
        if (
            self._wait_offers
            and isinstance(frame, Datagram)
            and frame.command == 0x0500
        ):
            self._pending_offer = None
        return "matched"

    def _dispatch_frame(self, frame):
        """Publish broadcasts independently; directly satisfy the armed waiter."""
        self._sequence += 1
        if isinstance(frame, Packet):
            route = (frame.destination, frame.source, frame.command)
            if (
                route not in self._broadcast_packets
                and len(self._broadcast_packets) == MAX_WIRE_ROUTES
            ):
                del self._broadcast_packets[next(iter(self._broadcast_packets))]
                self._broadcast_evictions += 1
            self._broadcast_packets.pop(route, None)
            self._broadcast_packets[route] = (
                frame,
                self._received_at,
                self._sequence,
            )
            self._broadcast_count += 1
        if isinstance(frame, Datagram) and frame.command == 0x0500:
            # One current offer, not an idle FIFO of obsolete grants.
            self._pending_offer = (frame, self._frame_started_at, self._received_at)
        disposition = self._match_frame(
            frame, self._frame_started_at, self._received_at
        )
        self._trace("rx", frame, disposition, self._frame_bytes)

    def wire_diagnostics(self, *, include_test=False):
        """Safe bounded evidence independent of active response consumption."""
        with self._reader_condition:
            return {
                "received_bytes": self._reader_bytes,
                "rx_sequence": self._sequence,
                "parser_rejections": dict(self._parser_rejections),
                "trace_evictions": self._wire_trace_evictions,
                **(
                    {
                        "raw_chunks": list(self._raw_chunks),
                        "raw_chunk_evictions": self._raw_chunk_evictions,
                        "reader_error": (
                            str(self._reader_error) if self._reader_error else None
                        ),
                    }
                    if include_test
                    else {}
                ),
                "frames": [
                    dict(row)
                    if include_test
                    else {k: v for k, v in row.items() if k not in ("hex", "value")}
                    for row in self._wire_trace
                ],
            }

    def begin_test_trace(self, address, index):
        """Capture binary DATA-mode traffic in an explicit engineering test."""
        with self._reader_condition:
            if self._test_route is None:
                self._raw_chunks.clear()
                self._raw_chunk_evictions = 0
            self._test_route = (address, index)
            if self._reader is None and self.buffer:
                self._capture_chunk("rx", bytes(self.buffer), self._received_at)

    def end_test_trace(self, *, retain=False):
        with self._reader_condition:
            result = self.wire_diagnostics(include_test=True)
            if not retain:
                self._test_route = None
            self._raw_chunks.clear()
            self._raw_chunk_evictions = 0
            for row in self._wire_trace:
                row.pop("hex", None)
                row.pop("value", None)
            return result

    def broadcast_snapshot(self, *, include_routes=False):
        """Read bounded live wire evidence without taking a grant or event."""
        with self._reader_condition:
            if (
                self._reader is None
                or self._reader_error is not None
                or self._reader_stopping
            ):
                return None
            snapshot = (
                self._broadcast_count,
                self._broadcast_evictions,
                tuple(self._broadcast_packets.values()),
            )
            if not include_routes:
                return snapshot
            # Reuse the sanitized, bounded receive trace. Never export payloads,
            # parameter values or transmit evidence as observed device routes.
            routes = {}
            for row in self._wire_trace:
                if (
                    row["direction"] != "rx"
                    or row["protocol"] == 0x10
                    or row["receipt"] is None
                ):
                    continue
                route = (
                    row["source"],
                    row["destination"],
                    row["protocol"],
                    row["command"],
                )
                routes[route] = row["receipt"]
            return (*snapshot, tuple((*route, at) for route, at in routes.items()))

    def prepare_for_grant(self):
        """Check the retained socket; do not drain or reset its reader."""
        with self._reader_condition:
            if (
                self._reader_error is not None
                or self._reader_stopping
                or self._ambiguous_replies
            ):
                raise VBusTransientError("VBus connection closed", "receive")
            self._not_before = None

    def _send_frame(self, frame, timeout):
        """Fence ingress at transmission after arming the correlated waiter."""
        if self._reader is None:
            self.connection.settimeout(timeout)
        else:
            with self._reader_condition:
                if self._reader_error is not None or self._reader_stopping:
                    raise VBusTransientError("VBus connection closed", "receive")
                self._not_before = monotonic()
                self._pending_offer = None
                self._capture_chunk("tx", frame, self._not_before)
                self._trace("tx", Datagram.decode(frame), "send_attempt", frame)
        self.connection.sendall(frame)

    @contextmanager
    def _listen(self, predicate, *, transmitting=False, offer=False):
        """One short-lived waiter; matching occurs on the continuous reader.

        The synchronous path uses the same predicate and decoder for the
        dedicated passive socket and existing wire fixtures.
        """
        if self._reader is None:

            def wait(timeout):
                deadline = monotonic() + timeout
                while True:
                    if offer and self.grant_wait_guard is not None:
                        self.grant_wait_guard()
                    frame = self._next_live_frame(deadline)
                    self._last_frame_started_at = self._frame_started_at
                    self._last_frame_received_at = self._received_at
                    if predicate(frame):
                        return frame

            yield wait
            return

        condition = self._reader_condition
        with condition:
            if self._wait_filter is not None:
                raise RuntimeError("Concurrent VBus waiter")
            self._wait_filter = predicate
            self._wait_result = None
            self._wait_offers = offer
            if transmitting:
                # Not eligible until _send_frame establishes the boundary.
                self._not_before = float("inf")
            elif offer and self._pending_offer is not None:
                pending = self._pending_offer
                self._pending_offer = None
                self._match_frame(*pending)
            condition.notify_all()

        def wait(timeout):
            deadline = monotonic() + timeout
            with condition:
                while self._wait_result is None:
                    if offer and self.grant_wait_guard is not None:
                        self.grant_wait_guard()
                    if self._reader_error is not None or self._reader_stopping:
                        raise VBusTransientError(
                            "VBus connection closed", "receive"
                        ) from self._reader_error
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise TimeoutError("VBus response timed out")
                    condition.wait(remaining)
                return self._wait_result

        try:
            yield wait
        finally:
            with condition:
                self._wait_filter = None
                self._wait_result = None
                self._wait_offers = False

    def wake_offer_wait(self):
        """Recheck existing hard work without interrupting an entered grant."""
        with self._reader_condition:
            self._reader_condition.notify_all()

    def _receive(self, deadline):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("VBus response timed out")
        self.connection.settimeout(remaining)
        data = self.connection.recv(4096)
        if not data:
            raise VBusTransientError("VBus connection closed", "receive")
        self._received_at = monotonic()
        if self._acquiring:
            self.acquisition_stats["received_bytes"] += len(data)
        return data

    def _command_line(self, deadline):
        while b"\n" not in self.buffer:
            self.buffer.extend(self._receive(deadline))
            if len(self.buffer) > 4096:
                raise VBusError("Invalid VBus greeting")
        end = self.buffer.index(10) + 1
        line = bytes(self.buffer[:end])
        del self.buffer[:end]
        return line

    def _line(self, deadline, *, rejection="command_rejected"):
        line = self._command_line(deadline)
        if not line.startswith(b"+"):
            raise VBusGatewayError(
                rejection if line.startswith(b"-") else "invalid_response",
                "VBus gateway rejected connection or credentials",
            )

    def _authenticate_command(self, password, deadline):
        if not password or "\r" in password or "\n" in password:
            raise VBusError("Invalid VBus password")
        self._line(deadline)
        self.connection.sendall(b"PASS " + password.encode("utf-8") + b"\r\n")
        self._line(deadline, rejection="authentication_denied")

    def discover_channels(self, password):
        """Read DL3 command-mode inventory without entering DATA or a grant."""
        deadline = monotonic() + 3
        self._authenticate_command(password, deadline)
        self.connection.sendall(b"CHANNELLIST\r\n")
        channels = set()
        while True:
            line = self._command_line(deadline)
            if line.startswith(b"+"):
                return tuple(sorted(channels))
            if line.startswith(b"-"):
                raise VBusGatewayError(
                    "command_rejected", "Invalid or rejected DL3 channel list"
                )
            number, separator, _label = line[1:].partition(b":")
            if (
                not line.startswith(b"*")
                or not separator
                or not 1 <= len(number) <= 3
                or not number.isdigit()
                or not 0 <= int(number) <= 255
                or int(number) in channels
                or len(channels) >= 6
            ):
                raise VBusGatewayError(
                    "invalid_response", "Invalid or rejected DL3 channel list"
                )
            # The native label can contain user text; retain only the channel ID.
            channels.add(int(number))

    def authenticate(self, password, *, post_data_crlf=False):
        """Authenticate with the local VBus gateway and enter data mode."""
        deadline = monotonic() + 5
        self._authenticate_command(password, deadline)
        self._enter_data_mode(deadline, post_data_crlf=post_data_crlf)

    def _enter_data_mode(self, deadline, *, post_data_crlf=False):
        self.connection.sendall(b"DATA\r\n")
        self._line(deadline)
        if post_data_crlf:
            # RPT 2.02 Dl2VBusConnection sends an empty line after +DATA.
            self.connection.sendall(b"\r\n")

    def observe_dl3_channel(self, password, channel):
        """Select one advertised DL3 channel; never send a binary command."""
        if type(channel) is not int or not 0 <= channel <= 255:
            raise VBusError("Invalid DL3 channel")
        deadline = monotonic() + 3
        self._authenticate_command(password, deadline)
        self.connection.sendall(f"CHANNEL {channel}\r\n".encode("ascii"))
        self._line(deadline)
        self._enter_data_mode(deadline)
        # DATA is irreversible. This dedicated, bounded observation connection
        # closes after the sample; neither a grant nor a reader thread is needed.
        deadline = monotonic() + 1.5
        routes = set()
        count = 0
        while count < 32:
            try:
                frame = self._next_live_frame(deadline)
            except TimeoutError:
                break
            protocol = (
                0x10
                if isinstance(frame, Packet)
                else 0x20
                if isinstance(frame, Datagram)
                else frame.protocol
            )
            routes.add((frame.source, frame.destination, protocol, frame.command))
            count += 1
        return {
            "status": "traffic_observed" if count else "selected_no_traffic",
            "frame_count": count,
            "routes": [
                {
                    "source_address": f"0x{source:04X}",
                    "destination_address": f"0x{destination:04X}",
                    "protocol": f"0x{protocol:02X}",
                    "command": f"0x{command:04X}",
                }
                for source, destination, protocol, command in sorted(routes)
            ],
        }

    def _datagram_matches(self, predicate, frame):
        if isinstance(frame, Datagram):
            return predicate(frame)
        if self._acquiring and isinstance(frame, Packet):
            key = (
                "controller_live_headers"
                if frame.source == self._acquisition_address
                else "other_live_headers"
            )
            self.acquisition_stats[key] += 1
        return False

    def receive_matching(self, predicate, timeout):
        """Wait for a live offer, including the latest unconsumed idle offer."""
        with self._listen(
            lambda frame: self._datagram_matches(predicate, frame), offer=True
        ) as wait:
            return wait(timeout)

    def raw_exchange(self, frame, timeout, reply_command=None):
        """Transmit one exact datagram, never retry or synthesize a readback."""
        packet = Datagram.decode(frame)
        command = packet.command
        if packet.source != SELF_ADDRESS or packet.destination != self._target_address:
            raise VBusError("Raw datagram must use the active grant target and client")
        if command in (0x0500, 0x0600):
            raise VBusError("Use ACQUIRE and RELEASE for bus ownership")
        if command == 0x1100:
            self.lookup_requests += 1
        elif command & 0xFF80 == 0x0300:
            self.read_requests += 1
        elif command != 0x1300:
            self.mutation_requests += 1

        def matches(reply):
            return (
                isinstance(reply, Datagram)
                and reply.source == packet.destination
                and reply.destination == SELF_ADDRESS
                and (reply_command is None or reply.command == reply_command)
                and (
                    reply.value == packet.value
                    if command == 0x1100
                    else command == 0x1300 or reply.index == packet.index
                )
            )

        with self._listen(matches, transmitting=True) as wait:
            try:
                self._send_frame(frame, timeout)
                reply = wait(timeout)
                if (
                    command & 0xFF80 in (0x0200, 0x0400)
                    and reply.command == (0x0100 | (command & 0x7F))
                    and reply.value == packet.value
                ):
                    self.write_acknowledgements += 1
                return reply
            except (OSError, VBusError) as error:
                raise VBusTransientError(
                    "Raw command response failed",
                    "response",
                    command=command,
                    index=packet.index,
                ) from error

    def request(
        self,
        address,
        command,
        index=0,
        value=0,
        *,
        replies=(0x0100,),
        acquisition=False,
        master_contact=False,
        capability_probe=False,
    ):
        """Correlate replies; only established read requests may retransmit."""
        if capability_probe and (
            command != 0x1300
            or replies != (0x1301,)
            or self._master_address is None
            or self._target_address != address
        ):
            raise VBusError("Optional capability probe requires an owned grant")
        self._initial_changeset = None
        # Any wire request breaks adjacency, including lookups and recovery.
        self._adjacent_read_changeset = None
        if (
            not acquisition
            and not master_contact
            and self._master_address is not None
            and self._master_address != self._target_address
            and address == self._target_address
            and monotonic() - self._master_contacted_at >= MASTER_CONTACT_SECONDS
        ):
            # Java customizer contacts a distinct offering master periodically.
            # Only a positively supplied master/target route may use this path.
            self.request(self._master_address, 0x0300, master_contact=True)
            self._master_contacted_at = monotonic()
        mutating = command & 0xFF80 in (0x0200, 0x0400, 0x1500) or command in (
            0x1400,
            0x1402,
            0x1404,
        )
        read_only = command in (0x1100, 0x1300) or command & 0xFF80 == 0x0300
        # The offer window is not a reusable grant. The initial changeset
        # request is sent once; a missed response requires passive recovery.
        timeouts = (
            (0.5,)
            if capability_probe
            else (POST_WRITE_READ_RESPONSE_SECONDS,)
            if self.post_write_recovery and read_only
            else (0.5,)
            if acquisition or master_contact
            else (0.5, 1.0, 1.5)
            if read_only
            else (1.5,)
        )
        frame = Datagram(address, SELF_ADDRESS, command, index, value).encode()

        def matches(packet):
            return (
                packet.destination == SELF_ADDRESS
                and packet.source == address
                and packet.command in replies
                and (
                    packet.value == value
                    if command == 0x1100
                    else command == 0x1300 or packet.index == index
                )
            )

        if any(matches(packet) for packet in self._ambiguous_replies):
            # Neither a GET nor a SET ACK contains a wire transaction ID.
            # Do not transmit another matching command on this connection.
            raise VBusTransientError(
                "VBus parameter response failed",
                "response",
                command=command,
                index=index,
            )

        for attempt, timeout in enumerate(timeouts):
            if command == 0x1100:
                self.lookup_requests += 1
            elif command & 0xFF80 == 0x0300:
                self.read_requests += 1
            if acquisition and self._offer_received is not None:
                delay = monotonic() - self._offer_received
                self.phase_seconds["offer_to_first_request"] = delay
                if delay > OFFER_WINDOW_SECONDS:
                    raise VBusTransientError("VBus bus acquisition failed", "acquire")
            if mutating:
                self.mutation_requests += 1
            with self._listen(
                lambda frame: self._datagram_matches(matches, frame),
                transmitting=True,
            ) as wait:
                try:
                    if acquisition:
                        self.acquisition_dispatched_at = monotonic()
                    self._send_frame(frame, timeout)
                except (OSError, VBusError) as error:
                    if mutating:
                        raise VBusError("VBus write outcome uncertain") from error
                    raise VBusTransientError(
                        "VBus command send failed", "send", command=command, index=index
                    ) from error
                try:
                    reply = wait(timeout)
                    if attempt:
                        # Even a successful retry may leave an older same-key
                        # reply outstanding. A different key can still be read,
                        # but later grants require a fresh connection.
                        self._ambiguous_replies.append(reply)
                    return reply
                except (OSError, VBusError) as error:
                    if mutating:
                        raise VBusError("VBus write outcome uncertain") from error
                    timed_out = isinstance(error, TimeoutError) or (
                        isinstance(error, VBusTransientError)
                        and str(error) == "VBus response timed out"
                    )
                    if timed_out and attempt + 1 < len(timeouts):
                        continue
                    if timed_out and capability_probe:
                        # A late 1301 might satisfy another capability request.
                        # Store only a correlation key, not a received frame.
                        # Existing prepare_for_grant retires this reply epoch.
                        self._ambiguous_replies.append(
                            Datagram(SELF_ADDRESS, address, 0x1301)
                        )
                        return None
                    raise VBusTransientError(
                        "VBus parameter response failed",
                        "response",
                        command=command,
                        index=index,
                    ) from error

    def resolve(self, address, name):
        """Resolve a known parameter name to the actual controller index."""
        result = self.request(
            address, 0x1100, value=parameter_hash(name), replies=(0x0100, 0x1101)
        )
        return result.index or None

    @contextmanager
    def read_only_lookup_cache(self, verified=None, *, coalesce_checks=False):
        """Reuse mappings and adjacent layout proof in a read-only grant."""
        self._read_lookup_cache = {} if verified is None else verified
        self._coalesce_read_checks = coalesce_checks
        self._adjacent_read_changeset = None
        try:
            yield
        finally:
            self._read_lookup_cache = None
            self._coalesce_read_checks = False
            self._adjacent_read_changeset = None

    def _resolve_observation(self, address, name, changeset, expected):
        # Do not cache the schema anchor, unknown mappings or mismatches.
        # A mapping is not a value: every dependency is still read live.
        cache = self._read_lookup_cache
        key = (address, changeset, name, expected)
        if cache is not None and expected and name != "Schema" and key in cache:
            self.lookup_cache_hits += 1
            return cache[key]
        index = self.resolve(address, name)
        if (
            cache is not None
            and name != "Schema"
            and index is not None
            and index == expected
        ):
            cache[key] = index
        return index

    def read_capabilities(self, address, *, optional=False):
        """Read controller capability flags (MIT getCaps1, RESOL RPT 2.02)."""
        reply = self.request(
            address, 0x1300, replies=(0x1301,), capability_probe=optional
        )
        return reply.value if reply is not None else None

    def read(self, address, index, *, subindex=0):
        """Read one correlated 32-bit parameter word.

        MIT resol-vbus connection.js getValueById encodes the seven-bit
        subindex in the command. A subindex does not change the semantic
        parameter ID. No inference about Blob length or bit ordering.
        """
        if type(subindex) is not int or not 0 <= subindex <= 127:
            raise VBusError("Invalid VBus parameter subindex")
        if index == 0 and subindex == 0 and self._initial_changeset is not None:
            owner, changeset = self._initial_changeset
            self._initial_changeset = None
            if owner == address:
                return changeset
        ack = 0x0100 | subindex
        reply = self.request(
            address,
            0x0300 | subindex,
            index,
            replies=(ack, 0x4300 | subindex),
        )
        if reply.command != ack:
            raise VBusReadRefused("Controller refused parameter read")
        if (
            self._coalesce_read_checks
            and self._target_address == address
            and index == 0
            and subindex == 0
        ):
            self._adjacent_read_changeset = (address, reply.value)
        return reply.value

    def _drop_prefix(self, count):
        del self.buffer[:count]
        if self._origins:
            del self._origins[:count]

    def _extract_live_frame(self):
        """Extract a complete frame without reading; retain incomplete suffix."""
        while True:
            start = self.buffer.find(b"\xaa")
            if start == -1:
                self._parser_rejections["resync_bytes"] += len(self.buffer)
                self._drop_prefix(len(self.buffer))
            elif start:
                self._parser_rejections["resync_bytes"] += start
                self._drop_prefix(start)
            if len(self.buffer) < 6:
                return None
            version = self.buffer[5]
            if version in (0x10, 0x30, 0x31):
                kind, header_size = (Packet, 10) if version == 0x10 else (Telegram, 8)
                if len(self.buffer) < header_size:
                    return None
                try:
                    size = kind.size(self.buffer[:header_size])
                except VBusError:
                    self._parser_rejections["invalid"] += 1
                    self._drop_prefix(1)
                    continue
                decode = kind.decode
            elif version == 0x20:
                size = 16
                decode = Datagram.decode
            else:
                self._parser_rejections["unknown"] += 1
                self._drop_prefix(1)
                continue
            next_sync = self.buffer.find(b"\xaa", 1, size)
            if next_sync != -1:
                self._parser_rejections["invalid"] += 1
                self._drop_prefix(next_sync)
                continue
            if len(self.buffer) < size:
                return None
            try:
                raw = bytes(self.buffer[:size])
                frame = decode(raw)
            except VBusError:
                self._parser_rejections["invalid"] += 1
                self._drop_prefix(1)
                continue
            self._frame_started_at = (
                self._origins[0] if self._origins else self._received_at
            )
            self._frame_bytes = raw
            self._drop_prefix(size)
            return frame

    def _next_live_frame(self, deadline):
        """Synchronous decoder path for passive receive and protocol tests."""
        while monotonic() < deadline:
            frame = self._extract_live_frame()
            if frame is not None:
                return frame
            self.buffer.extend(self._receive(deadline))
        raise TimeoutError("VBus response timed out")

    def receive_packet(self, timeout=5):
        """Receive a broadcast only, with local monotonic receipt evidence."""
        with self._listen(lambda frame: isinstance(frame, (Packet, Telegram))) as wait:
            return wait(timeout), self._last_frame_received_at

    def _master_returned(self, address, frame):
        """Only expected master traffic proves return; other traffic vetoes retry."""
        if isinstance(frame, Datagram):
            if frame.command == 0x0500:
                if frame.source == address and frame.destination in (0, SELF_ADDRESS):
                    self.release_confirmation = "controller_offer"
                    self.release_offer = {
                        "source": frame.source,
                        "destination": frame.destination,
                        "received_at_monotonic": self._last_frame_received_at,
                    }
                    return True
                self.other_release_offers += 1
        elif isinstance(frame, Packet) and frame.source == address:
            self.release_confirmation = "controller_live_packet"
            return True
        elif isinstance(frame, (Packet, Telegram)):
            self.other_live_packets += 1
        return False

    def _wait_for_master(self, address, timeout):
        """Observe the expected master after uncertain acquisition."""
        with self._listen(lambda frame: self._master_returned(address, frame)) as wait:
            wait(timeout)

    @contextmanager
    def bus(self, address, *, master_address=None, raw_test=False):
        """Acquire the verified offering master for an explicit parameter target.

        The caller must positively identify a distinct master before using
        it. The default retains the existing same-controller route.
        """
        if self.grant_attempt_guard is not None:
            # This is the actual acquisition boundary, including callers that
            # open a bus grant inside an already-authenticated session.
            self.grant_attempt_guard()
        master = address if master_address is None else master_address
        single_release = raw_test or self.single_release
        self._initial_changeset = None
        self._verified_read_schema = None
        self._adjacent_read_changeset = None
        started = monotonic()
        self._acquisition_address = master
        received_before = self._reader_bytes
        self.acquisition_stats = {
            "received_bytes": len(self.buffer) if self._reader is None else 0,
            "master_address": master,
            "target_address": address,
            "controller_live_headers": 0,
            "other_live_headers": 0,
            "non_offer_datagrams": 0,
            "other_source_offers": 0,
            "other_destination_offers": 0,
            "stale_offers": 0,
            "accepted_offers": 0,
            "confirmed_grants": 0,
            "recovery_confirmation": None,
        }

        def offered(packet):
            if packet.command != 0x0500:
                key = "non_offer_datagrams"
            elif packet.source != master:
                key = "other_source_offers"
            elif packet.destination not in (0, SELF_ADDRESS):
                key = "other_destination_offers"
            else:
                observed = (
                    self._last_frame_started_at
                    if self._reader is not None
                    else monotonic()
                )
                if observed is None or monotonic() - observed > OFFER_WINDOW_SECONDS:
                    self.acquisition_stats["stale_offers"] += 1
                    return False
                self.acquisition_stats["accepted_offers"] += 1
                self._offer_received = observed
                return True
            self.acquisition_stats[key] += 1
            return False

        self._acquiring = True
        try:
            self.prepare_for_grant()
            self.receive_matching(
                offered,
                POST_WRITE_OFFER_SECONDS
                if self.post_write_recovery
                else BUS_OFFER_SECONDS,
            )
            if self.grant_recovery_guard is not None:
                self.grant_recovery_guard(master)
        except (OSError, VBusError) as error:
            raise VBusTransientError(
                "VBus bus acquisition failed", "acquire"
            ) from error
        finally:
            self._acquiring = False
            if self._reader is not None:
                self.acquisition_stats["received_bytes"] = (
                    self._reader_bytes - received_before
                )
            self.phase_seconds["acquire"] = monotonic() - started
        if self.grant_entry_guard is not None:
            self.grant_entry_guard()
        started = monotonic()
        try:
            changeset = self.request(master, 0x0300, acquisition=True).value
        except (OSError, VBusError) as error:
            self.phase_seconds["grant_confirmation"] = monotonic() - started
            recovery_started = monotonic()
            # The first request might have arrived but the response may be
            # lost. Do not transmit a release or any other request on assumed
            # ownership. The controller returns after inactivity; observe
            # normal traffic before the outer owner can open another grant.
            try:
                self._wait_for_master(master, CONTROLLER_INACTIVITY_SECONDS)
            except (OSError, VBusError):
                self.acquisition_uncertain = self.acquisition_dispatched_at is not None
            else:
                self.acquisition_stats["recovery_confirmation"] = (
                    self.release_confirmation
                )
                if self.acquisition_dispatched_at is not None:
                    self.acquisition_censored_interval = (
                        self.acquisition_dispatched_at,
                        monotonic(),
                    )
            finally:
                self.phase_seconds["acquisition_recovery"] = (
                    monotonic() - recovery_started
                )
                self.release_confirmation = None
            raise VBusTransientError(
                "VBus bus acquisition failed", "acquire", command=0x0300, index=0
            ) from error
        self.phase_seconds["grant_confirmation"] = monotonic() - started
        self.acquisition_stats["confirmed_grants"] = 1
        self._initial_changeset = (master, changeset)
        self._master_address = master
        self._target_address = address
        self._master_contacted_at = operation_started = monotonic()
        try:
            yield self
        except BaseException as error:
            self.phase_seconds["operation"] = monotonic() - operation_started
            try:
                self._release(master, **({"single": True} if single_release else {}))
            except (OSError, VBusError):
                error.add_note("VBus bus release also failed")
            raise
        else:
            self.phase_seconds["operation"] = monotonic() - operation_started
            self._release(master, **({"single": True} if single_release else {}))
        finally:
            self._initial_changeset = None
            self._verified_read_schema = None
            self._adjacent_read_changeset = None
            self._master_address = None
            self._target_address = None
            self._master_contacted_at = None
            self.grant_intervals.append((started, monotonic()))

    def _release(self, address, *, single=False):
        """Keep one armed release waiter across the bounded recovery windows."""
        recovering = self.post_write_recovery or (single and self.mutation_requests > 0)
        single = single or recovering
        started = monotonic()
        self.release_failed = True
        self.release_confirmation = None
        self.release_offer = None
        self.other_live_packets = 0
        self.other_release_offers = 0
        last_send = started
        try:
            with self._listen(
                lambda frame: self._master_returned(address, frame),
                transmitting=True,
            ) as wait:
                windows = (
                    (POST_WRITE_RELEASE_SECONDS,)
                    if recovering
                    else (CONTROLLER_INACTIVITY_SECONDS,)
                    if single
                    else (1.5, 1.5)
                )
                for attempt, timeout in enumerate(windows):
                    with self._reader_condition:
                        if self._wait_result is not None:
                            self.release_failed = False
                            return
                        if attempt == 0 or not (
                            self.other_live_packets or self.other_release_offers
                        ):
                            self._send_frame(
                                Datagram(address, SELF_ADDRESS, 0x0600).encode(), 2
                            )
                            self.release_attempts += 1
                            last_send = monotonic()
                    try:
                        wait(timeout)
                    except TimeoutError:
                        if single:
                            self.release_deadline_misses += 1
                            raise
                        if attempt == 1:
                            self.release_deadline_misses += 1
                            remaining = CONTROLLER_INACTIVITY_SECONDS - (
                                monotonic() - last_send
                            )
                            recovery_started = monotonic()
                            try:
                                wait(remaining)
                            finally:
                                self.phase_seconds["release_recovery"] = (
                                    monotonic() - recovery_started
                                )
                            self.release_recoveries += 1
                            self.release_failed = False
                            return
                    else:
                        self.release_failed = False
                        return
        except (OSError, VBusError) as error:
            raise VBusTransientError(
                "VBus release not confirmed", "release", command=0x0600
            ) from error
        finally:
            self.phase_seconds["release"] = monotonic() - started

    def read_parameter_observations(
        self,
        address,
        names,
        changeset,
        *,
        strict=False,
        expected=None,
        schema=None,
        packed=None,
        stable=None,
        direct=(),
        reuse_schema=False,
    ):
        """Read exact IDs or resolve names; refusal is not a bus outage.

        Caller owns the bus and bounds the batch. Transport or changeset
        failures invalidate the batch, not individual parameter capabilities.
        """
        if direct and (
            schema is None
            or expected is None
            or not set(direct).issubset(names)
            or "Schema" in direct
            or any(
                type(expected.get(name)) is not int or not 0 < expected[name] <= 65535
                for name in direct
            )
        ):
            raise VBusError("Conflicting configuration parameter layout")
        # Reuse only layout proof from this exact acquired grant, never a
        # cached Schema value, a previous grant, or an action's lookup cache.
        reused_schema = (
            direct
            and reuse_schema
            and "Schema" not in names
            and self._target_address == address
            and self._verified_read_schema == (address, changeset, schema)
        )
        indices = {}
        if not reused_schema and (schema is not None or "Schema" in names):
            self._verified_read_schema = None
        if schema is not None and not reused_schema:
            try:
                index = self.resolve(address, "Schema")
            except VBusTransientError as error:
                error.index = schema
                raise
            if index != schema:
                raise VBusError("Unrecognized controller parameter layout")
            indices["Schema"] = index
        # Guard parameters must be read before their dependent values in
        # this same grant. No additional reads for unguarded batches.
        stable = stable or {}
        if any(
            guard not in names or not set(dependents).issubset(names)
            for guard, dependents in stable.items()
        ):
            raise VBusError("Unverified read guard layout")
        for name in dict.fromkeys((*stable, *names)):
            if name in indices:
                continue
            if name in direct:
                indices[name] = expected[name]
                continue
            try:
                indices[name] = self._resolve_observation(
                    address, name, changeset, expected.get(name) if expected else None
                )
            except VBusTransientError as error:
                # The wire lookup uses a hash; retain only the safe catalogue index.
                error.index = expected.get(name) if expected is not None else None
                raise
        # The preceding group's final live check is also this group's
        # entry check only if no intervening wire request has occurred.
        # The final check below is never omitted; actions do not opt in.
        if (
            self._adjacent_read_changeset != (address, changeset)
            and self.read(address, 0) != changeset
        ):
            self._verified_read_schema = None
            raise VBusError("Controller changeset changed during discovery")
        observations = {}
        if schema is not None and not reused_schema:
            # Read the known layout anchor once before other values.
            observations["Schema"] = ParameterObservation(
                schema, self.read(address, schema), "read"
            )
        for name, index in indices.items():
            if name in observations:
                continue
            if index is None:
                observations[name] = ParameterObservation(None, None, "not_resolved")
                continue
            if expected is not None and index != expected.get(name):
                observations[name] = ParameterObservation(
                    index, None, "layout_mismatch"
                )
                continue
            try:
                value = self.read(address, index)
            except VBusReadRefused:
                if strict:
                    raise
                observations[name] = ParameterObservation(index, None, "read_refused")
            else:
                observations[name] = ParameterObservation(index, value, "read")
        # The caller supplies only exact, nonsensitive catalogue days and
        # their two allocation flags. Read extra words only for an allocated,
        # initialized day; the result is raw evidence, not a decoded schedule.
        for name, flags in (packed or {}).items():
            observed = observations.get(name)
            if (
                observed is None
                or observed.status != "read"
                or len(flags) != 2
                or not all(
                    flag in observations
                    and observations[flag].status == "read"
                    and observations[flag].value == 1
                    for flag in flags
                )
            ):
                continue
            words = [observed.value]
            for subindex in (1, 2):
                try:
                    words.append(self.read(address, observed.index, subindex=subindex))
                except VBusReadRefused:
                    # Refusal is specific to this correlated subindex, not
                    # evidence that subsequent words are inaccessible.
                    words.append(None)
            observations[name] = ParameterObservation(
                observed.index, observed.value, observed.status, tuple(words)
            )
        for guard, dependents in stable.items():
            first = observations[guard]
            unchanged = False
            if first.status == "read":
                try:
                    unchanged = self.read(address, first.index) == first.value
                except VBusReadRefused:
                    pass
            if not unchanged:
                # A changed/refused selector withdraws only the dependent
                # observations, not unrelated successful sibling reads.
                for name in dependents:
                    row = observations[name]
                    if row.status == "read":
                        observations[name] = ParameterObservation(
                            row.index, None, "read_refused"
                        )
        if self.read(address, 0) != changeset:
            self._verified_read_schema = None
            raise VBusError("Controller changeset changed during discovery")
        anchor = observations.get("Schema")
        if (
            self._target_address == address
            and anchor is not None
            and anchor.status == "read"
            and anchor.index
            == (schema if schema is not None else (expected or {}).get("Schema"))
        ):
            self._verified_read_schema = (address, changeset, anchor.index)
        return {name: observations[name] for name in names}

    def read_parameters(self, address, names, changeset):
        """Existing strict capability read, backed by the same observation path."""
        observations = self.read_parameter_observations(
            address, names, changeset, strict=True
        )
        return {
            name: (result.index, result.value)
            for name, result in observations.items()
            if result.status == "read"
        }

    def write_verified(
        self, address, index, value, changeset, *, save=False, subindex=0
    ):
        """Internal write primitive; caller must hold the bus.

        The MIT resol-vbus connection.js reference distinguishes volatile
        writes (0x0200) from writes with save (0x0400). The caller's verified
        parameter profile must determine whether save is allowed. Readback
        confirms the live value, not physical power-cycle retention.

        Only a verified semantic mapping may invoke this primitive. Do not
        retry an uncertain write: report the error and re-read separately.
        """
        self.write_ack(address, index, value, save=save, subindex=subindex)
        if self.read(address, 0) != changeset:
            raise VBusError("Controller changeset changed during write")
        if self.read(address, index, subindex=subindex) != value:
            raise VBusError("VBus write readback differs")
        self.verified_writes += 1
        return value

    def write_ack(self, address, index, value, *, save=False, subindex=0):
        """Send one authorized mutation and verify its correlated ACK only.

        The grant owner must obtain independent readback before publishing
        success. On KM2 fresh grants this follows RELEASE and reconnect.
        """
        if type(subindex) is not int or not 0 <= subindex <= 127:
            raise VBusError("Invalid VBus parameter subindex")
        ack = self.request(
            address,
            (0x0400 if save else 0x0200) | subindex,
            index,
            value,
            replies=(0x0100 | subindex,),
        )
        if ack.value != value:
            raise VBusError("VBus write acknowledgement differs")
        self.write_acknowledgements += 1

    def write_packed_verified(self, address, index, before, wanted, changeset):
        """Write a caller-verified native Blob, not a fixed weekly wire shape."""
        if (
            type(index) is not int
            or not 0 < index <= 65535
            or not isinstance(before, tuple)
            or not isinstance(wanted, tuple)
            or len(before) != len(wanted)
            or not 1 <= len(wanted) <= 128
        ):
            raise VBusError("Invalid configuration value")
        observed = {(index, n): word for n, word in enumerate(before)}
        requested = {(index, n): word for n, word in enumerate(wanted)}
        result = self.write_bulk_verified(address, observed, requested, changeset)
        return tuple(result.values())

    def write_bulk_verified(self, address, before, wanted, changeset):
        """Internal ordered bulk transport for already authorized native words.

        RPT TransferSerial and AbstractVBusConnection encode the parameter ID
        and seven-bit subindex independently; BVT start/stage status is
        nonnegative on success. A fresh capability query must advertise BVT.
        Verify the entire requested set before and after the transaction.
        BX Plus stages mutate the live buffer immediately; a transaction is
        not atomic and no rollback is established. Never retry an uncertain
        stage or commit. This is transport, not a public raw-write service.
        """
        if (
            not isinstance(before, dict)
            or not isinstance(wanted, dict)
            or not wanted
            or before.keys() != wanted.keys()
            or any(
                not isinstance(key, tuple)
                or len(key) != 2
                or type(key[0]) is not int
                or not 0 < key[0] <= 65535
                or type(key[1]) is not int
                or not 0 <= key[1] <= 127
                or type(word) is not int
                or not -(2**31) <= word < 2**31
                for words in (before, wanted)
                for key, word in words.items()
            )
        ):
            raise VBusError("Invalid configuration value")
        if self.read(address, 0) != changeset:
            raise VBusError("Controller changeset changed before write")

        def read_words():
            return {
                (index, subindex): self.read(address, index, subindex=subindex)
                for index, subindex in wanted
            }

        if read_words() != before:
            raise VBusError("VBus write readback differs")
        if before == wanted:
            return dict(wanted)
        if not self.read_capabilities(address) & 0x08:
            raise VBusError("Controller does not advertise VBus bulk transactions")

        def acknowledged(command, reply, index=0, value=0):
            response = self.request(address, command, index, value, replies=(reply,))
            if response.value < 0:
                raise VBusError("VBus bulk transaction rejected")

        acknowledged(0x1400, 0x1401, value=10)
        try:
            for (index, subindex), word in wanted.items():
                acknowledged(0x1500 | subindex, 0x1600 | subindex, index, word)
            if self.read(address, 0) != changeset:
                raise VBusError("Controller changeset changed during write")
            acknowledged(0x1402, 0x1403, value=10)
        except (OSError, VBusError) as error:
            # Previous words can already be live, even after a rejection.
            raise VBusError("VBus write outcome uncertain") from error
        if self.read(address, 0) != changeset:
            raise VBusError("Controller changeset changed during write")
        if read_words() != wanted:
            raise VBusError("VBus write readback differs")
        return dict(wanted)


def read_gateway_channels(host, password):
    """One bounded DL3 command connection; never send binary VBus traffic."""
    with socket.create_connection((host, VBUS_PORT), timeout=2) as connection:
        return VBusSession(connection).discover_channels(password)


def read_gateway_channel(host, password, channel):
    """Bounded independent DL3 observation; no binary transmit path."""
    with socket.create_connection((host, VBUS_PORT), timeout=2) as connection:
        return VBusSession(connection).observe_dl3_channel(password, channel)


@contextmanager
def open_vbus(
    host,
    password,
    *,
    continuous=True,
    test_route=None,
    post_data_crlf=False,
    on_activity=None,
):
    """Open a fresh, local VBus session independent of HTTP sensor polling."""
    try:
        connection = socket.create_connection((host, VBUS_PORT), timeout=5)
    except OSError as error:
        raise VBusTransientError("VBus gateway connection failed", "connect") from error
    with connection:
        session = VBusSession(connection)
        try:
            session.authenticate(password, post_data_crlf=post_data_crlf)
        except (OSError, VBusTransientError) as error:
            raise VBusTransientError(
                "VBus gateway handshake failed", "handshake"
            ) from error
        if test_route is not None:
            session.begin_test_trace(*test_route)
        if continuous:
            session.start_reader(on_activity)
        try:
            yield session
        finally:
            session.stop_reader()


@contextmanager
def open_passive_vbus(
    host, password, *, trace=False, test_route=None, broadcast=False, on_activity=None
):
    """Expose receive-only access to the existing decoder, never a VBus writer.

    A continuous production reader exposes the existing bounded route snapshot.
    Explicit engineering traces retain raw evidence; the legacy synchronous
    packet consumer remains available. Each socket has exactly one reader.
    """
    with open_vbus(
        host,
        password,
        continuous=trace or broadcast,
        test_route=test_route,
        on_activity=on_activity if broadcast and not trace else None,
    ) as session:
        if trace:
            yield lambda: session.wire_diagnostics(include_test=True)
        elif broadcast:
            yield session.broadcast_snapshot
        else:
            yield session.receive_packet
