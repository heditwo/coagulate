"""Read one tagged entity per probe at each frozen time in a summon batch."""

import json
import re

from harness.diff import canon, plan, snbt
from harness.suite.entity_data import finite_scalar, valid_vector
from harness.suite.vehicles import captured_labels

TICKS = (0, 1, 4, 20)


def summon(probes):
    if not probes or len({tuple(p["pos"]) for p in probes}) != len(probes):
        raise ValueError("summon requires distinct positions and at least one probe")
    steps, owners, tags, chunks = [], {}, set(), set()
    for probe in probes:
        details = probe["details"]
        tag, payload = details.get("tag"), details.get("nbt")
        entry = probe["entry"]
        if (probe["registry"] != "entity_type" or probe["variant"] != "summon"
                or not re.fullmatch(r"minecraft:[a-z0-9_]+", entry)
                or probe["id"] != f"entity_type/{entry.removeprefix('minecraft:')}/summon"
                or details.get("client") is not False or details.get("restart")
                or details["ticks"] != list(TICKS) or details.get("seed") != 123456789
                or not isinstance(tag, str) or not re.fullmatch(r"parity_[0-9]+", tag) or tag in tags
                or not isinstance(payload, str) or any(c in payload for c in "\r\n\0")):
            raise ValueError(f"invalid summon probe: {probe['id']}")
        nbt = snbt.parse(payload)
        if not isinstance(nbt, dict) or nbt.get("Tags") != [json.dumps(tag)]:
            raise ValueError(f"wrong summon tag: {probe['id']}")
        tags.add(tag)
        x, _, z = probe["pos"]
        if (x >> 4, z >> 4) not in chunks:
            steps.append({"rcon": f"forceload add {x} {z}"})
            chunks.add((x >> 4, z >> 4))
    # Newly forced chunks can accept summons before their entities are visible to selectors.
    steps.append({"wait_ticks": 40})
    steps.append({"rcon": "tick freeze", "expect": "The game is frozen"})
    steps.append({"rcon": "time query gametime"})
    for probe in probes:
        coords = " ".join(map(str, probe["pos"]))
        owners[len(plan.PRELUDE) + len(steps)] = probe["id"]
        steps.append({"rcon": f"summon {probe['entry']} {coords} {probe['details']['nbt']}"})
    previous = 0
    for tick in TICKS:
        if tick:
            delta = tick - previous
            steps.extend([{"rcon": f"tick step {delta}"}, {"wait_ticks": delta + 4}])
        steps.append({"rcon": "time query gametime"})
        for probe in probes:
            owners[len(plan.PRELUDE) + len(steps)] = probe["id"]
            selector = f"type={probe['entry']},tag={probe['details']['tag']}"
            steps.append({"rcon": f"execute if entity @e[{selector}]", "expect": "Test passed. Count: 1"})
            owners[len(plan.PRELUDE) + len(steps)] = probe["id"]
            steps.append({"rcon": f"data get entity @e[limit=1,{selector}]"})
        steps.append({"rcon": "time query gametime"})
        previous = tick
    steps.append({"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"})
    return {"name": "summon", "profile": "flat-summon", "steps": steps}, owners


def observations(scenario, owners, result):
    if result.get("error") or result.get("errors") or plan.check(scenario, result["steps"]):
        raise ValueError("failed or incomplete summon lane")
    plan.require_flat_prelude(scenario, result["steps"])
    plan.require_probe_setup(result["steps"])
    base = None
    clocks = iter([0] + [t for tick in TICKS for t in (tick, tick)])
    reads = {}
    identities = {}
    uuid_owners = {}
    vehicles = {step["rcon"].split()[1] for step in scenario["steps"]
                if step.get("rcon", "").startswith("summon ") and step["rcon"].split()[1].endswith(("_boat", "_raft"))}
    labels = captured_labels(vehicles) if vehicles else {}
    for index, step in enumerate(result["steps"]):
        if step.get("error") or step.get("errors") or (step["kind"] == "save" and step.get("output") != step["expect"]):
            raise ValueError(f"failed step {index}")
        if step["phase"] == "prelude" or step["kind"] != "rcon":
            continue
        command, output = step["input"], step.get("output")
        if command.startswith("tick step ") and output != f"Stepping {command.split()[-1]} tick(s)":
            raise ValueError(f"invalid tick step reply at step {index}")
        if command == "tick freeze" and output != "The game is frozen":
            raise ValueError("summon clock did not freeze")
        if command.startswith("summon "):
            prefix = "Summoned new "
            if not isinstance(output, str) or not output.startswith(prefix) or not output[len(prefix):].strip():
                raise ValueError(f"summon failed at step {index}")
            entry = command.split()[1]
            if entry in labels and output != prefix + labels[entry]:
                raise ValueError(f"wrong vehicle label at step {index}")
        if command == "time query gametime":
            clock = plan.game_time(output)
            tick = next(clocks)
            if clock is None:
                raise ValueError(f"unreadable clock at step {index}")
            if base is None:
                base = clock
            if clock != base + tick:
                raise ValueError(f"wrong clock at step {index}, expected tick {tick}")
        if index not in owners or not command.startswith("data get entity "):
            continue
        if result["steps"][index - 1].get("output") != "Test passed. Count: 1":
            continue
        if not isinstance(output, str):
            continue
        label, _, payload = output.partition(canon.ENTITY_DATA)
        entry = command.split("type=", 1)[1].split(",", 1)[0]
        if not label.strip() or not payload or label != labels.get(entry, label):
            continue
        try:
            data = snbt.parse(payload)
        except snbt.SnbtError:
            continue
        tag = command.rsplit("tag=", 1)[1][:-1]
        if not isinstance(data, dict) or data.get("Tags") != [json.dumps(tag)]:
            continue
        rotation, uuid = data.get("Rotation"), data.get("UUID")
        if (not valid_vector(data.get("Pos")) or not valid_vector(data.get("Motion"))
                or not isinstance(rotation, list) or len(rotation) != 2
                or not all(finite_scalar(value, "f") for value in rotation)
                or not isinstance(uuid, tuple) or uuid[0] != "I" or len(uuid[1]) != 4
                or not all(re.fullmatch(r"-?[0-9]{1,10}", v) and -(1 << 31) <= int(v) < 1 << 31 for v in uuid[1])):
            continue
        key = owners[index]
        uuid = tuple(map(int, uuid[1]))
        if uuid_owners.setdefault(uuid, key) != key:
            raise ValueError(f"entity UUID reused by {key} at tick {tick}")
        if identities.setdefault(key, uuid) != uuid:
            raise ValueError(f"entity identity changed for {key} at tick {tick}")
        reads[key, "live", tick] = output
    return reads
