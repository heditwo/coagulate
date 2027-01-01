from pathlib import Path
import math
import re

from .records import read_json
from .saved import BLOCK_QUERY, RELEASE_ARENA, RESTORE_REPLY, initial_stacks
from .trees import VARIANTS, tree_case
from . import animals, vehicles

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
CACHE = Path.home() / ".cache/coagulate"
TIERS = ("fast", "nightly", "exhaustive")
CONTROL_FIELDS = {"freeze", "arena", "setup", "advance", "action", "finish", "clock", "check_hand"}
CONTROL_REPLIES = {"freeze": "The game is frozen", "arena": RESTORE_REPLY, "advance": "Stepping 1 tick(s)"}
BLOCK_TEST = re.compile(r"execute if block -?\d+ -?\d+ -?\d+ \S+")
ENTITY_COUNT = re.compile(r"execute if entity @e\[type=(?:minecraft:)?[a-z0-9_]+\]")
SADDLE_TEST = re.compile(r"execute if items entity @e\[tag=[a-zA-Z0-9_-]+,limit=1\] saddle minecraft:saddle")
SADDLE_SLOT = re.compile(r"execute if slots entity @e\[tag=[a-zA-Z0-9_-]+,limit=1\] saddle")
DATA_QUERY = re.compile(r"data get (?:entity|block|storage) \S+(?: \S+)*")
FORCE_QUERY = re.compile(r"forceload query (-?[0-9]{1,8}) (-?[0-9]{1,8})")
LIST_QUERY = re.compile(r"(?:list(?: uuids)?|(?:team|scoreboard players) list(?: \S+)?|scoreboard players get \S+ \S+)")
DIMENSION_QUERY = re.compile(r"execute in [a-z0-9_./:-]+ (.+)")
CONDITION = re.compile(r"(?:if|unless) (?:entity \S+|block(?: \S+){4}|blocks(?: \S+){9} (?:all|masked))")
VEHICLE_QUERY = re.compile(r"execute as [A-Za-z0-9_]{1,16} on vehicle if entity @s\[tag=[a-zA-Z0-9_-]+\]")


def matches_profile(case, requested):
    actual = case.get("profile", "flat")
    return actual != "flat-redstone" if requested is None else actual == requested


def authored(tier):
    if tier in ("nightly", "exhaustive"):
        yield "entities", vehicles.NAME, vehicles.case()
        yield from animals.cases()
    for path in sorted((HARNESS / "scenarios/suite").glob("*/*.json")):
        text = path.read_text()
        case = read_json(text)
        if TIERS.index(case.pop("tier")) <= TIERS.index(tier):
            yield path.parent.name, path.stem, case
            if path.parent.name == "entities" and path.stem == "pig-rider-effects":
                # Keep the observer at the flat spawn to isolate the second player's teleport.
                setup = []
                for step in case["setup"]:
                    if isinstance(step, str):
                        if step.startswith("fill "):
                            continue
                        step = step.replace("summon minecraft:pig 5.5 65 ", "summon minecraft:pig 5.5 -59 ")
                    elif "rcon" in step:
                        if step["rcon"].startswith("tp Bob "):
                            continue
                        step = step | {"rcon": step["rcon"].replace("tp Alice 5.5 65 ", "tp Alice 5.5 -59 ")}
                    setup.append(step)
                yield "entities", "pig-rider-spawn", case | {"setup": setup}
                permanent = {tick: [command.replace(" speed 5 ", " speed infinite ") for command in commands]
                             for tick, commands in case["at"].items()}
                yield "entities", "pig-rider-infinite", case | {"setup": setup, "at": permanent}
            if path.parent.name == "gameplay" and path.stem == "saddle-pig":
                if text.count("Silent:1b") != 1:
                    raise ValueError("Missing saddle sound control")
                audible = read_json(text.replace("Silent:1b", "Silent:0b"))
                del audible["tier"]
                yield "gameplay", "saddle-pig-audible", audible
                # LivingEntity.onEquipItem suppresses the sound before the first entity tick.
                yield "gameplay", "saddle-pig-delayed", audible | {"at": {"2": audible["at"]["1"]}}


def structure(value):
    if isinstance(value, str):
        yield "place template " + value
        return
    x, y, z = value["origin"]
    palette = value["palette"]
    for dy, layer in enumerate(value["layers"]):
        for dz, row in enumerate(layer):
            for dx, symbol in enumerate(row):
                if symbol != ".":
                    yield f"setblock {x + dx} {y + dy} {z + dz} {palette[symbol]}"


