"""Canonical form of a proxy trace, with explicit normalisation rules. Standard library only.

Each clientbound and serverbound frame becomes an Event: (step, direction, state, name, payload).
The payload keeps every field that the rules do not name. A packet that the harness cannot decode
keeps its full bytes, so unknown fields are compared strictly.

The rules (RULES) are the only places where a field is changed or left out. test_rules.py has two
trace pairs for each rule: one that differs only in the ignored field (must compare equal) and
one that differs in a kept field (must compare different).
"""

import array
import bisect
import datetime
import hashlib
import json
import os
import re
import struct
import sys
import uuid as uuidlib
from dataclasses import dataclass, field
from typing import NamedTuple


from harness.joinkit import commands
from harness.diff import plan
from harness.diff import snbt
from harness.joinkit import decoders
from harness.joinkit.wire import DecodeError, Reader, Unsupported, barrier_marker, offline_uuid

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
    "chunk_broadcast_units": "Within a step, a run of consecutive light and block change packets is one broadcast of "
                             "the changed chunks: vanilla walks its chunk holders in identity-hash order, and each "
                             "holder sends its changes (self run 20270101T140511Z, gravity: the setblock chunk's "
                             "block_update comes before, between or after the light updates, also before its own "
                             "light update). Such a run is compared as the sorted list of its packets (kind and "
                             "chunk); every packet, its count, its content and the position of the run in the step "
                             "are kept. A kept packet of another kind ends a run; a frame that a rule drops or moves "
                             "to another step (item motion, set_time) does not.",
    "light_update_order": "Within a step, consecutive light updates to distinct chunks may arrive in a different "
                          "order. Keep each packet, its count and the boundaries between groups.",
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
                  "vanilla interleaves packets from its tick and network threads differently in each run. "
                  "RCON give keeps repeated clientbound packets in order for each stack.",
    "world_volatile": "Saved chunks: ignore only the long values of LastUpdate and InhabitedTime.",
    "bottom_sky_padding": "All-zero SkyLight sections at Y=-5 may move between full, lit overworld chunks. "
                          "Keep the total count and require a zero bottom slice at Y=-4 on both sides.",
    "world_level": "level.dat: ignore only the long values of Data.LastPlayed and Data.Time.",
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
    "unsigned_chat_time": "Player Chat with the body that the server makes itself (vanilla SignedMessageBody.unsigned: "
                          "no signature, salt 0, no last-seen messages; /say from the console, unsigned chat in offline "
                          "mode): the timestamp is the server's wall clock, so it becomes t1, t2, ... in order of first "
                          "appearance in the trace. Every other Player Chat keeps its timestamp; content and every other "
                          "byte are kept, and every recipient of the n-th occurrence of one message must get the same "
                          "timestamp (trace check).",
    "client_chat_signature": "Signed chat in the trace of a real vanilla client (Chat, Signed Chat Command and the Player Chat that echoes "
                             "them): the client draws the salt at random, takes the timestamp from its own clock and "
                             "signs them, and the last-seen checksum folds those signatures, so none repeats between "
                             "two vanilla runs (self run 20270101T102827.559384Z signed-chat, all four messages). Each "
                             "distinct timestamp, salt, signature and checksum becomes a token in order of first "
                             "appearance in the player's trace, so an echo must carry the client's values. Message "
                             "text, command, argument names, last-seen offset and acknowledgements are kept.",
    "advancement_layout": "Update Advancements: the x and y of each advancement in the client's tree are vanilla's "
                          "layout of the tree, which differs between runs; they are left out. Parent, display, "
                          "requirements and progress are kept.",
    "latency_value": "Player Info Update with only latencies: the latency is vanilla's smoothed keep-alive round "
                     "trip in milliseconds, measured on the wall clock, so it changes between runs (suite self runs "
                     "20270101T130232.790662Z and two more: 1 vs 0 twice, 24 vs 0 once); in these updates the value "
                     "is left out, the entry and its player are kept. The latency in an update with other actions "
                     "(a join, a game mode change) is kept.",
    "latency_timing": "Player Info Update with only latencies: vanilla sends it every 600 ticks, so the step in which it "
                      "arrives depends on wall-clock time; it is compared as part of the whole trace, not per step. "
                      "A count that differs by one (the last broadcast falls just before or after the end of the "
                      "run; self runs: 1 vs 0, 22 vs 23) with the same forms is not a difference; any other "
                      "count or a changed form is.",
    "unordered_gamerule_nodes": "Commands: the children of the gamerule literal (one per game rule) come in another "
                                "order in each vanilla run; they are sorted. The whole tree, every other child order and "
                                "vanilla's breadth-first node numbering (trace check) are kept.",
    "unordered_item_enchantments": "Item stacks in packets: the entries of the enchantments and stored_enchantments "
                                   "components come from ItemEnchantments' Object2IntOpenHashMap of holders (identity "
                                   "hash), so their order changes per run (self run 20270101T055252.586933Z "
                                   "play-enchant-result steps 38 and 44: the same two enchantments in opposite order); "
                                   "the entries are sorted. Every enchantment, level and other component is kept.",
    "unordered_saved_game_rules": "Saved data/minecraft/game_rules.dat: vanilla writes the rules from a map keyed by "
                                  "game rule objects (identity hash), so the key order of the data compound changes "
                                  "per run (self run 20261231T194857Z, seven of 14 scenarios); that one key list is sorted. "
                                  "Every rule, value and every other compound's key order is kept.",
    "unordered_game_rule_values": "Game Rule Values: vanilla writes a HashMap keyed by ResourceKey (identity hash), so "
                                  "the order changes per run; entries are sorted. Every rule and value is kept.",
    "respawn_head_yaw": "Add Entity of a player that this client already saw (a respawn): the head yaw is left out; "
                        "the new player entity starts with a random head yaw. Position, body rotation, data and the "
                        "first Add Entity of each player are kept.",
    "tick_stats": "Award Statistics: the values of the custom statistics that count ticks (play_time, "
                  "total_world_time, time_since_death, time_since_rest) depend on when the client asks; they are "
                  "left out. Every other statistic and value is kept.",
    "chat_session": "Chat Session Update from the client, and the same chat session in Player Info Update (initialize "
                    "chat): session id, expiry, public key and signature come from a new player certificate for each "
                    "connection; only the lengths of the key and the signature are kept.",
    "vanilla_unstable": "A scenario with \"reference_runs\": N runs vanilla N times (java-ref, java-ref-2, ...). A "
                        "difference between Coagulate and java-ref is masked only at the exact places (cells: a block "
                        "position, a chunk packet, or the whole value) where java-ref and another vanilla run also differ, "
                        "and only if Coagulate's value there is that vanilla run's value. A remaining cell at a place where "
                        "vanilla varies is reported as a third value with the vanilla values. Trace checks, decode errors, "
                        "run errors and expectations are never masked. Normal world generation needs this: features "
                        "across chunk borders, fluid ticks and light depend on vanilla's chunk task order.",
    "rcon_timing": "RCON 'tick query': the measured times are left out.",
    "unordered_chunk_lists": "Saved chunks: the block_entities, block_ticks and fluid_ticks lists compared as "
                             "multisets. Before, they were always sorted without proof; now the saved order is "
                             "compared unless a vanilla-vs-vanilla run shows that it changes.",
    "step_boundary_shift": "Entity tracker packets (move, rotate, position sync, motion) while the game is frozen: "
                           "the server keeps ticking and the tracker sends updates on its own cadence by the wall "
                           "clock, so between two read-only RCON steps with no game tick an update falls on either "
                           "side of the step barrier (testsuite #800). Such a packet with the same payload, one copy "
                           "more in step k in one lane and in step k + 1 in the other, counts in step k. Only at that "
                           "boundary, only these packets, only when the move makes both steps equal.",
    "saved_attribute_order": "Saved players/data/*.dat (and .dat_old) and saved entities: the 'attributes' list "
                             "is written in the order of an attribute map that changes between vanilla runs "
                             "(testsuite run 20261227T180126.636281Z); it is compared as a multiset. Every attribute, "
                             "its base and its modifiers are kept.",
    "saved_recipe_book_order": "Saved players/data/*.dat (and .dat_old): recipeBook.recipes and "
                               "recipeBook.toBeDisplayed are sets in vanilla, written in an order that changes between "
                               "runs (testsuite run 20261227T180126.636281Z); they are compared as multisets.",
    "advancement_file_times": "Saved players/advancements/<uuid>.json: the time of each obtained criterion is the "
                              "wall clock; those time strings are left out. Which criteria are obtained is kept.",
    "player_tick_counters": "Saved player files: minecraft:custom play_time, total_world_time, time_since_death "
                            "and time_since_rest in players/stats/<uuid>.json, and warden_spawn_tracker "
                            "ticks_since_last_warning in players/data/<uuid>.dat, count the ticks that the player was "
                            "online, which depends on how long the run took (218 vs 217 in two vanilla runs); their "
                            "values are left out, their presence is kept. Every other statistic and field is kept.",
    "weather_timers": "Saved data/minecraft/weather.dat: rain_time and thunder_time are drawn at random when the "
                      "weather changes (vanilla-vs-vanilla run: different in every scenario) and are left out. raining, "
                      "thundering and clear_weather_time are kept.",
    "world_clock_ticks": "Saved data/minecraft/world_clocks.dat: total_ticks of each clock counts the ticks since "
                         "the start of the world, so it depends on how long the run took, like level.dat Time; it is "
                         "left out. The other clock fields are kept.",
    "level_dat_old": "Saved level.dat_old is the level.dat of the save before the last one, so its content depends on "
                     "when the earlier saves happened (vanilla-vs-vanilla run: a different spawn height). Only its "
                     "presence is compared; level.dat itself is compared.",
    "unordered_chunk_tickets": "Saved chunk_tickets.dat of each dimension: vanilla writes the tickets in hash order "
                               "(vanilla-vs-vanilla run: same 64 tickets, different order); the list is compared as a "
                               "multiset. Every ticket and its fields are kept.",
    "unordered_stat_types": "Saved players/stats/<uuid>.json: vanilla groups the statistics by type in a map keyed by "
                            "objects with identity hash codes, so the order of the type keys inside 'stats' changes "
                            "between runs; those keys are compared as a sorted list. The order and the values inside "
                            "each type are kept.",
    "real_client_cadence": "Traces of the unmodified vanilla client only (canonicalize real_client=True): the client "
                           "sends Client Tick End every client frame tick and repeats its position on its own "
                           "20-tick cadence, so their counts per step follow the client's frame timing. Client "
                           "Tick End is left out; the four Move Player packets are compared as the sequence of "
                           "player states (position, rotation, flags) that they change, each change once. Every "
                           "change and all server-bound packets of other types are kept. Bot traces are unchanged. "
                           "Proof: self run 20270101T102827.559384Z signed-chat, where these are the only "
                           "server-bound differences (15 count cells in 11 steps).",
    "unordered_rcon_attributes": "RCON 'data get entity <target> attributes' (and the attributes list of a whole "
                                 "'data get entity <target>'), also after 'execute ... run': the attributes are a map "
                                 "whose print order changes between vanilla runs; the attribute compounds are sorted by "
                                 "their exact text. Only a list in vanilla's exact form (', ' between elements) of valid "
                                 "attribute compounds (id, optional base and modifiers) with distinct ids is sorted. "
                                 "Values are kept, and the modifiers of one attribute keep their order.",
    "random_place_delay": "Saved chunks: the delay t of a block tick that vanilla schedules with a random "
                          "delay when the block is placed (fire: 30 + Level.random.nextInt(10), and Level.random is "
                          "unseeded) is left out for those blocks only. The tick itself (block, position, "
                          "priority) is kept.",
    "entity_uuids": "Entity UUIDs come from an unseeded random in vanilla. The UUID field of an entity in an RCON "
                    "'data get entity' reply (not of a scenario player) and of a saved entity in an entities "
                    "region becomes <u1>, <u2>, ... in order of first appearance (in the lane's replies, and in "
                    "each region file). Equal UUIDs stay equal; other UUID fields (Owner, Thrower) are kept.",
    "game_time_base": "RCON 'The game time is N tick(s)': N is made relative to the first game time query of "
                      "the scenario.",
}

