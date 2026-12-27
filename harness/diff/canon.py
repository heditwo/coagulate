"""Canonical form of a proxy trace, with explicit normalisation rules. Standard library only.

Each clientbound and serverbound frame becomes an Event: (step, direction, state, name, payload).
The payload keeps every field that the rules do not name. A packet that the harness cannot decode
keeps its full bytes, so unknown fields are compared strictly.

The rules (RULES) are the only places where a field is changed or left out. test_rules.py has two
trace pairs for each rule: one that differs only in the ignored field (must compare equal) and
one that differs in a kept field (must compare different).
"""

import datetime
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field


from harness.joinkit import decoders
from harness.joinkit.wire import DecodeError, Reader, Unsupported, offline_uuid

RULES = {
    "keep_alive_id": "Keep Alive IDs are random. Keep Alive is not compared between servers; in each trace every "
                     "client reply must carry the ID of an earlier server Keep Alive.",
    "uuid": "UUIDs of scenario players stay as player:<name> (offline UUIDs are fixed). Other UUIDs become "
            "u1, u2, ... in order of first appearance.",
    "session_id": "The session ID in Login Finished is random per server start and is left out.",
    "timestamps": "Set Time: the game time and the clock tick counters depend on start-up time and are left out; "
                  "clock IDs and rates are kept. Set Time is periodic (once a second): it is compared over the whole "
                  "connection as a set of distinct forms, not per step and not by count.",
    "unordered_login_dimensions": "Login (play): the dimension list is a set; it is sorted.",
    "chunk_order": "Chunks are compared keyed by coordinates; their order is free. Vanilla sends a chunk when its "
                   "generation finishes, so two vanilla runs already differ in order, also across distances "
                   "(vanilla-vs-vanilla run, orchestrate.py --self). Every chunk and its contents are kept.",
    "unordered_attributes": "Update Attributes: the attributes in one packet and the modifiers of one attribute are a "
                            "map; they are sorted. Values are kept.",
    "unordered_advancements": "Update Advancements: added advancements are sorted by ID, removed ones and criteria too.",
    "item_entity_motion": "Movement of item entities (set_entity_motion, move_entity_*, entity_position_sync) follows "
                          "from the random drop velocity and is left out. Spawn, data and removal of the item are kept; "
                          "movement of other entities is compared.",
    "entity_spawn_jitter": "Add Entity for an item entity: vanilla gives a dropped item a random offset and random "
                           "velocity, so the position is compared to the block and the velocity is left out. Type, "
                           "rotations and data are kept; other entity types are compared exactly.",
    "step_order": "Within one step, packets are compared as a multiset per packet type, plus the order of the first "
                  "packet of each clientbound type; the full interleaving inside a step is not compared, because "
                  "vanilla interleaves packets from its tick and network threads differently in each run.",
    "world_volatile": "Saved chunks: LastUpdate and InhabitedTime (run time) are left out.",
    "world_level": "level.dat: LastPlayed (wall clock) and Time (game time at save) are left out.",
    "unordered_heightmaps": "Chunk heightmaps are a map (vanilla's order changes between runs); they are sorted by type. "
                            "The heightmap data is kept.",
    "chunk_batching": "Chunk Batch Start/Finished and Chunk Batch Received are left out (batch size depends on load "
                      "speed). Every chunk must still arrive.",
    "unordered_tags": "Update Tags: registries, tags and the IDs in a tag are sorted.",
    "unordered_recipes": "Update Recipes: property sets and stonecutter entries are sorted. Recipe Book Add: "
                         "entries are sorted.",
    "advancement_time": "Update Advancements: the date when a criterion was obtained is wall-clock time; only whether "
                        "it was obtained is kept.",
    "sound_seed": "Sound and Sound Entity: the random seed (a new random long for each sound) is left out. Sound, "
                  "source, position, volume and pitch are kept.",
    "sound_pitch": "Sound and Sound Entity: the pitch is left out only for the sound events in RANDOM_PITCH_SOUNDS, for "
                   "which vanilla picks a random pitch (prove_rules.py proves each entry); other pitches are compared.",
    "login_key": "Online login, server Key packet: the challenge and the server's public key are new random values for "
                 "each connection; the server id and the authenticate flag are kept.",
    "client_key": "Online login, client Key packet: the client's key exchange reply is random for each connection; "
                  "only its length is kept.",
    "chat_session": "Chat Session Update from the client: session id, expiry, public key and signature come from a new "
                    "player certificate for each connection; only the lengths of the key and the signature are kept.",
    "vanilla_unstable": "A scenario with \"reference_runs\": 2 runs vanilla twice (java-ref and java-ref-2). A difference "
                        "between Coagulate and java-ref is masked only at the exact places (cells: a block position, a chunk "
                        "packet, or the whole value) where java-ref and java-ref-2 also differ, and only if Coagulate's value "
                        "there is java-ref-2's value. Trace checks, decode errors, run errors and expectations are never "
                        "masked. Normal world generation needs this: vanilla's trees, falling blocks, fluid ticks and light "
                        "near chunk borders change from run to run.",
    "rcon_timing": "RCON 'tick query': the measured times are left out.",
    "game_time_base": "RCON 'The game time is N tick(s)': N is made relative to the first game time query of "
                      "the scenario.",
}

