"""Observe inventory advancement criteria before and after the final required item."""

from datetime import datetime
from functools import cache
import re

from harness.diff import plan
from harness.diff.parity_client_entities import login_identity
from harness.joinkit import extra, wire
from harness.suite import matrix, recipe_map
from harness.suite.records import read_json
from harness.suite.trace import barrier_failure, complete_trace, step_frames

VARIANT = "criterion"
YES = "Test passed. Count: 1"
NO = "Test failed"


def target(probe):
    criterion = probe["details"]["criterion"]
    return criterion["advancement"], criterion["criterion"]


@cache
def item_registry():
    return recipe_map.ingredients(matrix.registries())


def resolve_item(ingredient):
    if not isinstance(ingredient, str) or not re.fullmatch(r"#?minecraft:[a-z0-9_]+", ingredient):
        raise ValueError("invalid inventory ingredient")
    if not ingredient.startswith("#"):
        return ingredient
    names, tags = item_registry()
    choices = tags.get(ingredient)
    if not choices or choices[0] not in names:
        raise ValueError(f"no generated item for {ingredient}")
    return choices[0]


def required_items(probe):
    details = probe["details"]
    criterion = details.get("criterion")
    conditions = criterion.get("conditions") if isinstance(criterion, dict) else None
    if (probe["registry"] != "trigger_type" or probe["variant"] != VARIANT
            or probe["entry"] != "minecraft:inventory_changed" or details.get("award") is not True
            or details["ticks"] != [0, 1] or not isinstance(conditions, dict)
            or not isinstance(criterion.get("criterion"), str)
            or not re.fullmatch(r"[a-zA-Z0-9_.+-]+", criterion["criterion"])
            or not isinstance(criterion.get("advancement"), str)
            or not re.fullmatch(r"minecraft:[a-z0-9_./-]+", criterion["advancement"])):
        raise ValueError(f"unsupported inventory criterion: {probe['id']}")
    if conditions == {"slots": {"occupied": {"min": 10}}}:
        colors = ("white", "orange", "magenta", "yellow", "lime", "pink", "gray", "cyan", "purple", "blue")
        return tuple(f"minecraft:{color}_wool" for color in colors)
    items = conditions.get("items")
    if (set(conditions) != {"items"} or not isinstance(items, list) or not 1 <= len(items) <= 36
            or any(not isinstance(item, dict) or set(item) != {"items"} for item in items)):
        raise ValueError("unsupported inventory predicates")
    resolved = tuple(resolve_item(item["items"]) for item in items)
    if len(set(resolved)) != len(resolved):
        raise ValueError("inventory predicates require distinct items")
    return resolved


def select_item(probes, item):
    selected = []
    for probe in probes:
        if probe["entry"] != "minecraft:inventory_changed":
            continue
        criterion = probe["details"].get("criterion")
        if isinstance(criterion, dict) and criterion.get("conditions") == {"items": [{"items": item}]}:
            selected.append(probe)
    return selected


def scenario(probes):
    groups = {required_items(probe) for probe in probes}
    if len(groups) != 1 or len({target(p) for p in probes}) != len(probes):
        raise ValueError("expected distinct criteria for one inventory sequence")
    items, = groups
    steps = [{"rcon": "tick freeze", "expect": "The game is frozen"}, {"join": "Probe"}]
    steps.extend({"rcon": f"give Probe {item}"} for item in items[:-1])
    owners = {}
    for tick in (0, 1):
        if tick:
            steps.extend([{"rcon": f"give Probe {items[-1]}"}, {"rcon": "tick step 1", "expect": "Stepping 1 tick(s)"},
                          {"wait_ticks": 5}])
        steps.append({"rcon": "time query gametime"})
        for probe in probes:
            advancement, criterion = target(probe)
            selector = f"@a[name=Probe,advancements={{{advancement}={{{criterion}=true}}}}]"
            owners[len(plan.PRELUDE) + len(steps)] = (probe, tick, "criterion")
            steps.append({"rcon": f"execute if entity {selector}", "expect": YES if tick else NO})
        steps.append({"rcon": "time query gametime"})
    steps.extend([{"leave": "Probe", "expect": "left"},
                  {"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"}])
    return {"name": "inventory-criteria", "profile": "flat-online", "steps": steps}, owners


