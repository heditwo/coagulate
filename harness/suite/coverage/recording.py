"""Validate one JaCoCo execution data dump per vanilla JVM."""

import struct


def session_id(data):
    # Java writeUTF encodes supplementary characters as two UTF-16 surrogates.
    units = data.decode("utf-8", "surrogatepass")
    if any(ord(c) > 0xffff for c in units):
        raise ValueError("Invalid JaCoCo session encoding")
    text = units.encode("utf-16-be", "surrogatepass").decode("utf-16-be")
    if not text or any((ord(c) < 32 and c not in "\t\n\r") or c in "\ufffe\uffff" for c in text):
        raise ValueError("Invalid JaCoCo session identifier for XML")
    return text.encode("utf-8")


def session(path):
    size = path.stat().st_size
    with path.open("rb") as stream:
        def read(size):
            data = stream.read(size)
            if len(data) != size:
                raise ValueError(f"Truncated JaCoCo recording: {path}")
            return data

        def name():
            return read(int.from_bytes(read(2), "big"))

        def probe_count():
            count = 0
            for shift in range(0, 35, 7):
                byte = read(1)[0]
                count |= (byte & 127) << shift
                if not byte & 128 and count <= 0x7fffffff:
                    return count
            raise ValueError(f"Invalid JaCoCo probe count: {path}")

        if read(6) != bytes.fromhex("01 c0c0 1007 10"):
            raise ValueError(f"Invalid JaCoCo recording header: {path}")
        identifier = session_id(name())
        start, end = struct.unpack(">qq", read(16))
        if not 0 < start <= end:
            raise ValueError(f"Invalid JaCoCo session: {path}")
        executed = False
        while marker := stream.read(1):
            if marker != b"\x11":
                raise ValueError(f"Expected a single JaCoCo session: {path}")
            read(8)
            cls = name()
            count = probe_count()
            length = (count + 7) // 8
            if length > size - stream.tell():
                raise ValueError(f"Truncated JaCoCo probes: {path}")
            probes = read(length)
            if count % 8 and probes[-1] >> (count % 8):
                raise ValueError(f"Invalid JaCoCo probe padding: {path}")
            if cls.startswith(b"net/minecraft/") and any(probes):
                executed = True
        if not executed:
            raise ValueError(f"No executed Minecraft probes in JaCoCo recording: {path}")
        return identifier, start, end


def check_sessions(paths):
    seen = {}
    for path in paths:
        identifier, start, end = session(path)
        if identifier in seen:
            raise ValueError(f"Duplicate JaCoCo session: {path}")
        seen[identifier] = (start, end)
    return seen