# Rules switched off for prove_rules.py: with a rule off, a vanilla-vs-vanilla run must show
# differences, or the rule is not proven and must go.
DISABLED: set = set()
# Rules that the scenario being compared switches off with "strict_rules" (for example summoned items with a
# fixed Motion and Rotation, which vanilla repeats exactly). The self-check proves that vanilla repeats them.
SCENARIO_DISABLED: set = set()


def on(rule: str) -> bool:
    # A rule that is not in RULES was removed (not proven by vanilla-vs-vanilla runs): the field is compared.
    return rule in RULES and rule not in DISABLED and rule not in SCENARIO_DISABLED


PERIODIC = {"set_time"}

# Sound events with a random pitch in vanilla, found and proven by prove_rules.py (random_pitch_sounds).
RANDOM_PITCH_SOUNDS: frozenset = frozenset({
    "minecraft:entity.item.pickup",
})

_SOUND_NAMES: list = []


def sound_name(holder) -> str:
    """Name of a sound holder: a sound_event registry id (from the vanilla report in the cache) or a direct id."""
    if isinstance(holder, dict):
        return holder["id"]
    if not _SOUND_NAMES:
        path = os.path.join(os.environ.get("COAGULATE_CACHE", os.path.expanduser("~/.cache/coagulate")),
                            "datagen", "26.4.1", "generated", "reports", "registries.json")
        if os.path.isfile(path):
            with open(path) as handle:
                entries = json.load(handle)["minecraft:sound_event"]["entries"]
            _SOUND_NAMES.extend(name for name, _ in sorted(entries.items(), key=lambda e: e[1]["protocol_id"]))
    return _SOUND_NAMES[holder] if 0 <= holder < len(_SOUND_NAMES) else f"sound_event#{holder}"


ITEM_ENTITY_TYPE = 74  # minecraft:item in the 26.4.1 entity type registry
ITEM_MOTION = {"set_entity_motion", "move_entity_pos", "move_entity_pos_rot", "move_entity_rot", "entity_position_sync"}
DROPPED = {"keep_alive", "chunk_batch_start", "chunk_batch_finished", "chunk_batch_received"}


PLAYSOUND = re.compile(r"(?:^|\brun\s+)playsound\s+(\S+)")


def command_sounds(commands: list) -> dict:
    """Step index -> sound events named by a playsound command in that step (their pitch is set by the
    command, so it is never random)."""
    out = {}
    for index, command in enumerate(commands or []):
        if isinstance(command, str):
            for name in PLAYSOUND.findall(command):
                out.setdefault(index, set()).add(name if ":" in name else f"minecraft:{name}")
    return out


def _sound(ctx: "Context", value: dict) -> dict:
    out = dict(value, sound=sound_name(value["sound"]))
    if on("sound_seed"):
        out.pop("seed")
    if on("sound_pitch") and out["sound"] in RANDOM_PITCH_SOUNDS \
            and out["sound"] not in ctx.command_sounds.get(ctx.step, ()):
        out.pop("pitch")
    return out


def dropped(name: str) -> bool:
    if name.startswith("chunk_batch"):
        return on("chunk_batching")
    if name == "keep_alive":
        return on("keep_alive_id")
    return True
# Packets whose first field is a VarInt entity ID.
ENTITY_FIRST = {
    "move_entity_pos", "move_entity_pos_rot", "move_entity_rot", "rotate_head", "set_entity_data",
    "set_entity_motion", "entity_position_sync", "set_equipment", "animate",
    "hurt_animation", "update_mob_effect", "remove_mob_effect", "set_entity_link", "teleport_entity",
    "damage_event", "move_minecart_along_track", "set_passengers", "projectile_power",
}


