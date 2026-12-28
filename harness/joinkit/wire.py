"""Minecraft Java Edition wire primitives for the harness. Standard library only.

Readers raise DecodeError on malformed input, so that a bad packet from a server under test
becomes a test failure with a clear message.
"""

import json
import os
import re
import socket
import struct
import typing
import uuid
import zlib

MAX_FRAME = (1 << 21) - 1
MAX_UNCOMPRESSED = 1 << 23


class DecodeError(Exception):
    pass


class Unsupported(DecodeError):
    """The packet is valid as far as the harness can tell, but uses a structure that the harness does
    not decode (for example an item stack with data components). It is reported, not failed."""


def encode_varint(value: int) -> bytes:
    value &= 0xFFFFFFFF
    out = bytearray()
    while True:
        if value & ~0x7F == 0:
            out.append(value)
            return bytes(out)
        out.append((value & 0x7F) | 0x80)
        value >>= 7


def encode_varlong(value: int) -> bytes:
    value &= 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while True:
        if value & ~0x7F == 0:
            out.append(value)
            return bytes(out)
        out.append((value & 0x7F) | 0x80)
        value >>= 7


def encode_string(text: str) -> bytes:
    raw = text.encode()
    return encode_varint(len(raw)) + raw


def offline_uuid(name: str) -> uuid.UUID:
    raw = bytearray(__import__("hashlib").md5(("OfflinePlayer:" + name).encode()).digest())
    raw[6] = (raw[6] & 0x0F) | 0x30
    raw[8] = (raw[8] & 0x3F) | 0x80
    return uuid.UUID(bytes=bytes(raw))


class Reader:
    def __init__(self, data: bytes, offset: int = 0, *, unique_nbt_keys: bool = False):
        self.data = data
        self.pos = offset
        self.unique_nbt_keys = unique_nbt_keys

    def remaining(self) -> int:
        return len(self.data) - self.pos

    def take(self, count: int) -> bytes:
        if count < 0 or count > self.remaining():
            raise DecodeError(f"need {count} bytes at offset {self.pos}, have {self.remaining()}")
        chunk = self.data[self.pos:self.pos + count]
        self.pos += count
        return chunk

    def end(self, what: str) -> None:
        if self.remaining():
            raise DecodeError(f"{what}: {self.remaining()} trailing bytes at offset {self.pos}")

    def varint(self) -> int:
        value = 0
        for position in range(5):
            byte = self.take(1)[0]
            value |= (byte & 0x7F) << (7 * position)
            if not byte & 0x80:
                return value - (1 << 32) if value & 0x80000000 else value
        raise DecodeError("VarInt is longer than 5 bytes")

    def varlong(self) -> int:
        value = 0
        for position in range(10):
            byte = self.take(1)[0]
            value |= (byte & 0x7F) << (7 * position)
            if not byte & 0x80:
                return value - (1 << 64) if value & (1 << 63) else value
        raise DecodeError("VarLong is longer than 10 bytes")

    def count(self, limit: int = 1 << 20) -> int:
        value = self.varint()
        if value < 0 or value > limit:
            raise DecodeError(f"bad count {value} (limit {limit})")
        return value

    def _unpack(self, fmt: str):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def bool(self) -> bool:
        value = self.take(1)[0]
        if value > 1:
            raise DecodeError(f"bad boolean {value}")
        return value == 1

    def byte(self) -> int:
        return self._unpack(">b")

    def ubyte(self) -> int:
        return self._unpack(">B")

    def short(self) -> int:
        return self._unpack(">h")

    def ushort(self) -> int:
        return self._unpack(">H")

    def int(self) -> int:
        return self._unpack(">i")

    def long(self) -> int:
        return self._unpack(">q")

    def float(self) -> float:
        return self._unpack(">f")

    def double(self) -> float:
        return self._unpack(">d")

    def uuid(self) -> uuid.UUID:
        return uuid.UUID(bytes=self.take(16))

    def string(self, max_chars: int = 32767) -> str:
        length = self.count(max_chars * 3)
        try:
            text = self.take(length).decode()
        except UnicodeDecodeError as error:
            raise DecodeError(f"bad UTF-8 string: {error}") from None
        if len(text) > max_chars:
            raise DecodeError(f"string has {len(text)} characters, limit {max_chars}")
        return text

    def identifier(self) -> str:
        text = self.string(32767)
        namespace, _, path = text.rpartition(":")
        allowed_ns = set("abcdefghijklmnopqrstuvwxyz0123456789_-.")
        if not path or any(c not in allowed_ns for c in namespace) or any(c not in allowed_ns | {"/"} for c in path):
            raise DecodeError(f"bad identifier {text!r}")
        return text

    def bytes_prefixed(self, limit: int = MAX_UNCOMPRESSED) -> bytes:
        return self.take(self.count(limit))

    def position(self) -> tuple[int, int, int]:
        value = self._unpack(">q")

        def signed(bits: int, width: int) -> int:
            return bits - (1 << width) if bits & (1 << (width - 1)) else bits

        return value >> 38, signed(value & 0xFFF, 12), signed((value >> 12) & 0x3FFFFFF, 26)

    def optional(self, read):
        return read() if self.bool() else None

    def array(self, read, limit: int = 1 << 20) -> list:
        return [read() for _ in range(self.count(limit))]

    def nbt(self, allow_end: bool = False):
        """Network NBT: a type byte, then an unnamed payload."""
        kind = self.ubyte()
        if kind == 0:
            if allow_end:
                return None
            raise DecodeError("NBT root is TAG_End")
        return _nbt_payload(self, kind, 0)


