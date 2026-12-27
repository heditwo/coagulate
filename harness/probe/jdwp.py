"""A small Java Debug Wire Protocol client for lab captures: breakpoints at method entry, reading the
arguments of the stopped frame by slot (the vanilla jar has no local variable tables) and the fields of an
object. Standard library only. Spec: the JDWP protocol of the JDK (version 25)."""

import socket
import struct

HANDSHAKE = b"JDWP-Handshake"
REPLY_FLAG = 0x80

# Event kinds and suspend policies (JDWP constants).
BREAKPOINT, CLASS_PREPARE = 2, 8
SUSPEND_EVENT_THREAD, SUSPEND_ALL = 1, 2
MOD_CLASS_MATCH, MOD_LOCATION_ONLY = 5, 7
TAG_CLASS = 1


class JdwpError(Exception):
    pass


class Buffer:
    def __init__(self, data: bytes, sizes: dict):
        self.data, self.pos, self.sizes = data, 0, sizes

    def take(self, count: int) -> bytes:
        if self.pos + count > len(self.data):
            raise JdwpError(f"reply too short: need {count} bytes at {self.pos} of {len(self.data)}")
        chunk = self.data[self.pos:self.pos + count]
        self.pos += count
        return chunk

    def byte(self) -> int:
        return self.take(1)[0]

    def int(self) -> int:
        return struct.unpack(">i", self.take(4))[0]

    def long(self) -> int:
        return struct.unpack(">q", self.take(8))[0]

    def string(self) -> str:
        return self.take(self.int()).decode("utf-8", "replace")

    def id(self, kind: str) -> int:
        return int.from_bytes(self.take(self.sizes[kind]), "big")

    def location(self) -> tuple:
        return self.byte(), self.id("reference"), self.id("method"), self.long()

    def value(self):
        """A tagged value: (tag, python value)."""
        tag = chr(self.byte())
        if tag in "I":
            return tag, self.int()
        if tag == "J":
            return tag, self.long()
        if tag == "Z" or tag == "B":
            return tag, self.byte()
        if tag in "SC":
            return tag, struct.unpack(">h", self.take(2))[0]
        if tag == "F":
            return tag, struct.unpack(">f", self.take(4))[0]
        if tag == "D":
            return tag, struct.unpack(">d", self.take(8))[0]
        if tag == "V":
            return tag, None
        return tag, self.id("object")


