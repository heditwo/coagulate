"""Tests for the JDWP client with a scripted fake VM. Run: python3 -m unittest harness.probe.test_jdwp"""

import socket
import struct
import threading
import unittest
from unittest import mock

from harness.probe import jdwp


def reply(packet_id: int, body: bytes, error: int = 0) -> bytes:
    return struct.pack(">iiBH", 11 + len(body), packet_id, 0x80, error) + body


def event(body: bytes) -> bytes:
    return struct.pack(">iiBBB", 11 + len(body), 900, 0, 64, 100) + body


class FakeVm(threading.Thread):
    """Answers each command with the next scripted reply body (and sends scripted events first)."""

    def __init__(self, server: socket.socket, script: list):
        super().__init__(daemon=True)
        self.server, self.script, self.commands = server, script, []

    def read(self, count: int) -> bytes:
        data = b""
        while len(data) < count:
            data += self.server.recv(count - len(data))
        return data

    def run(self) -> None:
        self.server.sendall(self.read(14))
        for item in self.script:
            if item[0] == "event":
                self.server.sendall(event(item[1]))
                continue
            length, packet_id, _, command_set, command = struct.unpack(">iiBBB", self.read(11))
            data = self.read(length - 11)
            self.commands.append((command_set, command, data))
            self.server.sendall(reply(packet_id, item[1], item[2] if len(item) > 2 else 0))


def connect(script: list, test: unittest.TestCase):
    client, server = socket.socketpair()
    test.addCleanup(client.close)
    test.addCleanup(server.close)
    vm = FakeVm(server, [("reply", struct.pack(">iiiii", 8, 8, 8, 8, 8))] + script)
    vm.start()
    with mock.patch.object(jdwp.socket, "create_connection", lambda *a, **k: client):
        return jdwp.Jdwp("vm", 5005), vm


class JdwpTest(unittest.TestCase):
    def test_breakpoint_and_frame_values(self):
        location = bytes([1]) + (7).to_bytes(8, "big") + (9).to_bytes(8, "big") + struct.pack(">q", 0)
        breakpoint_event = bytes([1]) + struct.pack(">i", 1) + bytes([jdwp.BREAKPOINT]) + struct.pack(">i", 3) \
            + (5).to_bytes(8, "big") + location
        frames = struct.pack(">i", 1) + (11).to_bytes(8, "big") + location
        values = struct.pack(">i", 3) + b"L" + (77).to_bytes(8, "big") + b"I" + struct.pack(">i", -16) + b"I" + struct.pack(">i", 3)
        vm, fake = connect([("reply", struct.pack(">i", 3)), ("event", breakpoint_event),
                            ("reply", frames), ("reply", values)], self)
        self.assertEqual(vm.breakpoint(7, 9), 3)
        [(kind, request, thread, where)] = vm.next_event()
        self.assertEqual((kind, request, thread, where), (jdwp.BREAKPOINT, 3, 5, (1, 7, 9, 0)))
        self.assertEqual(vm.frame_values(thread, [(0, "L"), (1, "I"), (2, "I")]), [77, -16, 3])
        set_command = fake.commands[1]
        self.assertEqual(set_command[:2], (15, 1))
        self.assertEqual(set_command[2][:2], bytes([jdwp.BREAKPOINT, jdwp.SUSPEND_EVENT_THREAD]))

    def test_error_reply_and_short_reply(self):
        vm, _ = connect([("reply", b"", 41)], self)
        with self.assertRaisesRegex(jdwp.JdwpError, "error 41"):
            vm.class_by_signature("LMissing;")
        with self.assertRaises(jdwp.JdwpError):
            jdwp.Buffer(b"\x00\x01", vm.sizes).int()

    def test_methods_and_fields(self):
        def entry(ident, name, signature):
            return (ident).to_bytes(8, "big") + struct.pack(">i", len(name)) + name.encode() \
                + struct.pack(">i", len(signature)) + signature.encode() + struct.pack(">i", 0)
        methods = struct.pack(">i", 1) + entry(4, "scheduleCandidate", "(IIILjava/util/function/Supplier;)V")
        fields = struct.pack(">i", 2) + entry(1, "radius", "I") + entry(2, "offset", "I")
        vm, _ = connect([("reply", methods), ("reply", fields)], self)
        self.assertEqual(vm.methods(7), {("scheduleCandidate", "(IIILjava/util/function/Supplier;)V"): 4})
        self.assertEqual(vm.fields(7), {"radius": 1, "offset": 2})


if __name__ == "__main__":
    unittest.main()