# Rules switched off for prove_rules.py: with a rule off, a vanilla-vs-vanilla run must show
# differences, or the rule is not proven and must go.
DISABLED: set = set()
# Rules that the scenario being compared switches off with "strict_rules" (for example summoned items with a
# fixed Motion and Rotation, which vanilla repeats exactly). The self-check proves that vanilla repeats them.
SCENARIO_DISABLED: set = set()


# Rules on hold: written and self-tested, but not applied until a vanilla-vs-vanilla run proves them.
# prove_rules.py turns each one on (PROOF_ENABLED) and counts the baseline differences that it removes.
HELD = {"unordered_game_rule_values", "respawn_head_yaw", "unordered_rcon_attributes",
        "level_dat_old", "unordered_chunk_lists",
        "step_boundary_shift", "bottom_sky_padding"}
PROOF_ENABLED: set = set()


def on(rule: str) -> bool:
    # A rule that is not in RULES was removed (not proven by vanilla-vs-vanilla runs): the field is compared.
    if rule in HELD and rule not in PROOF_ENABLED:
        return False
    return rule in RULES and rule not in DISABLED and rule not in SCENARIO_DISABLED


ENTITY_DATA = " has the following entity data: "
_ATTRIBUTES_PATH = re.compile(r"^data get entity \S+ attributes$")
_WHOLE_ENTITY = re.compile(r"^data get entity \S+$")
_ATTRIBUTE_KEYS = {"id", "base", "modifiers"}
_MODIFIER_KEYS = {"id", "amount", "operation"}
_DOUBLE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?d")
_OPERATIONS = {'"add_value"', '"add_multiplied_base"', '"add_multiplied_total"'}


