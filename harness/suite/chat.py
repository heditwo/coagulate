"""Check joinkit and real client messages. The server validates signatures."""

import random

from harness.joinkit.client import SB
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


def unsigned_text(frame):
    reader = Reader(bytes.fromhex(frame["hex"]))
    name = frame["name"]
    if name not in ("chat", "chat_command") or reader.varint() != SB["play", name]:
        raise DecodeError("Wrong unsigned input packet ID")
    text = reader.string(256 if name == "chat" else 32767)
    if name == "chat":
        timestamp = 1798000000000 + random.Random(text + "t").randrange(10 ** 9)
        if reader.long() != timestamp or reader.long() != random.Random(text).getrandbits(63):
            raise DecodeError("Wrong joinkit timestamp or salt")
        if reader.take(6) != bytes(6):
            raise DecodeError("Unexpected joinkit signature or acknowledgements")
    reader.end(name)
    return text


def chat_inputs(path, records, player, *, signed):
    expected = {}
    for index, row in enumerate(records):
        if row["kind"] not in ("chat", "command") or row["input"][0] != player:
            continue
        text = row["input"][1]
        if row["kind"] == "chat":
            expected[index] = ("chat", text)
        elif not signed:
            expected[index] = ("chat_command", text.lstrip("/"))
        elif text.lstrip("/").startswith(("me ", "msg ")):
            expected[index] = ("chat_command_signed", text.lstrip("/"))
    if not expected:
        return []
    found = {}
    session = not signed
    names = {"chat", "chat_command_signed", "chat_command"}
    if signed:
        names.add("chat_session_update")
    for index, frame in step_frames(path, records, "c2s", names, authenticated=signed):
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
                text = signed_text(frame) if signed else unsigned_text(frame)
                found.setdefault(index, []).append((frame["name"], text))
            except (DecodeError, KeyError, ValueError):
                return [index]
    return [index for index, packet in expected.items() if found.get(index) != [packet]]
