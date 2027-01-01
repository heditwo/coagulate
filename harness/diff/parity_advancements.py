"""Observe inventory advancement criteria before and after the final required item."""

from datetime import datetime
from functools import cache
import re

from harness.diff import parity_recipe_unlocks as unlocks, plan
from harness.diff import parity_adventure
from harness.diff.parity_client_entities import login_identity
from harness.joinkit import extra, wire
from harness.suite import data_map, inventory, matrix, recipe_map
from harness.suite.records import read_json
from harness.suite.trace import barrier_failure, complete_trace, step_frames

VARIANT = "criterion"
IMPOSSIBLE = "impossible"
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


def join_criterion(probe):
    from harness.diff import parity_join_award as joining
    return probe["entry"] == "minecraft:tick" and target(probe) == (joining.NAME, joining.CRITERION)


def food_item(probe):
    if probe["entry"] != "minecraft:consume_item" or probe["variant"] != VARIANT:
        return None
    name, criterion = target(probe)
    item = "minecraft:" + criterion
    if (name == "minecraft:husbandry/balanced_diet" and re.fullmatch("[a-z0-9_]+", criterion)
            and probe["details"]["criterion"]["conditions"] == {"item": {"items": item}}):
        return item
    return None


def scenario(probes):
    if probes and parity_adventure.supported(probes[0]):
        return parity_adventure.scenario(probes)
    control = len(probes) == 1 and probes[0]["variant"] == IMPOSSIBLE
    at_join = len(probes) == 1 and join_criterion(probes[0])
    recipes = probes and probes[0]["entry"] == unlocks.TRIGGER
    food = food_item(probes[0]) if len(probes) == 1 else None
    if food:
        from harness.diff.parity_map import check_inputs
        check_inputs(probes)
        items = ()
        grants = [{"use_item": "Probe", "expect": "used"}, {"wait_ticks": 45}]
    elif at_join:
        from harness.diff.parity_map import check_inputs
        check_inputs(probes)
        items, grants = (), []
    elif recipes:
        items = ()
        grants = unlocks.grant_steps(probes)
    elif control:
        from harness.diff.parity_map import check_inputs
        check_inputs(probes)
        items = ("minecraft:diamond",)
    else:
        groups = {required_items(probe) for probe in probes}
        if len(groups) != 1 or len({target(p) for p in probes}) != len(probes):
            raise ValueError("expected distinct criteria for one inventory sequence")
        items, = groups
    if not recipes and not at_join and not food:
        grants = [{"rcon": f"give Probe {items[-1]}"}]
    steps = [*plan.freeze_steps(), {"join": "Probe"}]
    if food:
        steps.extend([{"rcon": "gamemode creative Probe", "expect": "Set Probe's game mode to Creative Mode"},
                      {"hold": ["Probe", food, 0], "expect": "held"},
                      {"rcon": f"execute if items entity Probe weapon.mainhand {food}", "expect": YES}])
    steps.extend({"rcon": f"give Probe {item}"} for item in items[:-1])
    owners = {}
    for tick in (0, 1):
        if tick:
            steps.extend(grants)
            steps.extend([{"rcon": "tick step 1", "expect": "Stepping 1 tick(s)"}, {"wait_ticks": 5}])
        steps.append({"rcon": "time query gametime"})
        for probe in probes:
            advancement, criterion = target(probe)
            selector = f"@a[name=Probe,advancements={{{advancement}={{{criterion}=true}}}}]"
            owners[len(plan.PRELUDE) + len(steps)] = (probe, tick, "criterion")
            positive = at_join or (tick and not control)
            steps.append({"rcon": f"execute if entity {selector}", "expect": YES if positive else NO})
            if at_join:
                other = selector.replace(f"{criterion}=true", "has_the_recipe=true")
                steps.append({"rcon": f"execute if entity {other}", "expect": NO})
                steps.append({"rcon": f"execute if entity {other.replace('=true', '=false')}", "expect": YES})
            if control:
                inverse = selector.replace("=true", "=false")
                steps.append({"rcon": f"execute if entity {inverse}", "expect": YES})
        steps.append({"rcon": "time query gametime"})
    steps.extend([{"leave": "Probe", "expect": "left"},
                  {"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"}])
    name = "impossible-criterion" if control else "inventory-criteria"
    if recipes:
        name = "recipe-criteria"
    if at_join:
        name = "join-criterion"
    if food:
        name = "consume-criterion"
    return {"name": name, "profile": "flat-online", "steps": steps}, owners