class Jdwp:
    def __init__(self, host: str, port: int, timeout: float = 120.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.sendall(HANDSHAKE)
        if self._read(len(HANDSHAKE)) != HANDSHAKE:
            raise JdwpError("no JDWP handshake")
        self.next_id = 1
        self.events: list = []
        self.sizes = {"field": 8, "method": 8, "object": 8, "reference": 8, "frame": 8}
        b = self.command(1, 7)
        self.sizes = dict(zip(("field", "method", "object", "reference", "frame"), (b.int() for _ in range(5))))

    def _read(self, count: int) -> bytes:
        data = b""
        while len(data) < count:
            chunk = self.sock.recv(count - len(data))
            if not chunk:
                raise JdwpError("connection closed")
            data += chunk
        return data

    def _packet(self) -> tuple:
        length, packet_id, flags = struct.unpack(">iiB", self._read(9))
        rest = self._read(length - 9)
        return packet_id, flags, rest

    def command(self, command_set: int, command: int, data: bytes = b"") -> Buffer:
        packet_id = self.next_id
        self.next_id += 1
        self.sock.sendall(struct.pack(">iiBBB", 11 + len(data), packet_id, 0, command_set, command) + data)
        while True:
            got_id, flags, rest = self._packet()
            if flags & REPLY_FLAG:
                if got_id != packet_id:
                    raise JdwpError(f"reply {got_id} does not answer command {packet_id}")
                error = struct.unpack(">H", rest[:2])[0]
                if error:
                    raise JdwpError(f"command {command_set}/{command} failed with JDWP error {error}")
                return Buffer(rest[2:], self.sizes)
            self.events.append(rest)

    def ident(self, kind: str, value: int) -> bytes:
        return value.to_bytes(self.sizes[kind], "big")

    @staticmethod
    def jstring(text: str) -> bytes:
        raw = text.encode()
        return struct.pack(">i", len(raw)) + raw

    def class_by_signature(self, signature: str):
        b = self.command(1, 2, self.jstring(signature))
        count = b.int()
        if not count:
            return None
        b.byte()
        return b.id("reference")

    def methods(self, class_id: int) -> dict:
        b = self.command(2, 5, self.ident("reference", class_id))
        out = {}
        for _ in range(b.int()):
            method_id, name, signature, _ = b.id("method"), b.string(), b.string(), b.int()
            out[(name, signature)] = method_id
        return out

    def fields(self, class_id: int) -> dict:
        b = self.command(2, 4, self.ident("reference", class_id))
        out = {}
        for _ in range(b.int()):
            field_id, name, _, _ = b.id("field"), b.string(), b.string(), b.int()
            out[name] = field_id
        return out

    def watch_class(self, pattern: str) -> int:
        """Class Prepare events for the class (the VM stops when it loads, so that breakpoints can be set)."""
        data = bytes([CLASS_PREPARE, SUSPEND_ALL]) + struct.pack(">i", 1) + bytes([MOD_CLASS_MATCH]) + self.jstring(pattern)
        return self.command(15, 1, data).int()

    def breakpoint(self, class_id: int, method_id: int) -> int:
        location = bytes([TAG_CLASS]) + self.ident("reference", class_id) + self.ident("method", method_id) + struct.pack(">q", 0)
        data = bytes([BREAKPOINT, SUSPEND_EVENT_THREAD]) + struct.pack(">i", 1) + bytes([MOD_LOCATION_ONLY]) + location
        return self.command(15, 1, data).int()

    def resume_all(self) -> None:
        self.command(1, 9)

    def resume(self, thread: int) -> None:
        self.command(11, 3, self.ident("object", thread))

    def frame_values(self, thread: int, slots: list) -> list:
        """The values in the given (slot, type signature) pairs of the thread's top frame."""
        b = self.command(11, 6, self.ident("object", thread) + struct.pack(">ii", 0, 1))
        if b.int() != 1:
            raise JdwpError("no frame")
        frame = b.id("frame")
        data = self.ident("object", thread) + self.ident("frame", frame) + struct.pack(">i", len(slots))
        data += b"".join(struct.pack(">i", slot) + signature.encode() for slot, signature in slots)
        b = self.command(16, 1, data)
        return [b.value()[1] for _ in range(b.int())]

    def object_fields(self, obj: int, field_ids: list) -> list:
        data = self.ident("object", obj) + struct.pack(">i", len(field_ids)) + b"".join(self.ident("field", f) for f in field_ids)
        b = self.command(9, 2, data)
        return [b.value()[1] for _ in range(b.int())]

    def next_event(self) -> list:
        """The events of the next Composite event packet: [(kind, request id, thread, extra)]."""
        while not self.events:
            packet_id, flags, rest = self._packet()
            if not flags & REPLY_FLAG:
                self.events.append(rest)
        rest = self.events.pop(0)
        command_set, command = rest[0], rest[1]
        if (command_set, command) != (64, 100):
            raise JdwpError(f"unexpected command {command_set}/{command} from the VM")
        b = Buffer(rest[2:], self.sizes)
        b.byte()
        out = []
        for _ in range(b.int()):
            kind, request = b.byte(), b.int()
            if kind == BREAKPOINT:
                thread = b.id("object")
                out.append((kind, request, thread, b.location()))
            elif kind == CLASS_PREPARE:
                thread = b.id("object")
                tag, class_id, signature, status = b.byte(), b.id("reference"), b.string(), b.int()
                out.append((kind, request, thread, (class_id, signature)))
            elif kind in (90, 99):   # VM start, VM death
                out.append((kind, request, b.id("object") if kind == 90 else None, None))
            else:
                raise JdwpError(f"unexpected event kind {kind}")
        return out
