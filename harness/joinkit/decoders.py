"""Clientbound packet decoders for protocol 779 (26.4.1).

Each decoder reads one packet body (after the packet ID) and must read all of it. The layouts were
checked against vanilla traces in ~/.cache/coagulate/traces/java-ref/.
"""

import array
import json
import os

from harness.joinkit import extra
from harness.joinkit import recipes
from harness.joinkit.wire import DecodeError, Reader, Unsupported

CLIENTBOUND = {
    "login": """
        login_disconnect key login_finished setup_compression custom_query cookie_request apply_options
    """.split(),
    "configuration": """
        cookie_request custom_payload disconnect finish_configuration keep_alive ping reset_chat
        registry_data resource_pack_pop resource_pack_push post_effects store_cookie transfer
        update_enabled_features update_tags select_known_packs custom_report_details server_links
        clear_dialog show_dialog code_of_conduct commands
    """.split(),
    "play": """
        bundle_delimiter add_entity add_entity_motion animate award_stats block_changed_ack
        block_destruction block_entity_data block_event block_update boss_event change_difficulty
        chunk_batch_finished chunk_batch_start chunks_biomes clear_titles command_suggestions commands
        container_close container_set_content container_set_data container_set_slot cookie_request
        cooldown custom_chat_completions custom_payload damage_event debug/block_value
        debug/chunk_value debug/entity_value debug/event debug_sample delete_chat disconnect
        disguised_chat entity_event entity_position_sync explode add_transient_block
        forget_level_chunk game_event game_rule_values game_test_highlight_pos mount_screen_open
        hurt_animation initialize_border keep_alive level_chunk_with_light level_event
        level_particles light_update login low_disk_space_warning map_item_data merchant_offers
        move_entity_pos move_entity_pos_rot move_minecart_along_track move_entity_rot move_vehicle
        open_book open_screen open_sign_editor ping pong_response place_ghost_recipe player_abilities
        player_chat player_combat_end player_combat_enter player_combat_kill player_info_remove
        player_info_update player_look_at player_position player_rotation recipe_book_add
        recipe_book_remove recipe_book_settings remove_entities remove_mob_effect reset_score
        resource_pack_pop resource_pack_push post_effects respawn rotate_head section_blocks_update
        select_advancements_tab server_data set_action_bar_text set_border_center
        set_border_lerp_size set_border_size set_border_warning_delay set_border_warning_distance
        set_camera set_chunk_cache_center set_chunk_cache_radius set_cursor_item
        set_default_spawn_position set_display_objective set_entity_data set_entity_link
        set_entity_motion set_equipment set_experience set_health set_held_slot set_objective
        set_passengers set_player_inventory set_player_team set_score set_simulation_distance
        set_subtitle_text set_time set_title_text set_titles_animation sound_entity sound
        start_configuration stop_sound store_cookie swing_animation system_chat tab_list tag_query
        take_item_entity teleport_entity test_instance_block_status ticking_state ticking_step
        transfer update_advancements update_attributes update_mob_effect update_recipes update_tags
        projectile_power custom_report_details server_links waypoint clear_dialog show_dialog
    """.split(),
}

GAME_MODES = {0: "survival", 1: "creative", 2: "adventure", 3: "spectator"}
HEIGHTMAP_TYPES = {0: "WORLD_SURFACE_WG", 1: "WORLD_SURFACE", 2: "OCEAN_FLOOR_WG", 3: "OCEAN_FLOOR",
                   4: "MOTION_BLOCKING", 5: "MOTION_BLOCKING_NO_LEAVES"}
# Vanilla dimension types (min_y, height). The client uses them when the server sends no NBT
# because both sides know the minecraft:core pack.
VANILLA_DIMENSION_TYPES = {
    "minecraft:overworld": (-64, 384),
    "minecraft:overworld_caves": (-64, 384),
    "minecraft:the_end": (0, 256),
    "minecraft:the_nether": (0, 256),
}
FALLBACK_BLOCK_STATES = 37840
_blocks_report: dict | None = None