def observations(case, owners, result):
    steps = result["steps"]
    if (result.get("error") or result.get("errors") or result.get("scenario") != case["name"]
            or set(result["bots"]) != {"Probe"} or result["bots"]["Probe"]["errors"] != []
            or result["bots"]["Probe"]["disconnect_reason"] is not None or plan.check(case, steps)):
        raise ValueError("invalid advancement lane")
    reads = {}
    base = None
    clocks = iter((0, 0, 1, 1))
    for index, step in enumerate(steps):
        output = step.get("output")
        command = step["input"]
        if step.get("error") or step.get("errors"):
            raise ValueError(f"failed advancement step {index}")
        if step["phase"] == "prelude":
            if not plan.valid_prelude_reply(command, output):
                raise ValueError(f"invalid advancement prelude at step {index}")
        elif step["kind"] == "join":
            if (not isinstance(output, dict) or output.get("spawned") is not True
                    or output.get("whitelist") != "Added Probe to the whitelist"):
                raise ValueError("failed advancement player join")
        elif command == "time query gametime":
            clock = plan.game_time(output)
            if clock is None:
                raise ValueError("missing advancement clock")
            if base is None:
                base = clock
            tick = next(clocks)
            if clock != base + tick:
                raise ValueError("wrong advancement clock")
        elif index in owners:
            probe, planned, _ = owners[index]
            if planned != tick or step.get("end_game_time") != f"The game time is {base + tick} tick(s)":
                raise ValueError("criterion outside frozen window")
            if output in (YES, NO):
                reads[probe["id"], "live", tick] = output == YES
        elif step["kind"] == "rcon" and command.startswith("give "):
            if not isinstance(output, str) or not re.fullmatch(r"Gave 1 \[.+\] to Probe", output):
                raise ValueError("failed item grant")
        elif "expect" in step and output != step["expect"]:
            raise ValueError(f"wrong advancement reply at step {index}")
    return reads


def awards(trace, steps, joined, grant):
    if not complete_trace(trace, authenticated=True):
        raise ValueError("incomplete advancement trace")
    actions = [{s["kind"]: s["input"]} for s in steps]
    if barrier_failure(trace, actions, "Probe", joined, chat=True) is not None:
        raise ValueError("invalid advancement barriers")
    profile, _ = login_identity(trace)
    awarded = {}
    for index, frame in step_frames(trace, steps, "s2c", {"update_advancements"},
                                    authenticated=True, verify_clientbound=True):
        _, reader = wire.split_id(bytes.fromhex(frame["hex"]))
        packet = extra.update_advancements(reader)
        reader.end("update_advancements")
        if index >= grant and (packet["reset"] or packet["removed"]):
            raise ValueError("advancements reset during inventory probe")
        for name, values in packet["progress"].items():
            for criterion, when in values.items():
                key = name, criterion
                if when is not None:
                    previous = awarded.setdefault(key, (index, when))
                    if previous[1] != when:
                        raise ValueError("advancement award time changed during inventory probe")
                elif key in awarded:
                    raise ValueError("advancement revoked during inventory probe")
    return profile, awarded


def verify_lane(folder, probes, result, reads, diffs):
    steps = result["steps"]
    joined = next(i for i, s in enumerate(steps) if s["kind"] == "join")
    grants = [i for i, s in enumerate(steps) if s["kind"] == "rcon" and s["input"].startswith("give ")]
    if not grants:
        raise ValueError("missing inventory grant")
    grant = grants[-1]
    try:
        profile, awarded = awards(folder / "traces/Probe.jsonl", steps, joined, grants[0])
    except wire.DecodeError as error:
        raise ValueError("invalid advancement packet") from error
    saved = read_json((folder / "world/players/advancements" / f"{profile}.json").read_text())
    if not isinstance(saved, dict) or saved.get("DataVersion") != 5141:
        raise ValueError("invalid advancement save version")
    for probe in probes:
        key = probe["id"]
        name, criterion = target(probe)
        entry = saved.get(name, {})
        progress = entry.get("criteria") if isinstance(entry, dict) else None
        stamp = progress.get(criterion) if isinstance(progress, dict) else None
        index, millis = awarded.get((name, criterion), (None, None))
        saved_time = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S %z") if isinstance(stamp, str) else None
        if (index != grant or saved_time is None or saved_time.timestamp() != millis // 1000
                or reads.get((key, "live", 0)) is not False or reads.get((key, "live", 1)) is not True):
            diffs.append({"kind": "run", "server": result["server"], "probe_id": key,
                          "error": "inconsistent inventory criterion evidence",
                          "initial": reads.get((key, "live", 0)), "final": reads.get((key, "live", 1)),
                          "packet_step": index, "packet_millis": millis, "give_step": grant, "saved": stamp})
