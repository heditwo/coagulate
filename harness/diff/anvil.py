"""Reader for saved worlds: Anvil region files, chunk NBT and level.dat. Standard library only.

It reads; it does not write. Raw region bytes are never compared: the region header has timestamps
and the chunk payloads are compressed and padded.
"""

import gzip
import os
import re
import struct
import sys
import zlib


from harness.joinkit.wire import DecodeError, Reader, _nbt_payload, typed_nbt_payload

REGION_NAME = re.compile(r"r\.(0|-?[1-9][0-9]{0,7})\.(0|-?[1-9][0-9]{0,7})\.mca")


def region_coordinates(name):
    match = REGION_NAME.fullmatch(name)
    if not match:
        return None
    coords = tuple(map(int, match.groups()))
    # Each region contains 32 chunks per axis. Chunk coordinates are signed Java ints.
    if all(-(1 << 26) <= n < (1 << 26) for n in coords):
        return coords
    return None


class AnvilError(Exception):
    pass


def unwrap_lists(value):
    """NBT lists are homogeneous; since 25w09a a mixed list is saved as a list of compounds where a
    non-compound element is wrapped as {"": element}. This undoes the wrapping."""
    if isinstance(value, dict):
        return {k: unwrap_lists(v) for k, v in value.items()}
    if isinstance(value, list):
        return [unwrap_lists(v[""]) if isinstance(v, dict) and list(v) == [""] else unwrap_lists(v) for v in value]
    return value


def read_named_nbt(data: bytes, typed: bool = False):
    """The root compound as plain Python values (numbers of every width as int or float, lists and arrays
    as lists, mixed lists unwrapped), or with typed=True as harness.joinkit.wire.Tag values that keep every
    tag type and the saved form (mixed lists stay wrapped)."""
    r = Reader(data, unique_nbt_keys=True)
    kind = r.ubyte()
    if kind != 10:
        raise AnvilError(f"root tag is type {kind}, not a compound")
    r.take(r.ushort())
    value = typed_nbt_payload(r, kind) if typed else _nbt_payload(r, kind, 0)
    if r.remaining():
        raise AnvilError(f"{r.remaining()} bytes after the root tag")
    return value if typed else unwrap_lists(value)


def read_nbt_file(path: str, typed: bool = False):
    with open(path, "rb") as handle:
        data = handle.read()
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return read_named_nbt(data, typed)


def lz4_block(data: bytes, size: int) -> bytes:
    """Decompresses one raw LZ4 block (no frame)."""
    out = bytearray()
    i = 0
    while i < len(data):
        token = data[i]
        i += 1
        literal = token >> 4
        if literal == 15:
            while True:
                if i >= len(data):
                    raise AnvilError("truncated LZ4 literal length")
                extra = data[i]
                i += 1
                literal += extra
                if extra != 255:
                    break
        if literal > len(data) - i or literal > size - len(out):
            raise AnvilError("bad LZ4 literal length")
        out += data[i:i + literal]
        i += literal
        if i >= len(data):
            break
        if i + 2 > len(data):
            raise AnvilError("truncated LZ4 match offset")
        offset = data[i] | (data[i + 1] << 8)
        i += 2
        if offset == 0 or offset > len(out):
            raise AnvilError("bad LZ4 match offset")
        length = token & 15
        if length == 15:
            while True:
                if i >= len(data):
                    raise AnvilError("truncated LZ4 match length")
                extra = data[i]
                i += 1
                length += extra
                if extra != 255:
                    break
        length += 4
        if length > size - len(out):
            raise AnvilError("LZ4 match exceeds block size")
        start = len(out) - offset
        for k in range(length):
            out.append(out[start + k])
    if len(out) != size:
        raise AnvilError(f"LZ4 block gave {len(out)} bytes, expected {size}")
    return bytes(out)


def xxh32(data: bytes, seed: int) -> int:
    p1, p2, p3, p4, p5 = 2654435761, 2246822519, 3266489917, 668265263, 374761393
    mask = 0xFFFFFFFF

    def rotl(x, r):
        return ((x << r) | (x >> (32 - r))) & mask

    i, n = 0, len(data)
    if n >= 16:
        v = [(seed + p1 + p2) & mask, (seed + p2) & mask, seed & mask, (seed - p1) & mask]
        while i + 16 <= n:
            for k in range(4):
                lane = int.from_bytes(data[i:i + 4], "little")
                v[k] = (rotl((v[k] + lane * p2) & mask, 13) * p1) & mask
                i += 4
        h = (rotl(v[0], 1) + rotl(v[1], 7) + rotl(v[2], 12) + rotl(v[3], 18)) & mask
    else:
        h = (seed + p5) & mask
    h = (h + n) & mask
    while i + 4 <= n:
        h = (rotl((h + int.from_bytes(data[i:i + 4], "little") * p3) & mask, 17) * p4) & mask
        i += 4
    while i < n:
        h = (rotl((h + data[i] * p5) & mask, 11) * p1) & mask
        i += 1
    h ^= h >> 15
    h = (h * p2) & mask
    h ^= h >> 13
    h = (h * p3) & mask
    h ^= h >> 16
    return h