def _compound_key(r: Reader, fields: dict) -> str:
    name = _nbt_string(r)
    if r.unique_nbt_keys and name in fields:
        raise DecodeError(f"duplicate NBT key {name!r}")
    return name


def _nbt_payload(r: Reader, kind: int, depth: int):
    if depth > 512:
        raise DecodeError("NBT is nested too deep")
    if kind == 1:
        return r.byte()
    if kind == 2:
        return r.short()
    if kind == 3:
        return r.int()
    if kind == 4:
        return r.long()
    if kind == 5:
        return r.float()
    if kind == 6:
        return r.double()
    if kind == 7:
        return list(r.take(_nbt_len(r)))
    if kind == 8:
        return _nbt_string(r)
    if kind == 9:
        item = r.ubyte()
        length = r.int()
        if length < 0 or length > 1 << 24:
            raise DecodeError(f"bad NBT list length {length}")
        if item == 0 and length:
            raise DecodeError("NBT list of TAG_End is not empty")
        return [_nbt_payload(r, item, depth + 1) for _ in range(length)]
    if kind == 10:
        out = {}
        while True:
            item = r.ubyte()
            if item == 0:
                return out
            name = _compound_key(r, out)
            out[name] = _nbt_payload(r, item, depth + 1)
    if kind == 11:
        return [struct.unpack(">i", r.take(4))[0] for _ in range(_nbt_len(r))]
    if kind == 12:
        return [struct.unpack(">q", r.take(8))[0] for _ in range(_nbt_len(r))]
    raise DecodeError(f"bad NBT tag type {kind}")


NBT_TYPES = (None, "byte", "short", "int", "long", "float", "double", "byte_array", "string", "list", "compound",
             "int_array", "long_array")


class Tag(typing.NamedTuple):
    """One NBT tag with its type kept: number width, array kind, list element type (also for an empty
    list) and the order of list elements and compound entries. A compound's value is a dict of Tag, a list's
    value is a list of Tag, an array's value is a list of int (byte arrays signed, as in the file)."""
    type: str
    value: object
    element: str | None = None


def typed_nbt_payload(r: Reader, kind: int, depth: int = 0) -> Tag:
    if depth > 512:
        raise DecodeError("NBT is nested too deep")
    if kind == 9:
        item = r.ubyte()
        length = r.int()
        if length < 0 or length > 1 << 24:
            raise DecodeError(f"bad NBT list length {length}")
        if item == 0 and length:
            raise DecodeError("NBT list of TAG_End is not empty")
        if item >= len(NBT_TYPES):
            raise DecodeError(f"bad NBT tag type {item}")
        return Tag("list", [typed_nbt_payload(r, item, depth + 1) for _ in range(length)], NBT_TYPES[item] or "end")
    if kind == 10:
        out = {}
        while True:
            item = r.ubyte()
            if item == 0:
                return Tag("compound", out)
            name = _compound_key(r, out)
            out[name] = typed_nbt_payload(r, item, depth + 1)
    if kind == 7:
        return Tag("byte_array", [b - 256 if b > 127 else b for b in r.take(_nbt_len(r))])
    if 1 <= kind < len(NBT_TYPES):
        return Tag(NBT_TYPES[kind], _nbt_payload(r, kind, depth))
    raise DecodeError(f"bad NBT tag type {kind}")


def _nbt_len(r: Reader) -> int:
    length = r.int()
    if length < 0 or length > r.remaining():
        raise DecodeError(f"bad NBT array length {length}")
    return length


def _nbt_string(r: Reader) -> str:
    raw = r.take(r.ushort())
    try:
        return raw.decode("utf-8", errors="surrogatepass")
    except UnicodeDecodeError as error:
        raise DecodeError(f"bad NBT string: {error}") from None


