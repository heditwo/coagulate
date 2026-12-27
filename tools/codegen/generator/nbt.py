"""Network NBT bytes (reader and writer for Registry Data entries) and the Java HashMap order."""

import struct

from .common import check, GenError


TAG_END, TAG_BYTE, TAG_SHORT, TAG_INT, TAG_LONG, TAG_FLOAT, TAG_DOUBLE = 0, 1, 2, 3, 4, 5, 6

TAG_BYTE_ARRAY, TAG_STRING, TAG_LIST, TAG_COMPOUND, TAG_INT_ARRAY, TAG_LONG_ARRAY = 7, 8, 9, 10, 11, 12


def mutf8(s):
    out = bytearray()
    for ch in s:
        cp = ord(ch)
        units = [cp] if cp < 0x10000 else [0xD800 + ((cp - 0x10000) >> 10), 0xDC00 + ((cp - 0x10000) & 0x3FF)]
        for u in units:
            if 0 < u < 0x80:
                out.append(u)
            elif u < 0x800:
                out += bytes([0xC0 | (u >> 6), 0x80 | (u & 0x3F)])
            else:
                out += bytes([0xE0 | (u >> 12), 0x80 | ((u >> 6) & 0x3F), 0x80 | (u & 0x3F)])
    check(len(out) < 65536, "NBT string too long")
    return bytes(out)


def java_hash(s):
    h = 0
    units = s.encode("utf-16-be")
    for i in range(0, len(units), 2):
        h = (31 * h + ((units[i] << 8) | units[i + 1])) & 0xFFFFFFFF
    return h


def hash_map_order(keys):
    """Iteration order of a java.util.HashMap filled with keys in this order (default capacity)."""
    capacity = 16
    while len(keys) > capacity * 3 // 4:
        capacity *= 2

    def bucket(k):
        h = java_hash(k)
        return (h ^ (h >> 16)) & (capacity - 1)

    return [k for _, k in sorted(enumerate(keys), key=lambda ik: (bucket(ik[1]), ik[0]))]


def is_wrapper(tag):
    return tag[0] == TAG_COMPOUND and len(tag[1]) == 1 and tag[1][0][0] == ""


def write_payload(out, tag):
    t, v = tag
    if t == TAG_BYTE:
        out += struct.pack(">b", v)
    elif t == TAG_INT:
        out += struct.pack(">i", v)
    elif t == TAG_LONG:
        out += struct.pack(">q", v)
    elif t == TAG_FLOAT:
        out += struct.pack(">f", v)
    elif t == TAG_DOUBLE:
        out += struct.pack(">d", v)
    elif t == TAG_INT_ARRAY:
        out += struct.pack(">i", len(v)) + b"".join(struct.pack(">i", x) for x in v)
    elif t == TAG_STRING:
        b = mutf8(v)
        out += struct.pack(">H", len(b)) + b
    elif t == TAG_COMPOUND:
        for k, x in v:
            out.append(x[0])
            kb = mutf8(k)
            out += struct.pack(">H", len(kb)) + kb
            write_payload(out, x)
        out.append(TAG_END)
    elif t == TAG_LIST:
        kinds = {x[0] for x in v}
        if not v:
            elem = TAG_END
        elif len(kinds) == 1:
            elem = v[0][0]
        else:
            elem = TAG_COMPOUND
        out.append(elem)
        out += struct.pack(">i", len(v))
        for x in v:
            if elem == TAG_COMPOUND and (x[0] != TAG_COMPOUND or is_wrapper(x)):
                x = (TAG_COMPOUND, [("", x)])
            write_payload(out, x)
    else:
        raise GenError("cannot write tag %d" % t)


def read_nbt(data):
    """Decode network NBT to a typed tree: (tag type, value), compounds as lists of (key, tag)."""
    pos = [0]

    def take(n):
        check(pos[0] + n <= len(data), "NBT truncated")
        b = data[pos[0]:pos[0] + n]
        pos[0] += n
        return b

    def mstr():
        n = struct.unpack(">H", take(2))[0]
        return take(n).decode("utf-8", errors="surrogatepass")

    scalar = {TAG_BYTE: ">b", TAG_SHORT: ">h", TAG_INT: ">i", TAG_LONG: ">q", TAG_FLOAT: ">f", TAG_DOUBLE: ">d"}

    def payload(t):
        if t in scalar:
            return (t, struct.unpack(scalar[t], take(struct.calcsize(scalar[t])))[0])
        if t == TAG_STRING:
            return (t, mstr())
        if t == TAG_INT_ARRAY:
            n = struct.unpack(">i", take(4))[0]
            return (t, list(struct.unpack(">%di" % n, take(4 * n))))
        if t == TAG_COMPOUND:
            entries = []
            while True:
                k = take(1)[0]
                if k == TAG_END:
                    return (t, entries)
                name = mstr()
                entries.append((name, payload(k)))
        if t == TAG_LIST:
            e = take(1)[0]
            n = struct.unpack(">i", take(4))[0]
            items = [payload(e) for _ in range(n)]
            if e == TAG_COMPOUND:
                items = [x[1][0][1] if is_wrapper(x) else x for x in items]
            return (t, items)
        raise GenError("cannot read tag %d" % t)

    v = payload(take(1)[0])
    check(pos[0] == len(data), "NBT has trailing bytes")
    return v