def lz4_java_stream(data: bytes) -> bytes:
    """Region compression type 4: the lz4-java LZ4BlockOutputStream format that vanilla writes.
    Each block: 'LZ4Block', a method byte, compressed and decompressed length and an XXH32 checksum
    (seed 0x9747B28C, low 28 bits); an empty block ends the stream."""
    out = bytearray()
    i = 0
    while True:
        if data[i:i + 8] != b"LZ4Block" or i + 21 > len(data):
            raise AnvilError("bad LZ4Block header")
        method = data[i + 8] & 0xF0
        limit = 1 << (10 + (data[i + 8] & 15))
        compressed, size, checksum = struct.unpack("<iii", data[i + 9:i + 21])
        i += 21
        if method not in (0x10, 0x20):
            raise AnvilError(f"bad LZ4Block method {method:#x}")
        if not 0 <= size <= limit or not 0 <= compressed <= len(data) - i:
            raise AnvilError("invalid LZ4Block size")
        if size == 0:
            if compressed or checksum or i != len(data):
                raise AnvilError("invalid LZ4Block terminator")
            return bytes(out)
        if not compressed or (method == 0x10 and compressed != size):
            raise AnvilError("inconsistent LZ4Block lengths")
        chunk = data[i:i + compressed]
        i += compressed
        block = chunk if method == 0x10 else lz4_block(chunk, size)
        if xxh32(block, 0x9747B28C) & 0x0FFFFFFF != checksum:
            raise AnvilError("LZ4Block checksum does not match")
        out += block


def decompress(kind: int, data: bytes) -> bytes:
    try:
        if kind in (1, 2):
            stream = zlib.decompressobj(31 if kind == 1 else 15)
            payload = stream.decompress(data)
            if not stream.eof or stream.unused_data:
                raise AnvilError("incomplete chunk stream or trailing compressed data")
            return payload
    except (OSError, EOFError, zlib.error) as error:
        raise AnvilError(f"chunk data does not decompress: {error}") from None
    if kind == 3:
        return data
    if kind == 4:
        return lz4_java_stream(data)
    raise AnvilError(f"chunk compression type {kind} is not supported")


def region_bytes(path):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError as error:
        raise AnvilError(f"{path}: {type(error).__name__}: {error}") from None


def read_region(path: str, typed: bool = False) -> dict:
    """Returns {(chunk x, chunk z): chunk NBT} for one region file."""
    coords = region_coordinates(os.path.basename(path))
    if coords is None:
        raise AnvilError(f"bad region file name {path}")
    rx, rz = coords
    data = region_bytes(path)
    if not data:
        return {}
    if len(data) < 8192:
        raise AnvilError(f"{path}: region header is {len(data)} bytes, need 8192")
    chunks = {}
    allocated = set()
    for index in range(1024):
        entry = struct.unpack(">I", data[index * 4:index * 4 + 4])[0]
        offset, sectors = entry >> 8, entry & 0xFF
        if offset == 0 and sectors == 0:
            continue
        start = offset * 4096
        # The last sector of a file can be shorter than 4096 bytes, so only the chunk itself must fit.
        if offset < 2 or not sectors or start + 5 > len(data):
            raise AnvilError(f"{path}: chunk {index} has a bad location {offset}/{sectors}")
        span = range(offset, offset + sectors)
        if not allocated.isdisjoint(span):
            raise AnvilError(f"{path}: chunk {index} overlaps another chunk")
        allocated.update(span)
        length = struct.unpack(">i", data[start:start + 4])[0]
        if length < 1 or length > sectors * 4096 - 4 or start + 4 + length > len(data):
            raise AnvilError(f"{path}: chunk {index} has a bad length {length}")
        kind = data[start + 4]
        cx, cz = rx * 32 + index % 32, rz * 32 + index // 32
        if kind & 0x80:
            if length != 1:
                raise AnvilError(f"{path}: external chunk {cx},{cz} also has inline data")
            external = os.path.join(os.path.dirname(path), f"c.{cx}.{cz}.mcc")
            payload = decompress(kind & 0x7F, region_bytes(external))
        else:
            payload = decompress(kind, data[start + 5:start + 4 + length])
        try:
            chunks[(cx, cz)] = read_named_nbt(payload, typed)
        except DecodeError as error:
            raise AnvilError(f"{path}: chunk {cx},{cz}: {error}") from None
    return chunks