def initial_inventories(steps):
    placed = initial_stacks(steps)
    if placed:
        queries = {step.get("rcon") for step in steps if step["note"][0] == 0 and step["note"][1] not in CONTROL_FIELDS}
        for query in placed:
            if query not in queries:
                raise ValueError(f"Missing tick 0 inventory query: {query}")
    return placed


def observation_query(command):
    if FORCE_QUERY.fullmatch(command) or VEHICLE_QUERY.fullmatch(command):
        return True
    if (DATA_QUERY.fullmatch(command) or LIST_QUERY.fullmatch(command)
            or SADDLE_TEST.fullmatch(command) or SADDLE_SLOT.fullmatch(command)):
        return True
    if dimension := DIMENSION_QUERY.fullmatch(command):
        clause = dimension[1]
        if clause.startswith("run "):
            return bool(DATA_QUERY.fullmatch(clause[4:]))
    elif command.startswith("execute "):
        clause = command[8:]
    else:
        return False
    return bool(CONDITION.fullmatch(clause))


def check_players(steps):
    joined = set()
    active = set()
    for step in steps:
        kind, = step.keys() - {"note", "settle"}
        if kind in ("rcon", "sleep", "wait_ticks", "freeze_at", "wait_until", "save"):
            continue
        value = step[kind]
        player = value[0] if isinstance(value, list) and value else value
        if not isinstance(player, str) or not re.fullmatch("[a-zA-Z0-9_]{1,16}", player):
            raise ValueError(f"Invalid player for {kind}")
        if kind == "join":
            if value != player or player in joined:
                raise ValueError(f"Invalid or repeated join: {player}")
            active.add(player)
            joined.add(player)
        elif player not in active:
            raise ValueError(f"{kind} needs an active player: {player}")
        elif kind == "leave":
            if value != player:
                raise ValueError("Invalid leave")
            active.remove(player)
    return joined


def check_observations(steps):
    commands = set()
    for step in steps:
        tick, field = step["note"]
        if field in CONTROL_FIELDS:
            continue
        if "rcon" in step:
            command = step["rcon"]
            if command == "time query gametime":
                raise ValueError("Use the automatic game clock control")
            if not observation_query(command):
                raise ValueError(f"Unsupported observation query: {command}")
        else:
            block = step.get("client_block")
            if (not isinstance(block, list) or len(block) != 4 or not isinstance(block[0], str)
                    or not re.fullmatch("[a-zA-Z0-9_]{1,16}", block[0])
                    or any(type(value) is not int for value in block[1:])):
                raise ValueError("client_block needs a player and three integer coordinates")
            command = tuple(block)
        if (tick, command) in commands:
            raise ValueError(f"Duplicate observation: {command}")
        commands.add((tick, command))