def blocks_report() -> dict:
    """Block state IDs from the vanilla blocks report, if it is in the cache."""
    global _blocks_report
    if _blocks_report is None:
        _blocks_report = {}
        for path in (os.environ.get("COAGULATE_BLOCKS_JSON", ""), "/reports/blocks.json",
                     os.path.expanduser("~/.cache/coagulate/datagen/26.4.1/generated/reports/blocks.json")):
            if path and os.path.isfile(path):
                with open(path) as handle:
                    report = json.load(handle)
                ids = {name: [s["id"] for s in block["states"]] for name, block in report.items()}
                names = {}
                for name, block in report.items():
                    for state in block["states"]:
                        props = state.get("properties", {})
                        names[state["id"]] = name + ("[" + ",".join(f"{k}={v}" for k, v in sorted(props.items())) + "]" if props else "")
                _blocks_report = {
                    "names": names,
                    "defaults": {name: next((st.get("properties", {}) for st in block["states"] if st.get("default")), {})
                                 for name, block in report.items()},
                    "count": 1 + max(i for states in ids.values() for i in states),
                    "air": {i for name in ("minecraft:air", "minecraft:cave_air", "minecraft:void_air") for i in ids.get(name, [])},
                }
                break
    return _blocks_report


def state_name(state_id) -> str:
    """Block state as "minecraft:name[key=value,...]" with sorted keys, or the number if unknown."""
    if state_id is None:
        return None
    return blocks_report().get("names", {}).get(state_id, str(state_id))


def clientbound_names() -> dict:
    return {(state, i): name for state, names in CLIENTBOUND.items() for i, name in enumerate(names)}


class World:
    """What the client learned from the server."""

    def __init__(self):
        self.profile: dict | None = None
        self.compression_threshold: int | None = None
        self.brand: str | None = None
        self.features: list | None = None
        self.known_packs: list | None = None
        self.registries: dict[str, list] = {}
        self.tags: dict[str, dict] = {}
        self.login: dict | None = None
        self.spawn: dict | None = None   # spawn info of the latest Login or Respawn: the current dimension
        self.position: list | None = None
        self.default_spawn = None
        self.chunks: set = set()
        self.chunks_received = 0
        self.chunk_batches = 0
        self.batch_open = False
        self.game_events: list = []
        self.center = None
        self.chunk_blocks = 0
        self.light_masks = None
        # Block states per section, keyed by (chunk x, section index, chunk z); kept only when asked,
        # because a join holds about 2800 sections.
        self.keep_blocks = False
        self.sections: dict = {}
        self.block_entities: dict = {}
        self.entities: dict = {}   # entity id -> (type id, spawn position)
        self.containers: dict = {}  # window id -> {"state": state id, "slots": [(item, count) or None]}
        self.carried = None
        self.open_window = 0

    def min_y(self) -> int:
        return self.dimension()[0]

    def block_at(self, x: int, y: int, z: int):
        """State ID at a position as the client sees it, or None if the chunk is not loaded."""
        index = (y - self.min_y()) >> 4
        section = self.sections.get((x >> 4, index, z >> 4))
        if section is None:
            return None
        return section[((y & 15) << 8) | ((z & 15) << 4) | (x & 15)]

    def set_block(self, x: int, y: int, z: int, state: int) -> None:
        if not 0 <= state < self.block_state_count():
            raise DecodeError(f"block state {state} is outside the global palette")
        index = (y - self.min_y()) >> 4
        if not 0 <= index < self.section_count():
            raise DecodeError(f"block update at y={y} is outside the world")
        if (x >> 4, z >> 4) not in self.chunks:
            raise DecodeError(f"block update at {x},{y},{z} is in a chunk that the client does not have")
        section = self.sections.get((x >> 4, index, z >> 4))
        if section is not None:
            section[((y & 15) << 8) | ((z & 15) << 4) | (x & 15)] = state

    def dimension(self) -> tuple:
        """(min_y, height) of the dimension type of the latest Login or Respawn packet."""
        index = self.spawn["dimension_type"] if self.spawn else 0
        entries = self.registries.get("minecraft:dimension_type", [])
        if not 0 <= index < len(entries):
            raise DecodeError(f"dimension type ID {index} is outside the registry ({len(entries)} entries)")
        name, data = entries[index]
        if data:
            return data["min_y"], data["height"]
        if name not in VANILLA_DIMENSION_TYPES:
            raise DecodeError(f"dimension type {name} has no data and is not a vanilla type")
        return VANILLA_DIMENSION_TYPES[name]

    def dimension_height(self) -> int:
        return self.dimension()[1]

    def section_count(self) -> int:
        return self.dimension_height() // 16

    def block_state_count(self) -> int:
        return blocks_report().get("count", FALLBACK_BLOCK_STATES)

    def air_states(self):
        return blocks_report().get("air")

    def dimension_type_name(self, index):
        entries = self.registries.get("minecraft:dimension_type")
        if index is None or not entries or not 0 <= index < len(entries):
            return index
        return entries[index][0]

    def apply_teleport(self, value: dict) -> tuple:
        """Applies the relative flags of Synchronize Player Position, like the vanilla client."""
        old = self.position or [0.0, 0.0, 0.0, 0.0, 0.0]
        flags = value["relatives"]
        new = []
        for bit, (current, given) in enumerate(zip(old, value["position"] + [value["yaw"], value["pitch"]])):
            new.append(current + given if flags & (1 << bit) else given)
        self.position = new
        return tuple(new)


