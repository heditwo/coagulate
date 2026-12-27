"""Reads and writes NBT and Anvil region files, enough to edit a saved chunk for oracle runs.

NBT values are kept with their tag types so that a read and a write give the same bytes:
`Tag(type_id, value)`, where compounds are ordered lists of (name, Tag), lists are
`ListValue(element_type, [Tag, ...])`, and arrays are Python lists of ints.
Strings use Java's modified UTF-8, as vanilla writes them.
"""
import struct
import zlib
import gzip
from collections import namedtuple

END, BYTE, SHORT, INT, LONG, FLOAT, DOUBLE, BYTE_ARRAY, STRING, LIST, COMPOUND, INT_ARRAY, LONG_ARRAY = range(13)

Tag = namedtuple("Tag", "type value")
ListValue = namedtuple("ListValue", "element_type items")

_SCALARS = {BYTE: ">b", SHORT: ">h", INT: ">i", LONG: ">q", FLOAT: ">f", DOUBLE: ">d"}


class NbtError(Exception):
    pass


def encode_mutf8(text):
    """Java's modified UTF-8: UTF-16 code units, each in 1 to 3 bytes; NUL as C0 80. Lone
    surrogates are kept, as Java writes them."""
    raw = text.encode("utf-16-be", errors="surrogatepass")
    out = bytearray()
    for unit in struct.unpack(">%dH" % (len(raw) // 2), raw):
        if 0x0001 <= unit <= 0x007F:
            out.append(unit)
        elif unit <= 0x07FF:
            out += bytes([0xC0 | (unit >> 6), 0x80 | (unit & 0x3F)])
        else:
            out += bytes([0xE0 | (unit >> 12), 0x80 | ((unit >> 6) & 0x3F), 0x80 | (unit & 0x3F)])
    return bytes(out)


def _continuation(data, i):
    if i >= len(data):
        raise NbtError("truncated modified UTF-8")
    b = data[i]
    if b & 0xC0 != 0x80:
        raise NbtError("bad continuation byte %#x in modified UTF-8" % b)
    return b & 0x3F


def decode_mutf8(data):
    """Decodes Java's modified UTF-8 (as DataInputStream.readUTF): 1, 2 or 3 byte forms with
    10xxxxxx continuation bytes; truncated input, bad continuation bytes and 4-byte forms fail."""
    units = []
    i = 0
    while i < len(data):
        b = data[i]
        if b < 0x80:
            units.append(b)
            i += 1
        elif b & 0xE0 == 0xC0:
            units.append(((b & 0x1F) << 6) | _continuation(data, i + 1))
            i += 2
        elif b & 0xF0 == 0xE0:
            units.append(((b & 0x0F) << 12) | (_continuation(data, i + 1) << 6) | _continuation(data, i + 2))
            i += 3
        else:
            raise NbtError("bad modified UTF-8 byte %#x" % b)
    return struct.pack(">%dH" % len(units), *units).decode("utf-16-be", errors="surrogatepass")


class _Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, n):
        if n < 0 or self.pos + n > len(self.data):
            raise NbtError("truncated NBT at %d" % self.pos)
        b = self.data[self.pos:self.pos + n]
        self.pos += n
        return b

    def unpack(self, fmt):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def string(self):
        return decode_mutf8(self.take(self.unpack(">H")))

    def payload(self, t, depth=0):
        if depth > 512:
            raise NbtError("NBT too deep")
        if t in _SCALARS:
            return self.unpack(_SCALARS[t])
        if t == BYTE_ARRAY:
            n = self.unpack(">i")
            return list(struct.unpack(">%db" % n, self.take(n)))
        if t == STRING:
            return self.string()
        if t == LIST:
            et = self.unpack(">b")
            n = self.unpack(">i")
            if n < 0:
                raise NbtError("negative list length")
            return ListValue(et, [Tag(et, self.payload(et, depth + 1)) for _ in range(n)])
        if t == COMPOUND:
            items = []
            while True:
                et = self.unpack(">b")
                if et == END:
                    return items
                name = self.string()
                items.append((name, Tag(et, self.payload(et, depth + 1))))
        if t == INT_ARRAY:
            n = self.unpack(">i")
            return list(struct.unpack(">%di" % n, self.take(4 * n)))
        if t == LONG_ARRAY:
            n = self.unpack(">i")
            return list(struct.unpack(">%dq" % n, self.take(8 * n)))
        raise NbtError("unknown tag type %d" % t)


def read_named(data):
    """Reads a named root tag; answers (name, Tag). Trailing bytes are an error."""
    r = _Reader(data)
    t = r.unpack(">b")
    if t == END:
        raise NbtError("root tag is END")
    name = r.string()
    tag = Tag(t, r.payload(t))
    if r.pos != len(data):
        raise NbtError("%d trailing bytes" % (len(data) - r.pos))
    return name, tag


def _write_payload(out, tag):
    t, v = tag
    if t in _SCALARS:
        out += struct.pack(_SCALARS[t], v)
    elif t == BYTE_ARRAY:
        out += struct.pack(">i", len(v)) + struct.pack(">%db" % len(v), *v)
    elif t == STRING:
        b = encode_mutf8(v)
        out += struct.pack(">H", len(b)) + b
    elif t == LIST:
        out += struct.pack(">bi", v.element_type, len(v.items))
        for item in v.items:
            _write_payload(out, item)
    elif t == COMPOUND:
        for name, item in v:
            out += struct.pack(">b", item.type)
            b = encode_mutf8(name)
            out += struct.pack(">H", len(b)) + b
            _write_payload(out, item)
        out += b"\x00"
    elif t == INT_ARRAY:
        out += struct.pack(">i", len(v)) + struct.pack(">%di" % len(v), *v)
    elif t == LONG_ARRAY:
        out += struct.pack(">i", len(v)) + struct.pack(">%dq" % len(v), *v)
    else:
        raise NbtError("unknown tag type %d" % t)


def write_named(name, tag):
    out = bytearray(struct.pack(">b", tag.type))
    b = encode_mutf8(name)
    out += struct.pack(">H", len(b)) + b
    _write_payload(out, tag)
    return bytes(out)


def get(compound_tag, key):
    """The child tag of a compound tag, or None."""
    if compound_tag.type != COMPOUND:
        raise NbtError("not a compound")
    for name, item in compound_tag.value:
        if name == key:
            return item
    return None


def put(compound_tag, key, value):
    """Replaces or appends a child of a compound tag (in place, keeping the order)."""
    items = compound_tag.value
    for i, (name, _) in enumerate(items):
        if name == key:
            items[i] = (key, value)
            return
    items.append((key, value))


SECTOR = 4096


def region_file_name(cx, cz):
    return "r.%d.%d.mca" % (cx >> 5, cz >> 5)


def _location(header, cx, cz):
    i = 4 * ((cx & 31) + (cz & 31) * 32)
    entry = struct.unpack(">I", header[i:i + 4])[0]
    return i, entry >> 8, entry & 0xFF


def read_chunk(path, cx, cz):
    """The chunk's root (name, Tag) from a region file, or None when the chunk is absent."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise NbtError("cannot read %s: %s" % (path, e))
    if len(data) < 2 * SECTOR:
        raise NbtError("region file shorter than its header")
    _, offset, count = _location(data, cx, cz)
    if offset == 0:
        return None
    start = offset * SECTOR
    if start + 5 > len(data):
        raise NbtError("chunk outside the file")
    length = struct.unpack(">I", data[start:start + 4])[0]
    kind = data[start + 4]
    if kind & 0x80:
        raise NbtError("chunk stored in an external file")
    if length < 1 or start + 4 + length > len(data) or length + 4 > count * SECTOR:
        raise NbtError("bad chunk length")
    payload = data[start + 5:start + 4 + length]
    if kind == 2:
        raw = zlib.decompress(payload)
    elif kind == 1:
        raw = gzip.decompress(payload)
    elif kind == 3:
        raw = payload
    else:
        raise NbtError("unknown compression %d" % kind)
    return read_named(raw)


def write_chunk(path, cx, cz, name, tag):
    """Writes the chunk back with zlib compression: in its sectors when it fits, else at the end."""
    with open(path, "rb") as f:
        data = bytearray(f.read())
    i, offset, count = _location(data, cx, cz)
    payload = zlib.compress(write_named(name, tag))
    blob = struct.pack(">IB", len(payload) + 1, 2) + payload
    needed = (len(blob) + SECTOR - 1) // SECTOR
    if needed > 255:
        raise NbtError("chunk too large for the region file")
    blob += b"\x00" * (needed * SECTOR - len(blob))
    if offset != 0 and needed <= count:
        data[offset * SECTOR:offset * SECTOR + len(blob)] = blob
        new_offset, new_count = offset, count
    else:
        if len(data) % SECTOR:
            data += b"\x00" * (SECTOR - len(data) % SECTOR)
        new_offset, new_count = len(data) // SECTOR, needed
        data += blob
    data[i:i + 4] = struct.pack(">I", (new_offset << 8) | new_count)
    with open(path, "wb") as f:
        f.write(data)

def to_snbt(tag):
    """A readable SNBT form of a tag, for evidence files."""
    t, v = tag
    if t == BYTE:
        return "%db" % v
    if t == SHORT:
        return "%ds" % v
    if t == INT:
        return "%d" % v
    if t == LONG:
        return "%dL" % v
    if t == FLOAT:
        return "%rf" % v
    if t == DOUBLE:
        return "%rd" % v
    if t == STRING:
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if t == BYTE_ARRAY:
        return "[B;" + ",".join("%db" % x for x in v) + "]"
    if t == INT_ARRAY:
        return "[I;" + ",".join("%d" % x for x in v) + "]"
    if t == LONG_ARRAY:
        return "[L;" + ",".join("%dL" % x for x in v) + "]"
    if t == LIST:
        return "[" + ",".join(to_snbt(i) for i in v.items) + "]"
    if t == COMPOUND:
        return "{" + ",".join("%s:%s" % (k, to_snbt(i)) for k, i in v) + "}"
    raise NbtError("unknown tag type %d" % t)