def observations(case, owners, result):
    steps = result["steps"]
    if (result.get("error") or result.get("errors") or result.get("scenario") != case["name"]
            or set(result["bots"]) != {"Probe"} or result["bots"]["Probe"]["errors"] != []
            or result["bots"]["Probe"]["disconnect_reason"] is not None or plan.check(case, steps)):
        raise ValueError("invalid advancement lane")
    plan.require_flat_prelude(case, steps)
    plan.require_probe_setup(steps)
    reads = {}
    base = None
    clocks = iter((0, 0, 1, 1))
    for index, step in enumerate(steps):
        output = step.get("output")
        command = step["input"]
        if step.get("error") or step.get("errors"):
            raise ValueError(f"failed advancement step {index}")
        if step["phase"] == "prelude":
            continue
        if command == "time query gametime":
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
            adventure = parity_adventure.supported(probe)
            positive, negative = (parity_adventure.PASS, parity_adventure.FAIL) if adventure else (YES, NO)
            if output in (positive, negative):
                reads[probe["id"], "live", tick] = output == positive
        elif step["kind"] == "rcon" and command.startswith("item replace "):
            if not isinstance(output, str) or not re.fullmatch(r"Replaced 1 slot\(s\) on Probe with \[.+\]", output):
                raise ValueError("failed smithing ingredient setup")
        elif step["kind"] == "rcon" and command.startswith("give "):
            if not isinstance(output, str) or not re.fullmatch(r"Gave 1 \[.+\] to Probe", output):
                raise ValueError("failed item grant")
        elif "expect" in step and output != step["expect"]:
            raise ValueError(f"wrong advancement reply at step {index}")
    plan.require_frozen_barriers(steps, base)
    return reads


def authenticated_profile(trace, steps, joined):
    if not complete_trace(trace, authenticated=True):
        raise ValueError("incomplete advancement trace")
    actions = [{s["kind"]: s["input"]} for s in steps]
    if barrier_failure(trace, actions, "Probe", joined, chat=True) is not None:
        raise ValueError("invalid advancement barriers")
    profile, _ = login_identity(trace)
    return profile


def awards(trace, steps, joined, grant):
    profile = authenticated_profile(trace, steps, joined)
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


@cache
def advancement_definitions():
    return dict(data_map.definitions("advancement"))


def saved_progress(saved):
    if not isinstance(saved, dict) or type(saved.get("DataVersion")) is not int or saved["DataVersion"] != 5141:
        raise ValueError("invalid advancement save version")
    times = {}
    for name, entry in saved.items():
        if name == "DataVersion":
            continue
        if (not isinstance(entry, dict) or type(entry.get("done")) is not bool
                or not isinstance(entry.get("criteria"), dict)):
            raise ValueError("invalid saved advancement")
        criteria = entry["criteria"]
        definition = advancement_definitions().get(name)
        if definition is None or not criteria.keys() <= definition["criteria"].keys():
            raise ValueError(f"unknown saved advancement or criterion: {name}")
        done = all(any(key in criteria for key in group) for group in definition["requirements"])
        if entry["done"] != done:
            raise ValueError(f"wrong advancement completion: {name}")
        for key, stamp in criteria.items():
            pattern = "%Y-%m-%d %H:%M:%S %z"
            when = datetime.strptime(stamp, pattern) if isinstance(stamp, str) else None
            if when is None or when.strftime(pattern) != stamp:
                raise ValueError("invalid saved award time")
            times[name, key] = when
    return times