def _rest(r: Reader) -> bytes:
    return r.take(r.remaining())


# Common types ----------------------------------------------------------------------------------

def game_profile(r: Reader) -> dict:
    profile = {"uuid": r.uuid(), "name": r.string(16)}
    profile["properties"] = r.array(lambda: (r.string(64), r.string(32767), r.optional(lambda: r.string(1024))), 16)
    return profile


def text_component(r: Reader):
    return r.nbt()


def bitset(r: Reader) -> list:
    return [r.long() for _ in range(r.count(1 << 16))]


# Login -----------------------------------------------------------------------------------------

def login_finished(r: Reader, w: World) -> dict:
    profile = game_profile(r)
    profile["session_id"] = r.uuid()
    profile["options"] = r.byte()
    return profile


def custom_query(r: Reader, w: World) -> dict:
    return {"transaction": r.varint(), "channel": r.identifier(), "data": r.take(min(r.remaining(), 1 << 20))}


def login_disconnect(r: Reader, w: World):
    import json
    text = r.string(262144)
    try:
        return json.loads(text)
    except ValueError:
        raise DecodeError("login disconnect reason is not JSON") from None


# Configuration ---------------------------------------------------------------------------------

def custom_payload(r: Reader, w: World) -> dict:
    channel = r.identifier()
    data = _rest(r)
    if channel == "minecraft:brand":
        inner = Reader(data)
        w.brand = inner.string()
        inner.end("brand payload")
    return {"channel": channel, "data": data}


def update_enabled_features(r: Reader, w: World) -> list:
    w.features = r.array(r.identifier, 64)
    return w.features


def select_known_packs(r: Reader, w: World) -> list:
    w.known_packs = r.array(lambda: (r.string(), r.string(), r.string()), 64)
    return w.known_packs


def registry_data(r: Reader, w: World) -> dict:
    registry = r.identifier()
    entries = r.array(lambda: (r.identifier(), r.optional(r.nbt)), 1 << 16)
    names = [e[0] for e in entries]
    if len(set(names)) != len(names):
        raise DecodeError(f"registry {registry} has duplicate entries")
    if registry in w.registries:
        raise DecodeError(f"registry {registry} was sent twice")
    w.registries[registry] = entries
    return {"registry": registry, "entries": entries}


def update_tags(r: Reader, w: World) -> dict:
    out = {}
    for _ in range(r.count(1024)):
        registry = r.identifier()
        tags = {}
        for _ in range(r.count(1 << 16)):
            name = r.identifier()
            ids = r.array(r.varint, 1 << 20)
            size = len(w.registries[registry]) if registry in w.registries else None
            if size is not None and any(not 0 <= i < size for i in ids):
                raise DecodeError(f"tag {registry} #{name} refers to an ID outside the registry")
            tags[name] = ids
        out[registry] = tags
    w.tags.update(out)
    return out


def keep_alive(r: Reader, w: World) -> int:
    return r.long()


def ping(r: Reader, w: World) -> int:
    return r.int()


def empty(r: Reader, w: World):
    return None


def disconnect(r: Reader, w: World):
    return text_component(r)


def resource_pack_push(r: Reader, w: World) -> dict:
    return {"id": r.uuid(), "url": r.string(32767), "hash": r.string(40), "required": r.bool(),
            "prompt": r.optional(r.nbt)}


def custom_report_details(r: Reader, w: World) -> list:
    return r.array(lambda: (r.string(128), r.string(4096)), 32)


def cookie_request(r: Reader, w: World) -> str:
    return r.identifier()


def store_cookie(r: Reader, w: World) -> dict:
    return {"key": r.identifier(), "data": r.bytes_prefixed(5120)}


def code_of_conduct(r: Reader, w: World) -> str:
    return r.string()


# Play ------------------------------------------------------------------------------------------

