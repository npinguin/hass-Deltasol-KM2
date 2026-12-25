"""Test the real VBus protocol implementation without physical equipment."""

import importlib.util
import socket
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from time import monotonic
from unittest.mock import MagicMock, Mock, patch

SOURCE = Path(__file__).resolve().parents[1] / "custom_components/deltasol/vbus.py"
SPEC = importlib.util.spec_from_file_location("deltasol_vbus_test", SOURCE)
vbus = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = vbus
SPEC.loader.exec_module(vbus)

ADDRESS = 0x7112
NAME = "Relais_Regler_R4_Handbetrieb"


def response(command, index=0, value=0, source=ADDRESS):
    return vbus.Datagram(0x20, source, command, index, value).encode()


def live_packet():
    header = bytes.fromhex("1000127110000100")
    return b"\xaa" + header + bytes([127 - (sum(header) & 127)])


class VBusTests(unittest.TestCase):
    def test_passive_reference_packet_payload(self):
        # Independent literal frame: addresses 0010/7112, command 0100,
        # four payload bytes 00 80 ff 7f with the two high bits in the septet.
        frame = bytes.fromhex("aa10001271100001015a00007f7f067b")
        self.assertEqual(
            vbus.Packet.decode(frame),
            vbus.Packet(0x0010, ADDRESS, 0x0100, bytes.fromhex("0080ff7f")),
        )
        with self.assertRaises(vbus.VBusError):
            vbus.Packet.decode(frame[:-1])
        with self.assertRaises(vbus.VBusError):
            vbus.Packet.decode(frame[:-1] + bytes([frame[-1] ^ 1]))
        with self.assertRaises(vbus.VBusError):
            vbus.Packet.decode(frame[:-1] + b"\x80")

    def test_passive_stream_resync_and_no_bus_transmission(self):
        conn = Mock()
        header = bytes.fromhex("100012711000017f")
        truncated = b"\xaa" + header + bytes([127 - (sum(header) & 127)])
        valid = live_packet()
        corrupt = valid[:-1] + bytes([valid[-1] ^ 1])
        conn.recv.side_effect = [
            b"noise" + response(0x0100, 10, 7) + corrupt + truncated + valid[:3],
            valid[3:] + valid,
            b"",
        ]
        session = vbus.VBusSession(conn)
        first, received_at = session.receive_packet()
        second, second_received_at = session.receive_packet()
        self.assertEqual(first, vbus.Packet(0x0010, ADDRESS, 0x0100, b""))
        self.assertEqual(second, first)
        self.assertEqual(second_received_at, received_at)
        self.assertIsInstance(received_at, float)
        with self.assertRaisesRegex(vbus.VBusTransientError, "connection closed"):
            session.receive_packet()
        conn.sendall.assert_not_called()

    def test_dedicated_passive_connection_uses_only_handshake(self):
        conn = MagicMock()
        conn.__enter__.return_value = conn
        conn.recv.side_effect = [
            b"+HELLO\r\n",
            b"+OK\r\n",
            b"+DATA\r\n" + live_packet(),
            b"",
        ]
        with (
            patch.object(
                vbus.socket, "create_connection", return_value=conn
            ) as connect,
            vbus.open_passive_vbus("test-gateway", "test") as receive,
        ):
            packet, received_at = receive()
            self.assertEqual(packet.source, ADDRESS)
            self.assertIsInstance(received_at, float)
        connect.assert_called_once_with(("test-gateway", vbus.VBUS_PORT), timeout=5)
        self.assertEqual(
            [call.args[0] for call in conn.sendall.call_args_list],
            [b"PASS test\r\n", b"DATA\r\n"],
        )
        # The dedicated passive caller owns the sole recv; context closes it.
        conn.shutdown.assert_not_called()
        conn.__exit__.assert_called_once()

    def test_independent_java_wire_vectors_at_every_split(self):
        # Golden inputs from resol-vbus-java PacketTest/TelegramTest.
        packet_wire = bytes.fromhex(
            "aa362335331034430d2a0004080c00671014181c00272024282c0067"
            "3034383c00274044484c00675054585c00276064686c00677074787c0027"
            "0004080c0f581014181c0f182024282c0f583034383c0f184044484c0f58"
        )
        telegram_wire = bytes.fromhex("aa7177112030251160182b040000000454")
        telegram_three = bytes.fromhex(
            "aa2211443330772e000c1824303c48000354606c7804101c70472834404c5864707f6c"
        )
        telegram31_wire = bytes.fromhex("aa7177112031251060182b040000000454")
        datagram_wire = bytes.fromhex("aa362335332034433353300332630851")
        expected = (
            vbus.Packet(0x2336, 0x3335, 0x4334, bytes(range(0, 208, 4))),
            vbus.Telegram(0x7771, 0x2011, 0x25, bytes.fromhex("6018ab04000000")),
            vbus.Telegram(0x1122, 0x3344, 0x77, bytes(range(0, 252, 12))),
            vbus.Telegram(0x7771, 0x2011, 0x25, bytes.fromhex("6018ab04000000"), 0x31),
            vbus.Datagram(0x2336, 0x3335, 0x4334, 0x5333, 0x63328330),
        )
        wire = (
            packet_wire
            + telegram_wire
            + telegram_three
            + telegram31_wire
            + datagram_wire
        )
        for split in range(len(wire) + 1):
            with self.subTest(split=split):
                conn = Mock()
                conn.recv.side_effect = [
                    chunk for chunk in (wire[:split], wire[split:]) if chunk
                ]
                session = vbus.VBusSession(conn)
                self.assertEqual(
                    tuple(session._next_live_frame(float("inf")) for _ in expected),
                    expected,
                )
                self.assertFalse(session.buffer)
        self.assertEqual(
            tuple(frame.encode() for frame in expected),
            (
                packet_wire,
                telegram_wire,
                telegram_three,
                telegram31_wire,
                datagram_wire,
            ),
        )

    def test_packet_and_telegram_encoder_reject_invalid_wire_data(self):
        for frame in (
            vbus.Packet(ADDRESS, 0x20, 0x0100, b"\x00"),
            vbus.Packet(ADDRESS, 0x20, 0x0100, bytes(512)),
            vbus.Packet(0x7180, 0x20, 0x0100, b""),
            vbus.Telegram(ADDRESS, 0x20, 0x25, b""),
            vbus.Telegram(ADDRESS, 0x20, 0x80, b""),
            vbus.Telegram(ADDRESS, 0x20, 0x04, b"", 0x32),
        ):
            with self.subTest(frame=frame), self.assertRaises(vbus.VBusError):
                frame.encode()

    def test_telegram_does_not_confirm_release_or_active_reply(self):
        for telegram in (
            bytes.fromhex("aa7177112030251160182b040000000454"),
            bytes.fromhex("aa7177112031251060182b040000000454"),
        ):
            with self.subTest(protocol=telegram[5]):
                conn = Mock()
                conn.recv.side_effect = [telegram + response(0x0100, 10, 7)]
                session = vbus.VBusSession(conn)
                self.assertEqual(session.read(ADDRESS, 10), 7)
                conn.recv.side_effect = [telegram, TimeoutError()]
                with self.assertRaises(TimeoutError):
                    session._wait_for_master(0x2011, 1)
                self.assertIsNone(session.release_confirmation)

    def test_independent_sockets_observe_ten_consecutive_control_cycles(self):
        # Real local sockets, independent scripted peer, no gateway claims.
        # Field-pattern order: SET, ordinary GET, SET Auto, ordinary GET.
        # Each grant requires a distinct offer; a release offer is not reused.
        passive, passive_peer = socket.socketpair()
        active, active_peer = socket.socketpair()
        changeset = 12345
        index = 1321
        workload = ((True, 4), (False, 4), (True, 2), (False, 2)) * 10

        def read_exact(connection, count):
            result = bytearray()
            while len(result) < count:
                chunk = connection.recv(count - len(result))
                if not chunk:
                    raise EOFError("Peer disconnected")
                result.extend(chunk)
            return bytes(result)

        def handshake(connection):
            connection.settimeout(3)
            connection.sendall(b"+HELLO\r\n")
            self.assertEqual(read_exact(connection, 11), b"PASS test\r\n")
            connection.sendall(b"+OK\r\n")
            self.assertEqual(read_exact(connection, 6), b"DATA\r\n")
            connection.sendall(b"+DATA\r\n")

        def command(expected):
            wire = read_exact(active_peer, 16)
            self.assertEqual(vbus.Datagram.decode(wire), expected)

        def peer():
            handshake(passive_peer)
            handshake(active_peer)
            for write, value in workload:
                passive_peer.sendall(live_packet())
                active_peer.sendall(response(0x0500))
                command(vbus.Datagram(ADDRESS, 0x20, 0x0300))
                active_peer.sendall(response(0x0100, 0, changeset))
                if write:
                    command(vbus.Datagram(ADDRESS, 0x20, 0x0200, index, value))
                    ack = response(0x0100, index, value)
                    passive_peer.sendall(ack)
                    active_peer.sendall(ack)
                    command(vbus.Datagram(ADDRESS, 0x20, 0x0300))
                    active_peer.sendall(response(0x0100, 0, changeset))
                command(vbus.Datagram(ADDRESS, 0x20, 0x0300, index))
                active_peer.sendall(response(0x0100, index, value))
                command(vbus.Datagram(ADDRESS, 0x20, 0x0600))
                active_peer.sendall(response(0x0500) if write else live_packet())
            passive_peer.sendall(live_packet())
            # After all forty grants the passive owner must have sent
            # no bytes after the handshake, even when active replies arrived.
            self.assertEqual(passive_peer.recv(1), b"")

        with (
            passive_peer,
            active_peer,
            ThreadPoolExecutor(max_workers=1) as executor,
        ):
            result = executor.submit(peer)
            with (
                patch.object(
                    vbus.socket, "create_connection", side_effect=[passive, active]
                ),
                vbus.open_passive_vbus("test-gateway", "test") as receive,
                vbus.open_vbus("test-gateway", "test") as session,
            ):
                for write, value in workload:
                    packet, _ = receive()
                    self.assertEqual(packet.source, ADDRESS)
                    session.reset_operation_metrics()
                    with session.bus(ADDRESS):
                        if write:
                            actual = session.write_verified(
                                ADDRESS, index, value, changeset
                            )
                        else:
                            actual = session.read(ADDRESS, index)
                        self.assertEqual(actual, value)
                    self.assertEqual(session.mutation_requests, int(write))
                    self.assertEqual(session.release_attempts, 1)
                    self.assertEqual(
                        session.release_confirmation,
                        "controller_offer" if write else "controller_live_packet",
                    )
                # Consume the final copied reply and subsequent broadcast.
                self.assertEqual(receive()[0].source, ADDRESS)
            result.result(timeout=5)

    def test_fresh_socket_set_release_get_release_wire_order(self):
        workload = ((True, 4), (False, 4), (True, 2), (False, 2))
        sockets = [socket.socketpair() for _ in workload]

        def read_exact(connection, count):
            result = bytearray()
            while len(result) < count:
                chunk = connection.recv(count - len(result))
                if not chunk:
                    raise EOFError("Peer disconnected")
                result.extend(chunk)
            return bytes(result)

        def peer():
            observed = 2
            for (write, value), (_, connection) in zip(workload, sockets, strict=True):
                connection.settimeout(3)
                connection.sendall(b"+HELLO\r\n")
                self.assertEqual(read_exact(connection, 11), b"PASS test\r\n")
                connection.sendall(b"+OK\r\n")
                self.assertEqual(read_exact(connection, 6), b"DATA\r\n")
                connection.sendall(b"+DATA\r\n")
                self.assertEqual(read_exact(connection, 2), b"\r\n")
                connection.sendall(response(0x0500))
                self.assertEqual(
                    vbus.Datagram.decode(read_exact(connection, 16)),
                    vbus.Datagram(ADDRESS, 0x20, 0x0300),
                )
                connection.sendall(response(0x0100, 0, 12345))
                frame = vbus.Datagram.decode(read_exact(connection, 16))
                if write:
                    self.assertEqual(
                        frame, vbus.Datagram(ADDRESS, 0x20, 0x0200, 1321, value)
                    )
                    observed = value
                else:
                    self.assertEqual(frame, vbus.Datagram(ADDRESS, 0x20, 0x0300, 1321))
                    self.assertEqual(observed, value)
                connection.sendall(response(0x0100, 1321, observed))
                # Reject any hidden GET after SET, or additional mutation.
                self.assertEqual(
                    vbus.Datagram.decode(read_exact(connection, 16)),
                    vbus.Datagram(ADDRESS, 0x20, 0x0600),
                )
                connection.sendall(live_packet())
                self.assertEqual(connection.recv(1), b"")

        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                result = executor.submit(peer)
                with patch.object(
                    vbus.socket,
                    "create_connection",
                    side_effect=[active for active, _ in sockets],
                ):
                    for write, value in workload:
                        with vbus.open_vbus(
                            "test-gateway", "test", post_data_crlf=True
                        ) as session:
                            session.single_release = True
                            with session.bus(ADDRESS):
                                if write:
                                    session.write_ack(ADDRESS, 1321, value)
                                else:
                                    self.assertEqual(session.read(ADDRESS, 1321), value)
                            self.assertEqual(session.mutation_requests, int(write))
                            self.assertEqual(session.release_attempts, 1)
                            self.assertEqual(
                                session.release_confirmation, "controller_live_packet"
                            )
                result.result(timeout=5)
        finally:
            for active, connection in sockets:
                active.close()
                connection.close()

    def test_retained_socket_set_release_get_release_wire_order(self):
        workload = ((True, 4), (False, 4), (True, 2), (False, 2))
        active, connection = socket.socketpair()

        def read_exact(count):
            result = bytearray()
            while len(result) < count:
                chunk = connection.recv(count - len(result))
                if not chunk:
                    raise EOFError("Peer disconnected")
                result.extend(chunk)
            return bytes(result)

        def peer():
            observed = 2
            connection.settimeout(3)
            connection.sendall(b"+HELLO\r\n")
            self.assertEqual(read_exact(11), b"PASS test\r\n")
            connection.sendall(b"+OK\r\n")
            self.assertEqual(read_exact(6), b"DATA\r\n")
            connection.sendall(b"+DATA\r\n")
            self.assertEqual(read_exact(2), b"\r\n")
            for write, value in workload:
                connection.sendall(response(0x0500))
                self.assertEqual(
                    vbus.Datagram.decode(read_exact(16)),
                    vbus.Datagram(ADDRESS, 0x20, 0x0300),
                )
                connection.sendall(response(0x0100, 0, 12345))
                frame = vbus.Datagram.decode(read_exact(16))
                if write:
                    self.assertEqual(
                        frame, vbus.Datagram(ADDRESS, 0x20, 0x0200, 1321, value)
                    )
                    observed = value
                else:
                    self.assertEqual(frame, vbus.Datagram(ADDRESS, 0x20, 0x0300, 1321))
                    self.assertEqual(observed, value)
                connection.sendall(response(0x0100, 1321, observed))
                self.assertEqual(
                    vbus.Datagram.decode(read_exact(16)),
                    vbus.Datagram(ADDRESS, 0x20, 0x0600),
                )
                connection.sendall(live_packet())
            self.assertEqual(connection.recv(1), b"")

        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                result = executor.submit(peer)
                with patch.object(
                    vbus.socket, "create_connection", return_value=active
                ) as connect:
                    with vbus.open_vbus(
                        "test-gateway", "test", post_data_crlf=True
                    ) as session:
                        session.single_release = True
                        for write, value in workload:
                            session.reset_operation_metrics()
                            with session.bus(ADDRESS):
                                if write:
                                    session.write_ack(ADDRESS, 1321, value)
                                else:
                                    self.assertEqual(session.read(ADDRESS, 1321), value)
                            self.assertEqual(session.mutation_requests, int(write))
                            self.assertEqual(session.release_attempts, 1)
                            self.assertEqual(
                                session.release_confirmation, "controller_live_packet"
                            )
                    connect.assert_called_once()
                result.result(timeout=5)
        finally:
            active.close()
            connection.close()

    def test_active_reader_preserves_fresh_idle_offer_and_rejects_old_reply(self):
        active, peer = socket.socketpair()
        session = vbus.VBusSession(active)
        with active, peer:
            session.start_reader()
            try:
                # The old response and first half of a second response are
                # already in ingress before the request boundary.
                reply = response(0x0100, 10, 7)
                peer.sendall(reply + reply[:8])
                deadline = monotonic() + 2
                with session._reader_condition:
                    self.assertTrue(
                        session._reader_condition.wait_for(
                            lambda: session._sequence == 1, timeout=2
                        )
                    )
                self.assertLess(monotonic(), deadline)

                def respond():
                    peer.settimeout(2)
                    self.assertEqual(
                        vbus.Datagram.decode(peer.recv(16)),
                        vbus.Datagram(ADDRESS, 0x20, 0x0300, 10),
                    )
                    peer.sendall(reply[8:] + response(0x0100, 10, 42))

                with ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(respond)
                    self.assertEqual(session.read(ADDRESS, 10), 42)
                    future.result(timeout=3)
                # Idle offers remain observable; checking the socket does not
                # consume or relabel them.
                peer.sendall(response(0x0500))
                with session._reader_condition:
                    self.assertTrue(
                        session._reader_condition.wait_for(
                            lambda: session._sequence == 4, timeout=2
                        )
                    )
                session.prepare_for_grant()
                self.assertEqual(
                    session.receive_matching(lambda p: p.command == 0x0500, 1),
                    vbus.Datagram(0x20, ADDRESS, 0x0500),
                )
            finally:
                session.stop_reader()
            self.assertFalse(session._reader.is_alive())

    def test_armed_response_survives_unrelated_frame_flood(self):
        active, peer = socket.socketpair()
        session = vbus.VBusSession(active)
        with active, peer:
            session.start_reader()
            try:

                def respond():
                    peer.settimeout(2)
                    self.assertEqual(
                        vbus.Datagram.decode(peer.recv(16)),
                        vbus.Datagram(ADDRESS, 0x20, 0x0300, 10),
                    )
                    peer.sendall(response(0x0100, 10, 42) + live_packet() * 600)

                with ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(respond)
                    self.assertEqual(session.read(ADDRESS, 10), 42)
                    future.result(timeout=3)
                with session._reader_condition:
                    self.assertTrue(
                        session._reader_condition.wait_for(
                            lambda: session._sequence == 601, timeout=2
                        )
                    )
                self.assertEqual(session.broadcast_snapshot()[0], 600)
                trace = session.wire_diagnostics()
                self.assertEqual(trace["rx_sequence"], 601)
                self.assertLessEqual(len(trace["frames"]), vbus.MAX_WIRE_TRACE)
                self.assertTrue(all("value" not in row for row in trace["frames"]))
                self.assertIsNone(session._wait_filter)
            finally:
                session.stop_reader()

    def test_stale_idle_offer_is_counted_before_fresh_grant(self):
        active, peer = socket.socketpair()
        session = vbus.VBusSession(active)
        with active, peer:
            session.start_reader()
            try:
                peer.sendall(response(0x0500))
                with session._reader_condition:
                    self.assertTrue(
                        session._reader_condition.wait_for(
                            lambda: session._sequence == 1, timeout=2
                        )
                    )
                    frame, _, received = session._pending_offer
                    session._pending_offer = (
                        frame,
                        monotonic() - vbus.OFFER_WINDOW_SECONDS - 1,
                        received,
                    )

                def respond():
                    peer.settimeout(2)
                    with session._reader_condition:
                        self.assertTrue(
                            session._reader_condition.wait_for(
                                lambda: session._wait_filter is not None, timeout=2
                            )
                        )
                    peer.sendall(response(0x0500))
                    self.assertEqual(
                        vbus.Datagram.decode(peer.recv(16)),
                        vbus.Datagram(ADDRESS, 0x20, 0x0300),
                    )
                    peer.sendall(response(0x0100, 0, 123))
                    self.assertEqual(
                        vbus.Datagram.decode(peer.recv(16)),
                        vbus.Datagram(ADDRESS, 0x20, 0x0600),
                    )
                    peer.sendall(live_packet())

                with ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(respond)
                    with session.bus(ADDRESS):
                        self.assertEqual(session.read(ADDRESS, 0), 123)
                    future.result(timeout=3)
                self.assertEqual(session.acquisition_stats["stale_offers"], 1)
                self.assertEqual(session.acquisition_stats["accepted_offers"], 1)
            finally:
                session.stop_reader()

    def test_reader_activity_signals_snapshot_and_stream_loss_without_writes(self):
        active, peer = socket.socketpair()
        session = vbus.VBusSession(active)
        signal = Event()
        snapshots = []

        def observe():
            # A consumer can obtain evidence from the existing snapshot API.
            snapshots.append(session.broadcast_snapshot())
            signal.set()

        with active, peer:
            session.start_reader(observe)
            try:
                packet = vbus.Packet(0x10, ADDRESS, 0x100, b"\x01\x02\x03\x04")
                peer.sendall(packet.encode())
                self.assertTrue(signal.wait(2))
                self.assertEqual(snapshots[-1][2][0][0], packet)
                signal.clear()
                peer.shutdown(socket.SHUT_WR)
                self.assertTrue(signal.wait(2))
                self.assertIsNone(snapshots[-1])
                self.assertEqual(session.mutation_requests, 0)
                peer.settimeout(0.1)
                with self.assertRaises(TimeoutError):
                    peer.recv(1)
            finally:
                session.stop_reader()

    def test_shared_reader_broadcast_snapshot_survives_active_consumption(self):
        active, peer = socket.socketpair()
        session = vbus.VBusSession(active)
        with active, peer:
            session.start_reader()
            try:
                first = vbus.Packet(0x10, ADDRESS, 0x100, b"\x01\x02\x03\x04")
                second = vbus.Packet(0x10, ADDRESS, 0x100, b"\x05\x06\x07\x08")
                peer.sendall(first.encode() + response(0x0500) + second.encode())
                with session._reader_condition:
                    self.assertTrue(
                        session._reader_condition.wait_for(
                            lambda: session._sequence == 3, timeout=2
                        )
                    )
                self.assertEqual(
                    session.receive_matching(lambda p: p.command == 0x0500, 1),
                    vbus.Datagram(0x20, ADDRESS, 0x0500),
                )
                count, evictions, rows = session.broadcast_snapshot()
                self.assertEqual((count, evictions), (2, 0))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0][0], second)
                self.assertEqual(rows[0][2], 3)
                # Same socket, valid non-packet protocol evidence is independent
                # of the active waiter and never enters the packet value map.
                telegram = vbus.Telegram(0x10, ADDRESS, 0x20, b"\x00" * 7)
                telegram31 = vbus.Telegram(0x10, ADDRESS, 0x20, b"\x00" * 7, 0x31)
                peer.sendall(telegram.encode() + telegram31.encode())
                with session._reader_condition:
                    self.assertTrue(
                        session._reader_condition.wait_for(
                            lambda: session._sequence == 5, timeout=2
                        )
                    )
                evidence = session.broadcast_snapshot(include_routes=True)
                self.assertEqual(evidence[:3], (count, evictions, rows))
                self.assertEqual(
                    {route[:4] for route in evidence[3]},
                    {
                        (ADDRESS, 0x20, 0x20, 0x0500),
                        (ADDRESS, 0x10, 0x30, 0x20),
                        (ADDRESS, 0x10, 0x31, 0x20),
                    },
                )
                self.assertTrue(all(route[4] is not None for route in evidence[3]))
                session.reset_operation_metrics()
                self.assertEqual(session.broadcast_snapshot()[2], rows)
                self.assertEqual(session.mutation_requests, 0)
                peer.settimeout(0.1)
                with self.assertRaises(TimeoutError):
                    peer.recv(1)
            finally:
                session.stop_reader()
            self.assertIsNone(session.broadcast_snapshot())

    def test_real_socket_delayed_retry_cannot_complete_later_write(self):
        active, peer = socket.socketpair()
        session = vbus.VBusSession(active)

        def receive_command():
            data = bytearray()
            while len(data) < 16:
                chunk = peer.recv(16 - len(data))
                if not chunk:
                    raise EOFError("Peer disconnected")
                data.extend(chunk)
            return vbus.Datagram.decode(bytes(data))

        def respond():
            peer.settimeout(3)
            expected = vbus.Datagram(ADDRESS, 0x20, 0x0300, 10)
            self.assertEqual(receive_command(), expected)
            self.assertEqual(receive_command(), expected)
            peer.sendall(response(0x0100, 10, 7))
            # The previous attempt's response arrives after the first result.
            # It must never become an acknowledgement of a subsequent write.
            peer.sendall(response(0x0100, 10, 4))
            peer.settimeout(0.25)
            with self.assertRaises(TimeoutError):
                peer.recv(1)

        with active, peer, ThreadPoolExecutor(max_workers=1) as executor:
            session.start_reader()
            try:
                future = executor.submit(respond)
                self.assertEqual(session.read(ADDRESS, 10), 7)
                with self.assertRaises(vbus.VBusTransientError):
                    session.write_verified(ADDRESS, 10, 4, 12345)
                self.assertEqual(session.mutation_requests, 0)
                with self.assertRaises(vbus.VBusTransientError):
                    session.prepare_for_grant()
                future.result(timeout=3)
            finally:
                session.stop_reader()

    def test_optional_capability_probe_is_single_and_does_not_authorize_mutation(self):
        conn = Mock()
        session = vbus.VBusSession(conn)
        with self.assertRaises(vbus.VBusError):
            session.read_capabilities(ADDRESS, optional=True)
        conn.sendall.assert_not_called()
        session._master_address = session._target_address = ADDRESS
        conn.recv.side_effect = [response(0x1301, value=0xAE), TimeoutError()]
        self.assertEqual(session.read_capabilities(ADDRESS, optional=True), 0xAE)
        self.assertIsNone(session.read_capabilities(ADDRESS, optional=True))
        self.assertEqual(
            [
                vbus.Datagram.decode(call.args[0]).command
                for call in conn.sendall.call_args_list
            ],
            [0x1300, 0x1300],
        )
        self.assertEqual(session.mutation_requests, 0)
        # A late capability reply cannot satisfy the writer's mandatory query.
        with self.assertRaises(vbus.VBusTransientError):
            session.read_capabilities(ADDRESS)
        with self.assertRaises(vbus.VBusTransientError):
            session.prepare_for_grant()
        self.assertEqual(conn.sendall.call_count, 2)

    def test_read_only_mapping_reuse_does_not_cache_values_or_cross_grants(self):
        session = vbus.VBusSession(Mock())
        session.resolve = Mock(return_value=10)
        session.read = Mock(side_effect=lambda address, index: 123 if index == 0 else 7)
        names = {"Value": 10}

        def observe():
            return session.read_parameter_observations(
                ADDRESS, names, 123, expected=names
            )["Value"]

        with session.read_only_lookup_cache():
            self.assertEqual(observe().value, 7)
            session.read.side_effect = lambda address, index: 123 if index == 0 else 8
            self.assertEqual(observe().value, 8)
            self.assertEqual(session.resolve.call_count, 1)
        with session.read_only_lookup_cache():
            self.assertEqual(observe().value, 8)
            self.assertEqual(session.resolve.call_count, 2)
        self.assertEqual(observe().value, 8)
        self.assertEqual(session.resolve.call_count, 3)

    def test_volatile_action_reuses_mapping_but_reads_value_and_changeset_again(self):
        session = vbus.VBusSession(Mock())
        session.resolve = Mock(return_value=10)
        value, changeset = 7, 123
        session.read = Mock(
            side_effect=lambda _, index: changeset if index == 0 else value
        )
        verified = {}
        names = {"Value": 10}

        def observe():
            return session.read_parameter_observations(
                ADDRESS, names, 123, expected=names
            )["Value"]

        with session.read_only_lookup_cache(verified):
            self.assertEqual(observe().value, 7)
        value = 8
        with session.read_only_lookup_cache(verified):
            self.assertEqual(observe().value, 8)
            self.assertEqual(session.resolve.call_count, 1)
            changeset = 124
            with self.assertRaises(vbus.VBusError):
                observe()
        changeset = 123
        with session.read_only_lookup_cache():
            self.assertEqual(observe().value, 8)
        self.assertEqual(session.resolve.call_count, 2)

    def test_read_only_lookup_reuse_reduces_wire_exchanges(self):
        connection = Mock()
        connection.recv.return_value = b"".join(
            (
                response(0x0100, 10, vbus.parameter_hash("Value")),
                response(0x0100, 0, 123),
                response(0x0100, 10, 7),
                response(0x0100, 0, 123),
                response(0x0100, 0, 123),
                response(0x0100, 10, 8),
                response(0x0100, 0, 123),
            )
        )
        session = vbus.VBusSession(connection)
        names = {"Value": 10}
        with session.read_only_lookup_cache():
            for value in (7, 8):
                observed = session.read_parameter_observations(
                    ADDRESS, names, 123, expected=names
                )
                self.assertEqual(observed["Value"].value, value)
        self.assertEqual(connection.sendall.call_count, 7)
        self.assertEqual(session.lookup_requests, 1)
        self.assertEqual(session.read_requests, 6)
        self.assertEqual(session.lookup_cache_hits, 1)
        session.reset_operation_metrics()
        self.assertEqual(session.lookup_requests, 0)
        self.assertEqual(session.read_requests, 0)
        self.assertEqual(session.lookup_cache_hits, 0)

    def test_read_only_adjacent_checks_preserve_live_values_and_final_guard(self):
        conn = Mock()
        conn.recv.side_effect = [
            response(0x0500),
            response(0x0100, 0, 123),
            response(0x1101, 10, vbus.parameter_hash("Value")),
            response(0x0100, 0, 123),
            response(0x0100, 10, 7),
            response(0x0100, 0, 123),
            response(0x0100, 10, 8),
            response(0x0100, 0, 123),
            response(0x1101, 11, vbus.parameter_hash("Other")),
            response(0x0100, 0, 123),
            response(0x0100, 11, 9),
            response(0x0100, 0, 124),
            live_packet(),
        ]
        session = vbus.VBusSession(conn)
        names = {"Value": 10}
        with (
            session.bus(ADDRESS),
            session.read_only_lookup_cache(coalesce_checks=True),
        ):
            for value in (7, 8):
                observed = session.read_parameter_observations(
                    ADDRESS, names, 123, expected=names
                )
                self.assertEqual(observed["Value"].value, value)
            # A different lookup breaks adjacency; a changed final anchor
            # must reject even a positively read value.
            with self.assertRaisesRegex(vbus.VBusError, "changeset changed"):
                session.read_parameter_observations(
                    ADDRESS, {"Other": 11}, 123, expected={"Other": 11}
                )
        sent = [
            vbus.Datagram.decode(call.args[0]) for call in conn.sendall.call_args_list
        ]
        self.assertEqual(
            [packet.index for packet in sent if packet.command == 0x0300],
            [0, 0, 10, 0, 10, 0, 0, 11, 0],
        )
        self.assertIsNone(session._adjacent_read_changeset)
        self.assertFalse(session._coalesce_read_checks)
        self.assertEqual(session.mutation_requests, 0)

    def test_verified_direct_index_reads_keep_live_schema_and_fallback(self):
        connection = Mock()
        connection.recv.return_value = b"".join(
            (
                response(0x1101, 86, vbus.parameter_hash("Schema")),
                response(0x1101, 11, vbus.parameter_hash("Unknown")),
                response(0x0100, 0, 123),
                response(0x0100, 86, 1),
                response(0x0100, 10, 7),
                response(0x4300, 11),
                response(0x0100, 0, 123),
            )
        )
        session = vbus.VBusSession(connection)
        names = {"Known": 10, "Unknown": 11}
        result = session.read_parameter_observations(
            ADDRESS, names, 123, expected=names, schema=86, direct={"Known"}
        )
        self.assertEqual(result["Known"], vbus.ParameterObservation(10, 7, "read"))
        self.assertEqual(result["Unknown"].status, "read_refused")
        self.assertEqual(session.lookup_requests, 2)
        self.assertEqual(session.read_requests, 5)
        sent = [
            vbus.Datagram.decode(c.args[0]) for c in connection.sendall.call_args_list
        ]
        self.assertEqual(
            [packet.command for packet in sent], [0x1100, 0x1100] + [0x0300] * 5
        )
        self.assertEqual([packet.index for packet in sent[2:]], [0, 86, 10, 11, 0])
        legacy = Mock()
        legacy.recv.return_value = b"".join(
            (
                response(0x1101, 86, vbus.parameter_hash("Schema")),
                response(0x1101, 10, vbus.parameter_hash("Known")),
                response(0x1101, 11, vbus.parameter_hash("Unknown")),
                response(0x0100, 0, 123),
                response(0x0100, 86, 1),
                response(0x0100, 10, 7),
                response(0x4300, 11),
                response(0x0100, 0, 123),
            )
        )
        old = vbus.VBusSession(legacy)
        self.assertEqual(
            result,
            old.read_parameter_observations(
                ADDRESS, names, 123, expected=names, schema=86
            ),
        )
        self.assertEqual(old.lookup_requests, 3)
        self.assertEqual(old.read_requests, session.read_requests)
        self.assertEqual(legacy.sendall.call_count - connection.sendall.call_count, 1)

    def test_direct_schema_proof_is_reused_only_inside_the_acquired_grant(self):
        conn = Mock()
        # First grant: normal legacy layout anchor, then two live direct reads.
        # Second grant: repeat the anchor before any direct value.
        conn.recv.side_effect = [
            response(0x0500),
            response(0x0100, 0, 123),
            response(0x1101, 86, vbus.parameter_hash("Schema")),
            response(0x0100, 0, 123),
            response(0x0100, 86, 1),
            response(0x0100, 0, 123),
            response(0x0100, 0, 123),
            response(0x0100, 10, 7),
            response(0x0100, 0, 123),
            response(0x0100, 0, 123),
            response(0x0100, 10, 8),
            response(0x0100, 0, 123),
            live_packet(),
            response(0x0500),
            response(0x0100, 0, 123),
            response(0x1101, 86, vbus.parameter_hash("Schema")),
            response(0x0100, 0, 123),
            response(0x0100, 86, 1),
            response(0x0100, 10, 9),
            response(0x0100, 0, 123),
            live_packet(),
        ]
        session = vbus.VBusSession(conn)
        names = {"Known": 10}

        def direct():
            return session.read_parameter_observations(
                ADDRESS,
                names,
                123,
                expected=names,
                schema=86,
                direct={"Known"},
                reuse_schema=True,
            )["Known"]

        with session.bus(ADDRESS):
            session.read_parameter_observations(
                ADDRESS, {"Schema": 86}, 123, expected={"Schema": 86}, strict=True
            )
            self.assertEqual(direct().value, 7)
            self.assertEqual(direct().value, 8)
            self.assertEqual(session.lookup_requests, 1)
        self.assertIsNone(session._verified_read_schema)
        with session.bus(ADDRESS):
            self.assertEqual(direct().value, 9)
        self.assertEqual(session.lookup_requests, 2)
        self.assertEqual(session.mutation_requests, 0)
        self.assertIsNone(session._verified_read_schema)

    def test_direct_reads_stop_on_invalid_layout_or_changeset(self):
        names = {"Known": 10}
        for schema_index, changeset, refusal in (
            (85, 123, False),
            (86, 124, False),
            (86, 123, True),
        ):
            with self.subTest(
                schema=schema_index, changeset=changeset, refusal=refusal
            ):
                session = vbus.VBusSession(Mock())
                session.resolve = Mock(return_value=schema_index)

                def read(address, index, *, refusal=refusal, changeset=changeset):
                    if index == 86 and refusal:
                        raise vbus.VBusReadRefused("Controller refused parameter read")
                    return changeset if index == 0 else 1

                session.read = Mock(side_effect=read)
                with self.assertRaises(vbus.VBusError):
                    session.read_parameter_observations(
                        ADDRESS, names, 123, expected=names, schema=86, direct={"Known"}
                    )
                self.assertNotIn(
                    10, [call.args[1] for call in session.read.call_args_list]
                )
        session = vbus.VBusSession(Mock())
        session.resolve = Mock()
        with self.assertRaises(vbus.VBusError):
            session.read_parameter_observations(
                ADDRESS, names, 123, expected=names, direct={"Known"}
            )
        session.resolve.assert_not_called()

    def test_read_only_mapping_cache_rejects_unverified_index(self):
        session = vbus.VBusSession(Mock())
        session.resolve = Mock(side_effect=[11, 10, 12])
        session.read = Mock(side_effect=lambda address, index: 123 if index == 0 else 7)
        names = {"Value": 10}

        def observe(changeset=123):
            return session.read_parameter_observations(
                ADDRESS, names, changeset, expected=names
            )["Value"]

        with session.read_only_lookup_cache():
            self.assertEqual(observe().status, "layout_mismatch")
            self.assertEqual(observe().value, 7)
            session.read.side_effect = lambda address, index: 124 if index == 0 else 7
            self.assertEqual(observe(124).status, "layout_mismatch")
        self.assertEqual(session.resolve.call_count, 3)

    def test_reference_datagram(self):
        packet = vbus.Datagram(0x2336, 0x3335, 0x4334, 0x5333, 0x63328330)
        raw = bytes.fromhex("aa362335332034433353300332630851")
        self.assertEqual(packet.encode(), raw)
        self.assertEqual(vbus.Datagram.decode(raw), packet)

    def test_read_subindex_correlates_word_and_refusal(self):
        conn = Mock()
        conn.recv.return_value = (
            response(0x0100, 18419, 17)
            + response(0x0101, 18420, 18)
            + response(0x0101, 18419, -1)
            + response(0x4302, 18419)
        )
        session = vbus.VBusSession(conn)
        self.assertEqual(session.read(ADDRESS, 18419, subindex=1), -1)
        with self.assertRaises(vbus.VBusReadRefused):
            session.read(ADDRESS, 18419, subindex=2)
        for invalid in (-1, 128, True, 1.5):
            with self.assertRaises(vbus.VBusError):
                session.read(ADDRESS, 18419, subindex=invalid)
        sent = [vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list]
        self.assertEqual([p.command for p in sent], [0x0301, 0x0302])
        self.assertEqual([p.index for p in sent], [18419, 18419])

    def test_packed_words_require_live_allocation_and_keep_refusal(self):
        names = {"Day": 10, "Allocated": 11, "Initialized": 12}
        for allocated, first_refused in ((0, False), (1, False), (1, True)):
            conn = Mock()
            conn.recv.return_value = b"".join(
                (
                    *(
                        response(0x0100, i, vbus.parameter_hash(n))
                        for n, i in names.items()
                    ),
                    response(0x0100, 0, 123),
                    response(0x0100, 10, 1),
                    response(0x0100, 11, allocated),
                    response(0x0100, 12, 1),
                    *(
                        (
                            (response(0x4301, 10), response(0x0102, 10, 0))
                            if first_refused
                            else (response(0x0101, 10, -1), response(0x4302, 10))
                        )
                        if allocated
                        else ()
                    ),
                    response(0x0100, 0, 123),
                )
            )
            result = vbus.VBusSession(conn).read_parameter_observations(
                ADDRESS,
                names,
                123,
                expected=names,
                packed={"Day": {"Allocated": 11, "Initialized": 12}},
            )
            expected_words = (1, None, 0) if first_refused else (1, -1, None)
            self.assertEqual(
                result["Day"].packed_words, expected_words if allocated else ()
            )
            sent = [
                vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list
            ]
            self.assertEqual(
                [p.command for p in sent if p.command in (0x0301, 0x0302)],
                [0x0301, 0x0302] if allocated else [],
            )

    def test_bulk_packed_transaction_correlates_and_verifies_all_words(self):
        index = 18419
        changeset = 0x2734DABC
        before = (-1, -1, -1)
        wanted = (0x50482820, -1, -1)
        conn = Mock()
        conn.recv.return_value = b"".join(
            (
                response(0x0100, 0, changeset),
                *(response(0x0100 | n, index, word) for n, word in enumerate(before)),
                response(0x1301, value=8, source=0x7111),
                response(0x1301, index=7, value=0x18),
                response(0x1401),
                response(0x1601, index),  # unrelated staged reply
                response(0x1600, index + 1),
                response(0x1600, index),
                response(0x1601, index),
                response(0x1602, index),
                response(0x0100, 0, changeset),
                response(0x1403),
                response(0x0100, 0, changeset),
                *(response(0x0100 | n, index, word) for n, word in enumerate(wanted)),
            )
        )
        session = vbus.VBusSession(conn)
        self.assertEqual(
            session.write_packed_verified(ADDRESS, index, before, wanted, changeset),
            wanted,
        )
        sent = [vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list]
        self.assertEqual(
            [p.command for p in sent],
            [
                0x0300,
                0x0300,
                0x0301,
                0x0302,
                0x1300,
                0x1400,
                0x1500,
                0x1501,
                0x1502,
                0x0300,
                0x1402,
                0x0300,
                0x0300,
                0x0301,
                0x0302,
            ],
        )
        self.assertEqual([p.value for p in sent[6:9]], list(wanted))
        self.assertEqual(sent[5].value, 10)
        self.assertEqual(sent[10].value, 10)

    def test_bulk_variable_words_and_multiple_native_ids(self):
        changeset = 123
        keys = ((18419, 0), (18419, 1), (18419, 2), (18419, 3), (18420, 127))
        before = dict.fromkeys(keys, -1)
        wanted = dict(zip(keys, (11, 22, 33, 44, 55), strict=True))
        conn = Mock()
        conn.recv.return_value = b"".join(
            (
                response(0x0100, 0, changeset),
                *(
                    response(0x0100 | sub, index, value)
                    for (index, sub), value in before.items()
                ),
                response(0x1301, value=8),
                response(0x1401, value=1),
                *(response(0x1600 | sub, index, 2) for index, sub in wanted),
                response(0x0100, 0, changeset),
                response(0x1403, value=3),
                response(0x0100, 0, changeset),
                *(
                    response(0x0100 | sub, index, value)
                    for (index, sub), value in wanted.items()
                ),
            )
        )
        self.assertEqual(
            vbus.VBusSession(conn).write_bulk_verified(
                ADDRESS, before, wanted, changeset
            ),
            wanted,
        )
        sent = [vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list]
        self.assertEqual(
            [
                (p.index, p.command & 127, p.value)
                for p in sent
                if p.command & 0xFF80 == 0x1500
            ],
            [(index, sub, value) for (index, sub), value in wanted.items()],
        )
        self.assertEqual(sum(p.command == 0x1402 for p in sent), 1)

    def test_variable_packed_words_and_invalid_shape(self):
        index, changeset = 18419, 123
        conn = Mock()
        conn.recv.return_value = b"".join(
            (
                response(0x0100, 0, changeset),
                *(response(0x0100 | n, index, n) for n in range(5)),
            )
        )
        session = vbus.VBusSession(conn)
        words = tuple(range(5))
        self.assertEqual(
            session.write_packed_verified(ADDRESS, index, words, words, changeset),
            words,
        )
        for before, wanted in (((), ()), ((0,), (0, 1)), ((0,) * 129, (0,) * 129)):
            with self.assertRaises(vbus.VBusError):
                session.write_packed_verified(ADDRESS, index, before, wanted, changeset)
        for invalid in (0, -1, 65536, True, []):
            with self.assertRaises(vbus.VBusError):
                session.write_packed_verified(ADDRESS, invalid, words, words, changeset)
        self.assertEqual(conn.sendall.call_count, 6)

    def test_bulk_packed_stage_failure_stops_without_rollback_or_commit(self):
        index, changeset = 18419, 123
        before, wanted = (-1, -1, -1), (0x50482820, 0x10203040, -1)
        for lost_response in (False, True):
            with self.subTest(lost_response=lost_response):
                conn = Mock()
                # The independent response fixture applies the first word
                # immediately. The second mutation is refused or its ACK lost.
                applied = list(before)
                sent = []
                replies = [
                    response(0x0100, 0, changeset),
                    *(response(0x0100 | n, index, -1) for n in range(3)),
                    response(0x1301, value=8),
                    response(0x1401),
                    response(0x1600, index),
                    TimeoutError() if lost_response else response(0x1601, index, -1),
                ]

                def on_send(
                    data, sent=sent, applied=applied, lost_response=lost_response
                ):
                    packet = vbus.Datagram.decode(data)
                    sent.append(packet.command)
                    if packet.command == 0x1500 or (
                        lost_response and packet.command == 0x1501
                    ):
                        applied[packet.command & 0xFF] = packet.value

                conn.sendall.side_effect = on_send
                conn.recv.side_effect = replies
                with self.assertRaisesRegex(vbus.VBusError, "write outcome uncertain"):
                    vbus.VBusSession(conn).write_packed_verified(
                        ADDRESS, index, before, wanted, changeset
                    )
                self.assertEqual(sent[-3:], [0x1400, 0x1500, 0x1501])
                self.assertEqual(applied[0], wanted[0])
                self.assertEqual(applied[1], wanted[1] if lost_response else before[1])
                self.assertNotIn(0x1402, sent)
                self.assertNotIn(0x1404, sent)
                self.assertNotIn(0x1502, sent)

    def test_bulk_packed_precommit_and_commit_rejections_are_uncertain(self):
        index, changeset = 18419, 123
        before, wanted = (-1, -1, -1), (0x50482820, -1, -1)
        for changed in (False, True):
            with self.subTest(changed=changed):
                conn = Mock()
                conn.recv.return_value = b"".join(
                    (
                        response(0x0100, 0, changeset),
                        *(response(0x0100 | n, index, -1) for n in range(3)),
                        response(0x1301, value=8),
                        response(0x1401),
                        *(response(0x1600 | n, index) for n in range(3)),
                        response(0x0100, 0, changeset + changed),
                        response(0x1403, value=-1),
                    )
                )
                with self.assertRaisesRegex(vbus.VBusError, "write outcome uncertain"):
                    vbus.VBusSession(conn).write_packed_verified(
                        ADDRESS, index, before, wanted, changeset
                    )
                commands = [
                    vbus.Datagram.decode(c.args[0]).command
                    for c in conn.sendall.call_args_list
                ]
                self.assertEqual(commands.count(0x1402), 0 if changed else 1)
                self.assertNotIn(0x1404, commands)
                self.assertEqual(commands.count(0x1400), 1)

    def test_bulk_packed_uncertain_commit_never_retries_or_rolls_back(self):
        index, changeset = 18419, 123
        conn = Mock()
        conn.recv.side_effect = [
            b"".join(
                (
                    response(0x0100, 0, changeset),
                    *(response(0x0100 | n, index, -1) for n in range(3)),
                    response(0x1301, value=8),
                    response(0x1401),
                    *(response(0x1600 | n, index) for n in range(3)),
                    response(0x0100, 0, changeset),
                )
            ),
            TimeoutError(),
        ]
        with self.assertRaisesRegex(vbus.VBusError, "write outcome uncertain"):
            vbus.VBusSession(conn).write_packed_verified(
                ADDRESS, index, (-1, -1, -1), (0x50482820, -1, -1), changeset
            )
        sent = [vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list]
        self.assertEqual([p.command for p in sent[-2:]], [0x0300, 0x1402])
        self.assertNotIn(0x1404, [p.command for p in sent])

    def test_bulk_packed_requires_advertised_capability(self):
        index, changeset = 18419, 123
        before, wanted = (-1, -1, -1), (0x50482820, -1, -1)
        for flags in (0, 4, None):
            with self.subTest(flags=flags):
                conn = Mock()
                conn.recv.side_effect = [
                    response(0x0100, 0, changeset)
                    + b"".join(response(0x0100 | n, index, -1) for n in range(3)),
                    *(
                        [response(0x1301, value=flags)]
                        if flags is not None
                        else [TimeoutError(), TimeoutError(), TimeoutError()]
                    ),
                ]
                with self.assertRaises(vbus.VBusError) as raised:
                    vbus.VBusSession(conn).write_packed_verified(
                        ADDRESS, index, before, wanted, changeset
                    )
                if flags is None:
                    self.assertIsInstance(raised.exception, vbus.VBusTransientError)
                else:
                    self.assertEqual(
                        vbus.ERROR_CODES[str(raised.exception)], "bulk_unsupported"
                    )
                sent = [
                    vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list
                ]
                self.assertEqual(
                    [p.command for p in sent],
                    [0x0300, 0x0300, 0x0301, 0x0302]
                    + [0x1300] * (3 if flags is None else 1),
                )

    def test_bulk_packed_stale_or_noop_never_begins_transaction(self):
        index, changeset = 18419, 123
        for before in ((-1, -1, -1), (1, -1, -1)):
            conn = Mock()
            conn.recv.return_value = b"".join(
                (
                    response(0x0100, 0, changeset),
                    *(response(0x0100 | n, index, -1) for n in range(3)),
                )
            )
            session = vbus.VBusSession(conn)
            if before[0] == -1:
                self.assertEqual(
                    session.write_packed_verified(
                        ADDRESS, index, before, before, changeset
                    ),
                    before,
                )
            else:
                with self.assertRaisesRegex(vbus.VBusError, "readback differs"):
                    session.write_packed_verified(
                        ADDRESS, index, before, before, changeset
                    )
            sent = [
                vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list
            ]
            self.assertEqual(
                [p.command for p in sent], [0x0300, 0x0300, 0x0301, 0x0302]
            )

    def test_corrupt_frame_rejected(self):
        raw = bytearray(response(0x0100, 1321, 2))
        raw[-1] ^= 1
        with self.assertRaises(vbus.VBusError):
            vbus.Datagram.decode(raw)

    def test_discovery_is_read_only_and_skips_unsupported(self):
        conn = Mock()
        unsupported = "Relais_Regler_R99_Handbetrieb"
        stream = b"".join(
            (
                response(0x0500, source=0x7721),
                response(0x0500),
                response(0x0100, 0, 12345),
                response(0x0100, 1321, vbus.parameter_hash(NAME)),
                response(0x1101, 0, vbus.parameter_hash(unsupported)),
                response(0x0100, 0, 12345),
                response(0x0100, 1321, 2),
                response(0x0100, 0, 12345),
                live_packet(),
            )
        )
        conn.recv.side_effect = [stream[:19], stream[19:]]
        session = vbus.VBusSession(conn)
        with session.bus(ADDRESS):
            changeset = session.read(ADDRESS, 0)
            self.assertEqual(
                session.read_parameters(ADDRESS, [NAME, unsupported], changeset),
                {NAME: (1321, 2)},
            )
        sent = [
            vbus.Datagram.decode(call.args[0]) for call in conn.sendall.call_args_list
        ]
        self.assertEqual(
            [p.command for p in sent],
            [0x0300, 0x1100, 0x1100, 0x0300, 0x0300, 0x0300, 0x0600],
        )
        self.assertTrue(all(p.destination == ADDRESS for p in sent))

    def test_discovery_releases_bus_on_failure(self):
        conn = Mock()
        conn.recv.side_effect = [
            response(0x0500),
            response(0x0100, 0, 12345),
            b"",
            live_packet(),
        ]
        session = vbus.VBusSession(conn)
        with self.assertRaises(vbus.VBusError), session.bus(ADDRESS):
            session.read(ADDRESS, 1)
        packet = vbus.Datagram.decode(conn.sendall.call_args.args[0])
        self.assertEqual(packet.command, 0x0600)

    def test_native_single_release_accepts_full_packet_or_fails_without_replay(self):
        for confirmed in (True, False):
            with self.subTest(confirmed=confirmed):
                conn = Mock()
                conn.recv.side_effect = [
                    response(0x0500),
                    response(0x0100, 0, 12345),
                    *(
                        [live_packet()[:5], live_packet()[5:]]
                        if confirmed
                        else [TimeoutError()]
                    ),
                ]
                session = vbus.VBusSession(conn)
                session.single_release = True
                if confirmed:
                    with session.bus(ADDRESS):
                        pass
                    self.assertEqual(
                        session.release_confirmation, "controller_live_packet"
                    )
                    self.assertFalse(session.release_failed)
                else:
                    with (
                        self.assertRaises(vbus.VBusTransientError),
                        session.bus(ADDRESS),
                    ):
                        pass
                    self.assertTrue(session.release_failed)
                sent = [
                    vbus.Datagram.decode(call.args[0]).command
                    for call in conn.sendall.call_args_list
                ]
                self.assertEqual(sent, [0x0300, 0x0600])
                self.assertEqual(session.release_attempts, 1)

    def test_post_write_recovery_waits_for_fresh_offer_and_full_release(self):
        for recovery in (False, True):
            with self.subTest(recovery=recovery):
                conn = Mock()
                conn.recv.side_effect = [
                    response(0x0500),
                    response(0x0100, 0, 12345),
                    live_packet()[:5],
                    live_packet()[5:],
                ]
                session = vbus.VBusSession(conn)
                session.single_release = True
                session.post_write_recovery = recovery
                with (
                    patch.object(
                        session, "receive_matching", wraps=session.receive_matching
                    ) as receive,
                    patch.object(
                        session, "_next_live_frame", wraps=session._next_live_frame
                    ) as next_frame,
                    session.bus(ADDRESS),
                ):
                    pass
                self.assertEqual(receive.call_args.args[1], 60 if recovery else 20)
                # The last frame deadline belongs to the single release waiter.
                remaining = next_frame.call_args.args[0] - monotonic()
                self.assertGreater(remaining, 29 if recovery else 9)
                self.assertEqual(session.release_confirmation, "controller_live_packet")
                self.assertEqual(session.release_attempts, 1)
                self.assertEqual(
                    [
                        vbus.Datagram.decode(call.args[0]).command
                        for call in conn.sendall.call_args_list
                    ],
                    [0x0300, 0x0600],
                )

    def test_delayed_post_write_offer_and_fragmented_release_no_replay(self):
        for offer_arrives in (True, False):
            with self.subTest(offer_arrives=offer_arrives):
                self._exercise_delayed_post_write(offer_arrives)

    def _exercise_delayed_post_write(self, offer_arrives):
        now = 100.0
        timeout = 0.0
        conn = Mock()
        offer = vbus.Datagram(0, ADDRESS, 0x0500).encode()
        marker = vbus.Datagram(0, ADDRESS, 0x0900, 2173, 2).encode()
        packet = bytes.fromhex("aa10001271100001015a00007f7f067b")
        frames = iter(
            [
                (0, offer),
                (0.08, response(0x0100, 0, 12345)),
                (0.06, response(0x0100, 2173, 2)),
                (0.07, response(0x0100, 0, 12345)),
                (0.06, response(0x0100, 2173, 2)),
                (1.5, packet),
                (34, marker),
                *(
                    [
                        (2, offer),
                        (0.08, response(0x0100, 0, 12345)),
                        (0.06, response(0x0100, 2173, 2)),
                        (8, packet[:10]),
                        (5, packet[10:]),
                    ]
                    if offer_arrives
                    else [(61, offer)]
                ),
            ]
        )

        def settimeout(value):
            nonlocal timeout
            timeout = value

        def recv(_size):
            nonlocal now
            delay, data = next(frames)
            if delay > timeout:
                now += timeout
                raise TimeoutError("VBus response timed out")
            now += delay
            return data

        conn.settimeout.side_effect = settimeout
        conn.recv.side_effect = recv
        session = vbus.VBusSession(conn)
        session.single_release = True
        with patch.object(vbus, "monotonic", side_effect=lambda: now):
            with session.bus(ADDRESS):
                self.assertEqual(session.write_verified(ADDRESS, 2173, 2, 12345), 2)
            self.assertEqual(session.write_acknowledgements, 1)
            self.assertEqual(session.verified_writes, 1)
            self.assertEqual(session.release_attempts, 1)
            session.reset_operation_metrics()
            session.post_write_recovery = True
            if offer_arrives:
                with session.bus(ADDRESS):
                    self.assertEqual(session.read(ADDRESS, 2173), 2)
                self.assertEqual(session.acquisition_stats["non_offer_datagrams"], 1)
                self.assertAlmostEqual(session.phase_seconds["acquire"], 36)
                self.assertAlmostEqual(
                    session.phase_seconds["grant_confirmation"], 0.08
                )
                self.assertAlmostEqual(session.phase_seconds["operation"], 0.06)
                self.assertAlmostEqual(session.phase_seconds["release"], 13)
                self.assertEqual(session.release_confirmation, "controller_live_packet")
            else:
                with (
                    self.assertRaisesRegex(
                        vbus.VBusTransientError, "bus acquisition failed"
                    ),
                    session.bus(ADDRESS),
                ):
                    self.fail("A marker is not a bus grant")
                self.assertAlmostEqual(session.phase_seconds["acquire"], 60)
        sent = [
            vbus.Datagram.decode(call.args[0]).command
            for call in conn.sendall.call_args_list
        ]
        self.assertEqual(sent.count(0x0200), 1)
        self.assertEqual(sent.count(0x0600), 2 if offer_arrives else 1)

    def test_release_retries_only_release_on_silence(self):
        conn = Mock()
        conn.recv.side_effect = [
            response(0x0500),
            response(0x0100, 0, 12345),
            TimeoutError(),
            live_packet(),
        ]
        session = vbus.VBusSession(conn)
        with session.bus(ADDRESS):
            pass
        sent = [vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list]
        self.assertEqual([p.command for p in sent], [0x0300, 0x0600, 0x0600])
        self.assertEqual(session.release_attempts, 2)
        self.assertFalse(session.release_failed)

    def test_release_waits_for_expected_master_after_other_live_packet(self):
        conn = Mock()
        header = bytes.fromhex("1000516610000100")
        other = b"\xaa" + header + bytes([127 - (sum(header) & 127)])
        conn.recv.side_effect = [
            response(0x0500),
            response(0x0100, 0, 12345),
            other,
            TimeoutError(),
            live_packet(),
        ]
        session = vbus.VBusSession(conn)
        with session.bus(ADDRESS):
            pass
        self.assertEqual(session.release_attempts, 1)
        self.assertEqual(session.other_live_packets, 1)

    def test_release_telegram_prevents_retry_but_does_not_confirm(self):
        telegram = bytes.fromhex("aa7177112030251160182b040000000454")
        for master_returns in (True, False):
            with self.subTest(master_returns=master_returns):
                conn = Mock()
                conn.recv.side_effect = [
                    response(0x0500),
                    response(0x0100, 0, 12345),
                    telegram,
                    TimeoutError(),
                    *(
                        [live_packet()]
                        if master_returns
                        else [TimeoutError(), TimeoutError()]
                    ),
                ]
                session = vbus.VBusSession(conn)
                if master_returns:
                    with session.bus(ADDRESS):
                        pass
                    self.assertEqual(
                        session.release_confirmation, "controller_live_packet"
                    )
                    self.assertFalse(session.release_failed)
                else:
                    with (
                        self.assertRaises(vbus.VBusTransientError),
                        session.bus(ADDRESS),
                    ):
                        pass
                    self.assertIsNone(session.release_confirmation)
                    self.assertTrue(session.release_failed)
                self.assertEqual(session.release_attempts, 1)
                self.assertEqual(session.other_live_packets, 1)

    def test_release_accepts_correlated_offer_without_second_release(self):
        for destination in (0, vbus.SELF_ADDRESS):
            with self.subTest(destination=destination):
                conn = Mock()
                offer = vbus.Datagram(destination, ADDRESS, 0x0500).encode()
                conn.recv.side_effect = [
                    response(0x0500),
                    response(0x0100, 0, 12345),
                    offer[:9],
                    offer[9:],
                ]
                session = vbus.VBusSession(conn)
                with session.bus(ADDRESS):
                    pass
                self.assertEqual(session.release_attempts, 1)
                self.assertEqual(session.release_confirmation, "controller_offer")
                self.assertFalse(session.release_failed)

    def test_release_other_offer_prevents_retry_but_does_not_confirm(self):
        for offer in (
            response(0x0500, source=0x7111),
            vbus.Datagram(0x21, ADDRESS, 0x0500).encode(),
        ):
            with self.subTest(offer=offer):
                conn = Mock()
                conn.recv.side_effect = [
                    response(0x0500),
                    response(0x0100, 0, 12345),
                    offer,
                    TimeoutError(),
                    TimeoutError(),
                    TimeoutError(),
                ]
                session = vbus.VBusSession(conn)
                with self.assertRaises(vbus.VBusTransientError), session.bus(ADDRESS):
                    pass
                self.assertEqual(session.release_attempts, 1)
                self.assertEqual(session.other_release_offers, 1)
                self.assertIsNone(session.release_confirmation)
                self.assertTrue(session.release_failed)

    def test_changed_relay_and_return_to_auto_with_release_offer(self):
        for wanted in (1, 2):
            conn = Mock()
            conn.recv.side_effect = [
                response(0x0500),
                response(0x0100, 0, 12345),
                response(0x0100, 1321, wanted),
                response(0x0100, 0, 12345),
                response(0x0100, 1321, wanted),
                response(0x0500),
            ]
            session = vbus.VBusSession(conn)
            with session.bus(ADDRESS):
                self.assertEqual(
                    session.write_verified(ADDRESS, 1321, wanted, 12345), wanted
                )
            sent = [
                vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list
            ]
            self.assertEqual(
                [p.command for p in sent], [0x0300, 0x0200, 0x0300, 0x0300, 0x0600]
            )
            self.assertEqual(sent[1].value, wanted)
            self.assertEqual(session.release_confirmation, "controller_offer")

    def test_release_retry_does_not_repeat_verified_write(self):
        conn = Mock()
        conn.recv.side_effect = [
            response(0x0500),
            response(0x0100, 0, 12345),
            response(0x0100, 1321, 2),
            response(0x0100, 0, 12345),
            response(0x0100, 1321, 2),
            TimeoutError(),
            live_packet(),
        ]
        session = vbus.VBusSession(conn)
        with session.bus(ADDRESS):
            session.write_verified(ADDRESS, 1321, 2, 12345)
        sent = [vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list]
        self.assertEqual(
            [p.command for p in sent], [0x0300, 0x0200, 0x0300, 0x0300, 0x0600, 0x0600]
        )

    def test_release_resyncs_after_truncated_frame(self):
        conn = Mock()
        header = bytes.fromhex("100012711000017f")
        truncated = b"\xaa" + header + bytes([127 - (sum(header) & 127)])
        conn.recv.side_effect = [
            response(0x0500),
            response(0x0100, 0, 12345),
            truncated + live_packet()[:6],
            live_packet()[6:],
        ]
        session = vbus.VBusSession(conn)
        with session.bus(ADDRESS):
            pass
        self.assertEqual(session.release_attempts, 1)

    def test_acquisition_distinguishes_silence_from_rejected_offers(self):
        other_offer = response(0x0500, source=0x7111)
        wrong_destination = vbus.Datagram(0x21, ADDRESS, 0x0500).encode()
        non_offer = response(0x0100, 1, 2)
        traffic = live_packet() + other_offer + wrong_destination + non_offer
        for chunks in ([], [traffic[:7], traffic[7:]]):
            with self.subTest(traffic=bool(chunks)):
                conn = Mock()
                conn.recv.side_effect = [*chunks, TimeoutError()]
                session = vbus.VBusSession(conn)
                with (
                    self.assertRaisesRegex(vbus.VBusTransientError, "acquisition"),
                    session.bus(ADDRESS),
                ):
                    self.fail("Unexpected bus ownership")
                self.assertEqual(
                    session.acquisition_stats,
                    {
                        "received_bytes": len(traffic) if chunks else 0,
                        "master_address": ADDRESS,
                        "target_address": ADDRESS,
                        "controller_live_headers": int(bool(chunks)),
                        "other_live_headers": 0,
                        "non_offer_datagrams": int(bool(chunks)),
                        "other_source_offers": int(bool(chunks)),
                        "other_destination_offers": int(bool(chunks)),
                        "stale_offers": 0,
                        "accepted_offers": 0,
                        "confirmed_grants": 0,
                        "recovery_confirmation": None,
                    },
                )
                conn.sendall.assert_not_called()

    def test_closed_reader_before_offer_is_acquisition_failure(self):
        session = vbus.VBusSession(Mock())
        session._reader_error = OSError("closed")
        with (
            self.assertRaisesRegex(vbus.VBusTransientError, "acquisition"),
            session.bus(ADDRESS),
        ):
            self.fail("Closed reader cannot grant bus ownership")
        self.assertEqual(session.acquisition_stats["confirmed_grants"], 0)
        session.connection.sendall.assert_not_called()

    def test_offer_without_changeset_response_never_releases_or_writes(self):
        conn = Mock()
        conn.recv.side_effect = [response(0x0500), TimeoutError(), live_packet()]
        session = vbus.VBusSession(conn)
        with (
            self.assertRaisesRegex(vbus.VBusTransientError, "acquisition"),
            session.bus(ADDRESS),
        ):
            self.fail("Offer alone cannot authorize an operation")
        sent = [
            vbus.Datagram.decode(call.args[0]) for call in conn.sendall.call_args_list
        ]
        self.assertEqual([(p.command, p.index) for p in sent], [(0x0300, 0)])
        self.assertEqual(session.release_attempts, 0)
        self.assertEqual(session.acquisition_stats["confirmed_grants"], 0)
        self.assertEqual(
            session.acquisition_stats["recovery_confirmation"],
            "controller_live_packet",
        )
        self.assertEqual(session.grant_intervals, [])
        self.assertIn("grant_confirmation", session.phase_seconds)
        self.assertIn("acquisition_recovery", session.phase_seconds)
        self.assertNotIn("operation", session.phase_seconds)
        self.assertFalse(session.acquisition_uncertain)
        start, end = session.acquisition_censored_interval
        self.assertEqual(start, session.acquisition_dispatched_at)
        self.assertGreaterEqual(end, start)

    def test_uncertain_acquisition_requires_positive_recovery(self):
        conn = Mock()
        conn.recv.side_effect = [response(0x0500), TimeoutError(), TimeoutError()]
        session = vbus.VBusSession(conn)
        with (
            self.assertRaisesRegex(vbus.VBusTransientError, "acquisition"),
            session.bus(ADDRESS),
        ):
            self.fail("An unconfirmed acquisition cannot enter")
        self.assertTrue(session.acquisition_uncertain)
        self.assertIsNotNone(session.acquisition_dispatched_at)
        self.assertIsNone(session.acquisition_censored_interval)
        self.assertEqual(session.acquisition_stats["recovery_confirmation"], None)
        self.assertEqual(session.release_attempts, 0)

    def test_recovery_guard_runs_after_offer_before_transmission(self):
        conn = Mock()
        conn.recv.side_effect = [
            response(0x0500),
            response(0x0100, 0, 12345),
            live_packet(),
        ]
        session = vbus.VBusSession(conn)

        def verify(master):
            self.assertEqual(master, ADDRESS)
            conn.sendall.assert_not_called()

        session.grant_recovery_guard = Mock(side_effect=verify)
        with session.bus(ADDRESS):
            pass
        session.grant_recovery_guard.assert_called_once_with(ADDRESS)

    def test_recovery_lookup_and_read_use_one_request_for_delayed_replies(self):
        conn = Mock()
        now = 100.0
        timeout = 0.0
        replies = iter(
            [
                (0.85, response(0x1101, 1321, vbus.parameter_hash(NAME))),
                (1.004, response(0x0100, 1321, 4)),
                (3.1, response(0x0100, 1321, 4)),
            ]
        )

        def settimeout(value):
            nonlocal timeout
            timeout = value

        def recv(_size):
            nonlocal now
            delay, reply = next(replies)
            if delay > timeout:
                now += timeout
                raise TimeoutError()
            now += delay
            return reply

        conn.settimeout.side_effect = settimeout
        conn.recv.side_effect = recv
        session = vbus.VBusSession(conn)
        session.post_write_recovery = True
        with patch.object(vbus, "monotonic", side_effect=lambda: now):
            self.assertEqual(session.resolve(ADDRESS, NAME), 1321)
            self.assertEqual(session.read(ADDRESS, 1321), 4)
            self.assertAlmostEqual(now, 101.854)
            self.assertFalse(session._ambiguous_replies)
            with self.assertRaises(vbus.VBusTransientError):
                session.read(ADDRESS, 1321)
            self.assertAlmostEqual(now, 104.854)
        self.assertEqual(
            [
                vbus.Datagram.decode(call.args[0]).command
                for call in conn.sendall.call_args_list
            ],
            [0x1100, 0x0300, 0x0300],
        )
        self.assertEqual(session.mutation_requests, 0)

    def test_read_retry_follows_reference_and_resynchronizes(self):
        conn = Mock()
        conn.recv.side_effect = [
            TimeoutError(),
            TimeoutError(),
            response(0x0100, 1321, vbus.parameter_hash(NAME)),
            response(0x0100, 1321, vbus.parameter_hash(NAME)),
            response(0x0100, 0, 12345),
        ]
        session = vbus.VBusSession(conn)
        self.assertEqual(session.resolve(ADDRESS, NAME), 1321)
        self.assertEqual(session.read(ADDRESS, 0), 12345)
        # A delayed lookup ACK using the same index can satisfy a GET.
        # Never dispatch that independent GET or SET on this reply epoch.
        with self.assertRaises(vbus.VBusTransientError):
            session.read(ADDRESS, 1321)
        with self.assertRaises(vbus.VBusTransientError):
            session.write_verified(ADDRESS, 1321, 2, 12345)
        sent = [
            vbus.Datagram.decode(call.args[0]) for call in conn.sendall.call_args_list
        ]
        self.assertEqual([p.command for p in sent], [0x1100, 0x1100, 0x1100, 0x0300])
        self.assertEqual(session.lookup_requests, 3)
        self.assertEqual(session.mutation_requests, 0)
        with self.assertRaises(vbus.VBusTransientError):
            session.prepare_for_grant()

    def test_distinct_master_and_target_release_and_periodic_contact(self):
        target = 0x6651
        conn = Mock()
        conn.recv.side_effect = [
            response(0x0500, source=target),
            response(0x0500),
            response(0x0100, 0, 12345),
            response(0x0100, 0, 456, source=target),
            response(0x0100, 0, 12345),
            response(0x0100, 20, 7, source=target),
            response(0x0500),
        ]
        session = vbus.VBusSession(conn)
        with session.bus(target, master_address=ADDRESS):
            self.assertEqual(session.read(target, 0), 456)
            session._master_contacted_at -= vbus.MASTER_CONTACT_SECONDS + 1
            self.assertEqual(session.read(target, 20), 7)
        sent = [
            vbus.Datagram.decode(call.args[0]) for call in conn.sendall.call_args_list
        ]
        self.assertEqual(
            [(p.destination, p.command, p.index) for p in sent],
            [
                (ADDRESS, 0x0300, 0),
                (target, 0x0300, 0),
                (ADDRESS, 0x0300, 0),
                (target, 0x0300, 20),
                (ADDRESS, 0x0600, 0),
            ],
        )
        self.assertEqual(session.acquisition_stats["other_source_offers"], 1)
        self.assertEqual(session.acquisition_stats["master_address"], ADDRESS)
        self.assertEqual(session.acquisition_stats["target_address"], target)
        self.assertEqual(session.release_offer["source"], ADDRESS)
        self.assertEqual(session.release_confirmation, "controller_offer")

    def test_release_inactivity_recovery_never_transmits_a_third_release(self):
        conn = Mock()
        conn.recv.side_effect = [
            response(0x0500),
            response(0x0100, 0, 12345),
            TimeoutError(),
            TimeoutError(),
            live_packet(),
        ]
        session = vbus.VBusSession(conn)
        with session.bus(ADDRESS):
            pass
        sent = [
            vbus.Datagram.decode(call.args[0]) for call in conn.sendall.call_args_list
        ]
        self.assertEqual([p.command for p in sent], [0x0300, 0x0600, 0x0600])
        self.assertEqual(session.release_deadline_misses, 1)
        self.assertEqual(session.release_recoveries, 1)
        self.assertFalse(session.release_failed)
        self.assertEqual(session.release_confirmation, "controller_live_packet")

    def test_release_unconfirmed_preserves_failure(self):
        conn = Mock()
        conn.recv.side_effect = [
            response(0x0500),
            response(0x0100, 0, 12345),
            TimeoutError(),
            TimeoutError(),
            TimeoutError(),
        ]
        session = vbus.VBusSession(conn)
        with self.assertRaises(vbus.VBusTransientError), session.bus(ADDRESS):
            pass
        self.assertTrue(session.release_failed)
        self.assertEqual(session.release_attempts, 2)

    def test_authentication_preserves_buffered_bus_data(self):
        conn = Mock()
        conn.recv.side_effect = [
            b"+HELLO\r\n",
            b"+OK\r\n",
            b"+DATA\r\n" + response(0x0500),
            response(0x0100, 0, 12345),
            live_packet(),
        ]
        session = vbus.VBusSession(conn)
        session.authenticate("test")
        with session.bus(ADDRESS):
            pass
        self.assertEqual(conn.sendall.call_args_list[0].args[0], b"PASS test\r\n")
        self.assertEqual(conn.sendall.call_args_list[1].args[0], b"DATA\r\n")

    def test_rpt_post_data_line_preserves_binary_and_requires_positive_data(self):
        for accepted in (True, False):
            with self.subTest(accepted=accepted):
                conn = Mock()
                offer = response(0x0500)
                conn.recv.side_effect = [
                    b"+HELLO\r\n",
                    b"+OK\r\n",
                    b"+DATA\r\n" + offer if accepted else b"-DENIED\r\n",
                ]
                session = vbus.VBusSession(conn)
                expected = [b"PASS test\r\n", b"DATA\r\n"]
                if accepted:
                    session.authenticate("test", post_data_crlf=True)
                    expected.append(b"\r\n")
                    self.assertEqual(bytes(session.buffer), offer)
                else:
                    with self.assertRaises(vbus.VBusError):
                        session.authenticate("test", post_data_crlf=True)
                self.assertEqual(
                    [call.args[0] for call in conn.sendall.call_args_list], expected
                )

    def test_dl3_channel_list_is_fragmented_read_only_and_sanitized(self):
        conn = Mock()
        conn.recv.side_effect = [
            b"+HELLO\r\n",
            b"+OK\r\n",
            b"*3:private ",
            b"label\r\n*1:other\r\n+OK\r\n",
        ]
        self.assertEqual(vbus.VBusSession(conn).discover_channels("test"), (1, 3))
        self.assertEqual(
            [call.args[0] for call in conn.sendall.call_args_list],
            [b"PASS test\r\n", b"CHANNELLIST\r\n"],
        )

    def test_dl3_channel_list_empty_rejected_or_malformed(self):
        for reply, accepted in (
            (b"+OK\r\n", True),
            (b"-DENIED\r\n", False),
            (b"*1:a\r\n*1:b\r\n+OK\r\n", False),
            (b"*256:a\r\n+OK\r\n", False),
            (b"*x:a\r\n+OK\r\n", False),
            (b"*1\r\n+OK\r\n", False),
            (b"".join(f"*{n}:a\r\n".encode() for n in range(7)), False),
        ):
            with self.subTest(reply=reply):
                conn = Mock()
                conn.recv.side_effect = [b"+HELLO\r\n", b"+OK\r\n", reply]
                session = vbus.VBusSession(conn)
                if accepted:
                    self.assertEqual(session.discover_channels("test"), ())
                else:
                    with self.assertRaises(vbus.VBusGatewayError) as error:
                        session.discover_channels("test")
                    expected = (
                        "command_rejected"
                        if reply.startswith(b"-")
                        else "invalid_response"
                    )
                    self.assertEqual(error.exception.status, expected)
                self.assertEqual(conn.sendall.call_count, 2)

    def test_dl3_channel_list_requires_final_ack_and_live_connection(self):
        for failure in (b"", TimeoutError()):
            with self.subTest(failure=failure):
                conn = Mock()
                conn.recv.side_effect = [
                    b"+HELLO\r\n",
                    b"+OK\r\n",
                    b"*1:a\r\n",
                    failure,
                ]
                with self.assertRaises((vbus.VBusTransientError, TimeoutError)):
                    vbus.VBusSession(conn).discover_channels("test")
                self.assertEqual(conn.sendall.call_count, 2)

    def test_dl3_selected_channel_decodes_mixed_routes_without_binary_send(self):
        conn = Mock()
        packet = vbus.Packet(0x10, ADDRESS, 0x100, b"\x00" * 4).encode()
        datagram = vbus.Datagram(0x20, ADDRESS, 0x500).encode()
        telegram = vbus.Telegram(0x10, ADDRESS, 0, b"", 0x31).encode()
        conn.recv.side_effect = [
            b"+HELLO\r\n",
            b"+OK\r\n",
            b"+OK\r\n",
            b"+DATA\r\n" + packet[:8],
            packet[8:] + datagram + telegram,
            TimeoutError(),
        ]
        result = vbus.VBusSession(conn).observe_dl3_channel("test", 3)
        self.assertEqual(result["status"], "traffic_observed")
        self.assertEqual(result["frame_count"], 3)
        self.assertEqual(
            {route["protocol"] for route in result["routes"]},
            {"0x10", "0x20", "0x31"},
        )
        self.assertEqual(
            [call.args[0] for call in conn.sendall.call_args_list],
            [b"PASS test\r\n", b"CHANNEL 3\r\n", b"DATA\r\n"],
        )

    def test_dl3_selected_channel_quiet_or_rejected(self):
        conn = Mock()
        conn.recv.side_effect = [
            b"+HELLO\r\n",
            b"+OK\r\n",
            b"+OK\r\n",
            b"+DATA\r\n",
            TimeoutError(),
        ]
        result = vbus.VBusSession(conn).observe_dl3_channel("test", 1)
        self.assertEqual(
            result, {"status": "selected_no_traffic", "frame_count": 0, "routes": []}
        )
        conn.reset_mock()
        conn.recv.side_effect = [b"+HELLO\r\n", b"+OK\r\n", b"-DENIED\r\n"]
        with self.assertRaises(vbus.VBusGatewayError) as error:
            vbus.VBusSession(conn).observe_dl3_channel("test", 3)
        self.assertEqual(error.exception.status, "command_rejected")
        self.assertEqual(
            [call.args[0] for call in conn.sendall.call_args_list],
            [b"PASS test\r\n", b"CHANNEL 3\r\n"],
        )

    def test_dl3_channel_list_never_queries_after_denied_password(self):
        conn = Mock()
        conn.recv.side_effect = [b"+HELLO\r\n", b"-DENIED\r\n"]
        with self.assertRaises(vbus.VBusGatewayError) as error:
            vbus.VBusSession(conn).discover_channels("test")
        self.assertEqual(error.exception.status, "authentication_denied")
        conn.sendall.assert_called_once_with(b"PASS test\r\n")

    def test_malformed_handshake_is_not_authentication_denial(self):
        conn = Mock()
        conn.recv.side_effect = [b"+HELLO\r\n", b"private malformed reply\r\n"]
        with self.assertRaises(vbus.VBusGatewayError) as error:
            vbus.VBusSession(conn).discover_channels("test")
        self.assertEqual(error.exception.status, "invalid_response")
        self.assertNotIn("private", str(error.exception))
        conn.sendall.assert_called_once_with(b"PASS test\r\n")

    def test_authentication_rejection(self):
        conn = Mock()
        conn.recv.side_effect = [b"+HELLO\r\n", b"-DENIED\r\n"]
        with self.assertRaises(vbus.VBusError):
            vbus.VBusSession(conn).authenticate("test")
        self.assertEqual(conn.sendall.call_count, 1)

    def test_write_requires_independent_readback_and_is_not_retried(self):
        conn = Mock()
        conn.recv.return_value = (
            response(0x0100, 1321, 2)
            + response(0x0100, 0, 12345)
            + response(0x0100, 1321, 0)
        )
        session = vbus.VBusSession(conn)
        with self.assertRaises(vbus.VBusError):
            session.write_verified(ADDRESS, 1321, 2, 12345)
        sent = [
            vbus.Datagram.decode(call.args[0]) for call in conn.sendall.call_args_list
        ]
        self.assertEqual([p.command for p in sent], [0x0200, 0x0300, 0x0300])

    def test_write_ack_sends_only_one_correlated_mutation(self):
        for save in (False, True):
            with self.subTest(save=save):
                conn = Mock()
                conn.recv.return_value = response(0x0100, 1321, 2)
                session = vbus.VBusSession(conn)
                session.write_ack(ADDRESS, 1321, 2, save=save)
                sent = vbus.Datagram.decode(conn.sendall.call_args.args[0])
                self.assertEqual(sent.command, 0x0400 if save else 0x0200)
                self.assertEqual(conn.sendall.call_count, 1)
                self.assertEqual(session.read_requests, 0)
                self.assertEqual(session.mutation_requests, 1)

    def test_write_ack_rejects_mismatch_without_read_or_replay(self):
        conn = Mock()
        conn.recv.return_value = response(0x0100, 1321, 0)
        session = vbus.VBusSession(conn)
        with self.assertRaisesRegex(vbus.VBusError, "acknowledgement differs"):
            session.write_ack(ADDRESS, 1321, 2)
        self.assertEqual(conn.sendall.call_count, 1)
        self.assertEqual(session.read_requests, 0)

    def test_write_readback_success(self):
        conn = Mock()
        conn.recv.return_value = (
            response(0x0100, 1321, 2)
            + response(0x0100, 0, 12345)
            + response(0x0100, 1321, 2)
        )
        session = vbus.VBusSession(conn)
        self.assertEqual(session.write_verified(ADDRESS, 1321, 2, 12345), 2)

    def test_persistent_save_uses_distinct_command_and_readback(self):
        conn = Mock()
        conn.recv.return_value = (
            response(0x0100, 1321, 2)
            + response(0x0100, 0, 12345)
            + response(0x0100, 1321, 2)
        )
        session = vbus.VBusSession(conn)
        self.assertEqual(session.write_verified(ADDRESS, 1321, 2, 12345, save=True), 2)
        sent = [
            vbus.Datagram.decode(call.args[0]) for call in conn.sendall.call_args_list
        ]
        self.assertEqual([p.command for p in sent], [0x0400, 0x0300, 0x0300])

    def test_scalar_write_subindex_correlates_ack_and_readback(self):
        for save in (False, True):
            conn = Mock()
            conn.recv.return_value = (
                response(0x0100, 1321, 17)
                + response(0x0105, 1322, 17)
                + response(0x0105, 1321, 17)
                + response(0x0100, 0, 12345)
                + response(0x0105, 1321, 17)
            )
            session = vbus.VBusSession(conn)
            self.assertEqual(
                session.write_verified(ADDRESS, 1321, 17, 12345, save=save, subindex=5),
                17,
            )
            sent = [
                vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list
            ]
            self.assertEqual(
                [p.command for p in sent],
                [0x0405 if save else 0x0205, 0x0300, 0x0305],
            )
            for invalid in (-1, 128, True, 1.5):
                with self.assertRaises(vbus.VBusError):
                    session.write_verified(ADDRESS, 1321, 17, 12345, subindex=invalid)
            self.assertEqual(conn.sendall.call_count, 3)

    def test_persistent_save_timeout_never_retries(self):
        conn = Mock()
        conn.recv.side_effect = TimeoutError()
        session = vbus.VBusSession(conn)
        with self.assertRaisesRegex(vbus.VBusError, "write outcome uncertain"):
            session.write_verified(ADDRESS, 1321, 2, 12345, save=True)
        self.assertEqual(conn.sendall.call_count, 1)
        self.assertEqual(
            vbus.Datagram.decode(conn.sendall.call_args.args[0]).command, 0x0400
        )

    def test_persistent_send_failure_is_uncertain(self):
        conn = Mock()
        conn.sendall.side_effect = OSError()
        session = vbus.VBusSession(conn)
        with self.assertRaisesRegex(vbus.VBusError, "write outcome uncertain"):
            session.write_verified(ADDRESS, 1321, 2, 12345, save=True)
        self.assertEqual(conn.sendall.call_count, 1)


