"""NBT for the Registry Data packet: data pack JSON to tags as vanilla converts it, and NBT bytes."""

import struct

from .common import check, GenError


# The network codecs of these registries do not contain these fields, so the client never reads them.
SERVER_ONLY_FIELDS = {
    "worldgen/biome": ["carvers", "features", "spawners", "spawn_costs"],
    "cat_variant": ["spawn_conditions"],
    "chicken_variant": ["spawn_conditions"],
    "cow_variant": ["spawn_conditions"],
    "frog_variant": ["spawn_conditions"],
    "pig_variant": ["spawn_conditions"],
    "wolf_variant": ["spawn_conditions"],
    "zombie_nautilus_variant": ["spawn_conditions"],
}


# Environment attributes and timeline tracks that the server does not synchronise. Learned from a
# vanilla 26.4.1 capture (tools/codegen/traces/capture.py). Any other gameplay attribute stops the generator.
SERVER_ONLY_ATTRIBUTES = {
    "minecraft:gameplay/baby_villager_activity", "minecraft:gameplay/villager_activity",
    "minecraft:gameplay/bed_rule", "minecraft:gameplay/bees_stay_in_hive",
    "minecraft:gameplay/can_pillager_patrol_spawn", "minecraft:gameplay/can_start_raid",
    "minecraft:gameplay/cat_waking_up_gift_chance", "minecraft:gameplay/creature_world_gen_spawn_probability",
    "minecraft:gameplay/eyeblossom_open", "minecraft:gameplay/increased_fire_burnout",
    "minecraft:gameplay/monsters_burn", "minecraft:gameplay/natural_mob_spawns",
    "minecraft:gameplay/nether_portal_spawns_piglin", "minecraft:gameplay/respawn_anchor_works",
    "minecraft:gameplay/snow_golem_melts", "minecraft:gameplay/straw_bed_rule",
    "minecraft:gameplay/surface_slime_spawn_chance", "minecraft:gameplay/turtle_egg_hatch_chance",
}
SYNCED_GAMEPLAY_ATTRIBUTES = {
    "minecraft:gameplay/creaking_active", "minecraft:gameplay/fast_lava", "minecraft:gameplay/piglins_zombify",
    "minecraft:gameplay/sky_light_level", "minecraft:gameplay/water_evaporates",
}
ATTRIBUTE_MAPS = {"worldgen/biome": "attributes", "dimension_type": "attributes", "timeline": "tracks"}


# The network codecs write decimals as float, except these fields (paths: ".key" for a compound
# entry, "[]" for a list element). Learned from a vanilla 26.4.1 capture.
DOUBLE_FIELDS = {
    "dimension_type": {".coordinate_scale", ".attributes.minecraft:audio/ambient_sounds.mood.offset"},
    "worldgen/biome": {".attributes.minecraft:audio/ambient_sounds.mood.offset",
                       ".attributes.minecraft:audio/ambient_sounds.additions.tick_chance"},
    "dispense_behavior": {"[].offset[]", "[].scale"},
    "enchantment": {
        ".effects.minecraft:post_attack[].requirements.predicate.minecraft:movement.fall_distance.min",
        ".effects.minecraft:post_piercing_attack[].effect.effects[].coordinate_scale[]",
        ".effects.minecraft:post_piercing_attack[].effect.effects[].direction[]",
        ".effects.minecraft:tick[].requirements.predicate.minecraft:movement.horizontal_speed.min",
        ".effects.minecraft:tick[].requirements.terms[].predicate.minecraft:movement.horizontal_speed.min",
    },
    "sulfur_cube_archetype": {".attribute_modifiers[].amount"},
    "worldgen/block_state_provider": {".noise.base_amplitude", ".slow_noise.base_amplitude"},
}
LONG_FIELDS = {"worldgen/block_state_provider": {".seed"}}


# Block positions (Vec3i codec) are int arrays.
INT_ARRAY_KEYS = {"offset"}


# ---------------------------------------------------------------- network NBT