def verify_lane(folder, probes, result, reads, diffs):
    steps = result["steps"]
    joined = next(i for i, s in enumerate(steps) if s["kind"] == "join")
    grants = [i for i, s in enumerate(steps) if s["kind"] == "rcon" and s["input"].startswith(("give ", "recipe give "))]
    at_join = len(probes) == 1 and join_criterion(probes[0])
    food = food_item(probes[0]) if len(probes) == 1 else None
    adventure = len(probes) == 1 and parity_adventure.supported(probes[0])
    if adventure:
        if grants:
            raise ValueError("unexpected adventure grant")
        window = parity_adventure.verify_action(folder, result, probes[0], joined)
        grants = [window.start]
    if food:
        if grants:
            raise ValueError("unexpected grant during consumption")
        use, = [i for i, step in enumerate(steps) if step["kind"] == "use_item"]
        grants = [use]
    if not grants and not at_join:
        raise ValueError("missing inventory grant")
    trace = folder / "traces/Probe.jsonl"
    recipe_steps = {}
    try:
        if at_join:
            from harness.diff import parity_join_award
            if grants:
                raise ValueError("unexpected grant during join probe")
            profile = authenticated_profile(trace, steps, joined)
            millis = parity_join_award.verify_packets(trace, steps, joined)
        else:
            profile, awarded = awards(trace, steps, joined, grants[0])
        if probes[0]["entry"] == unlocks.TRIGGER:
            recipe_steps = {steps[i]["input"].split()[-1]: i for i in grants}
            unlocks.verify_displays(trace, steps, recipe_steps)
    except wire.DecodeError as error:
        raise ValueError("invalid advancement packet") from error
    if food:
        if inventory.missing_actions(trace, steps, "Probe"):
            raise ValueError("missing held food or use packet")
        stats = read_json((folder / "world/players/stats" / f"{profile}.json").read_text())
        count = stats["stats"]["minecraft:used"][food]
        if type(count) is not int or count != 1 or stats.get("DataVersion") != 5141:
            raise ValueError("invalid saved food use count")
    if at_join or recipe_steps:
        unlocks.verify_saved_book(folder, profile, recipe_steps)
    saved = read_json((folder / "world/players/advancements" / f"{profile}.json").read_text())
    times = saved_progress(saved)
    if at_join:
        probe, = probes
        name, criterion = target(probe)
        if (set(saved.get(name, {}).get("criteria", {})) != {criterion}
                or times[name, criterion].timestamp() != millis // 1000
                or any(reads.get((probe["id"], "live", tick)) is not True for tick in (0, 1))):
            raise ValueError("inconsistent crafting table join evidence")
        return
    for probe in probes:
        key = probe["id"]
        grant = recipe_steps[unlocks.recipe_id(probe)] if recipe_steps else grants[-1]
        name, criterion = target(probe)
        if probe["variant"] == IMPOSSIBLE:
            if (any(reads.get((key, "live", tick)) is not False for tick in (0, 1))
                    or (name, criterion) in awarded or name in saved):
                raise ValueError("impossible criterion was awarded or not observed")
            name, criterion = "minecraft:story/mine_diamond", "diamond"
        stamp = saved.get(name, {}).get("criteria", {}).get(criterion)
        index, millis = awarded.get((name, criterion), (None, None))
        saved_time = times.get((name, criterion))
        expected = probe["details"]["award"]
        in_window = index == grant
        if food:
            in_window = index in (grant, grant + 1)
        if adventure:
            in_window = index in window
            root = parity_adventure.ROOT, "killed_something"
            action, = [i for i, s in enumerate(steps) if s["kind"] == "rcon" and s["input"].startswith("damage ")]
            if (root not in awarded or awarded[root][0] != action or root not in times
                    or times[root].timestamp() != awarded[root][1] // 1000):
                raise ValueError("missing adventure root award")
        if (not in_window or saved_time is None or saved_time.timestamp() != millis // 1000
                or reads.get((key, "live", 0)) is not False or reads.get((key, "live", 1)) is not expected):
            diffs.append({"kind": "run", "server": result["server"], "probe_id": key,
                          "error": "inconsistent advancement criterion evidence",
                          "initial": reads.get((key, "live", 0)), "final": reads.get((key, "live", 1)),
                          "packet_step": index, "packet_millis": millis, "give_step": grant, "saved": stamp})