@dataclass
class Event:
    step: int
    dir: str
    state: str
    name: str
    payload: object
    seq: int

    def key(self) -> str:
        return f"{self.state}/{self.dir}/{self.name}"

    def text(self) -> str:
        return json.dumps(self.payload, sort_keys=True, default=str)


@dataclass
class Canonical:
    events: list = field(default_factory=list)
    problems: list = field(default_factory=list)   # trace checks that fail on their own


def _hex_tail(r: Reader) -> str:
    return r.data[r.pos:].hex()


class Context:
    def __init__(self, players: dict):
        self.world = decoders.World()
        self.entities: dict = {}
        self.uuids: dict = {}
        self.teleports: dict = {}
        self.keep_alive_ids: set = set()
        self.ping_ids: set = set()
        self.players = {str(offline_uuid(name)): name for name in players}
        self.center = (0, 0)
        self.items: set = set()
        self.step = 0
        self.command_sounds: dict = {}   # step -> sound events that a playsound command of that step names

    def entity(self, entity_id: int):
        if not on("entity_id"):
            return entity_id
        if entity_id not in self.entities:
            self.entities[entity_id] = f"e{len([v for v in self.entities.values() if v != 'self']) + 1}"
        return self.entities[entity_id]

    def uuid(self, value) -> str:
        text = str(value)
        if not on("uuid"):
            return text
        if text in self.players:
            return f"player:{self.players[text]}"
        if text not in self.uuids:
            self.uuids[text] = f"u{len(self.uuids) + 1}"
        return self.uuids[text]