def compile_case(area, name, case):
    if (area == "_run" or "--" in area or area.endswith("-")
            or any(not re.fullmatch("[a-z0-9_-]+", key) for key in (area, name))):
        raise ValueError((area, name))
    extra = case.keys() - {"profile", "prelude", "setup", "ticks", "at", "observe", "finish", "client",
                           "require_change", "change_from", "saved_containers", "tree"}
    if case.get("client", "joinkit") not in ("joinkit", "vanilla"):
        raise ValueError("Unknown client")
    ticks = case["ticks"]
    at = case.get("at", {})
    if (extra or type(ticks) != int or not 0 <= ticks <= 10000 or not isinstance(case["observe"], dict)
            or not case["observe"] or not all(isinstance(k, str) and k.strip() for k in case["observe"])):
        raise ValueError(f"invalid case {area}/{name}: {extra}")
    if not isinstance(at, dict) or not all(isinstance(k, str) for k in at):
        raise ValueError("at must map tick numbers to action lists")
    if any(not isinstance(group, list) for group in (case.get("setup", []), case.get("finish", []), *at.values())):
        raise ValueError("Use a list for each action sequence")
    if CONTROL_FIELDS.intersection(case["observe"]):
        raise ValueError("Choose observation names that do not match control steps")
    changes = case.get("require_change", [])
    if not isinstance(changes, list) or any(
            not isinstance(field, str) or not isinstance(case["observe"].get(field), str)
            or not (case["observe"][field].startswith("data get entity ")
                    or BLOCK_TEST.fullmatch(case["observe"][field])
                    or ENTITY_COUNT.fullmatch(case["observe"][field])
                    or SADDLE_TEST.fullmatch(case["observe"][field])
                    or BLOCK_QUERY.fullmatch(case["observe"][field])) for field in changes):
        raise ValueError("require_change needs entity data, an entity count, a block test or a container query")
    if changes and not ticks:
        raise ValueError("require_change needs at least two observations per field")
    change_from = case.get("change_from", 0)
    if "change_from" in case and (not changes or type(change_from) is not int or not 0 <= change_from < ticks):
        raise ValueError("change_from needs at least two ticks for require_change")
    containers = case.get("saved_containers", [])
    if (area, name) == ("entities", vehicles.NAME):
        if case != vehicles.case():
            raise ValueError("Incomplete chest vehicle plan")
    elif not isinstance(containers, list) or any(
            not isinstance(field, str) or not isinstance(case["observe"].get(field), str)
            or not BLOCK_QUERY.fullmatch(case["observe"][field]) for field in containers):
        raise ValueError("saved_containers needs names of full block queries at fixed positions")
    if containers and case.get("finish") not in ([{"save": True}], [RELEASE_ARENA, {"save": True}]):
        raise ValueError("saved_containers requires a final save with an optional arena release")
    if any(not k.isdecimal() or str(int(k)) != k or int(k) > ticks for k in at):
        raise ValueError(f"invalid tick in {name}")
    steps = []

    def emit(tick, field, action):
        if field not in CONTROL_FIELDS and isinstance(action, dict) and not ({"rcon", "client_block"} & action.keys()):
            raise ValueError("An observation needs a command or a client block reading")
        if isinstance(action, dict) and set(action) == {"structure"}:
            for command in structure(action["structure"]):
                emit(tick, field, command)
            return
        step = {"rcon": action} if isinstance(action, str) else action
        if (not isinstance(step, dict) or len(step.keys() - {"settle"}) != 1
                or {"expect", "note", "phase"} & step.keys()):
            raise ValueError(action)
        if "rcon" in step and (not isinstance(step["rcon"], str) or not step["rcon"].strip()):
            raise ValueError("Empty command")
        settle = step.get("settle", 0)
        if type(settle) not in (int, float) or settle < 0 or not math.isfinite(settle):
            raise ValueError("Invalid settle time")
        steps.append(dict(step, note=[tick, field]))

    emit(0, "freeze", "tick freeze")
    if ticks == 0:
        emit(0, "clock", "time query gametime")
    emit(0, "arena", {"rcon": "forceload add -16 -16 15 15", "settle": 1})
    for action in case.get("setup", []):
        if isinstance(action, dict) and "check_hand" in action:
            previous = steps[-1]
            selection = previous.get("hold") or previous.get("slot")
            expected_length = (3, 4) if "hold" in previous else (2,)
            if (len(action) != 1 or action["check_hand"] is not True or not isinstance(selection, list)
                    or len(selection) not in expected_length or not isinstance(selection[0], str)
                    or not re.fullmatch("[a-zA-Z0-9_]{1,16}", selection[0])):
                raise ValueError("check_hand must follow hold or slot")
            slot = selection[2] if "hold" in previous else selection[1]
            if type(slot) is not int or not 0 <= slot < 9:
                raise ValueError("check_hand needs a hotbar slot")
            emit(0, "check_hand", f"data get entity {selection[0]} Inventory")
        else:
            emit(0, "setup", action)
    for tick in range(ticks + 1):
        for action in at.get(str(tick), []):
            emit(tick, "action", action)
        if tick:
            emit(tick, "advance", {"rcon": "tick step 1", "settle": 0.15})
        emit(tick, "clock", "time query gametime")
        start = len(steps)
        for field, action in case["observe"].items():
            emit(tick, field, action)
        if tick == 0:
            check_observations(steps[start:])
    if ticks == 0:
        emit(0, "clock", "time query gametime")
    for action in case.get("finish", []):
        emit(ticks, "finish", action)
    check_players(steps)
    initial_inventories(steps)
    profile = case.get("profile", "flat")
    if not re.fullmatch("[a-z0-9-]+", profile):
        raise ValueError("invalid lab profile")
    compiled = {"name": f"{area}--{name}", "profile": profile, "steps": steps}
    if "tree" in case:
        if case["tree"] not in VARIANTS or case != tree_case(case["tree"]):
            raise ValueError("A tree case needs the complete planting, bone-meal and save sequence")
        compiled["tree"] = case["tree"]
    if changes:
        compiled["require_change"] = changes
        if change_from:
            compiled["change_from"] = change_from
    if containers:
        compiled["saved_containers"] = containers
    if case.get("client") == "vanilla":
        compiled["client"] = "vanilla"
    if "prelude" in case:
        prelude = case["prelude"]
        if not isinstance(prelude, list) or not all(isinstance(c, str) and c.strip() for c in prelude):
            raise ValueError("prelude must be a list of RCON commands")
        compiled["prelude"] = prelude
    return compiled
