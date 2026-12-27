"""harness.json for the Python harness."""

import json
import os

from .common import load_json, short_name, sort_key
from .files import replace_file


def write_harness_json(m, extract_dir, gen_dir):
    """A plain JSON summary for the Python harness, keyed by network ids (list index = id)."""
    block_tags = {}
    for reg, tags in m.tag_registries:
        if reg["name"] == "minecraft:block":
            block_tags = dict(tags)
    mineable = sorted((n for n in block_tags if n.startswith("minecraft:mineable/")), key=sort_key)
    tools_of = {}
    for n in mineable:
        for b in block_tags[n]:
            tools_of.setdefault(b, []).append(n)
    state_block = []
    for i, blk in enumerate(m.blocks):
        state_block.extend([i] * blk["count"])
    states = []
    for sid, s in enumerate(m.x_blocks["states"]):
        b = state_block[sid]
        states.append({"block": m.blocks[b]["name"], "hardness": s["hardness"],
                       "requires_correct_tool": s["requires_correct_tool"], "tool_tags": tools_of.get(b, [])})
    comp_root = os.path.join(gen_dir, "reports", "minecraft", "components", "item")
    items = []
    for name in m.by_name["minecraft:item"]["entries"]:
        c = load_json(os.path.join(comp_root, short_name(name) + ".json"))["components"]
        items.append({"name": name, "max_stack_size": c.get("minecraft:max_stack_size", 1),
                      "max_damage": c.get("minecraft:max_damage"), "tool": c.get("minecraft:tool"),
                      "food": c.get("minecraft:food"), "consumable": c.get("minecraft:consumable")})
    entities = [{"name": x["name"], "width": x["width"], "height": x["height"], "eye_height": x["eye_height"]}
                for x in m.x_entities]
    out = {"block_states": states, "items": items, "entity_types": entities,
           "block_tags": {n: block_tags[n] for n in sorted(block_tags, key=sort_key)}}
    text = json.dumps(out, separators=(",", ":"), sort_keys=True).encode("utf-8")
    replace_file(os.path.join(extract_dir, "harness.json"), lambda f: f.write(text))
