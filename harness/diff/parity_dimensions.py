"""Observe generated terrain in any dimension and verify the saved generator and target chunk."""

import json
from pathlib import Path

from harness.diff import anvil, parity_map, plan
from harness.joinkit.wire import Tag
from harness.suite.records import read_json

OVERWORLD = "minecraft:overworld"
DEBUG_PRESET = "minecraft:debug_all_block_states"
PROFILES = {
    "minecraft:normal": "default",
    "minecraft:flat": "preset-flat",
    "minecraft:flat_all_dimensions": "preset-flat-all-dimensions",
    "minecraft:large_biomes": "preset-large-biomes",
    "minecraft:amplified": "preset-amplified",
    "minecraft:single_biome_surface": "preset-single-biome-surface",
    DEBUG_PRESET: "debug-online",
}
DIMENSIONS = {"minecraft:overworld", "minecraft:the_nether", "minecraft:the_end"}


def supported(probe):
    return (probe["registry"] == "dimension" and probe["variant"] in ("generate", "reload")
            and probe["entry"] in DIMENSIONS and probe["details"]["preset"] in PROFILES)


def scenario(probes, *, restarted=False):
    if len(probes) != 1 or not supported(probes[0]):
        raise ValueError("expected one generation probe")
    probe, = probes
    if restarted and probe["variant"] != "reload":
        raise ValueError("unexpected dimension restart")
    parity_map.check_inputs(probes)
    preset = probe["details"]["preset"]
    entry = probe["entry"]
    x, y, z = probe["pos"]
    prefix = "" if entry == OVERWORLD else f"execute in {entry} "
    suffix = "" if entry == OVERWORLD else "-" + entry.split(":")[1]
    seed = {"rcon": "seed", "expect": f"Seed: [{probe['details']['seed']}]"}
    read = {"rcon": f"{prefix or 'execute '}if block {x} {y} {z} minecraft:air"}
    save = {"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"}
    if restarted:
        name = "reload-" + preset.split(":")[1] + suffix + "--reload"
        steps = [{"rcon": "tick freeze", "expect": "The game is frozen"},
                 seed,
                 {"rcon": "time query gametime"},
                 read,
                 {"rcon": "time query gametime"},
                 save]
        # The generation lane has no prelude, so the reopened world keeps the default game rules.
        case = {"name": name, "profile": PROFILES[preset], "prelude": [], "steps": steps}
    else:
        # A debug world never advances its game time, so it cannot reach the frozen-time default.
        if preset == DEBUG_PRESET:
            from harness.diff.parity_lab import DEBUG_FREEZE
            freeze = [dict(DEBUG_FREEZE)]
        else:
            # No gamerule stops the weather in these worlds: clear it again at the frozen time, so the
            # countdown does not depend on the game time at the first clear.
            freeze = [*plan.freeze_steps(), {"rcon": plan.CLEAR_WEATHER, "expect": plan.CLEAR_REPLY}]
        load = {"rcon": f"{prefix}{'run ' if prefix else ''}forceload add {x} {z}"}
        if entry != OVERWORLD:
            load["expect"] = f"Marked chunk [{x >> 4}, {z >> 4}] in {entry} to be force loaded"
        # Vanilla's forceload add returns before the chunk generates; a sprint that ends before the forced
        # chunks tick keeps their saved fluid ticks unrun (worldgen #7236).
        loaded = {"wait_until": [f"{prefix or 'execute '}if loaded {x} {y} {z}", "Test passed", 60]}
        prefix_name = "generate" if probe["variant"] == "generate" else "reload"
        case = {"name": f"{prefix_name}-{preset.split(':')[1]}{suffix}",
                "profile": PROFILES[preset], "prelude": [],
                "steps": [load, loaded, *freeze, seed,
                          {"rcon": "time query gametime"}, read,
                          {"rcon": "time query gametime"}, save]}
        steps = case["steps"]
    index, = [i for i, step in enumerate(steps) if "if block " in step.get("rcon", "")]
    return case, {index: (probe, 0, "air")}


