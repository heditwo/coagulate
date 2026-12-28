"""Block states and per-state properties."""

from .common import check, const_name, fit_type, float_array, header, int_array, NONE16, short_name, sort_key, str_array


def emit_blocks(m, src):
    out = [header(src), "namespace vanilla.block\n\n"]
    out.append("pub const STATE_COUNT: u32 = %d\n" % m.state_count)
    out.append("pub const BLOCK_COUNT: u32 = %d\n" % len(m.blocks))
    out.append("/// Bits for one entry of the global block state palette in chunk data.\n")
    out.append("pub const STATE_BITS: u32 = %d\n" % (m.state_count - 1).bit_length())
    out.append(int_array("FIRST_STATE", "u32", [b["first"] for b in m.blocks] + [m.state_count], 16))
    offsets = [b["default"] - b["first"] for b in m.blocks]
    out.append(int_array("DEFAULT_OFFSET", fit_type(offsets), offsets))
    starts, props = [0], []
    for b in m.blocks:
        props.extend(b["props"])
        starts.append(len(props))
    out.append(int_array("PROP_START", fit_type(starts), starts))
    out.append(int_array("BLOCK_PROP", fit_type(props), props))
    out.append(str_array("PROP_NAME", [p for p, _ in m.prop_defs]))
    vstarts, values = [0], []
    for _, vals in m.prop_defs:
        values.extend(vals)
        vstarts.append(len(values))
    out.append(int_array("PROP_VALUE_START", fit_type(vstarts), vstarts))
    out.append(str_array("PROP_VALUE", values, 10))
    out.append("\nnamespace vanilla.block_state\n\n")
    for b in m.blocks:
        out.append("pub const %s: u32 = %d\n" % (const_name(short_name(b["name"])), b["default"]))
    return "".join(out)


# ---------------------------------------------------------------- extracted data (tools/codegen/extractor/extract.sh)

STATE_FLAGS = ["propagates_skylight_down", "use_shape_for_light_occlusion", "solid", "solid_render",
               "can_occlude", "redstone_conductor", "suffocating", "collision_full_block", "large_collision",
               "replaceable", "air", "liquid", "ignited_by_lava", "requires_correct_tool", "random_ticking",
               "block_entity", "signal_source", "analog_output", "offset", "fluid_source",
               "collision_context_dependent", "fluid_falling"]
SHAPE_KINDS = ["collision", "outline", "interaction", "occlusion", "support"]
PUSH_REACTIONS = ["push_pull", "push", "popped", "immoveable", "ignore_entity"]
# The order of vanilla.block.SpawnPredicate (templates/block_properties.blood).
SPAWN_PREDICATES = ["default", "never", "always", "ocelot_or_parrot", "polar_bear", "fire_immune"]


