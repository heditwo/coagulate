"""Observe generated overworld terrain and verify the saved generator and target chunk."""

from pathlib import Path

from harness.diff import anvil, parity_map, plan
from harness.joinkit.wire import Tag
from harness.suite import data_map

PROFILES = {"minecraft:normal": "default", "minecraft:flat": "preset-flat"}


def supported(probe):
    return (probe["registry"] == "dimension" and probe["variant"] == "generate"
            and probe["entry"] == "minecraft:overworld" and probe["details"]["preset"] in PROFILES)


def scenario(probes):
    if len(probes) != 1 or not supported(probes[0]):
        raise ValueError("expected one overworld generation probe")
    parity_map.check_inputs(probes)
    probe, = probes
    preset = probe["details"]["preset"]
    x, y, z = probe["pos"]
    steps = [{"rcon": f"forceload add {x} {z}"},
             {"wait_ticks": 40}, {"rcon": "tick freeze", "expect": "The game is frozen"},
             {"rcon": "seed", "expect": f"Seed: [{probe['details']['seed']}]"},
             {"rcon": "time query gametime"},
             {"rcon": f"execute if block {x} {y} {z} minecraft:air"},
             {"rcon": "time query gametime"},
             {"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"}]
    case = {"name": "generate-" + preset.split(":")[1], "profile": PROFILES[preset], "prelude": [], "steps": steps}
    index, = [i for i, step in enumerate(steps) if step.get("rcon", "").startswith("execute if block ")]
    return case, {index: (probe, 0, "air")}


def observations(case, owners, result):
    records = result["steps"]
    if (result.get("error") or result.get("errors") or result.get("bots") != {}
            or result.get("scenario") != case["name"] or plan.check(case, records)):
        raise ValueError("incomplete generation lane")
    plan.require_probe_setup(records)
    for record in records:
        if (record.get("error") or record.get("errors")
                or "expect" in record and record.get("output") != record["expect"]):
            raise ValueError(f"wrong generation reply at step {record['step']}")
    (index, (probe, tick, _)), = owners.items()
    start = plan.game_time(records[index - 1].get("output"))
    if start is None or start != plan.game_time(records[index + 1].get("output")):
        raise ValueError("generation read outside frozen window")
    reply = records[index].get("output")
    if reply not in ("Test passed", "Test failed"):
        raise ValueError("missing generated block read")
    return {(probe["id"], "live", tick): reply == "Test passed"}


def preset_tag(value):
    if isinstance(value, dict):
        return Tag("compound", {key: preset_tag(v) for key, v in value.items()})
    if isinstance(value, list):
        items = [preset_tag(v) for v in value]
        return Tag("list", items, items[0].type if items else "end")
    if type(value) is bool:
        return Tag("byte", int(value))
    if type(value) is int:
        return Tag("int", value)
    if isinstance(value, str):
        return Tag("string", value)
    raise ValueError("unsupported world preset field")


def verify_settings(root, details):
    if root.type != "compound" or root.value.get("DataVersion") != Tag("int", 5141):
        raise ValueError("invalid world generation data version")
    data = root.value["data"].value
    if (data["seed"] != Tag("long", details["seed"]) or data["generate_structures"] != Tag("byte", 1)
            or data["bonus_chest"] != Tag("byte", 0)):
        raise ValueError("wrong saved generation settings")
    preset = dict(data_map.definitions("worldgen/world_preset"))[details["preset"]]
    if data["dimensions"] != preset_tag(preset["dimensions"]):
        raise ValueError("wrong saved world preset")


def generated_state(folder, probe):
    from harness.diff.parity_lab import saved_state

    world = folder / "world"
    details = probe["details"]
    verify_settings(anvil.read_nbt_file(world / "data/minecraft/world_gen_settings.dat", typed=True), details)
    x, _, z = probe["pos"]
    path = Path(anvil.region_folder(world)) / f"r.{x >> 9}.{z >> 9}.mca"
    chunks = anvil.read_region(path)
    chunk = chunks[x >> 4, z >> 4]
    bottom = details["min_y"] // 16
    if chunk.get("DataVersion") != 5141 or chunk.get("yPos") != bottom:
        raise ValueError("wrong generated chunk version or height")
    sections = {s["Y"]: s for s in chunk["sections"]}
    if len(sections) != len(chunk["sections"]):
        raise ValueError("duplicate generated section")
    for y in range(bottom, bottom + details["height"] // 16):
        section = sections[y]
        anvil.unpack_palette(section["block_states"], 4096, 4)
        anvil.unpack_palette(section["biomes"], 4096, 1)
    state = saved_state(chunks, probe["pos"])
    if not state:
        raise ValueError("missing full generation chunk")
    return state


def verify_save(folder, probe, reads):
    state = generated_state(folder, probe)
    key = probe["id"], "live", 0
    if reads[key] != (state == "minecraft:air"):
        raise ValueError("saved terrain disagrees with the block read")
    reads[key] = state