def login(r: Reader, w: World) -> dict:
    value = {
        "entity_id": r.int(),
        "hardcore": r.bool(),
        "dimensions": r.array(r.identifier, 1024),
        "max_players": r.varint(),
        "chunk_radius": r.varint(),
        "simulation_distance": r.varint(),
        "reduced_debug_info": r.bool(),
        "show_death_screen": r.bool(),
        "limited_crafting": r.bool(),
        "spawn": spawn_info(r),
        "online_mode": r.bool(),
        "enforces_secure_chat": r.bool(),
    }
    if value["spawn"]["dimension"] not in value["dimensions"]:
        raise DecodeError(f"dimension {value['spawn']['dimension']} is not in the dimension list")
    w.login = value
    w.spawn = value["spawn"]
    return value


def respawn(r: Reader, w: World) -> dict:
    """Respawn (also a dimension change): the client makes a new level, so its chunks and block states go,
    and the new dimension type decides the section count of the chunks that follow."""
    value = {"spawn": spawn_info(r), "data_kept": r.ubyte()}
    if w.login is None:
        raise DecodeError("Respawn before Login")
    if value["spawn"]["dimension"] not in w.login["dimensions"]:
        raise DecodeError(f"dimension {value['spawn']['dimension']} is not in the dimension list")
    previous, w.spawn = w.spawn, value["spawn"]
    try:
        w.dimension()
    except DecodeError:
        w.spawn = previous
        raise
    w.chunks.clear()
    w.sections.clear()
    w.block_entities.clear()
    return value


def spawn_info(r: Reader) -> dict:
    info = {
        "dimension_type": r.varint(),
        "dimension": r.identifier(),
        "game_mode": r.varint(),
        "previous_game_mode": r.varint() - 1,
        "is_flat": r.bool(),
        "last_death": r.optional(lambda: (r.identifier(), r.position())),
        "portal_cooldown": r.varint(),
        "sea_level": r.varint(),
    }
    if info["game_mode"] not in GAME_MODES:
        raise DecodeError(f"bad game mode {info['game_mode']}")
    if info["previous_game_mode"] not in (-1, *GAME_MODES):
        raise DecodeError(f"bad previous game mode {info['previous_game_mode']}")
    info["game_mode_name"] = GAME_MODES[info["game_mode"]]
    return info


def player_position(r: Reader, w: World) -> dict:
    return {
        "teleport_id": r.varint(),
        "position": [r.double(), r.double(), r.double()],
        "delta": [r.double(), r.double(), r.double()],
        "yaw": r.float(),
        "pitch": r.float(),
        "relatives": r.int(),
    }


def game_event(r: Reader, w: World) -> tuple:
    event = (r.ubyte(), r.float())
    w.game_events.append(list(event))
    return event


def set_chunk_cache_center(r: Reader, w: World) -> tuple:
    w.center = (r.varint(), r.varint())
    return w.center


def set_chunk_cache_radius(r: Reader, w: World) -> int:
    return r.varint()


def set_simulation_distance(r: Reader, w: World) -> int:
    return r.varint()


def chunk_batch_start(r: Reader, w: World):
    if w.batch_open:
        raise DecodeError("Chunk Batch Start while a batch is open")
    w.batch_open = True


def chunk_batch_finished(r: Reader, w: World) -> int:
    size = r.varint()
    if not w.batch_open:
        raise DecodeError("Chunk Batch Finished without Chunk Batch Start")
    w.batch_open = False
    w.chunk_batches += 1
    return size