def _data_command(command: str) -> str:
    """The data command that an RCON command runs: the command itself, or the part after the last 'run'
    of an execute chain in which every part before it is an execute part. Otherwise ''."""
    parts = command.strip().split(" run ")
    if len(parts) > 1 and not all(part.startswith("execute ") for part in parts[:-1]):
        return ""
    return parts[-1].strip()


def _quoted(value) -> bool:
    return isinstance(value, str) and len(value) >= 2 and value.startswith('"') and value.endswith('"')


def _valid_modifier(value) -> bool:
    return isinstance(value, dict) and set(value) == _MODIFIER_KEYS and _quoted(value["id"]) \
        and isinstance(value["amount"], str) and bool(_DOUBLE.fullmatch(value["amount"])) \
        and value["operation"] in _OPERATIONS


def _split_top(body: str) -> list | None:
    """The elements of a list or compound body at depth 0, with their exact text; None if the brackets or
    quotes do not balance."""
    items, depth, quote, start, index = [], 0, "", 0, 0
    while index < len(body):
        char = body[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
            if depth < 0:
                return None
        elif char == "," and depth == 0:
            items.append(body[start:index].strip())
            start = index + 1
        index += 1
    if quote or depth:
        return None
    if body.strip():
        items.append(body[start:].strip())
    return items


def _attribute_id(text: str) -> str | None:
    """The id of one printed attribute compound, or None when it is not exactly one: an id string, an
    optional base and an optional modifiers list, nothing else."""
    try:
        value = snbt.parse(text)
    except snbt.SnbtError:
        return None
    if not isinstance(value, dict) or not set(value) <= _ATTRIBUTE_KEYS or not _quoted(value.get("id")):
        return None
    if "base" in value and not (isinstance(value["base"], str) and _DOUBLE.fullmatch(value["base"])):
        return None
    modifiers = value.get("modifiers", [])
    if not isinstance(modifiers, list) or not all(_valid_modifier(m) for m in modifiers):
        return None
    return value["id"]


def _sorted_attributes(text: str) -> str:
    """Sorts the attribute compounds of a printed attribute list. The modifiers inside one attribute keep
    their order: no vanilla run has shown that it changes."""
    if not (text.startswith("[") and text.endswith("]")):
        return text
    items = _split_top(text[1:-1])
    if items is None or "[" + ", ".join(items) + "]" != text:
        return text
    ids = [_attribute_id(item) for item in items]
    if None in ids or len(set(ids)) != len(ids):
        return text
    return "[" + ", ".join(sorted(items)) + "]"


def _with_attributes(compound: str) -> str:
    if not (compound.startswith("{") and compound.endswith("}")):
        return compound
    entries = _split_top(compound[1:-1])
    if entries is None or "{" + ", ".join(entries) + "}" != compound:
        return compound
    prefix = "attributes: "
    return "{" + ", ".join(prefix + _sorted_attributes(e[len(prefix):]) if e.startswith(prefix) else e
                           for e in entries) + "}"


def rcon_entity_data(command: str, output: str) -> str:
    """Applies unordered_rcon_attributes to the reply of one RCON data get entity command."""
    if not on("unordered_rcon_attributes") or ENTITY_DATA not in output:
        return output
    head, _, data = output.partition(ENTITY_DATA)
    command = _data_command(command)
    if _ATTRIBUTES_PATH.match(command):
        return head + ENTITY_DATA + _sorted_attributes(data)
    if _WHOLE_ENTITY.match(command):
        return head + ENTITY_DATA + _with_attributes(data)
    return output


_RCON_UUID = re.compile(r"(?<![\w.])UUID: \[I; (-?\d+), (-?\d+), (-?\d+), (-?\d+)\]")


def uuid_alias(value, seen: dict) -> str:
    return seen.setdefault(value, f"<u{len(seen) + 1}>")


def rcon_entity_uuids(output: str, state: dict) -> str:
    """Applies entity_uuids to one RCON reply; state holds the lane's players and aliases so far."""
    if not on("entity_uuids") or ENTITY_DATA not in output:
        return output
    head, _, data = output.partition(ENTITY_DATA)
    if head in state.get("players", ()) or not _RCON_UUID.search(data):
        return output
    seen = state.setdefault("uuids", {})
    # A quoted alias keeps the reply valid SNBT for the readers that parse it.
    return head + ENTITY_DATA + _RCON_UUID.sub(lambda m: f'UUID: "{uuid_alias(m.groups(), seen)}"', data)


PERIODIC = {"set_time"}

# Sound events with a random pitch in vanilla, found and proven by prove_rules.py (random_pitch_sounds).
RANDOM_PITCH_SOUNDS: frozenset = frozenset({
    "minecraft:block.chest.close",
    "minecraft:block.chest.open",
    "minecraft:entity.arrow.hit",
    "minecraft:entity.item.pickup",
    "minecraft:entity.pig.death",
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
_PLAYER_TYPE: list = []


def player_entity_type() -> int:
    """minecraft:player in the entity type registry (from the vanilla report; -1 without it)."""
    if not _PLAYER_TYPE:
        names = _registry_names("minecraft:entity_type")
        _PLAYER_TYPE.append(names.index("minecraft:player") if "minecraft:player" in names else -1)
    return _PLAYER_TYPE[0]
ITEM_MOTION = {"set_entity_motion", "move_entity_pos", "move_entity_pos_rot", "move_entity_rot", "entity_position_sync"}
DROPPED = {"keep_alive", "chunk_batch_start", "chunk_batch_finished", "chunk_batch_received"}


PLAYSOUND = re.compile(r"(?:^|\brun\s+)playsound\s+(\S+)")


CUSTOM_STAT_TYPE = 8   # minecraft:custom in the stat_type registry
TICK_STATS = {"minecraft:play_time", "minecraft:total_world_time", "minecraft:time_since_death",
              "minecraft:time_since_rest"}
_CUSTOM_STATS: list = []


def _registry_names(registry: str) -> list:
    path = os.path.join(os.environ.get("COAGULATE_CACHE", os.path.expanduser("~/.cache/coagulate")),
                        "datagen", "26.4.1", "generated", "reports", "registries.json")
    if not os.path.isfile(path):
        return []
    with open(path) as handle:
        entries = json.load(handle)[registry]["entries"]
    return [name for name, _ in sorted(entries.items(), key=lambda e: e[1]["protocol_id"])]


def _commands(ctx: "Context", body: bytes):
    r = Reader(body)
    r.varint()
    packet = commands.decode(r)
    r.end("commands")
    problem = commands_enumeration_problem(packet)
    if problem:
        ctx.problems.append(problem)
    nodes = [dict(node, children=list(node["children"])) for node in packet["nodes"]]
    if on("unordered_gamerule_nodes"):
        for child in nodes[packet["root"]]["children"]:
            if nodes[child]["flags"] & 3 == 1 and nodes[child]["name"] == "gamerule":
                nodes[child]["children"].sort(key=lambda i: (nodes[i]["flags"] & 3, nodes[i]["name"] or ""))
    return _flat_graph(nodes, packet["root"])


def _flat_graph(nodes: list, root: int) -> list:
    """The node graph renumbered breadth-first (as vanilla numbers it) after the gamerule sort: every
    field of every node, including all flag bits, with children and redirect as new indices. Shared
    nodes stay shared; nodes that the root does not reach keep their place at the end."""
    order, seen, queue = [], set(), [root]
    while queue:
        index = queue.pop(0)
        if index in seen:
            continue
        seen.add(index)
        order.append(index)
        queue.extend(nodes[index]["children"])
        if nodes[index]["redirect"] is not None:
            queue.append(nodes[index]["redirect"])
    order += [i for i in range(len(nodes)) if i not in seen]
    new = {old: position for position, old in enumerate(order)}
    out = []
    for old in order:
        node = nodes[old]
        out.append(dict(node, children=[new[child] for child in node["children"]],
                        redirect=None if node["redirect"] is None else new[node["redirect"]]))
    return out


def commands_enumeration_problem(packet: dict) -> str | None:
    """Vanilla numbers the nodes breadth-first from the root (children in their order, then the redirect;
    ClientboundCommandsPacket.enumerateNodes). The canonical tree has no indices, so this check keeps
    the node order strict."""
    nodes, order, seen, queue = packet["nodes"], [], set(), [packet["root"]]
    while queue:
        index = queue.pop(0)
        if index in seen:
            continue
        seen.add(index)
        order.append(index)
        queue.extend(nodes[index]["children"])
        if nodes[index]["redirect"] is not None:
            queue.append(nodes[index]["redirect"])
    if order != list(range(len(nodes))):
        first = next((i for i, n in enumerate(order) if i != n), len(order))
        return f"commands: nodes are not in vanilla's breadth-first order (first at position {first})"
    return None


def _award_stats(body: bytes) -> list:
    if not _CUSTOM_STATS:
        _CUSTOM_STATS.extend(_registry_names("minecraft:custom_stat") or ["?"])
    r = Reader(body)
    r.varint()
    out = []
    for _ in range(r.count(1 << 16)):
        kind, stat, value = r.varint(), r.varint(), r.varint()
        name = _CUSTOM_STATS[stat] if kind == CUSTOM_STAT_TYPE and 0 <= stat < len(_CUSTOM_STATS) else None
        out.append([kind, stat, None if name in TICK_STATS and on("tick_stats") else value])
    r.end("award_stats")
    return out


def _remap_uuids(ctx: "Context", value):
    """Entity UUIDs inside a text component (hover events: four ints) go through the uuid rule."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("uuid", "id") and isinstance(item, list) and len(item) == 4 and all(isinstance(v, int) for v in item):
                packed = b"".join((v & 0xFFFFFFFF).to_bytes(4, "big") for v in item)
                found = uuidlib.UUID(bytes=packed)
                out[key] = ctx.uuid(found) if str(found) in ctx.entity_uuids else item
            elif key == "insertion" and isinstance(item, str) and item in ctx.entity_uuids:
                # Vanilla puts the entity's UUID as the click insertion of its name; only the UUID of an
                # entity that this client was shown is mapped.
                out[key] = ctx.uuid(uuidlib.UUID(item))
            else:
                out[key] = _remap_uuids(ctx, item)
        return out
    if isinstance(value, list):
        return [_remap_uuids(ctx, item) for item in value]
    return value


def _player_chat(ctx: "Context", body: bytes) -> dict:
    r = Reader(body)
    r.varint()
    global_index, sender, index = r.varint(), r.uuid(), r.varint()
    signature = r.take(256).hex() if r.bool() else None
    content = r.string(256)
    timestamp, salt = r.long(), r.long()
    rest = _hex_tail(r)
    if signature is not None and ctx.real_client and on("client_chat_signature"):
        timestamp, salt = _signed_token(ctx, "time", timestamp), _signed_token(ctx, "salt", salt)
        signature = _signed_token(ctx, "signature", signature)
    # Only vanilla's server-made body (SignedMessageBody.unsigned): no signature, salt 0, no last-seen
    # messages. Its timestamp is Instant.now() on the server.
    elif signature is None and salt == 0 and rest.startswith("00"):
        key = json.dumps((str(sender), index, content, rest))
        occurrence = sum(1 for k, _, _ in ctx.chat_times if k == key)
        ctx.chat_times.append((key, occurrence, timestamp))
        if on("unsigned_chat_time"):
            timestamp = ctx.chat_tokens.setdefault(timestamp, f"t{len(ctx.chat_tokens) + 1}")
    return {"global_index": global_index, "sender": ctx.uuid(sender), "index": index, "signature": signature,
            "content": content, "timestamp": timestamp, "salt": salt, "rest": rest}


def _signed_token(ctx: "Context", kind: str, value):
    tokens = ctx.signed_tokens.setdefault(kind, {})
    return tokens.setdefault(value, f"{kind}{len(tokens) + 1}")


def _client_chat(ctx: "Context", name: str, r: Reader) -> dict:
    """Chat or Signed Chat Command from the client, with client_chat_signature applied."""
    text = r.string(256) if name == "chat" else r.string(32767)
    timestamp, salt = _signed_token(ctx, "time", r.long()), _signed_token(ctx, "salt", r.long())
    if name == "chat":
        signatures = [_signed_token(ctx, "signature", r.take(256).hex())] if r.bool() else []
    else:
        signatures = [[r.string(16), _signed_token(ctx, "signature", r.take(256).hex())] for _ in range(r.count(8))]
    offset, acknowledged = r.varint(), r.take(3).hex()
    checksum = _signed_token(ctx, "checksum", r.take(1)[0])
    r.end(name)
    return {"text": text, "timestamp": timestamp, "salt": salt, "signatures": signatures,
            "offset": offset, "acknowledged": acknowledged, "checksum": checksum}


def _session_key(session) -> list:
    """(session id, expiry, public key, signature) as comparable text."""
    session_id, expiry, key, signature = session
    return [str(session_id), expiry, bytes(key).hex(), bytes(signature).hex()]


def chat_session_problems(traces: dict) -> list:
    """Within one lane: the chat session that the server shows for a player in Player Info Update must be
    the one that this player's client sent in Chat Session Update (the random values are left out of the
    comparison between lanes, so they are checked here)."""
    sent = {str(offline_uuid(player)): c.session_sent for player, c in traces.items() if c.session_sent}
    problems = []
    for player, canonical in sorted(traces.items()):
        for player_uuid, session in canonical.sessions_seen:
            if player_uuid in sent and session != sent[player_uuid]:
                problems.append(f"{player} sees another chat session for {player_uuid} than that client sent")
            elif player_uuid not in sent:
                problems.append(f"{player} sees a chat session for {player_uuid}, but no client sent one")
    return problems


def chat_time_problems(traces: dict) -> list:
    """Recipient consistency for server-made Player Chat: traces is {player: Canonical} of one server. The
    n-th occurrence of one message (same sender, index, content and other bytes) must have the same
    timestamp for every recipient."""
    seen: dict = {}
    problems = []
    for player, canonical in sorted(traces.items()):
        for key, occurrence, timestamp in canonical.chat_times:
            first = seen.setdefault((key, occurrence), (player, timestamp))
            if first[0] != player and first[1] != timestamp:
                problems.append(f"unsigned Player Chat {json.loads(key)[2]!r} (occurrence {occurrence + 1}): timestamp "
                                f"{first[1]} for {first[0]}, {timestamp} for {player}")
    return problems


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


class SectionEvidence(NamedTuple):
    block_count: int
    fluid_count: int
    blocks: bytes
    biomes: bytes
    block_encoding: bytes
    biome_encoding: bytes


@dataclass
class Event:
    step: int
    dir: str
    state: str
    name: str
    payload: object
    seq: int
    light_masks: tuple | None = None
    sections: dict[int, SectionEvidence] | None = None

    def key(self) -> str:
        return f"{self.state}/{self.dir}/{self.name}"

    def text(self) -> str:
        return json.dumps(self.payload, sort_keys=True, default=str)


@dataclass
class Canonical:
    events: list = field(default_factory=list)
    problems: list = field(default_factory=list)   # trace checks that fail on their own
    chat_times: list = field(default_factory=list)  # (message key, timestamp) of unsigned Player Chat
    session_sent: object = None
    sessions_seen: list = field(default_factory=list)


ENCHANTMENT_COMPONENTS = ("minecraft:enchantments", "minecraft:stored_enchantments")


def _sorted_enchantments(value):
    if isinstance(value, tuple) and len(value) == 2 and value[0] in ENCHANTMENT_COMPONENTS and isinstance(value[1], tuple):
        return value[0], tuple(sorted(value[1]))
    if isinstance(value, (list, tuple)):
        return type(value)(_sorted_enchantments(item) for item in value)
    if isinstance(value, dict):
        return {key: _sorted_enchantments(item) for key, item in value.items()}
    return value


def _hex_tail(r: Reader) -> str:
    return r.data[r.pos:].hex()


class Context:
    def __init__(self, players: dict):
        self.world = decoders.World()
        self.sections = {}
        self.entities: dict = {}
        self.uuids: dict = {}
        self.teleports: dict = {}
        self.keep_alive_ids: set = set()
        self.ping_ids: set = set()
        self.players = {str(offline_uuid(name)): name for name in players}
        self.center = (0, 0)
        self.items: set = set()
        self.step = 0
        self.real_client = False
        self.player_state: tuple = (None, None, None)
        self.chat_times: list = []
        self.chat_tokens: dict = {}
        self.signed_tokens: dict = {}  # client_chat_signature tokens by kind
        self.problems: list = []        # trace checks found while a packet is canonicalised
        self.players_added: dict = {}   # player UUID -> entity id of its last Add Entity
        self.removed: set = set()       # entity ids that a Remove Entities removed
        self.entity_uuids: set = set()  # UUIDs that an Add Entity or Player Info showed
        self.session_sent = None        # the chat session that this client sent (Chat Session Update)
        self.sessions_seen: list = []   # (player uuid, chat session) from Player Info Update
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
        ctx.sections = {}
        return {"x": x, "z": z, "sha1": hashlib.sha1(body).hexdigest(),
                "parts": chunk_parts(body, ctx.world, ctx.sections)}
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
            raw_uuid = str(entry["uuid"])
            ctx.entity_uuids.add(raw_uuid)
            entry = dict(entry, uuid=ctx.uuid(entry["uuid"]))
            if set(entry) <= {"uuid", "latency"} and on("latency_value"):
                entry.pop("latency", None)
            if entry.get("chat"):
                ctx.sessions_seen.append((raw_uuid, _session_key(entry["chat"])))
            if entry.get("chat") and on("chat_session"):
                # The chat session of the player's client: new random session id, key and signature, and an
                # expiry from the certificate time, for each connection (rule chat_session).
                entry["chat"] = {"public_key_length": len(entry["chat"][2]), "signature_length": len(entry["chat"][3])}
            entries.append(entry)
        return entries
    if name == "update_advancements":
        if not on("advancement_time") and not on("unordered_advancements") and not on("advancement_layout"):
            return {"hex": body[1:].hex()}
        progress = value["progress"]
        if on("advancement_time"):
            progress = {k: {c: v is not None for c, v in crit.items()} for k, crit in progress.items()}
        added = value["added"]
        if on("advancement_layout"):
            added = [{k: v for k, v in a.items() if k not in ("x", "y")} for a in added]
        if on("unordered_advancements"):
            progress = {k: dict(sorted(crit.items())) for k, crit in sorted(progress.items())}
            return dict(value, progress=progress, added=sorted(added, key=lambda a: a["id"]),
                        removed=sorted(value["removed"]))
        return dict(value, progress=progress, added=added)
    if name == "update_attributes":
        entity, attributes = value
        items = [[a, base, sorted(mods) if on("unordered_attributes") else mods] for a, base, mods in attributes]
        return {"entity": ctx.entity(entity), "attributes": sorted(items) if on("unordered_attributes") else items}
    if name == "commands":
        return _commands(ctx, body)
    if name == "game_rule_values":
        r = Reader(body)
        r.varint()
        values = [[r.identifier(), r.string()] for _ in range(r.count(1024))]
        r.end("game_rule_values")
        if len({k for k, _ in values}) != len(values):
            # A map has each key once; with a key twice the order matters, so nothing is sorted.
            ctx.problems.append("game_rule_values: a game rule is sent twice")
            return values
        return sorted(values) if on("unordered_game_rule_values") else values
    if name == "award_stats":
        return _award_stats(body)
    if name == "open_screen":
        return dict(value, title=_remap_uuids(ctx, value["title"]))
    if name == "player_chat":
        return _player_chat(ctx, body)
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
        raw_entity = r.varint()
        # The id is in use again, so an earlier removal of it no longer counts as respawn evidence.
        ctx.removed.discard(raw_entity)
        entity = ctx.entity(raw_entity)
        raw_uuid = r.uuid()
        ctx.entity_uuids.add(str(raw_uuid))
        uuid = ctx.uuid(raw_uuid)
        kind = r.varint()
        position = [r.double(), r.double(), r.double()]
        velocity_start = r.pos
        decoders.lp_vec3(r)
        velocity = body[velocity_start:r.pos].hex()
        rotation = [r.byte(), r.byte(), r.byte()]
        data = r.varint()
        r.end("add_entity")
        if kind == player_entity_type():
            # A respawned player is a new entity (new entity id) whose head yaw starts random
            # (LivingEntity), sent before the first rotation update (self run coverage-client: 78 vs -11).
            # Only with that evidence: the same UUID, an earlier entity id that was removed, and a new id.
            # Tracking again (same id) keeps the head yaw.
            earlier = ctx.players_added.get(str(raw_uuid))
            if earlier is not None and earlier in ctx.removed and earlier != raw_entity and on("respawn_head_yaw"):
                rotation[2] = None
            ctx.players_added[str(raw_uuid)] = raw_entity
        if kind == ITEM_ENTITY_TYPE:
            if on("entity_spawn_jitter"):
                position, velocity, rotation[1] = [int(v // 1) for v in position], None, None
            ctx.items.add(entity)
        return {"entity": entity, "uuid": uuid, "type": kind, "position": position, "velocity": velocity,
                "rotation": rotation, "data": data}
    if name == "remove_entities":
        ctx.removed.update(value)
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
        return _jsonable(_sorted_enchantments(value) if on("unordered_item_enchantments") else value)
    return {"hex": body[1:].hex() if body else ""}


def chunk_parts(body: bytes, world, details: dict) -> dict:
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
    bottom = world.min_y() // 16
    for index in range(world.section_count()):
        counts = (buffer.short(), buffer.short())
        start = buffer.pos
        states = decoders.paletted_container(buffer, 4096, world.block_state_count(), block_states=True)
        middle = buffer.pos
        biomes = decoders.paletted_container(buffer, 4096, biome_count, block_states=False)
        blocks = array.array("I", states).tobytes()
        biome_ids = array.array("I", biomes).tobytes()
        details[bottom + index] = SectionEvidence(
            *counts, hashlib.sha1(blocks).digest(), hashlib.sha1(biome_ids).digest(),
            hashlib.sha1(raw_sections[start:middle]).digest(), hashlib.sha1(raw_sections[middle:buffer.pos]).digest())
        if on("chunk_palette"):
            resolved.append(struct.pack(">hh", *counts) + blocks + biome_ids)
    sections = b"".join(resolved) if on("chunk_palette") else raw_sections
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


_MOVE_PLAYER = {"move_player_pos": ">dddB", "move_player_pos_rot": ">dddffB", "move_player_rot": ">ffB",
                "move_player_status_only": ">B"}


def _player_state(ctx: Context, name: str, body: bytes, problems: list, seq: int):
    """real_client_cadence: the new player state after one Move Player packet, or None when it repeats the
    state that the client already sent."""
    layout = _MOVE_PLAYER[name]
    payload = body[1:]
    if len(payload) != struct.calcsize(layout):
        problems.append(f"seq {seq}: {name} has {len(payload)} bytes, need {struct.calcsize(layout)}")
        return {"hex": payload.hex()}
    # Exact bytes, so that for example +0.0 and -0.0 are different states.
    position, rotation, flags = ctx.player_state
    if name in ("move_player_pos", "move_player_pos_rot"):
        position = payload[:24].hex()
    if name == "move_player_pos_rot":
        rotation = payload[24:32].hex()
    if name == "move_player_rot":
        rotation = payload[:8].hex()
    flags = payload[-1:].hex()
    state = (position, rotation, flags)
    if state == ctx.player_state:
        return None
    ctx.player_state = state
    return {"position": position, "rotation": rotation, "flags": flags}


def canonical_c2s(ctx: Context, state: str, name: str, body: bytes, problems: list, seq: int):
    if ctx.real_client and state == "play" and on("real_client_cadence"):
        if name == "client_tick_end" and len(body) == 1:
            return None
        if name in _MOVE_PLAYER:
            return _player_state(ctx, name, body, problems, seq)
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
    if name == "chat_session_update":
        sent = (str(r.uuid()), r.long(), r.bytes_prefixed(512), r.bytes_prefixed(4096))
        r.end("chat_session_update")
        ctx.session_sent = _session_key(sent)
        if on("chat_session"):
            return {"public_key_length": len(sent[2]), "signature_length": len(sent[3])}
        return {"hex": body[1:].hex()}
    if ctx.real_client and state == "play" and name in ("chat", "chat_command_signed") and on("client_chat_signature"):
        return _client_chat(ctx, name, r)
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


_BARRIER_MARKERS = {"s2c": "pong_response", "c2s": "ping_request"}


def barrier_markers(records: list, step_count: int) -> dict:
    """For each direction, the (record index, step) of the step barrier's markers in this trace: the
    'harness-barrier-<value>' (or the real-client driver's 'suite-barrier-<value>') chat message that the
    main thread sends (s2c), and in older traces the Ping Request (c2s) and Pong Response (s2c). Everything
    that one side sent before its marker of step k was sent in step k or earlier, and everything after it
    in step k + 1 or later, whatever the clocks say."""
    out = {"s2c": [], "c2s": []}
    for index, record in enumerate(records):
        if record.get("type") != "frame" or record.get("state") != "play" or "hex" not in record:
            continue
        chat = record["dir"] == "s2c" and record["name"] == "system_chat"
        if not chat and _BARRIER_MARKERS.get(record["dir"]) != record["name"]:
            continue
        try:
            body = bytes.fromhex(record["hex"])
        except ValueError:
            continue
        value = None
        if chat:
            marker = barrier_marker(body)
            value = marker[1] if marker else None
        else:
            r = Reader(body)
            try:
                r.varint()
                value = r.long()
            except DecodeError:
                continue
        if value is None:
            continue
        step = value - plan.BARRIER_PING
        if 0 <= step < step_count:
            out[record["dir"]].append((index, step))
    return out


def bounded_step(step: int, index: int, markers: list) -> int:
    """The time-based step of a frame, kept between the barrier markers around it."""
    positions = [position for position, _ in markers]
    at = bisect.bisect_left(positions, index)
    if at > 0 and positions[at - 1] < index:
        step = max(step, markers[at - 1][1] + 1)
    if at < len(markers):
        step = min(step, markers[at][1])
    return step


def canonicalize(path_or_records, players, starts: list | None = None, commands: list | None = None,
                 real_client: bool = False) -> Canonical:
    """Canonical events of one trace. starts: step start times; events are tagged with the step.
    commands: the RCON command of each step (None for other steps), for the playsound pitch.
    real_client: the trace comes from the unmodified vanilla client (for real_client_cadence); the caller
    must know this from the run (scenario and driver records), not guess it from the trace."""
    records = path_or_records
    if isinstance(path_or_records, str):
        with open(path_or_records) as handle:
            records = [json.loads(line) for line in handle]
    header = next((r for r in records if r.get("type") == "header"), {"started": "1970-01-01T00:00:00+00:00"})
    ctx = Context(players)
    ctx.command_sounds = command_sounds(commands)
    ctx.real_client = real_client
    out = Canonical()
    markers = barrier_markers(records, len(starts)) if starts else {"s2c": [], "c2s": []}
    for direction, found in markers.items():
        steps = [step for _, step in found]
        if steps != sorted(set(steps)):
            # A repeated or late marker makes the step boundaries of this trace unknown.
            out.problems.append(f"{direction} barrier markers out of order or repeated: steps {steps}")
    for position, record in enumerate(records):
        if record.get("type") != "frame":
            continue
        step = step_of(frame_time(header, record), starts) if starts else 0
        if starts and record.get("dir") in markers:
            step = bounded_step(step, position, markers[record["dir"]])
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
        elif name == "player_info_update" and on("latency_timing") and payload \
                and all(set(e) <= {"uuid", "latency"} for e in payload):
            step = -1
        event = Event(step, direction, state, name, payload, record["seq"])
        if name == "level_chunk_with_light" and "parts" in payload:
            event.sections = ctx.sections
        if name in ("level_chunk_with_light", "light_update") and "x" in payload and ctx.world.light_masks:
            event.light_masks = (ctx.world.min_y() // 16 - 1, *ctx.world.light_masks)
        out.events.append(event)
    out.chat_times = ctx.chat_times
    out.session_sent, out.sessions_seen = ctx.session_sent, ctx.sessions_seen
    out.problems += ctx.problems
    return out
