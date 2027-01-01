"""Frozen block entity queries before and after restarting the original server."""

from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess

from harness.diff import anvil, compare_runs, orchestrate, plan, snbt
from harness.suite.records import read_json
from harness.suite.restart import started
from harness.suite.saved import block_data, component_value, saved_container

VARIANTS = ("save_reload", "filled", "moving_piston")
TICKS = (0, 1, 4, 20)
PISTON_TICKS = (0, 1)
MOVING = "minecraft:moving_piston[facing=east,type=normal]"
HEAD = "minecraft:piston_head[facing=east,short=false,type=normal]"
NO_ENTITY = "The target block is not a block entity"
NAME = re.compile(r"minecraft:[a-z0-9_]+")


def scenario(probes, *, reload=False):
    variant = probes[0]["variant"]
    piston = variant == "moving_piston"
    ticks = PISTON_TICKS if piston else TICKS
    steps = []
    seen = set()
    prelude = [] if reload else plan.PRELUDE
    for probe in probes:
        details = probe["details"]
        x, y, z = probe["pos"]
        block, nbt = details.get("block"), details.get("nbt")
        if (variant not in VARIANTS or probe["variant"] != variant or probe["registry"] != "block_entity_type"
                or not NAME.fullmatch(probe["entry"]) or not isinstance(block, str) or not NAME.fullmatch(block)
                or probe["id"] != f"block_entity_type/{probe['entry'].removeprefix('minecraft:')}/{variant}"
                or details.get("restart") is not True or details.get("client") is not False
                or details.get("seed") != 123456789 or details.get("ticks") != list(ticks)
                or (x % 16, y, z % 16) != (8, 65, 8) or (x, z) in seen):
            raise ValueError(f"invalid block entity probe: {probe['id']}")
        if piston and (len(probes) != 1 or probe["entry"] != "minecraft:piston" or block != "minecraft:moving_piston"):
            raise ValueError("moving piston requires a single piston target")
        if variant == "filled":
            if not isinstance(nbt, str) or any(c in nbt for c in "\r\n\0"):
                raise ValueError("invalid fill data")
            data = snbt.parse(nbt)
            if not isinstance(data, dict) or not data or {"x", "y", "z", "id"}.intersection(data):
                raise ValueError("invalid fill compound")
        elif nbt is not None:
            raise ValueError("unexpected fill data")
        seen.add((x, z))
        if not reload:
            steps.append({"rcon": f"forceload add {x} {z}"})
    if reload:
        steps.append({"rcon": "tick freeze", "expect": "The game is frozen"})
    else:
        steps.extend(plan.freeze_steps())
    if piston and not reload:
        x, y, z = probes[0]["pos"]
        for pos, state in ((x - 1, "piston[facing=east]"), (x - 2, "redstone_block")):
            steps.append({"rcon": f"setblock {pos} {y} {z} minecraft:{state}",
                          "expect": f"Changed the block at {pos}, {y}, {z}"})
        # The piston block entity first exists after the block event runs.
        steps.extend([{"rcon": "tick step 1", "expect": "Stepping 1 tick(s)"}, {"wait_ticks": 5}])
    steps.append({"rcon": "time query gametime"})
    if not reload and not piston:
        for probe in probes:
            x, y, z = probe["pos"]
            details = probe["details"]
            for height, state in ((y - 1, "minecraft:stone"), (y, details["block"] + (details["nbt"] or "") + " strict")):
                steps.append({"rcon": f"setblock {x} {height} {z} {state}",
                              "expect": f"Changed the block at {x}, {height}, {z}"})
    name = variant + ("--reload" if reload else "")
    return timed_queries(name, probes, steps, ticks, prelude, piston=piston, reload=reload)


def timed_queries(name, probes, steps, ticks, prelude, *, piston=False, reload=False):
    owners = {}
    previous = 0
    for tick in ticks:
        if tick:
            delta = tick - previous
            steps.extend([{"rcon": f"tick step {delta}", "expect": f"Stepping {delta} tick(s)"},
                          {"wait_ticks": delta + 4}])
        steps.append({"rcon": "time query gametime"})
        for probe in probes:
            coords = " ".join(map(str, probe["pos"]))
            if piston:
                steps.append({"rcon": f"execute if block {coords} {HEAD if reload else MOVING}", "expect": "Test passed"})
            owners[len(prelude) + len(steps)] = (probe, tick)
            steps.append({"rcon": f"data get block {coords}"})
        steps.append({"rcon": "time query gametime"})
        previous = tick
    steps.append({"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"})
    return {"name": name, "profile": "flat-online",
            "prelude": prelude, "steps": steps}, owners