def level_chunk_with_light(r: Reader, w: World) -> tuple:
    x, z = r.int(), r.int()
    heightmaps = {}
    for _ in range(r.count(16)):
        kind = r.varint()
        if kind not in HEIGHTMAP_TYPES:
            raise DecodeError(f"bad heightmap type {kind}")
        length = r.count(r.remaining() // 8)
        heightmaps[HEIGHTMAP_TYPES[kind]] = [r.long() for _ in range(length)]
    sections = w.section_count()
    size = r.count(2097152)
    base = r.pos
    buffer = Reader(r.take(size))
    non_empty = []
    try:
        for index in range(sections):
            section_start = buffer.pos
            try:
                count, states = chunk_section(buffer, w, index)
                non_empty.append(count)
                if w.keep_blocks:
                    w.sections[(x, index, z)] = array.array("H", states)
            except DecodeError as error:
                raise DecodeError(f"section {index} (starts at offset {base + section_start}): {error}") from None
        buffer.end(f"chunk {x},{z} section data ({sections} sections)")
    except DecodeError as error:
        error.offset = base + buffer.pos
        raise
    for _ in range(r.count(1 << 16)):
        r.byte()
        r.short()
        r.varint()
        r.nbt(allow_end=True)  # OPTIONAL_COMPOUND_TAG: TAG_End means no data
    w.light_masks = light_data(r, sections)
    for name, values in heightmaps.items():
        bits = (w.dimension_height() + 1).bit_length()
        expected = -(-256 // (64 // bits))
        if len(values) != expected:
            raise DecodeError(f"heightmap {name} has {len(values)} longs, expected {expected}")
    w.chunks.add((x, z))
    w.chunks_received += 1
    w.chunk_blocks += sum(non_empty)
    return x, z


def chunk_section(r: Reader, w: World, index: int) -> int:
    non_empty = r.short()
    r.short()
    states = paletted_container(r, 4096, w.block_state_count(), block_states=True)
    biomes = paletted_container(r, 4096, len(w.registries.get("minecraft:worldgen/biome", [])) or 1, block_states=False)
    air = w.air_states()
    if air is not None:
        counted = sum(1 for state in states if state not in air)
        if counted != non_empty:
            raise DecodeError(f"non-empty block count is {non_empty}, but {counted} blocks are not air")
    return non_empty, states


def paletted_container(r: Reader, entries: int, global_size: int, block_states: bool) -> list:
    bits = r.ubyte()
    global_bits = max(1, (global_size - 1).bit_length())
    if bits == 0:
        value = r.varint()
        if not 0 <= value < global_size:
            raise DecodeError(f"single-value palette entry {value} is outside the global palette ({global_size})")
        return [value] * entries
    if block_states and bits < 4:
        raise DecodeError(f"block states use {bits} bits; the vanilla client reads 1 to 3 bits as 4-bit storage")
    palette = None
    storage_bits = bits
    if bits <= 8:
        palette = r.array(r.varint, 1 << bits)
        if not palette:
            raise DecodeError("empty palette")
        if any(not 0 <= v < global_size for v in palette):
            raise DecodeError("palette entry outside the global palette")
    else:
        storage_bits = global_bits
        if bits != global_bits:
            raise DecodeError(f"direct palette uses {bits} bits, the client expects {global_bits}")
    per_long = 64 // storage_bits
    longs = [r.long() & 0xFFFFFFFFFFFFFFFF for _ in range(-(-entries // per_long))]
    mask = (1 << storage_bits) - 1
    shifts = [storage_bits * i for i in range(per_long)]
    indices = [(long >> shift) & mask for long in longs for shift in shifts][:entries]
    if palette is not None:
        if max(indices) >= len(palette):
            index = next(i for i, v in enumerate(indices) if v >= len(palette))
            raise DecodeError(f"palette index {indices[index]} at entry {index} is outside a palette of {len(palette)}")
        return [palette[v] for v in indices]
    if max(indices) >= global_size:
        index = next(i for i, v in enumerate(indices) if v >= global_size)
        raise DecodeError(f"global ID {indices[index]} at entry {index} is outside the global palette")
    return indices


def light_data(r: Reader, sections: int) -> tuple:
    raw_masks = [r.bytes_prefixed(64) for _ in range(4)]
    # BitSet.toByteArray never ends with a zero byte; another form decodes, but differs from vanilla bytes.
    if any(raw and raw[-1] == 0 for raw in raw_masks):
        raise DecodeError("light mask has a trailing zero byte (vanilla uses BitSet.toByteArray)")
    masks = [int.from_bytes(raw, "little") for raw in raw_masks]
    for mask in masks:
        if mask >> (sections + 2):
            raise DecodeError(f"light mask has bits above section {sections + 1}")
    sky, block, empty_sky, empty_block = masks
    if sky & empty_sky or block & empty_block:
        raise DecodeError("a light section is in the update mask and in the empty mask")
    for mask, what in ((sky, "sky"), (block, "block")):
        arrays = r.array(lambda: r.bytes_prefixed(2048), sections + 2)
        if len(arrays) != bin(mask).count("1"):
            raise DecodeError(f"{what} light: {len(arrays)} arrays for {bin(mask).count('1')} mask bits")
        if any(len(a) != 2048 for a in arrays):
            raise DecodeError(f"{what} light array is not 2048 bytes")
    return sky, block, empty_sky, empty_block


def light_update(r: Reader, w: World) -> tuple:
    x, z = r.varint(), r.varint()
    w.light_masks = light_data(r, w.section_count())
    return x, z


def set_default_spawn_position(r: Reader, w: World) -> dict:
    w.default_spawn = {"dimension": r.identifier(), "position": list(r.position()), "yaw": r.float(), "pitch": r.float()}
    return w.default_spawn


def initialize_border(r: Reader, w: World) -> dict:
    return {"center": [r.double(), r.double()], "old_size": r.double(), "new_size": r.double(),
            "lerp_time": r.varlong(), "max_size": r.varint(), "warning_blocks": r.varint(), "warning_time": r.varint()}


def set_time(r: Reader, w: World) -> dict:
    game_time = r.long()
    clocks = {}
    for _ in range(r.count(64)):
        clock = r.varint()
        size = len(w.registries.get("minecraft:world_clock", []))
        if size and not 0 <= clock < size:
            raise DecodeError(f"world clock ID {clock} is outside the registry")
        clocks[clock] = (r.varlong(), r.float(), r.float())
    return {"game_time": game_time, "clocks": clocks}


def server_data(r: Reader, w: World) -> dict:
    return {"motd": r.nbt(), "icon": r.optional(lambda: r.bytes_prefixed())}


def ticking_state(r: Reader, w: World) -> tuple:
    return r.float(), r.bool()


def ticking_step(r: Reader, w: World) -> int:
    return r.varint()


def set_health(r: Reader, w: World) -> tuple:
    return r.float(), r.varint(), r.float()


def set_experience(r: Reader, w: World) -> tuple:
    return r.float(), r.varint(), r.varint()


def lp_vec3(r: Reader) -> None:
    lowest = r.ubyte()
    if lowest == 0:
        return
    r.ubyte()
    r.int()
    if lowest & 4:
        r.varint()


def add_entity(r: Reader, w: World) -> int:
    entity = r.varint()
    r.uuid()
    kind = r.varint()
    position = (r.double(), r.double(), r.double())
    w.entities[entity] = (kind, position)
    lp_vec3(r)
    r.byte(), r.byte(), r.byte()
    r.varint()
    return entity


def set_entity_motion(r: Reader, w: World) -> int:
    entity = r.varint()
    lp_vec3(r)
    return entity


def rotate_head(r: Reader, w: World) -> tuple:
    return r.varint(), r.byte()


def entity_event(r: Reader, w: World) -> tuple:
    return r.int(), r.byte()


def player_info_update(r: Reader, w: World) -> list:
    actions = r.ubyte()
    entries = []
    for _ in range(r.count(1 << 12)):
        entry = {"uuid": r.uuid()}
        if actions & 0x01:
            entry["name"] = r.string(16)
            entry["properties"] = r.array(lambda: (r.string(64), r.string(32767), r.optional(lambda: r.string(1024))), 16)
        if actions & 0x02:
            entry["chat"] = r.optional(lambda: (r.uuid(), r.long(), r.bytes_prefixed(512), r.bytes_prefixed(4096)))
        if actions & 0x04:
            entry["game_mode"] = r.varint()
            if entry["game_mode"] not in GAME_MODES:
                raise DecodeError(f"bad game mode {entry['game_mode']}")
        if actions & 0x08:
            entry["listed"] = r.bool()
        if actions & 0x10:
            entry["latency"] = r.varint()
        if actions & 0x20:
            entry["display_name"] = r.optional(r.nbt)
        if actions & 0x40:
            entry["list_order"] = r.varint()
        if actions & 0x80:
            entry["show_hat"] = r.bool()
        entries.append(entry)
    return entries


def update_attributes(r: Reader, w: World) -> tuple:
    entity = r.varint()
    attributes = r.array(lambda: (r.varint(), r.double(), r.array(lambda: (r.identifier(), r.double(), r.varint()), 1024)), 128)
    for _, _, modifiers in attributes:
        if any(op not in (0, 1, 2) for _, _, op in modifiers):
            raise DecodeError("bad attribute modifier operation")
    return entity, attributes


def remove_entities(r: Reader, w: World) -> list:
    removed = r.array(r.varint, 1 << 16)
    for entity in removed:
        w.entities.pop(entity, None)
    return removed

def forget_level_chunk(r: Reader, w: World):
    z, x = r.int(), r.int()
    w.chunks.discard((x, z))
    for key in [k for k in w.sections if k[0] == x and k[2] == z]:
        del w.sections[key]


def stack_component(r: Reader, name: str):
    if name in ("minecraft:damage", "minecraft:repair_cost"):
        return name, r.count(0x7fffffff)
    if name == "minecraft:custom_name":
        if r.data[r.pos:r.pos + 1] not in (b"\x08", b"\x09", b"\x0a"):
            raise DecodeError("invalid custom name tag")
        return name, text_component(r)
    if name in ("minecraft:enchantments", "minecraft:stored_enchantments"):
        # The received order stays; vanilla's map order is not stable between runs (harness #7277).
        levels, seen = [], set()
        for _ in range(r.count(1024)):
            enchantment, level = r.count(0x7fffffff), r.count(255)
            if not level or enchantment in seen:
                raise DecodeError("invalid or duplicate enchantment")
            seen.add(enchantment)
            levels.append((enchantment, level))
        return name, tuple(levels)
    if name == "minecraft:trim":
        material, pattern = r.varint(), r.varint()
        if material <= 0 or pattern <= 0:
            raise Unsupported("inline or invalid armor trim holder")
        return name, material - 1, pattern - 1
    if name == "minecraft:base_color":
        return name, r.count(15)
    raise Unsupported(f"unsupported stack component {name}")


def item_stack(r: Reader):
    """Optional stack with the component patch when present."""
    count = r.count(0x7fffffff)
    if not count:
        return None
    item = r.count(0x7fffffff)
    added, removed = r.count(256), r.count(256)
    if not (added or removed):
        return item, count
    names = extra._component_types()
    seen = set()

    def component_id():
        kind = r.varint()
        if not 0 <= kind < len(names) or kind in seen:
            raise DecodeError(f"unknown or duplicate component id {kind}")
        seen.add(kind)
        return kind

    patch = [stack_component(r, names[component_id()]) for _ in range(added)]
    if removed:
        patch.append(("removed", tuple(component_id() for _ in range(removed))))
    return item, count, *patch


def container_set_content(r: Reader, w: World) -> dict:
    window, state = r.varint(), r.varint()
    slots = [item_stack(r) for _ in range(r.count(1024))]
    carried = item_stack(r)
    w.containers[window] = {"state": state, "slots": slots}
    w.carried = carried
    return {"window": window, "state": state, "slots": slots, "carried": carried}


def container_set_slot(r: Reader, w: World) -> dict:
    window, state, slot = r.varint(), r.varint(), r.short()
    stack = item_stack(r)
    container = w.containers.setdefault(window, {"state": state, "slots": []})
    container["state"] = state
    if 0 <= slot < len(container["slots"]):
        container["slots"][slot] = stack
    return {"window": window, "state": state, "slot": slot, "stack": stack}


def set_cursor_item(r: Reader, w: World):
    w.carried = item_stack(r)
    return w.carried


def set_player_inventory(r: Reader, w: World) -> tuple:
    return r.varint(), item_stack(r)


def open_screen(r: Reader, w: World) -> dict:
    window, menu = r.varint(), r.varint()
    title = r.nbt()
    w.open_window = window
    return {"window": window, "menu": menu, "title": title}


def container_close(r: Reader, w: World) -> int:
    window = r.varint()
    w.open_window = 0
    return window


def block_update(r: Reader, w: World) -> tuple:
    x, y, z = r.position()
    state = r.varint()
    w.set_block(x, y, z, state)
    return (x, y, z), state


def section_blocks_update(r: Reader, w: World) -> list:
    packed = r.long()
    sx, sy, sz = packed >> 42, ((packed & 0xFFFFF) ^ 0x80000) - 0x80000, (((packed >> 20) & 0x3FFFFF) ^ 0x200000) - 0x200000
    changes = []
    for _ in range(r.count(4096)):
        value = r.varlong()
        local, state = value & 0xFFF, value >> 12
        x, y, z = sx * 16 + (local >> 8), sy * 16 + (local & 15), sz * 16 + ((local >> 4) & 15)
        w.set_block(x, y, z, state)
        changes.append(((x, y, z), state))
    return changes


def block_changed_ack(r: Reader, w: World) -> int:
    return r.varint()


def block_entity_data(r: Reader, w: World) -> tuple:
    position = r.position()
    kind = r.varint()
    tag = r.nbt(allow_end=True)
    w.block_entities[position] = (kind, tag)
    return position, kind, tag


def change_difficulty(r: Reader, w: World) -> tuple:
    difficulty = r.ubyte()
    if difficulty > 3:
        raise DecodeError(f"bad difficulty {difficulty}")
    return difficulty, r.bool()


def player_abilities(r: Reader, w: World) -> tuple:
    return r.byte(), r.float(), r.float()


def set_held_slot(r: Reader, w: World) -> int:
    slot = r.varint()
    if not 0 <= slot <= 8:
        raise DecodeError(f"bad held slot {slot}")
    return slot


DECODERS = {
    ("login", "login_disconnect"): login_disconnect,
    ("login", "login_finished"): login_finished,
    ("login", "setup_compression"): lambda r, w: r.varint(),
    ("login", "custom_query"): custom_query,
    ("login", "cookie_request"): cookie_request,
    ("configuration", "custom_payload"): custom_payload,
    ("configuration", "update_enabled_features"): update_enabled_features,
    ("configuration", "select_known_packs"): select_known_packs,
    ("configuration", "registry_data"): registry_data,
    ("configuration", "update_tags"): update_tags,
    ("configuration", "keep_alive"): keep_alive,
    ("configuration", "ping"): ping,
    ("configuration", "finish_configuration"): empty,
    ("configuration", "reset_chat"): empty,
    ("configuration", "disconnect"): disconnect,
    ("configuration", "resource_pack_push"): resource_pack_push,
    ("configuration", "custom_report_details"): custom_report_details,
    ("configuration", "cookie_request"): cookie_request,
    ("configuration", "store_cookie"): store_cookie,
    ("configuration", "code_of_conduct"): code_of_conduct,
    ("play", "login"): login,
    ("play", "respawn"): respawn,
    ("play", "player_position"): player_position,
    ("play", "keep_alive"): keep_alive,
    ("play", "ping"): ping,
    ("play", "disconnect"): disconnect,
    ("play", "start_configuration"): empty,
    ("play", "bundle_delimiter"): empty,
    ("play", "game_event"): game_event,
    ("play", "set_chunk_cache_center"): set_chunk_cache_center,
    ("play", "set_chunk_cache_radius"): set_chunk_cache_radius,
    ("play", "set_simulation_distance"): set_simulation_distance,
    ("play", "chunk_batch_start"): chunk_batch_start,
    ("play", "chunk_batch_finished"): chunk_batch_finished,
    ("play", "level_chunk_with_light"): level_chunk_with_light,
    ("play", "light_update"): light_update,
    ("play", "set_default_spawn_position"): set_default_spawn_position,
    ("play", "initialize_border"): initialize_border,
    ("play", "set_time"): set_time,
    ("play", "server_data"): server_data,
    ("play", "ticking_state"): ticking_state,
    ("play", "ticking_step"): ticking_step,
    ("play", "set_health"): set_health,
    ("play", "set_experience"): set_experience,
    ("play", "add_entity"): add_entity,
    ("play", "set_entity_motion"): set_entity_motion,
    ("play", "rotate_head"): rotate_head,
    ("play", "entity_event"): entity_event,
    ("play", "remove_entities"): remove_entities,
    ("play", "player_info_update"): player_info_update,
    ("play", "update_attributes"): update_attributes,
    ("play", "update_tags"): update_tags,
    ("play", "update_recipes"): recipes.update_recipes,
    ("play", "update_advancements"): extra.update_advancements,
    ("play", "sound"): extra.sound,
    ("play", "sound_entity"): extra.sound_entity,
    ("play", "waypoint"): extra.waypoint,
    ("play", "recipe_book_add"): recipes.recipe_book_add,
    ("play", "recipe_book_remove"): recipes.recipe_book_remove,
    ("play", "recipe_book_settings"): recipes.recipe_book_settings,
    ("play", "forget_level_chunk"): forget_level_chunk,
    ("play", "block_update"): block_update,
    ("play", "section_blocks_update"): section_blocks_update,
    ("play", "block_changed_ack"): block_changed_ack,
    ("play", "block_entity_data"): block_entity_data,
    ("play", "container_set_content"): container_set_content,
    ("play", "container_set_slot"): container_set_slot,
    ("play", "set_cursor_item"): set_cursor_item,
    ("play", "set_player_inventory"): set_player_inventory,
    ("play", "open_screen"): open_screen,
    ("play", "pong_response"): lambda r, w: r.long(),
    ("play", "container_close"): container_close,
    ("play", "change_difficulty"): change_difficulty,
    ("play", "player_abilities"): player_abilities,
    ("play", "set_held_slot"): set_held_slot,
    ("play", "resource_pack_push"): resource_pack_push,
    ("play", "cookie_request"): cookie_request,
    ("play", "store_cookie"): store_cookie,
}

# A server must not send these without the client being able to check them.
REQUIRED = {
    ("login", "login_finished"),
    ("configuration", "registry_data"),
    ("configuration", "update_tags"),
    ("configuration", "select_known_packs"),
    ("play", "login"),
    ("play", "player_position"),
    ("play", "level_chunk_with_light"),
    ("play", "chunk_batch_finished"),
}