def emit_block_properties(m, src):
    b = m.x_blocks
    st = b["states"]
    fluids = m.by_name["minecraft:fluid"]["ids"]
    sounds = sorted({s["sound_set"] for s in st if s["sound_set"]}, key=sort_key)
    instruments = sorted({s["instrument"] for s in st}, key=sort_key)
    path_types = b["path_types"]
    props, prop_index, state_prop = [], {}, []
    shape_sets, shape_set_index, state_shape = [], {}, []
    for s in st:
        flags = 0
        for i, f in enumerate(STATE_FLAGS):
            if s[f]:
                flags |= 1 << i
        check(s["push_reaction"] in PUSH_REACTIONS, "unknown push reaction " + s["push_reaction"])
        rec = (s["hardness"], s["light_emission"], s["light_dampening"], s["map_color"],
               PUSH_REACTIONS.index(s["push_reaction"]),
               sounds.index(s["sound_set"]) + 1 if s["sound_set"] else 0,
               instruments.index(s["instrument"]), fluids[s["fluid"]], s["fluid_amount"], s["face_sturdy"], flags,
               path_types.index(s["path_type_raw"]),
               sum(1 << i for i, v in enumerate(s["pathfindable"]) if v),
               sum(1 << i for i, v in enumerate(s["heightmap_opaque"]) if v))
        if rec not in prop_index:
            prop_index[rec] = len(props)
            props.append(rec)
        state_prop.append(prop_index[rec])
        shp = tuple(s[k] for k in SHAPE_KINDS) + tuple(s["face_occlusion"])
        if shp not in shape_set_index:
            shape_set_index[shp] = len(shape_sets)
            shape_sets.append(shp)
        state_shape.append(shape_set_index[shp])
    out = [header(src), "namespace vanilla.block\n\n"]
    out.append(int_array("STATE_PROPS", "u16", state_prop))
    out.append(int_array("STATE_SHAPES", "u16", state_shape))
    cols = list(zip(*props))
    out.append(float_array("P_HARDNESS", "f32", list(cols[0])))
    for name, col in (("P_LIGHT_EMISSION", 1), ("P_LIGHT_DAMPENING", 2), ("P_MAP_COLOR", 3), ("P_PUSH", 4),
                      ("P_SOUND", 5), ("P_INSTRUMENT", 6), ("P_FLUID", 7), ("P_FLUID_AMOUNT", 8)):
        out.append(int_array(name, "u8", list(cols[col]), 40))
    out.append(int_array("P_STURDY", "u32", list(cols[9]), 16))
    out.append(int_array("P_PATH_TYPE", "u8", list(cols[11]), 40))
    out.append(int_array("P_PATHFINDABLE", "u8", list(cols[12]), 40))
    out.append(int_array("P_HEIGHTMAP_OPAQUE", "u8", list(cols[13]), 40))
    out.append(str_array("PATH_TYPE_NAME", path_types, 4))
    out.append(int_array("P_FLAGS", "u32", list(cols[10]), 16))
    out.append(str_array("SOUND_SET_NAME", sounds, 4))
    out.append(str_array("INSTRUMENT_NAME", instruments, 6))
    flat = [i for sset in shape_sets for i in sset]
    out.append(int_array("SHAPE_SET", "u16", flat))
    shapes = b["shapes"]
    starts, boxes = [0], []
    for shape in shapes:
        for box in shape["boxes"]:
            boxes.extend(box)
        starts.append(len(boxes) // 6)
    out.append(int_array("SHAPE_START", "u16", starts))
    out.append(float_array("SHAPE_BOX", "f64", boxes))
    blocks_id = [i for i, x in enumerate(shapes) if x["is_block"]]
    empty_id = [i for i, x in enumerate(shapes) if x["is_empty"]]
    check(len(blocks_id) == 1 and len(empty_id) == 1, "Shapes.block() or Shapes.empty() not found once")
    out.append("pub const EMPTY_SHAPE: u32 = %d\n" % empty_id[0])
    out.append("pub const FULL_CUBE_SHAPE: u32 = %d\n" % blocks_id[0])
    out.append("pub const SHAPE_COUNT: u32 = %d\n" % len(shapes))
    sout = ["\nnamespace vanilla.shape\n\n"]
    kinds = sorted({x["kind"] for x in shapes}, key=sort_key)
    sout.append(str_array("KIND_NAME", kinds, 4))
    sout.append(int_array("KIND", "u8", [kinds.index(x["kind"]) for x in shapes], 40))
    sout.append(int_array("SIZE", "u8", [v for x in shapes for v in x["size"]], 30))
    cstart, coords = [0], []
    for x in shapes:
        check(all(len(x["coords"][i]) == x["size"][i] + 1 for i in range(3)), "coordinate count is not size + 1")
        for axis in x["coords"]:
            coords.extend(axis)
            cstart.append(len(coords))
    sout.append(int_array("COORD_START", "u32", cstart, 16))
    sout.append(int_array("CUBE_RANGE", "u8", [1 if v else 0 for x in shapes for v in x["coords_is_cube_range"]], 30))
    sout.append(float_array("COORD", "f64", coords, 8))
    fstart, fbytes = [0], bytearray()
    for x in shapes:
        fbytes += bytes.fromhex(x["full"])
        fstart.append(len(fbytes))
    sout.append(int_array("FULL_START", "u32", fstart, 16))
    sout.append(int_array("FULL", "u8", list(fbytes), 40))
    sout.append("const FIRST_FULL: [i32; %d] = [%s]\n" % (len(shapes) * 3, ", ".join(str(v) for x in shapes for v in x["first_full"])))
    sout.append("const LAST_FULL: [i32; %d] = [%s]\n" % (len(shapes) * 3, ", ".join(str(v) for x in shapes for v in x["last_full"])))
    blk = b["blocks"]
    items = m.by_name["minecraft:item"]["ids"]
    out.append(float_array("B_EXPLOSION_RESISTANCE", "f32", [x["explosion_resistance"] for x in blk]))
    out.append(float_array("B_FRICTION", "f32", [x["friction"] for x in blk]))
    out.append(float_array("B_SPEED_FACTOR", "f32", [x["speed_factor"] for x in blk]))
    out.append(float_array("B_JUMP_FACTOR", "f32", [x["jump_factor"] for x in blk]))
    out.append(float_array("B_BOUNCE", "f32", [x["bounce_restitution"] for x in blk]))
    out.append(int_array("B_BURN_ODDS", "u8", [x["burn_odds"] for x in blk], 40))
    out.append(int_array("B_IGNITE_ODDS", "u8", [x["ignite_odds"] for x in blk], 40))
    out.append(int_array("B_DYNAMIC_SHAPE", "u8", [1 if x["dynamic_shape"] else 0 for x in blk], 40))
    for x in blk:
        check(x["spawn_predicate"] in SPAWN_PREDICATES, "unknown spawn predicate " + x["spawn_predicate"])
    out.append(int_array("B_SPAWN_PREDICATE", "u8", [SPAWN_PREDICATES.index(x["spawn_predicate"]) for x in blk], 40))
    bclasses = sorted({x["class"] for x in blk}, key=sort_key)
    out.append(int_array("B_CLASS", "u16", [bclasses.index(x["class"]) for x in blk]))
    out.append(str_array("BLOCK_CLASS_NAME", bclasses, 4))
    first = {}
    for x in blk:
        first.setdefault(x["class"], x)
    type_names = sorted({n for x in blk for n in x["class_chain"] + x["interfaces"]}, key=sort_key)
    chain_start, chain, iface_start, ifaces = [0], [], [0], []
    for c in bclasses:
        x = first[c]
        check(x["class_chain"][0] == c and x["class_chain"][-1] == "Block", "class chain of %s" % c)
        check(all((y["class_chain"], y["interfaces"]) == (x["class_chain"], x["interfaces"]) for y in blk if y["class"] == c),
              "block class %s has more than one class chain" % c)
        chain.extend(type_names.index(n) for n in x["class_chain"])
        chain_start.append(len(chain))
        ifaces.extend(type_names.index(n) for n in x["interfaces"])
        iface_start.append(len(ifaces))
    out.append(str_array("TYPE_NAME", type_names, 4))
    out.append(int_array("CLASS_CHAIN_START", "u16", chain_start))
    out.append(int_array("CLASS_CHAIN", "u16", chain))
    out.append(int_array("INTERFACE_START", "u16", iface_start))
    out.append(int_array("INTERFACE", "u16", ifaces))
    out.append(str_array("B_FIELDS", [x["fields"] for x in blk], 1))
    offsets = ["none", "xz", "xyz"]
    out.append(int_array("B_OFFSET_TYPE", "u8", [offsets.index(x["offset_type"]) for x in blk], 40))
    out.append(float_array("B_MAX_H_OFFSET", "f32", [x["max_horizontal_offset"] for x in blk]))
    out.append(float_array("B_MAX_V_OFFSET", "f32", [x["max_vertical_offset"] for x in blk]))
    out.append(int_array("B_ITEM", "u16", [items[x["item"]] for x in blk]))
    bet = m.by_name["minecraft:block_entity_type"]["ids"]
    out.append(int_array("B_BLOCK_ENTITY", "u16", [bet[x["block_entity_type"]] if x["block_entity_type"] else NONE16 for x in blk]))
    return "".join(out) + "".join(sout)