def assign_reads(diffs, owners, phase):
    for difference in diffs:
        match = re.match(r"step (\d+) ", difference["key"])
        if match and int(match[1]) in owners:
            probe, tick = owners[int(match[1])]
            difference.update(probe_id=probe["id"], phase=phase, tick=tick)


def includes_fill(data, fill):
    if isinstance(fill, dict):
        return isinstance(data, dict) and all(k in data and includes_fill(data[k], v) for k, v in fill.items())
    if isinstance(fill, list):
        return (isinstance(data, list) and len(data) == len(fill)
                and all(includes_fill(a, b) for a, b in zip(data, fill)))
    return data == fill


def piston_data(probe, tick):
    return dict(zip("xyz", map(str, probe["pos"])), id='"minecraft:piston"', facing="5b",
                progress=("0.0f", "0.5f")[tick], source="1b", extending="1b", components={},
                blockState={"id": '"minecraft:piston_head"',
                            "properties": {"facing": '"east"', "type": '"normal"', "short": '"false"'}})


def read_block(step, probe, phase, tick):
    output = step.get("output")
    if not isinstance(output, str):
        raise ValueError("missing block entity output")
    if probe["variant"] == "moving_piston":
        if phase == "reload":
            if output != NO_ENTITY:
                raise ValueError("piston block entity remains after restart")
            return HEAD
        if output == NO_ENTITY:
            return None
    data = block_data(step)
    if data.get("id") != json.dumps(probe["entry"]):
        raise ValueError("wrong block entity type")
    if probe["variant"] == "moving_piston" and data != piston_data(probe, tick):
        raise ValueError("wrong moving piston data")
    if phase == "live" and tick == 0 and probe["variant"] == "filled":
        if not includes_fill(data, snbt.parse(probe["details"]["nbt"])):
            raise ValueError("missing initial block entity contents")
    return snbt.canonical(data)


def observations(scenario, owners, result, *, diffs=None):
    ticks = PISTON_TICKS if scenario["name"].removesuffix("--reload") == "moving_piston" else TICKS
    return timed_observations(scenario, owners, result, ticks, read_block, diffs=diffs)


def timed_observations(scenario, owners, result, ticks, read, *, diffs=None):
    if (result.get("error") or result.get("errors") or result.get("scenario") != scenario["name"]
            or plan.check(scenario, result["steps"])):
        raise ValueError("incomplete block entity lane")
    phase = "reload" if scenario["name"].endswith("--reload") else "live"
    plan.require_flat_prelude(scenario, result["steps"], reload=phase == "reload")
    plan.require_probe_setup(result["steps"])
    clocks = iter([0] + [t for tick in ticks for t in (tick, tick)])
    base = None
    reads = {}
    for index, step in enumerate(result["steps"]):
        output = step.get("output")
        if step.get("error") or step.get("errors") or ("expect" in step and output != step["expect"]):
            raise ValueError(f"failed block entity step {index}")
        if step["phase"] == "prelude":
            continue
        if step["input"] == "time query gametime":
            tick = next(clocks)
            clock = plan.game_time(output)
            if clock is None:
                raise ValueError("missing block entity clock")
            if base is None:
                base = clock
                # The block event needs one tick to create the moving piston.
                if phase == "live" and base != plan.FREEZE_TIME + (scenario["name"] == "moving_piston"):
                    raise ValueError("wrong block entity clock origin")
            if clock != base + tick:
                raise ValueError("wrong block entity clock")
        elif index in owners:
            probe, planned_tick = owners[index]
            if tick != planned_tick:
                raise ValueError("block entity query outside its tick window")
            try:
                value = read(step, probe, phase, tick)
            except (KeyError, TypeError, ValueError) as error:
                if diffs is None:
                    raise
                diffs.append({"kind": "run", "server": result["server"], "phase": phase,
                              "probe_id": probe["id"], "tick": tick, "step": index, "error": str(error)})
                continue
            if value is not None:
                reads[probe["id"], phase, tick] = value
    return reads


def verify_save(folder, probes, reads, phase, *, diffs=None):
    chunks = anvil.read_chunks(folder / "world", typed=True)
    for probe in probes:
        try:
            verify_record(folder, chunks, probe, reads, phase)
        except (KeyError, TypeError, ValueError, IndexError, OverflowError) as error:
            if diffs is None:
                raise
            diffs.append({"kind": "run", "server": folder.name, "phase": phase,
                          "probe_id": probe["id"], "error": f"saved block entity: {error}"})


