"""Check joinkit and real client messages. The server validates signatures."""

import random

from harness.joinkit.client import SB
from harness.joinkit.wire import DecodeError, Reader, offline_uuid
from .trace import step_frames


def signed_message(frame, player):
    reader = Reader(bytes.fromhex(frame["hex"]))
    chat = frame["name"] == "chat"
    if reader.varint() != (0x09 if chat else 0x08):
        raise DecodeError("Wrong signed input packet ID")
    text = reader.string(256 if chat else 32767)
    metadata = reader.take(16)
    content = text
    deliveries = [(1, None)]
    if chat:
        if not reader.bool():
            raise DecodeError("Unsigned message")
    else:
        command, _, content = text.partition(" ")
        if command == "msg":
            recipient, _, content = content.partition(" ")
            deliveries = [(4, recipient)]
            if recipient == player:
                deliveries.append((3, None))
        elif command == "me":
            deliveries = [(2, None)]
        argument = "message" if command == "msg" else "action"
        if command not in ("me", "msg") or not content or reader.count(8) != 1 or reader.string(16) != argument:
            raise DecodeError("Wrong signed command argument")
    signature = reader.take(256)
    reader.varint()
    reader.take(4)
    reader.end(frame["name"])
    return text, (signature, content, metadata), deliveries


def check_delivery(reader, player, delivery, global_index):
    for _ in range(reader.count(20)):
        if reader.count(min(128, global_index)) == 0:
            reader.take(256)
    chat_type, target = delivery
    if reader.bool() or reader.varint() != 0 or reader.varint() != chat_type:
        raise DecodeError("Unexpected unsigned content, filter or chat type")
    sender = reader.nbt()
    recipient = reader.optional(reader.nbt)
    if not isinstance(sender, dict) or sender.get("text") != player:
        raise DecodeError("Wrong chat sender name")
    if target is None:
        if recipient is not None:
            raise DecodeError("Unexpected chat target")
    elif not isinstance(recipient, dict) or recipient.get("text") != target:
        raise DecodeError("Wrong private message target")
    reader.end("player_chat")


def signed_replies(path, records, player, expected):
    pending = iter(expected)
    reply = next(pending, None)
    for step, frame in step_frames(path, records, "s2c", {"player_chat"}, authenticated=True):
        if reply is None:
            return [expected[-1][0]]
        index, sequence, global_index, message_index, body, delivery = reply
        try:
            reader = Reader(bytes.fromhex(frame["hex"]))
            if (step != index or frame["seq"] <= sequence or reader.varint() != 0x43
                    or reader.varint() != global_index or reader.uuid() != offline_uuid(player)
                    or reader.varint() != message_index or not reader.bool()
                    or (reader.take(256), reader.string(256), reader.take(16)) != body):
                return [index]
            check_delivery(reader, player, delivery, global_index)
        except (DecodeError, KeyError, ValueError):
            return [index]
        reply = next(pending, None)
    return [reply[0]] if reply else []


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
        elif signed and text.lstrip("/").startswith(("me ", "msg ")):
            expected[index] = ("chat_command_signed", text.lstrip("/"))
        else:
            expected[index] = ("chat_command", text.lstrip("/"))
    if not expected:
        return []
    found = {}
    replies = []
    message_index = 0
    session = not signed
    names = {"chat", "chat_command_signed", "chat_command"}
    if signed:
        names.add("chat_session_update")
    for index, frame in step_frames(path, records, "c2s", names, authenticated=signed):
        if frame["name"] == "chat_session_update":
            try:
                reader = Reader(bytes.fromhex(frame["hex"]))
                if session or reader.varint() != 0x0A:
                    return list(expected)
                reader.uuid()
                reader.long()
                session = bool(reader.bytes_prefixed(512)) and bool(reader.bytes_prefixed(4096))
                reader.end("chat_session_update")
                if not session:
                    return list(expected)
            except (DecodeError, KeyError, ValueError):
                return list(expected)
        elif not session:
            return list(expected)
        elif index not in expected:
            return [index]
        else:
            try:
                if signed and frame["name"] != "chat_command":
                    text, body, deliveries = signed_message(frame, player)
                    for delivery in deliveries:
                        replies.append((index, frame["seq"], len(replies), message_index, body, delivery))
                    message_index += 1
                else:
                    text = unsigned_text(frame)
                found.setdefault(index, []).append((frame["name"], text))
            except (DecodeError, KeyError, ValueError):
                found.setdefault(index, []).append(None)
    failures = [index for index, packet in expected.items() if found.get(index) != [packet]]
    if not signed or not replies:
        return failures
    return sorted(set(failures + signed_replies(path, records, player, replies)))