def observations(case, owners, result):
    records = result["steps"]
    if (result.get("error") or result.get("errors") or result.get("bots") != {}
            or result.get("scenario") != case["name"] or plan.check(case, records)):
        raise ValueError("incomplete generation lane")
    plan.require_probe_setup(records)
    for record in records:
        if (record.get("error") or record.get("errors")
                or "expect" in record and record.get("output") != record["expect"]
                or record.get("kind") == "wait_until" and record.get("output") != record["input"][1]):
            raise ValueError(f"wrong generation reply at step {record['step']}")
    (index, (probe, tick, _)), = owners.items()
    start = plan.game_time(records[index - 1].get("output"))
    end = plan.game_time(records[index + 1].get("output"))
    restarted = case["name"].endswith("--reload")
    debug = probe["details"]["preset"] == DEBUG_PRESET
    if start is None or end is None or start != end or not restarted and not debug and start != plan.FREEZE_TIME:
        raise ValueError("generation read outside frozen window")
    reply = records[index].get("output")
    if reply not in ("Test passed", "Test failed"):
        raise ValueError("missing generated block read")
    phase = "reload" if restarted else "live"
    return {(probe["id"], phase, tick): reply == "Test passed"}


def verify_settings(root, details):
    if root.type != "compound" or root.value.get("DataVersion") != Tag("int", 5141):
        raise ValueError("invalid world generation data version")
    data = root.value["data"].value
    if (data["seed"] != Tag("long", details["seed"]) or data["generate_structures"] != Tag("byte", 1)
            or data["bonus_chest"] != Tag("byte", 0)):
        raise ValueError("wrong saved generation settings")
    # The saved dimensions are compared between the lanes with the other world files; vanilla writes the
    # resolved generator settings (flat structure_overrides, the flat biome), not the preset file as it is.
    if data.get("dimensions") is None or data["dimensions"].type != "compound":
        raise ValueError("missing saved dimensions")


def generated_state(folder, probe):
    from harness.diff.parity_lab import saved_state

    world = folder / "world"
    details = probe["details"]
    verify_settings(anvil.read_nbt_file(world / "data/minecraft/world_gen_settings.dat", typed=True), details)
    x, _, z = probe["pos"]
    path = Path(anvil.region_folder(world, probe["entry"])) / f"r.{x >> 9}.{z >> 9}.mca"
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


def verify_save(folder, probe, reads, phase="live"):
    state = generated_state(folder, probe)
    key = probe["id"], phase, 0
    if reads[key] != (state == "minecraft:air"):
        raise ValueError("saved terrain disagrees with the block read")
    reads[key] = state


def restart_batch(probes, out, env, lanes, diffs):
    from harness.diff import compare_runs, parity_block_entities, parity_lab

    case, owners = scenario(probes, restarted=True)
    folder = out / case["name"]
    folder.mkdir()
    path = out / "cases" / f"{folder.name}.json"
    path.write_text(json.dumps(case))
    (folder / "scenario.json").write_text(path.read_text())
    for server in parity_lab.orchestrate.SERVERS:
        try:
            parity_block_entities.restart_lane(server, env, path, folder)
            lane = folder / server
            try:
                result = read_json((lane / "result.json").read_text())
                if not isinstance(result, dict) or result.get("server") != server:
                    raise ValueError("wrong restart lane")
                lanes[server].update(observations(case, owners, result))
            except parity_lab.LAB_ERRORS as error:
                diffs.append({"kind": "run", "phase": "reload", "server": server, "error": str(error)})
            verify_save(lane, probes[0], lanes.get(server), phase="reload")
        except parity_lab.LAB_ERRORS as error:
            diffs.append({"kind": "run", "phase": "reload", "server": server, "error": str(error)})
    comparison = compare_runs.compare_scenario(str(folder))
    (folder / "comparison.json").write_text(json.dumps(comparison, indent=1))
    diffs.extend(comparison["diffs"])
