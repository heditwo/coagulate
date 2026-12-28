"""Frozen block entity queries before and after restarting the original server."""

from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess

from harness.diff import anvil, compare_runs, orchestrate, plan, snbt
from harness.suite.restart import started
from harness.suite.saved import block_data, component_value, saved_container

VARIANTS = ("save_reload", "filled")
TICKS = (0, 1, 4, 20)
NAME = re.compile(r"minecraft:[a-z0-9_]+")


def scenario(probes, *, reload=False):
    variant = probes[0]["variant"]
    steps, owners = [], {}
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
                or details.get("seed") != 123456789 or details.get("ticks") != list(TICKS)
                or (x % 16, y, z % 16) != (8, 65, 8) or (x, z) in seen):
            raise ValueError(f"invalid block entity probe: {probe['id']}")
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
    if not reload:
        steps.append({"wait_ticks": 40})
    steps.append({"rcon": "tick freeze", "expect": "The game is frozen"})
    steps.append({"rcon": "time query gametime"})
    if not reload:
        for probe in probes:
            x, y, z = probe["pos"]
            details = probe["details"]
            for height, state in ((y - 1, "minecraft:stone"), (y, details["block"] + (details["nbt"] or "") + " strict")):
                steps.append({"rcon": f"setblock {x} {height} {z} {state}",
                              "expect": f"Changed the block at {x}, {height}, {z}"})
    previous = 0
    for tick in TICKS:
        if tick:
            delta = tick - previous
            steps.extend([{"rcon": f"tick step {delta}", "expect": f"Stepping {delta} tick(s)"},
                          {"wait_ticks": delta + 4}])
        steps.append({"rcon": "time query gametime"})
        for probe in probes:
            coords = " ".join(map(str, probe["pos"]))
            owners[len(prelude) + len(steps)] = probe
            steps.append({"rcon": f"data get block {coords}"})
        steps.append({"rcon": "time query gametime"})
        previous = tick
    steps.append({"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"})
    return {"name": variant + ("--reload" if reload else ""), "profile": "flat-online",
            "prelude": prelude, "steps": steps}, owners


def includes_fill(data, fill):
    if isinstance(fill, dict):
        return isinstance(data, dict) and all(k in data and includes_fill(data[k], v) for k, v in fill.items())
    if isinstance(fill, list):
        return (isinstance(data, list) and len(data) == len(fill)
                and all(includes_fill(a, b) for a, b in zip(data, fill)))
    return data == fill


def observations(scenario, owners, result):
    if (result.get("error") or result.get("errors") or result.get("scenario") != scenario["name"]
            or plan.check(scenario, result["steps"])):
        raise ValueError("incomplete block entity lane")
    phase = "reload" if scenario["name"].endswith("--reload") else "live"
    clocks = iter([0] + [t for tick in TICKS for t in (tick, tick)])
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
            match = compare_runs.GAME_TIME.fullmatch(output) if isinstance(output, str) else None
            if not match:
                raise ValueError("missing block entity clock")
            if base is None:
                base = int(match[1])
            if int(match[1]) != base + tick:
                raise ValueError("wrong block entity clock")
        elif index in owners:
            probe = owners[index]
            if not isinstance(output, str):
                raise ValueError("missing block entity output")
            data = block_data(step)
            if data.get("id") != json.dumps(probe["entry"]):
                raise ValueError("wrong block entity type")
            if phase == "live" and tick == 0 and probe["variant"] == "filled":
                if not includes_fill(data, snbt.parse(probe["details"]["nbt"])):
                    raise ValueError("missing initial block entity contents")
            reads[probe["id"], phase, tick] = snbt.canonical(data)
    return reads


def verify_save(folder, probes, reads, phase):
    chunks = anvil.read_chunks(folder / "world", typed=True)
    for probe in probes:
        key = probe["id"]
        saved = saved_container(chunks, tuple(probe["pos"]))
        live = snbt.parse(reads[key, phase, TICKS[-1]])
        if "keepPacked" in live or component_value(saved) != component_value(live | {"keepPacked": "0b"}):
            raise ValueError(f"{phase} saved block entity differs from final read: {key}")


def restart_lane(server, env, path, folder):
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
            result = json.loads((lane / "result.json").read_text())
            if result["server"] != server:
                raise ValueError("wrong restart lane")
            reads = observations(definition, owners, result)
            lanes[server].update(reads)
            for probe in probes:
                key = probe["id"]
                if (probe["entry"] in ("minecraft:chest", "minecraft:trapped_chest")
                        and reads[key, "reload", 0] != lanes[server][key, "live", TICKS[-1]]):
                    diffs.append({"kind": "world", "key": "chest changed on restart", "probe_id": key,
                                  "phase": "reload", "tick": 0, "server": server})
            verify_save(lane, probes, reads, "reload")
        except (OSError, RuntimeError, ValueError, KeyError, anvil.AnvilError, subprocess.CalledProcessError) as error:
            diffs.append({"kind": "run", "phase": "reload", "server": server, "error": str(error)})
    comparison = compare_runs.compare_scenario(str(folder))
    (folder / "comparison.json").write_text(json.dumps(comparison, indent=1))
    diffs.extend(comparison["diffs"])