BARRIER_TEXT = re.compile(r"(harness|suite)-barrier-(0|[1-9][0-9]{0,18})", re.ASCII)


def barrier_marker(body: bytes) -> tuple[str, int] | None:
    """(driver, value) when a System Chat packet (body with its packet id) is exactly a step barrier
    marker: the text component is one String tag that is the whole marker text, and overlay is false.
    Anything else (text around it, a styled component, the action bar) is not a marker."""
    r = Reader(body)
    try:
        r.varint()
        if r.ubyte() != 8:
            return None
        text = _nbt_string(r)
        overlay = r.ubyte()
    except DecodeError:
        return None
    if overlay != 0 or r.remaining():
        return None
    match = BARRIER_TEXT.fullmatch(text)
    if not match or str(int(match.group(2))) != match.group(2):
        # Only the canonical ASCII decimal spelling that the harness sends (no leading zeros, no other
        # digit forms that Python's int() would read).
        return None
    return match.group(1), int(match.group(2))


def text_of(component) -> str:
    """Plain text of a text component (NBT or JSON form)."""
    if component is None:
        return ""
    if isinstance(component, str):
        return component
    if isinstance(component, list):
        return "".join(text_of(c) for c in component)
    if isinstance(component, dict):
        out = component.get("text", "")
        if "translate" in component:
            out += component["translate"]
            args = component.get("with")
            if args:
                out += "(" + ", ".join(text_of(a) for a in args) + ")"
        for extra in component.get("extra", []):
            out += text_of(extra)
        return out
    return str(component)


def read_exact(sock: socket.socket, count: int) -> bytes:
    data = bytearray()
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise EOFError("connection closed")
        data.extend(chunk)
    return bytes(data)


def read_raw_frame(sock: socket.socket) -> tuple[bytes, bytes]:
    """Returns (length prefix bytes, frame body bytes) exactly as they were on the wire."""
    prefix = bytearray()
    length = 0
    for position in range(3):
        byte = sock.recv(1)
        if not byte:
            if not prefix:
                raise EOFError("connection closed")
            raise DecodeError("connection closed inside a frame length")
        prefix += byte
        length |= (byte[0] & 0x7F) << (7 * position)
        if not byte[0] & 0x80:
            break
    else:
        raise DecodeError("frame length is longer than 3 bytes")
    return bytes(prefix), read_exact(sock, length)


def unpack_body(frame: bytes, threshold: int | None) -> bytes:
    """Converts a frame body to packet ID + data. threshold is None while compression is off."""
    if threshold is None:
        return frame
    r = Reader(frame)
    data_length = r.varint()
    rest = frame[r.pos:]
    if data_length == 0:
        return rest
    if data_length < 0 or data_length > MAX_UNCOMPRESSED:
        raise DecodeError(f"bad uncompressed length {data_length}")
    if data_length < threshold:
        raise DecodeError(f"compressed packet of {data_length} bytes is below threshold {threshold}")
    try:
        inflater = zlib.decompressobj()
        body = inflater.decompress(rest, data_length + 1)
    except zlib.error as error:
        raise DecodeError(f"zlib: {error}") from None
    if len(body) != data_length or not inflater.eof or inflater.unused_data:
        raise DecodeError(f"declared {data_length} uncompressed bytes, got {len(body)}")
    return body


def pack_body(body: bytes, threshold: int | None) -> bytes:
    if threshold is None:
        frame = body
    elif len(body) >= threshold:
        frame = encode_varint(len(body)) + zlib.compress(body)
    else:
        frame = b"\x00" + body
    return encode_varint(len(frame)) + frame


def split_id(body: bytes) -> tuple[int, Reader]:
    r = Reader(body)
    return r.varint(), r


def load_packet_names(path: str | None = None) -> dict:
    """Maps (state, direction, id) to a packet name from the vanilla packets report."""
    candidates = [path] if path else []
    candidates += [
        os.environ.get("COAGULATE_PACKETS_JSON", ""),
        "/reports/packets.json",
        os.path.expanduser("~/.cache/coagulate/datagen/26.4.1/generated/reports/packets.json"),
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            with open(candidate) as handle:
                report = json.load(handle)
            names = {}
            for state, directions in report.items():
                for direction, packets in directions.items():
                    short = "c2s" if direction == "serverbound" else "s2c"
                    for name, info in packets.items():
                        names[(state, short, info["protocol_id"])] = name.removeprefix("minecraft:")
            return names
    return {}


def ids_by_name(names: dict) -> dict:
    return {(state, direction, name): packet_id for (state, direction, packet_id), name in names.items()}