def external_chunks(path: str) -> set:
    """(chunk x, chunk z) of the chunks that a region file stores in external c.X.Z.mcc files."""
    coords = region_coordinates(os.path.basename(path))
    if coords is None:
        return set()
    rx, rz = coords
    data = region_bytes(path)
    out = set()
    for index in range(1024 if len(data) >= 8192 else 0):
        entry = struct.unpack(">I", data[index * 4:index * 4 + 4])[0]
        offset = entry >> 8
        start = offset * 4096
        if offset >= 2 and start + 5 <= len(data) and data[start + 4] & 0x80:
            out.add((rx * 32 + index % 32, rz * 32 + index // 32))
    return out


def region_folder(world: str, dimension: str = "minecraft:overworld", kind: str = "region") -> str:
    namespace, path = dimension.split(":")
    return os.path.join(world, "dimensions", namespace, path, kind)


def read_chunks(world: str, dimension: str = "minecraft:overworld", kind: str = "region",
                typed: bool = False, *, files=None) -> dict:
    folder = region_folder(world, dimension, kind)
    chunks = {}
    if files is None:
        try:
            names = os.listdir(folder)
        except FileNotFoundError:
            return chunks
        except OSError as error:
            raise AnvilError(f"{folder}: {type(error).__name__}: {error}") from None
    else:
        relative = os.path.relpath(folder, world)
        names = [os.path.basename(path) for path in files if os.path.dirname(path) == relative]
    for name in sorted(names):
        if region_coordinates(name) is not None:
            region = read_region(os.path.join(folder, name), typed)
            if not chunks.keys().isdisjoint(region):
                raise AnvilError(f"{name}: duplicate chunk coordinates in {folder}")
            chunks.update(region)
    return chunks


def plain_value(tag):
    if tag.type == "compound":
        return {key: plain_value(value) for key, value in tag.value.items()}
    if tag.type == "list":
        return [plain_value(item.value[""] if item.type == "compound" and item.value.keys() == {""} else item)
                for item in tag.value]
    if tag.type == "byte_array":
        return [byte & 255 for byte in tag.value]
    return tag.value


def _palette_fields(container):
    if not isinstance(container, dict):
        raise AnvilError("palette container is not a compound")
    palette = container.get("palette")
    if not isinstance(palette, list) or not palette:
        raise AnvilError("expected a nonempty palette list")
    data = container.get("data")
    if "data" in container and (not isinstance(data, list) or not data or any(type(v) is not int for v in data)):
        raise AnvilError("invalid packed palette data")
    return palette, data


def unpack_palette(container: dict, entries: int, minimum_bits: int) -> list:
    """Palette indices to palette values for a saved paletted container (no values across longs)."""
    palette, data = _palette_fields(container)
    for entry in palette:
        if isinstance(entry, str) and entry:
            continue
        if minimum_bits != 4 or not isinstance(entry, dict):
            raise AnvilError("invalid palette entry")
        name = entry.get("id", entry.get("Name"))
        props = entry.get("properties", entry.get("Properties", {}))
        if (not isinstance(name, str) or not name or not isinstance(props, dict)
                or any(not isinstance(value, str) for value in props.values())):
            raise AnvilError("invalid block state in palette")
    if data is None:
        if len(palette) != 1:
            raise AnvilError(f"palette has {len(palette)} entries but no data")
        return [palette[0]] * entries
    bits = max(minimum_bits, (len(palette) - 1).bit_length())
    per_long = 64 // bits
    if len(data) != -(-entries // per_long):
        raise AnvilError(f"{len(data)} longs for {entries} entries at {bits} bits")
    mask = (1 << bits) - 1
    out = []
    for index in range(entries):
        value = ((data[index // per_long] & 0xFFFFFFFFFFFFFFFF) >> (bits * (index % per_long))) & mask
        if value >= len(palette):
            raise AnvilError(f"palette index {value} is outside a palette of {len(palette)}")
        out.append(palette[value])
    return out


def biome_entries(container: dict) -> int:
    """26.4 stores biomes per block (4096); older worlds per 4x4x4 cell (64)."""
    palette, data = _palette_fields(container)
    if data is None:
        return 4096
    bits = max(1, (len(palette) - 1).bit_length())
    per_long = 64 // bits
    for entries in (4096, 64):
        if len(data) == -(-entries // per_long):
            return entries
    raise AnvilError(f"biome data has {len(data)} longs, which fits neither 64 nor 4096 entries")


def state_text(entry) -> str:
    """26.3 and later save a state as a plain name or as {id, properties}; older worlds use Name/Properties."""
    if isinstance(entry, str):
        return entry
    props = entry.get("properties", entry.get("Properties", {}))
    name = entry.get("id", entry.get("Name", "?"))
    return name + ("[" + ",".join(f"{k}={v}" for k, v in sorted(props.items())) + "]" if props else "")
