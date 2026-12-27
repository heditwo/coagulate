"""Decoders for play packets that the differential harness needs: advancements, sounds, waypoints.
Advancements with a display (an item stack with components) are not supported; such a packet
raises DecodeError, and the comparison falls back to the raw bytes.
"""

from harness.joinkit.wire import DecodeError, Reader, Unsupported


def update_advancements(r: Reader, w=None) -> dict:
    reset = r.bool()
    added = []
    for _ in range(r.count(1 << 16)):
        identifier = r.identifier()
        parent = r.optional(r.identifier)
        if r.bool():
            raise Unsupported("advancement with a display (not supported by the harness)")
        requirements = [[r.string() for _ in range(r.count(4096))] for _ in range(r.count(4096))]
        telemetry = r.bool()
        added.append({"id": identifier, "parent": parent, "requirements": requirements, "telemetry": telemetry,
                      "x": r.float(), "y": r.float()})
    removed = [r.identifier() for _ in range(r.count(1 << 16))]
    progress = {}
    for _ in range(r.count(1 << 16)):
        identifier = r.identifier()
        progress[identifier] = {r.string(): r.optional(r.long) for _ in range(r.count(4096))}
    return {"reset": reset, "added": added, "removed": removed, "progress": progress, "show": r.bool()}


def _sound_holder(r: Reader):
    sound = r.varint()
    if sound:
        return sound - 1
    return {"id": r.identifier(), "range": r.optional(r.float)}


def sound(r: Reader, w=None) -> dict:
    return {"sound": _sound_holder(r), "source": r.varint(), "x": r.int(), "y": r.int(), "z": r.int(),
            "volume": r.float(), "pitch": r.float(), "seed": r.long()}


def sound_entity(r: Reader, w=None) -> dict:
    return {"sound": _sound_holder(r), "source": r.varint(), "entity": r.varint(), "volume": r.float(),
            "pitch": r.float(), "seed": r.long()}


def waypoint(r: Reader, w=None) -> dict:
    operation = r.varint()
    identifier = r.uuid() if r.bool() else r.string()
    return {"operation": operation, "id": identifier, "rest": r.take(r.remaining()).hex()}