TAG_END, TAG_BYTE, TAG_SHORT, TAG_INT, TAG_LONG, TAG_FLOAT, TAG_DOUBLE = 0, 1, 2, 3, 4, 5, 6
TAG_BYTE_ARRAY, TAG_STRING, TAG_LIST, TAG_COMPOUND, TAG_INT_ARRAY, TAG_LONG_ARRAY = 7, 8, 9, 10, 11, 12


def mutf8(s):
    out = bytearray()
    for ch in s:
        cp = ord(ch)
        units = [cp] if cp < 0x10000 else [0xD800 + ((cp - 0x10000) >> 10), 0xDC00 + ((cp - 0x10000) & 0x3FF)]
        for u in units:
            if 0 < u < 0x80:
                out.append(u)
            elif u < 0x800:
                out += bytes([0xC0 | (u >> 6), 0x80 | (u & 0x3F)])
            else:
                out += bytes([0xE0 | (u >> 12), 0x80 | ((u >> 6) & 0x3F), 0x80 | (u & 0x3F)])
    check(len(out) < 65536, "NBT string too long")
    return bytes(out)


def java_hash(s):
    h = 0
    units = s.encode("utf-16-be")
    for i in range(0, len(units), 2):
        h = (31 * h + ((units[i] << 8) | units[i + 1])) & 0xFFFFFFFF
    return h


def hash_map_order(keys):
    """Iteration order of a java.util.HashMap filled with keys in this order (default capacity)."""
    capacity = 16
    while len(keys) > capacity * 3 // 4:
        capacity *= 2

    def bucket(k):
        h = java_hash(k)
        return (h ^ (h >> 16)) & (capacity - 1)

    return [k for _, k in sorted(enumerate(keys), key=lambda ik: (bucket(ik[1]), ik[0]))]


def strip_attributes(registry, value):
    key = ATTRIBUTE_MAPS.get(registry)
    if key is None or not isinstance(value.get(key), dict):
        return
    attributes = value[key]
    for name in list(attributes):
        if name.startswith("minecraft:gameplay/"):
            check(name in SERVER_ONLY_ATTRIBUTES or name in SYNCED_GAMEPLAY_ATTRIBUTES,
                  "unknown gameplay attribute %s: is it synchronised?" % name)
        if name in SERVER_ONLY_ATTRIBUTES:
            del attributes[name]
    if not attributes:
        del value[key]


def to_tag(v, registry="", path=""):
    """Convert a JSON value to (tag type, value) as the vanilla network codec writes it."""
    if isinstance(v, bool):
        return (TAG_BYTE, 1 if v else 0)
    if isinstance(v, int):
        if path in LONG_FIELDS.get(registry, ()):
            return (TAG_LONG, v)
        if -2**31 <= v < 2**31:
            return (TAG_INT, v)
        check(-2**63 <= v < 2**63, "integer out of range: %d" % v)
        return (TAG_LONG, v)
    if isinstance(v, float):
        return (TAG_DOUBLE if path in DOUBLE_FIELDS.get(registry, ()) else TAG_FLOAT, v)
    if isinstance(v, str):
        return (TAG_STRING, v)
    if isinstance(v, dict):
        return (TAG_COMPOUND, [(k, to_tag(v[k], registry, path + "." + k)) for k in hash_map_order(list(v))])
    if isinstance(v, list):
        key = path.rsplit(".", 1)[-1]
        if key in INT_ARRAY_KEYS and v and all(isinstance(x, int) and not isinstance(x, bool) for x in v):
            return (TAG_INT_ARRAY, v)
        items = [to_tag(x, registry, path + "[]") for x in v]
        kinds = {t for t, _ in items}
        if kinds and kinds <= {TAG_INT, TAG_LONG, TAG_FLOAT, TAG_DOUBLE} and len(kinds) > 1:
            target = max(kinds, key=[TAG_INT, TAG_LONG, TAG_FLOAT, TAG_DOUBLE].index)
            items = [(target, float(x) if target in (TAG_FLOAT, TAG_DOUBLE) else x) for _, x in items]
        return (TAG_LIST, items)
    raise GenError("unsupported JSON value: %r" % (v,))