def verify_record(folder, chunks, probe, reads, phase):
    key = probe["id"]
    if probe["variant"] == "moving_piston":
        from harness.diff.parity_lab import saved_state
        state = saved_state(anvil.read_chunks(folder / "world"), probe["pos"])
        if state != (HEAD if phase == "reload" else MOVING):
            raise ValueError(f"wrong saved piston state: {state}")
        if phase == "reload":
            x, _, z = probe["pos"]
            records = chunks[x >> 4, z >> 4].value["block_entities"].value
            if any([record.value[k].value for k in "xyz"] == probe["pos"] for record in records):
                raise ValueError("saved piston block entity remains after restart")
            return
    saved = saved_container(chunks, tuple(probe["pos"]))
    if probe["variant"] == "moving_piston":
        live = piston_data(probe, 1)
    else:
        live = snbt.parse(reads[key, phase, probe["details"]["ticks"][-1]])
    if "keepPacked" in live or component_value(saved) != component_value(live | {"keepPacked": "0b"}):
        raise ValueError(f"{phase} saved block entity differs from final read: {key}")


def restart_lane(server, env, path, folder):
    try:
        _run_restart(server, env, path, folder)
    finally:
        orchestrate.save_server_log(folder / server, server, env)


def _run_restart(server, env, path, folder):
    before = started(server, env)
    orchestrate.compose("stop", server, env=env)
    orchestrate.compose("up", "-d", "--no-recreate", "--wait", server, env=env)
    after = started(server, env)
    lane = folder / server
    lane.mkdir()
    (lane / "restart.json").write_text(json.dumps({"before": before, "after": after}))
    if (not before["container"] or before["container"] != after["container"]
            or datetime.fromisoformat(before["started"]) >= datetime.fromisoformat(after["started"])):
        raise ValueError("expected restart of the original container")
    relative = os.path.relpath(path, Path(orchestrate.HARNESS) / "scenarios")
    orchestrate.compose("--profile", "diff", "run", "--rm", "-T", "diff-runner",
                        "--scenario", f"/scenarios/{relative}", "--server", server,
                        "--via", f"diff-proxy-{server}", "--out", f"/out/{folder.name}/{server}", env=env)
    error = orchestrate.copy_world(server, str(lane / "world"), env)
    if error:
        raise ValueError(error)


def reload_batch(probes, out, env, lanes, diffs):
    definition, owners = scenario(probes, reload=True)
    folder = out / definition["name"]
    folder.mkdir()
    path = out / "cases" / f"{folder.name}.json"
    path.write_text(json.dumps(definition))
    (folder / "scenario.json").write_text(path.read_text())
    for server in orchestrate.SERVERS:
        try:
            restart_lane(server, env, path, folder)
            lane = folder / server
            try:
                result = read_json((lane / "result.json").read_text())
                if not isinstance(result, dict) or result.get("server") != server or result.get("bots") != {}:
                    raise ValueError("wrong restart lane")
                reads = observations(definition, owners, result, diffs=diffs)
            except (OSError, ValueError, KeyError, RecursionError) as error:
                diffs.append({"kind": "run", "phase": "reload", "server": server, "error": str(error)})
                reads = {}
            lanes[server].update(reads)
            for probe in probes:
                key = probe["id"]
                if (probe["entry"] in ("minecraft:chest", "minecraft:trapped_chest")
                        and (key, "reload", 0) in reads and (key, "live", TICKS[-1]) in lanes[server]
                        and reads[key, "reload", 0] != lanes[server][key, "live", TICKS[-1]]):
                    diffs.append({"kind": "world", "key": "chest changed on restart", "probe_id": key,
                                  "phase": "reload", "tick": 0, "server": server})
            verify_save(lane, probes, reads, "reload", diffs=diffs)
        except (OSError, RuntimeError, ValueError, KeyError, anvil.AnvilError, subprocess.CalledProcessError) as error:
            diffs.append({"kind": "run", "phase": "reload", "server": server, "error": str(error)})
    comparison = compare_runs.compare_scenario(str(folder))
    assign_reads(comparison["diffs"], owners, "reload")
    (folder / "comparison.json").write_text(json.dumps(comparison, indent=1))
    diffs.extend(comparison["diffs"])
