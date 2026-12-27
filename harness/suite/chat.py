"""Check signed input from the vanilla client. The server validates signatures."""

from harness.joinkit.wire import DecodeError, Reader
from .trace import step_frames


def signed_text(frame):
    reader = Reader(bytes.fromhex(frame["hex"]))
    chat = frame["name"] == "chat"
    if reader.varint() != (0x09 if chat else 0x08):
        raise DecodeError("Wrong signed input packet ID")
    text = reader.string(256 if chat else 32767)
    reader.take(16)
    if chat:
        if not reader.bool():
            raise DecodeError("Unsigned message")
        reader.take(256)
    else:
        count = reader.count(8)
        if not count:
            raise DecodeError("No signed arguments")
        for _ in range(count):
            reader.string(16)
            reader.take(256)
    reader.varint()
    reader.take(4)
    reader.end(frame["name"])
    return text


def signed_inputs(path, records, player):
    expected = {}
    for index, row in enumerate(records):
        if row["kind"] not in ("chat", "command") or row["input"][0] != player:
            continue
        text = row["input"][1]
        if row["kind"] == "chat":
            expected[index] = ("chat", text)
        elif text.lstrip("/").startswith(("me ", "msg ")):
            expected[index] = ("chat_command_signed", text.lstrip("/"))
    if not expected:
        return []
    found = {}
    session = False
    names = {"chat_session_update", "chat", "chat_command_signed"}
    for index, frame in step_frames(path, records, "c2s", names, authenticated=True):
        if frame["name"] == "chat_session_update":
            try:
                reader = Reader(bytes.fromhex(frame["hex"]))
                if reader.varint() != 0x0A:
                    return list(expected)
                reader.uuid()
                reader.long()
                session = bool(reader.bytes_prefixed(512)) and bool(reader.bytes_prefixed(4096))
                reader.end("chat_session_update")
            except (DecodeError, KeyError, ValueError):
                return list(expected)
        elif session and index in expected:
            try:
                found.setdefault(index, []).append((frame["name"], signed_text(frame)))
            except (DecodeError, KeyError, ValueError):
                return [index]
    return [index for index, packet in expected.items() if found.get(index) != [packet]]