def is_wrapper(tag):
    return tag[0] == TAG_COMPOUND and len(tag[1]) == 1 and tag[1][0][0] == ""


def write_payload(out, tag):
    t, v = tag
    if t == TAG_BYTE:
        out += struct.pack(">b", v)
    elif t == TAG_INT:
        out += struct.pack(">i", v)
    elif t == TAG_LONG:
        out += struct.pack(">q", v)
    elif t == TAG_FLOAT:
        out += struct.pack(">f", v)
    elif t == TAG_DOUBLE:
        out += struct.pack(">d", v)
    elif t == TAG_INT_ARRAY:
        out += struct.pack(">i", len(v)) + b"".join(struct.pack(">i", x) for x in v)
    elif t == TAG_STRING:
        b = mutf8(v)
        out += struct.pack(">H", len(b)) + b
    elif t == TAG_COMPOUND:
        for k, x in v:
            out.append(x[0])
            kb = mutf8(k)
            out += struct.pack(">H", len(kb)) + kb
            write_payload(out, x)
        out.append(TAG_END)
    elif t == TAG_LIST:
        kinds = {x[0] for x in v}
        if not v:
            elem = TAG_END
        elif len(kinds) == 1:
            elem = v[0][0]
        else:
            elem = TAG_COMPOUND
        out.append(elem)
        out += struct.pack(">i", len(v))
        for x in v:
            if elem == TAG_COMPOUND and (x[0] != TAG_COMPOUND or is_wrapper(x)):
                x = (TAG_COMPOUND, [("", x)])
            write_payload(out, x)
    else:
        raise GenError("cannot write tag %d" % t)


def network_nbt(value, registry=""):
    tag = to_tag(value, registry)
    out = bytearray([tag[0]])
    write_payload(out, tag)
    return bytes(out)


def read_nbt(data):
    """Decode network NBT to the typed tree that to_tag makes, to verify the writer."""
    pos = [0]

    def take(n):
        check(pos[0] + n <= len(data), "NBT truncated")
        b = data[pos[0]:pos[0] + n]
        pos[0] += n
        return b

    def mstr():
        n = struct.unpack(">H", take(2))[0]
        return take(n).decode("utf-8", errors="surrogatepass")

    scalar = {TAG_BYTE: ">b", TAG_SHORT: ">h", TAG_INT: ">i", TAG_LONG: ">q", TAG_FLOAT: ">f", TAG_DOUBLE: ">d"}

    def payload(t):
        if t in scalar:
            return (t, struct.unpack(scalar[t], take(struct.calcsize(scalar[t])))[0])
        if t == TAG_STRING:
            return (t, mstr())
        if t == TAG_INT_ARRAY:
            n = struct.unpack(">i", take(4))[0]
            return (t, list(struct.unpack(">%di" % n, take(4 * n))))
        if t == TAG_COMPOUND:
            entries = []
            while True:
                k = take(1)[0]
                if k == TAG_END:
                    return (t, entries)
                name = mstr()
                entries.append((name, payload(k)))
        if t == TAG_LIST:
            e = take(1)[0]
            n = struct.unpack(">i", take(4))[0]
            items = [payload(e) for _ in range(n)]
            if e == TAG_COMPOUND:
                items = [x[1][0][1] if is_wrapper(x) else x for x in items]
            return (t, items)
        raise GenError("cannot read tag %d" % t)

    v = payload(take(1)[0])
    check(pos[0] == len(data), "NBT has trailing bytes")
    return v


def rounded(tag):
    t, v = tag
    if t == TAG_FLOAT:
        return (t, struct.unpack(">f", struct.pack(">f", v))[0])
    if t == TAG_COMPOUND:
        return (t, [(k, rounded(x)) for k, x in v])
    if t == TAG_LIST:
        return (t, [rounded(x) for x in v])
    return tag
