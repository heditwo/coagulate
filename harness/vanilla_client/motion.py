"""Bind smoke test movement and camera readings to the client's own packets."""

import math

from harness.joinkit import decoders


def vector(step, key, size):
    values = step.get(key)
    if (not isinstance(values, list) or len(values) != size
            or not all(type(v) in (int, float) and abs(v) < 3.5e38 for v in values)):
        raise ValueError("invalid smoke movement observation")
    return values


def verify_motion(packets, steps):
    from harness.vanilla_client.session import FEET

    rows = {row["step"]: row for row in steps}
    walk, look = rows["walk_forward"], rows["look_around"]
    start, end = vector(walk, "before", 3), vector(walk, "after", 3)
    initial, final = vector(look, "before", 2), vector(look, "after", 2)
    if (start != [0.5, FEET, 0.5] or end[:2] != start[:2] or not 1 < end[2] - start[2] <= 8
            or initial != [0, 30] or not 1 < (final[0] - initial[0]) % 360 < 180 or not 31 < final[1] <= 90):
        raise ValueError("unexpected smoke movement or camera pose")
    inputs = []
    moved = turned = False
    clock = None
    noon = (6000, 0.0, 0.0)
    world = decoders.World()
    for packet, reader in packets:
        if packet == "set_time":
            update = decoders.set_time(reader, world)
            reader.end(packet)
            clock = update["clocks"].get(0, clock)
            if inputs and clock != noon:
                raise ValueError(f"smoke clock changed after setup: {clock}")
        elif packet == "player_input":
            if clock != noon:
                raise ValueError(f"expected a frozen noon clock before walking, got {clock}")
            inputs.append(reader.ubyte())
            reader.end(packet)
            if inputs not in ([1], [1, 0]):
                raise ValueError("unexpected smoke movement input")
        elif packet in ("move_player_pos", "move_player_pos_rot", "move_player_rot") and inputs:
            pos = None if packet == "move_player_rot" else [reader.double() for _ in range(3)]
            rot = None if packet == "move_player_pos" else [reader.float() for _ in range(2)]
            flags = reader.ubyte()
            reader.end(packet)
            if flags == 1 and inputs == [1, 0]:
                if pos == end:
                    moved = True
                if moved and rot and all(math.isclose(a, b, abs_tol=0.00001) for a, b in zip(rot, final)):
                    turned = True
        else:
            if packet == "player_action" and not turned:
                raise ValueError("missing movement before block action")
            yield packet, reader
    if not turned:
        raise ValueError("missing client movement or rotation")
