"""Assign action packets to the same steps as the differential comparator."""

import re

from harness.diff import canon, plan
from harness.joinkit import wire
from harness.joinkit.client import SB
from harness.joinkit.decoders import CLIENTBOUND
from harness.joinkit.wire import encode_varint
from .records import read_json

PING = encode_varint(SB["play", "ping_request"])
PONG = encode_varint(CLIENTBOUND["play"].index("pong_response"))
SYSTEM_CHAT = encode_varint(CLIENTBOUND["play"].index("system_chat"))


def chat_barrier(frame, prefix, index, end):
    if frame.get("state") != "play" or frame.get("name") != "system_chat":
        return False
    raw = bytes.fromhex(frame["hex"])
    if b"suite-barrier-" not in raw and b"harness-barrier-" not in raw:
        return False
    value = plan.BARRIER_PING + index
    text = f"{prefix}-barrier-{value}".encode("ascii")
    expected = SYSTEM_CHAT + b"\x08" + len(text).to_bytes(2, "big") + text + b"\x00"
    if (index >= end or frame["dir"] != "s2c" or raw != expected
            or hasattr(wire, "barrier_marker") and wire.barrier_marker(raw) != (prefix, value)):
        raise InvalidTrace(f"Invalid chat barrier at step {min(index, end - 1)}")
    return True


def client_barrier_failure(path, steps, player, joined, prefix="suite"):
    end = next((i for i in range(joined, len(steps)) if steps[i].get("leave") == player), len(steps))
    index = joined
    with path.open() as stream:
        for frame in map(trace_record, stream):
            try:
                if chat_barrier(frame, prefix, index, end):
                    index += 1
            except InvalidTrace:
                return min(index, end - 1)
    return index if index < end else None


def barrier_failure(path, steps, player, joined, *, chat=False):
    if chat:
        failed = client_barrier_failure(path, steps, player, joined, "harness")
        if failed is not None:
            return failed
    expected = []
    for index in range(joined, len(steps)):
        step = steps[index]
        if step.get("leave") == player:
            break
        if "ping_request" in step and step["ping_request"][0] == player:
            expected.append((index, step["ping_request"][1], False))
        if not chat:
            expected.append((index, plan.BARRIER_PING + index, True))
    sent = received = 0
    with path.open() as stream:
        for frame in map(trace_record, stream):
            if frame.get("state") != "play" or frame.get("name") not in ("ping_request", "pong_response"):
                continue
            request = frame["name"] == "ping_request"
            cursor = sent if request else received
            if cursor == len(expected):
                return expected[-1][0] if expected else joined
            index, value, _ = expected[cursor]
            if request and sent > received and expected[sent - 1][2]:
                return expected[sent - 1][0]
            if not request and received == sent:
                return index
            direction, prefix = ("c2s", PING) if request else ("s2c", PONG)
            if type(value) is not int or not -(1 << 63) <= value < 1 << 63:
                return index
            payload = prefix + value.to_bytes(8, "big", signed=True)
            if frame["dir"] != direction or bytes.fromhex(frame["hex"]) != payload:
                return index
            if request:
                sent += 1
            else:
                received += 1
    if received < len(expected):
        return expected[received][0]
    return None


class InvalidTrace(ValueError):
    pass


def trace_record(line):
    record = read_json(line)
    if not isinstance(record, dict):
        raise InvalidTrace("Expected a trace record object")
    return record


def authenticated_end(record):
    encryption = record.get("encryption")
    return isinstance(encryption, dict) and encryption.get("authenticated") is True


def packet_names():
    names = wire.load_packet_names()
    if names:
        return names
    names = {(state, "c2s", number): name for (state, name), number in SB.items()}
    for state, packets in CLIENTBOUND.items():
        for number, name in enumerate(packets):
            names[state, "s2c", number] = name
    return names


def checked_frames(stream, *, authenticated=False):
    """Consume through the end record before accepting any observations."""
    names = packet_names() if authenticated else {}
    for count, line in enumerate(stream):
        frame = trace_record(line)
        if frame.get("type") == "end":
            if (count > 0 and type(frame.get("frames")) is int and frame["frames"] == count
                    and frame.get("errors") == []
                    and (not authenticated or authenticated_end(frame))
                    and not stream.read(1)):
                return
            raise InvalidTrace("Invalid trace end")
        raw = frame.get("hex")
        if (frame.get("type") != "frame" or frame.get("error")
                or type(frame.get("seq")) is not int or frame["seq"] != count
                or type(frame.get("len")) is not int or not isinstance(raw, str)
                or len(raw) != 2 * frame["len"] or not re.fullmatch("[0-9a-fA-F]+", raw)):
            raise InvalidTrace(f"Invalid trace frame {count}")
        if authenticated:
            state, direction = frame.get("state"), frame.get("dir")
            try:
                packet, _ = wire.split_id(bytes.fromhex(raw[:10]))
            except wire.DecodeError as error:
                raise InvalidTrace(f"Invalid packet ID at frame {count}") from error
            if (not isinstance(state, str) or direction not in ("c2s", "s2c")
                    or type(frame.get("id")) is not int or packet != frame["id"]
                    or not isinstance(frame.get("name"), str)
                    or names.get((state, direction, packet)) != frame["name"]):
                raise InvalidTrace(f"Invalid packet identity at frame {count}")
        yield frame
    raise InvalidTrace("Missing trace end")


def complete_trace(path, *, authenticated=False):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        try:
            if trace_record(next(stream, b"{}")).get("type") != "header":
                return False
            for _ in checked_frames(stream, authenticated=authenticated):
                pass
        except InvalidTrace:
            return False
    return True


def step_frames(path, records, direction, names, *, authenticated=False, verify_clientbound=False):
    starts = [row["start"] for row in records]
    markers = {"ping_request"} if direction == "c2s" else {"pong_response", "system_chat"}
    frames = []
    with path.open() as stream:
        header = trace_record(next(stream, "{}"))
        if header.get("type") != "header":
            raise ValueError("Missing trace header")
        for frame in map(trace_record, stream):
            if frame.get("type") == "end":
                if authenticated and not authenticated_end(frame):
                    return
                break
            if verify_clientbound and frame.get("dir") == "s2c" and frame.get("state") == "play":
                try:
                    packet, _ = wire.split_id(bytes.fromhex(frame["hex"]))
                except wire.DecodeError as error:
                    raise ValueError("Invalid clientbound packet ID") from error
                if (type(frame.get("id")) is not int or packet != frame["id"]
                        or not 0 <= packet < len(CLIENTBOUND["play"]) or CLIENTBOUND["play"][packet] != frame["name"]):
                    raise ValueError("Wrong clientbound packet identity")
            if (frame.get("dir") == direction and frame.get("state") == "play"
                    and (frame["name"] in names or frame["name"] in markers)):
                frames.append(frame)
        else:
            raise ValueError("Missing trace end")
    markers = canon.barrier_markers(frames, len(starts))[direction]
    for position, frame in enumerate(frames):
        if frame["name"] in names:
            index = canon.step_of(canon.frame_time(header, frame), starts)
            if markers:
                index = canon.bounded_step(index, position, markers)
            yield index, frame