def canonical_s2c(ctx: Context, state: str, name: str, body: bytes):
    """Returns the canonical payload of a clientbound packet, or raises DecodeError."""
    r = Reader(body)
    r.varint()
    decoder = decoders.DECODERS.get((state, name))
    value = None
    if decoder is not None:
        value = decoder(r, ctx.world)
        r.end(f"{state}/{name}")
    if state == "login" and name == "login_finished":
        out = {"uuid": ctx.uuid(value["uuid"]), "name": value["name"], "properties": value["properties"],
               "options": value["options"]}
        if not on("session_id"):
            out["session_id"] = str(value["session_id"])
        return out
    if name in ("keep_alive", "ping"):
        (ctx.keep_alive_ids if name == "keep_alive" else ctx.ping_ids).add(value)
        if name == "ping" or not on("keep_alive_id"):
            return {"id": value}
        return None
    if name == "login" and state == "play":
        if on("entity_id"):
            ctx.entities[value["entity_id"]] = "self"
        dims = sorted(value["dimensions"]) if on("unordered_login_dimensions") else value["dimensions"]
        return dict(value, entity_id=ctx.entity(value["entity_id"]), dimensions=dims)
    if name == "section_blocks_update":
        changes = [[list(position), state_id] for position, state_id in value]
        return sorted(changes) if on("unordered_section_updates") else changes
    if name == "player_position":
        handle = f"t{len(ctx.teleports) + 1}" if on("teleport_id") else value["teleport_id"]
        ctx.teleports[value["teleport_id"]] = handle
        return dict(value, teleport_id=handle)
    if name == "set_time":
        if not on("timestamps"):
            return {"game_time": value["game_time"], "clocks": sorted([c, list(v)] for c, v in value["clocks"].items())}
        return {"clocks": sorted((clock, rate) for clock, (_, _, rate) in value["clocks"].items())}
    if name == "set_chunk_cache_center":
        ctx.center = value
        return list(value)
    if name == "level_chunk_with_light":
        x, z = value
        return {"x": x, "z": z, "sha1": hashlib.sha1(body).hexdigest(), "parts": chunk_parts(body, ctx.world)}
    if name == "light_update":
        x, z = value
        return {"x": x, "z": z, "sha1": hashlib.sha1(body).hexdigest()}
    if name == "update_tags":
        if not on("unordered_tags"):
            return {"hex": body[1:].hex()}
        return {reg: {tag: sorted(ids) for tag, ids in sorted(tags.items())} for reg, tags in sorted(value.items())}
    if name == "update_recipes":
        if not on("unordered_recipes"):
            return {"hex": body[1:].hex()}
        return {"property_sets": {k: sorted(v) for k, v in sorted(value["property_sets"].items())},
                "stonecutter": sorted(json.dumps(e, default=str) for e in value["stonecutter"])}
    if name == "recipe_book_add":
        entries = [json.dumps(e, sort_keys=True, default=str) for e in value["entries"]]
        return {"entries": sorted(entries) if on("unordered_recipes") else entries, "replace": value["replace"]}
    if name == "player_info_update":
        entries = []
        for entry in value:
            entry = dict(entry, uuid=ctx.uuid(entry["uuid"]))
            if on("player_latency"):
                entry.pop("latency", None)
            entries.append(entry)
        return entries
    if name == "update_advancements":
        if not on("advancement_time") and not on("unordered_advancements"):
            return {"hex": body[1:].hex()}
        progress = value["progress"]
        if on("advancement_time"):
            progress = {k: {c: v is not None for c, v in crit.items()} for k, crit in progress.items()}
        if on("unordered_advancements"):
            progress = {k: dict(sorted(crit.items())) for k, crit in sorted(progress.items())}
            return dict(value, progress=progress, added=sorted(value["added"], key=lambda a: a["id"]),
                        removed=sorted(value["removed"]))
        return dict(value, progress=progress)
    if name == "update_attributes":
        entity, attributes = value
        items = [[a, base, sorted(mods) if on("unordered_attributes") else mods] for a, base, mods in attributes]
        return {"entity": ctx.entity(entity), "attributes": sorted(items) if on("unordered_attributes") else items}
    if name == "sound":
        return _sound(ctx, value)
    if name == "sound_entity":
        return dict(_sound(ctx, value), entity=ctx.entity(value["entity"]))
    if name == "boss_event":
        r = Reader(body)
        r.varint()
        return {"id": ctx.uuid(r.uuid()), "rest": _hex_tail(r)}
    if state == "login" and name == "key" and on("login_key"):
        r = Reader(body)
        r.varint()
        r.take(8)
        server_id = r.string(20)
        r.bytes_prefixed(512)
        return {"server_id": server_id, "authenticate": r.bool()}
    if name == "waypoint":
        return dict(value, id=ctx.uuid(value["id"]) if not isinstance(value["id"], str) else value["id"])
    if name == "add_entity":
        r = Reader(body)
        r.varint()
        entity = ctx.entity(r.varint())
        uuid = ctx.uuid(r.uuid())
        kind = r.varint()
        position = [r.double(), r.double(), r.double()]
        velocity_start = r.pos
        decoders.lp_vec3(r)
        velocity = body[velocity_start:r.pos].hex()
        rotation = [r.byte(), r.byte(), r.byte()]
        data = r.varint()
        r.end("add_entity")
        if kind == ITEM_ENTITY_TYPE:
            if on("entity_spawn_jitter"):
                position, velocity, rotation[1] = [int(v // 1) for v in position], None, None
            ctx.items.add(entity)
        return {"entity": entity, "uuid": uuid, "type": kind, "position": position, "velocity": velocity,
                "rotation": rotation, "data": data}
    if name == "remove_entities":
        return [ctx.entity(e) for e in value]
    if name == "entity_event":
        return [ctx.entity(value[0]), value[1]]
    if name in ENTITY_FIRST:
        r = Reader(body)
        r.varint()
        entity = ctx.entity(r.varint())
        if entity in ctx.items and name in ITEM_MOTION and on("item_entity_motion"):
            return None
        return {"entity": entity, "rest": _hex_tail(r)}
    if name == "take_item_entity":
        r = Reader(body)
        r.varint()
        return {"item": ctx.entity(r.varint()), "collector": ctx.entity(r.varint()), "rest": _hex_tail(r)}
    if value is not None and name not in ("registry_data",):
        return _jsonable(value)
    return {"hex": body[1:].hex() if body else ""}


def chunk_parts(body: bytes, world) -> dict:
    """Hashes of the parts of a chunk packet (rules unordered_heightmaps and chunk_palette)."""
    r = Reader(body)
    r.varint()
    r.int(), r.int()
    heightmap_list = []
    for _ in range(r.count(16)):
        kind = r.varint()
        heightmap_list.append((kind, r.take(8 * r.count(4096)).hex()))
    heightmaps = json.dumps(sorted(heightmap_list) if on("unordered_heightmaps") else heightmap_list).encode()
    raw_sections = r.bytes_prefixed(2097152)
    buffer = Reader(raw_sections)
    resolved = []
    biome_count = len(world.registries.get("minecraft:worldgen/biome", [])) or 1
    for _ in range(world.section_count()):
        counts = (buffer.short(), buffer.short())
        states = decoders.paletted_container(buffer, 4096, world.block_state_count(), block_states=True)
        biomes = decoders.paletted_container(buffer, 4096, biome_count, block_states=False)
        resolved.append(json.dumps([counts, states, biomes]))
    sections = "|".join(resolved).encode() if on("chunk_palette") else raw_sections
    start = r.pos
    for _ in range(r.count(1 << 16)):
        r.byte(), r.short(), r.varint()
        r.nbt(allow_end=True)
    block_entities = body[start:r.pos]
    light = body[r.pos:]

    def digest(data: bytes) -> str:
        return hashlib.sha1(data).hexdigest()[:12]

    return {"heightmaps": digest(heightmaps), "sections": digest(sections), "block_entities": digest(block_entities),
            "light": digest(light)}


def canonical_c2s(ctx: Context, state: str, name: str, body: bytes, problems: list, seq: int):
    r = Reader(body)
    r.varint()
    if name == "keep_alive":
        value = r.long()
        if value not in ctx.keep_alive_ids:
            problems.append(f"seq {seq}: client Keep Alive {value} answers no server Keep Alive")
        return None if on("keep_alive_id") else {"id": value}
    if name == "pong":
        value = r.int()
        if value not in ctx.ping_ids:
            problems.append(f"seq {seq}: client Pong {value} answers no server Ping")
        return {"id": value}
    if state == "login" and name == "key" and on("client_key"):
        return {"length": len(body) - r.pos}
    if name == "chat_session_update" and on("chat_session"):
        r.take(16 + 8)
        public = len(r.bytes_prefixed(512))
        return {"public_key_length": public, "signature_length": len(r.bytes_prefixed(4096))}
    if name == "accept_teleportation":
        teleport = r.varint()
        if teleport not in ctx.teleports:
            problems.append(f"seq {seq}: Accept Teleportation {teleport} answers no server teleport")
        return {"teleport_id": ctx.teleports.get(teleport, "unknown"), "rest": _hex_tail(r)}
    return {"hex": body[1:].hex()}


def _jsonable(value):
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    if isinstance(value, (int, float, str, bool)) or value is None:
        return value
    return str(value)


def frame_time(header: dict, record: dict) -> float:
    started = datetime.datetime.fromisoformat(header["started"]).timestamp()
    return started + record["t"]


def step_of(time_value: float, starts: list) -> int:
    """Index of the last step that started before time_value (0 if none)."""
    index = 0
    for i, start in enumerate(starts):
        if start <= time_value:
            index = i
        else:
            break
    return index


def canonicalize(path_or_records, players, starts: list | None = None, commands: list | None = None) -> Canonical:
    """Canonical events of one trace. starts: step start times; events are tagged with the step.
    commands: the RCON command of each step (None for other steps), for the playsound pitch."""
    records = path_or_records
    if isinstance(path_or_records, str):
        with open(path_or_records) as handle:
            records = [json.loads(line) for line in handle]
    header = next((r for r in records if r.get("type") == "header"), {"started": "1970-01-01T00:00:00+00:00"})
    ctx = Context(players)
    ctx.command_sounds = command_sounds(commands)
    out = Canonical()
    for record in records:
        if record.get("type") != "frame":
            continue
        step = step_of(frame_time(header, record), starts) if starts else 0
        if "hex" not in record:
            out.problems.append(f"seq {record['seq']}: proxy could not decode the frame: {record.get('error')}")
            continue
        body = bytes.fromhex(record["hex"])
        state, name, direction = record["state"], record["name"], record["dir"]
        ctx.step = step
        try:
            if direction == "s2c":
                payload = canonical_s2c(ctx, state, name, body)
            else:
                payload = canonical_c2s(ctx, state, name, body, out.problems, record["seq"])
        except Unsupported:
            payload = {"hex": body[1:].hex()}
        except DecodeError as error:
            out.problems.append(f"seq {record['seq']} {state}/{name}: decode error: {error}")
            payload = {"hex": body[1:].hex(), "decode_error": True}
        if payload is None or (name in DROPPED and dropped(name)):
            continue
        if name in PERIODIC and on("timestamps"):
            step = -1
        out.events.append(Event(step, direction, state, name, payload, record["seq"]))
    return out