class ObservationTests(unittest.TestCase):
    def test_read_batch_preserves_zero_missing_refused_and_other_values(self):
        conn = Mock()
        names = ("Schema", "Missing", "Refused", NAME)
        conn.recv.return_value = b"".join(
            (
                response(0x0100, 86, vbus.parameter_hash(names[0])),
                response(0x1101, 0, vbus.parameter_hash(names[1])),
                response(0x0100, 99, vbus.parameter_hash(names[2])),
                response(0x0100, 2019, vbus.parameter_hash(names[3])),
                response(0x0100, 0, 12345),
                response(0x0100, 86, 0),
                response(0x4300, 99),
                response(0x0100, 2019, 2),
                response(0x0100, 0, 12345),
            )
        )
        result = vbus.VBusSession(conn).read_parameter_observations(
            ADDRESS, names, 12345
        )
        self.assertEqual(
            result,
            {
                "Schema": vbus.ParameterObservation(86, 0, "read"),
                "Missing": vbus.ParameterObservation(None, None, "not_resolved"),
                "Refused": vbus.ParameterObservation(99, None, "read_refused"),
                NAME: vbus.ParameterObservation(2019, 2, "read"),
            },
        )
        sent = [vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list]
        self.assertTrue(all(p.command in (0x1100, 0x0300) for p in sent))

    def test_guarded_read_rejects_changed_selector_without_losing_sibling(self):
        names = {"Selector": 60, "Proxy": 224, NAME: 2019}
        for after in (0, 1):
            conn = Mock()
            conn.recv.return_value = b"".join(
                (
                    response(0x0100, 60, vbus.parameter_hash("Selector")),
                    response(0x0100, 224, vbus.parameter_hash("Proxy")),
                    response(0x0100, 2019, vbus.parameter_hash(NAME)),
                    response(0x0100, 0, 12345),
                    response(0x0100, 60, 0),
                    response(0x0100, 224, 371),
                    response(0x0100, 2019, 2),
                    response(0x0100, 60, after),
                    response(0x0100, 0, 12345),
                )
            )
            result = vbus.VBusSession(conn).read_parameter_observations(
                ADDRESS,
                names,
                12345,
                expected=names,
                stable={"Selector": ("Proxy",)},
            )
            self.assertEqual(
                result["Proxy"],
                vbus.ParameterObservation(
                    224,
                    371 if after == 0 else None,
                    "read" if after == 0 else "read_refused",
                ),
            )
            self.assertEqual(result[NAME], vbus.ParameterObservation(2019, 2, "read"))
            sent = [
                vbus.Datagram.decode(call.args[0])
                for call in conn.sendall.call_args_list
            ]
            self.assertTrue(all(packet.command in (0x1100, 0x0300) for packet in sent))
            self.assertEqual(
                [packet.index for packet in sent if packet.command == 0x0300],
                [0, 60, 224, 2019, 60, 0],
            )

    def test_layout_mismatch_is_not_read(self):
        conn = Mock()
        conn.recv.return_value = b"".join(
            (
                response(0x1101, 86, vbus.parameter_hash("Schema")),
                response(0x1101, 55, vbus.parameter_hash(NAME)),
                response(0x0100, 0, 12345),
                response(0x0100, 86, 1),
                response(0x0100, 0, 12345),
            )
        )
        result = vbus.VBusSession(conn).read_parameter_observations(
            ADDRESS, {NAME: 2019}, 12345, expected={NAME: 2019}, schema=86
        )
        self.assertEqual(
            result[NAME], vbus.ParameterObservation(55, None, "layout_mismatch")
        )
        sent = [vbus.Datagram.decode(c.args[0]) for c in conn.sendall.call_args_list]
        self.assertNotIn(55, [p.index for p in sent if p.command == 0x0300])
        self.assertEqual(len(sent), 5)

    def test_changeset_change_invalidates_batch(self):
        conn = Mock()
        conn.recv.return_value = (
            response(0x0100, 86, vbus.parameter_hash("Schema"))
            + response(0x0100, 0, 12345)
            + response(0x0100, 86, 0)
            + response(0x0100, 0, 12346)
        )
        with self.assertRaisesRegex(vbus.VBusError, "changeset changed"):
            vbus.VBusSession(conn).read_parameter_observations(
                ADDRESS, ["Schema"], 12345
            )

    def test_transport_error_is_not_refusal(self):
        conn = Mock()
        conn.recv.side_effect = TimeoutError()
        with self.assertRaises(vbus.VBusTransientError) as raised:
            vbus.VBusSession(conn).read_parameter_observations(
                ADDRESS, ["Schema"], 12345, expected={"Schema": 86}
            )
        self.assertEqual(
            raised.exception.evidence(),
            {"phase": "response", "command": "0x1100", "reference_index": 86},
        )
        self.assertEqual(conn.sendall.call_count, 3)
