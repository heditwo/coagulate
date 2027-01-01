"""Check the real client's break and placement on the protocol 779 smoke platform."""

from pathlib import Path

from harness.joinkit import decoders, wire
from harness.joinkit.client import SB
from harness.joinkit.proxy import TERMINAL
from harness.suite.records import read_json
from harness.vanilla_client.motion import verify_motion
from harness.vanilla_client.session import PLATFORM_TOP, dirt_stack

TARGET = (0, PLATFORM_TOP, 1)
WALL = (0, PLATFORM_TOP, 2)
DIRT_ITEM = 67
DIRT_STATE = 10
ITEM_ENTITY = 74
SERVERBOUND = {
    **SB,
    ("play", "chat_command_signed"): 0x08,
    ("play", "move_player_pos"): 0x1E,
    ("play", "move_player_rot"): 0x20,
    ("play", "move_player_status_only"): 0x21,
    ("play", "move_vehicle"): 0x22,
    ("play", "paddle_boat"): 0x23,
    ("play", "player_command"): 0x2A,
    ("play", "player_input"): 0x2B,
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def packets(stream, name, server, online, *, world=None):
    records = map(read_json, stream)
    header = next(records, {})
    require(header["type"] == "header" and header["protocol"] == 779, "Wrong smoke trace header")
    if server is not None:
        require(header.get("server") == server and header.get("version") == "26.4.1" and header.get("format") == 1,
                "Wrong smoke server or version")
    states = {"c2s": "handshake", "s2c": "handshake"}
    identity = wire.offline_uuid(name)
    hello = False
    keys = []
    count = 0
    for frame in records:
        if frame["type"] == "end":
            require(type(frame["frames"]) is int and frame["frames"] == count and frame["errors"] == []
                    and frame["encryption"]["authenticated"] is online and not stream.readline(),
                    "Incomplete smoke trace or wrong authentication mode")
            return
        require(frame["type"] == "frame" and "error" not in frame
                and type(frame["seq"]) is int and frame["seq"] == count, "Invalid smoke frame sequence")
        count += 1
        state, direction, packet = frame["state"], frame["dir"], frame["name"]
        raw = bytes.fromhex(frame["hex"])
        number, r = wire.split_id(raw)
        require(states[direction] == state and type(frame["len"]) is int and len(raw) == frame["len"]
                and len(frame["hex"]) == 2 * len(raw)
                and type(frame["id"]) is int and number == frame["id"], "Invalid smoke packet header")
        if direction == "s2c":
            names = decoders.CLIENTBOUND[state]
            require(0 <= number < len(names) and names[number] == packet, "Wrong clientbound packet")
        else:
            require(SERVERBOUND[state, packet] == number, "Wrong serverbound packet")
        states[direction] = TERMINAL.get((state, direction, packet), state)
        if state == "handshake":
            require(r.varint() == 779, "Wrong client protocol")
            r.string(1024)
            r.ushort()
            require(r.varint() == 2, "Expected a login handshake")
            states = dict.fromkeys(states, "login")
        elif packet == "hello":
            require(not hello and r.string(16) == name and r.uuid() == identity, "Wrong smoke client")
            hello = True
        elif packet == "login_finished":
            require(keys == (["s2c", "c2s"] if online else []), "Missing or unexpected login key exchange")
            profile = decoders.login_finished(r, decoders.World())
            require(hello and profile["name"] == name and profile["uuid"] == identity, "Wrong smoke profile")
        elif state == "login" and packet == "key":
            require(hello and r.remaining() > 0, "Invalid login key exchange")
            keys.append(direction)
            continue
        elif state == "configuration" and packet == "registry_data" and world is not None:
            decoders.registry_data(r, world)
        elif packet in ("login_acknowledged", "finish_configuration"):
            require(states["s2c"] == states["c2s"] or direction == "s2c", "Premature client acknowledgement")
        elif state == "play":
            require(states["s2c"] == states["c2s"], "Incomplete play transition")
            require(packet not in ("respawn", "start_configuration", "configuration_acknowledged", "disconnect"),
                    "Interrupted smoke session")
            yield packet, r
            continue
        else:
            continue
        r.end(packet)
    raise ValueError("Missing smoke trace end")


def hit(r):
    require(r.varint() == 0 and r.position() == WALL and r.varint() == 2, "Expected main hand on north wall")
    x, y, z = r.float(), r.float(), r.float()
    require(0 <= x <= 1 and 0 <= y <= 1 and z == 0 and not r.bool() and not r.bool(), "Invalid wall hit")
    return r.varint()


def check_session(stream, name, server, online, steps):
    world = decoders.World()
    player = selected = drop = sequence = None
    revision = None
    spawned = set()
    dig_sequence = 0
    pending_digs = []
    wall_dig = False
    broken = air = placed = acknowledged = False
    dirt_drop = taken = removed = False
    counts = []
    events = packets(stream, name, server, online, world=world)
    if steps is not None:
        events = verify_motion(events, steps)
    for packet, r in events:
        if packet == "login":
            require(player is None, "Duplicate play login")
            login = decoders.login(r, world)
            player = login["entity_id"]
            require(player > 0 and login["online_mode"] is online and login["spawn"]["dimension"] == "minecraft:overworld"
                    and login["spawn"]["game_mode"] == 0, "Expected survival login in the configured mode")
        elif player is None:
            raise ValueError("Missing play login")
        elif packet in ("set_held_slot", "set_carried_item"):
            slot = decoders.set_held_slot(r, world) if packet == "set_held_slot" else r.short()
            require(0 <= slot <= 8 and (not counts or slot == selected), "Changed smoke slot")
            selected = slot
        elif packet == "container_set_content":
            menu = decoders.container_set_content(r, world)
            require(revision is None and menu["window"] == 0 and len(menu["slots"]) == 46
                    and not any(menu["slots"]) and menu["carried"] is None, "Unexpected inventory reset")
            revision = menu["state"]
            require(0 <= revision < 32768, "Invalid smoke inventory revision")
        elif packet == "container_set_slot":
            update = decoders.container_set_slot(r, world)
            require(update["window"] == 0 and selected is not None and revision is not None
                    and update["state"] == revision + 1, "Wrong smoke inventory or revision")
            revision = update["state"]
            if update["slot"] == 36 + selected:
                if not counts:
                    expected = 4
                elif counts == [4] and taken and sequence is None:
                    expected = 5
                elif counts == [4] and sequence is not None:
                    expected = 3
                elif (counts == [4, 3] and taken) or (counts == [4, 5] and sequence is not None):
                    expected = 4
                else:
                    raise ValueError("Unexpected selected slot change")
                # The generic stack decoder skips removed components. Smoke dirt has no patch.
                require(update["stack"] == (DIRT_ITEM, expected)
                        and r.data == (wire.encode_varint(decoders.CLIENTBOUND["play"].index(packet))
                                       + b"\0" + wire.encode_varint(revision)
                                       + bytes([0, 36 + selected, expected, DIRT_ITEM, 0, 0])),
                        "Invalid selected dirt transition")
                counts.append(expected)
            else:
                require(not counts and update["slot"] == 0 and update["stack"] is None, "Unexpected slot change")
        elif packet in ("set_player_inventory", "set_cursor_item", "container_click", "open_screen",
                        "use_item", "set_creative_mode_slot"):
            raise ValueError("Competing inventory action")
        elif packet == "player_action":
            action, pos, face, seq = r.varint(), r.position(), r.ubyte(), r.varint()
            require(counts in ([4], [4, 5]) and sequence is None, "Unexpected digging time")
            if not broken:
                require(pos == TARGET and face == 1 and seq > dig_sequence and action == (3 if dig_sequence else 0),
                        "Wrong smoke break")
                broken = action == 3
            else:
                require(pos == WALL and ((not wall_dig and action == 0 and seq > dig_sequence)
                                         or (wall_dig and action == 2 and seq == 0)), "Unexpected extra digging")
                wall_dig = action == 0
            dig_sequence = max(dig_sequence, seq)
            pending_digs.append(seq)
        elif packet == "add_entity":
            entity = decoders.add_entity(r, world)
            require(entity > 0 and entity != player and entity not in spawned, "Reused smoke entity")
            spawned.add(entity)
            if broken:
                kind, (x, y, z) = world.entities[entity]
                if kind == ITEM_ENTITY and 0 <= x < 1 and PLATFORM_TOP <= y < PLATFORM_TOP + 1 and 1 <= z < 2:
                    require(drop is None and sequence is None, "Ambiguous block drop")
                    drop = entity
        elif packet == "set_entity_data":
            entity = r.varint()
            require(entity == player or entity in world.entities, "Unknown metadata entity")
            if entity != drop:
                continue
            require(not taken and r.ubyte() == 8 and r.varint() == 7 and r.remaining() == 5
                    and decoders.item_stack(r) == (DIRT_ITEM, 1) and r.ubyte() == 255, "Wrong dropped dirt")
            dirt_drop = True
        elif packet == "remove_entities":
            for entity in r.array(r.varint, 65536):
                require(entity != player and entity in world.entities, "Unknown entity removal")
                kind, _ = world.entities.pop(entity)
                # Out of tracking range, vanilla pairs a mob again with its id when the player comes back.
                # An item id must stay new, or the given stack could stand in for the block drop.
                if kind != ITEM_ENTITY:
                    spawned.discard(entity)
                if entity == drop:
                    require(taken, "Dirt disappeared before pickup")
                    removed = True
        elif packet == "use_item_on":
            require(sequence is None and counts == ([4, 5] if taken else [4])
                    and air and dirt_drop and not wall_dig and not pending_digs,
                    "Unattributed placement")
            sequence = hit(r)
            require(sequence > dig_sequence, "Invalid placement sequence")
        elif packet == "block_update":
            pos, state = r.position(), r.varint()
            require(not counts or pos != WALL or state != 0, "Missing clicked wall")
            if pos == TARGET:
                if sequence is None:
                    require(broken and state == 0, "Expected air after break")
                    air = True
                else:
                    require(state == DIRT_STATE, "Wrong placed block")
                    placed = True
        elif counts and packet == "section_blocks_update":
            changes = decoders.section_blocks_update(r, world)
            require(all(pos not in (TARGET, WALL) for pos, _ in changes), "Ambiguous smoke block updates")
        elif packet in ("level_chunk_with_light", "forget_level_chunk"):
            # A section update can refer to a chunk loaded before the first inventory change.
            if packet == "level_chunk_with_light":
                chunk = (r.int(), r.int())
                world.chunks.add(chunk)
            else:
                z, x = r.int(), r.int()
                chunk = (x, z)
                world.chunks.discard(chunk)
                r.end(packet)
            require(not counts or chunk != (0, 0), "Smoke platform chunk replaced")
            continue
        elif packet == "block_changed_ack":
            ack = decoders.block_changed_ack(r, world)
            if sequence is None:
                require(pending_digs and ack == pending_digs.pop(0), "Wrong digging acknowledgement")
            else:
                require(not acknowledged and ack == sequence and placed and counts == ([4, 5, 4] if taken else [4, 3]),
                        "Wrong placement acknowledgement")
                acknowledged = True
        elif packet == "take_item_entity":
            # A high drop can still touch the player when the ten-tick pickup delay expires.
            before_use = sequence is None and air and dirt_drop and counts == [4]
            require((before_use or acknowledged) and not taken
                    and (r.varint(), r.varint(), r.varint()) == (drop, player, 1),
                    "Wrong dirt pickup")
            taken = True
        else:
            continue
        r.end(packet)
    require(acknowledged and removed == taken and (counts in ([4, 5, 4], [4, 3, 4]) if taken else counts == [4, 3]),
            "Incomplete smoke placement")
    if steps is not None:
        rows = {row["step"]: row for row in steps}
        require(rows["break_block"]["held_after_give"] == dirt_stack(name, 4)
                and rows["place_block"]["held_after"] == dirt_stack(name, counts[-1]),
                "Smoke RCON inventory differs from selected slot")


def verify_placement(trace: Path, name: str, *, server=None, online=True, steps=None) -> None:
    """Verify one smoke session, including any pickup of the broken block."""
    try:
        with trace.open(encoding="utf-8") as stream:
            check_session(stream, name, server, online, steps)
    except (OSError, wire.DecodeError, KeyError, IndexError, TypeError, AttributeError, RecursionError) as error:
        raise ValueError(f"Invalid smoke trace: {error}") from error
