from pathlib import Path
import json
import re

from .saved import BLOCK_QUERY

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
CACHE = Path.home() / ".cache/coagulate"
TIERS = ("fast", "nightly", "exhaustive")
CONTROL_FIELDS = {"freeze", "arena", "setup", "advance", "action", "finish", "clock"}
BLOCK_TEST = re.compile(r"execute if block -?\d+ -?\d+ -?\d+ \S+")


def authored(tier):
    for path in sorted((HARNESS / "scenarios/suite").glob("*/*.json")):
        case = json.loads(path.read_text())
        if TIERS.index(case.pop("tier")) <= TIERS.index(tier):
            yield path.parent.name, path.stem, case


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


def compile_case(area, name, case):
    if any(not re.fullmatch("[a-z0-9_-]+", key) for key in (area, name)):
        raise ValueError((area, name))
    extra = case.keys() - {"profile", "prelude", "setup", "ticks", "at", "observe", "finish", "client",
                           "require_change", "change_from", "saved_containers"}
    if case.get("client", "joinkit") not in ("joinkit", "vanilla"):
        raise ValueError("Unknown client")
    ticks = case["ticks"]
    at = case.get("at", {})
    if extra or type(ticks) != int or not 0 <= ticks <= 10000 or not case["observe"]:
        raise ValueError(f"invalid case {area}/{name}: {extra}")
    if CONTROL_FIELDS.intersection(case["observe"]):
        raise ValueError("Choose observation names that do not match control steps")
    changes = case.get("require_change", [])
    if not isinstance(changes, list) or any(
            not isinstance(field, str) or not isinstance(case["observe"].get(field), str)
            or not (case["observe"][field].startswith("data get entity ")
                    or BLOCK_TEST.fullmatch(case["observe"][field])
                    or BLOCK_QUERY.fullmatch(case["observe"][field])) for field in changes):
        raise ValueError("require_change needs entity data, a block test or a container query")
    if changes and not ticks:
        raise ValueError("require_change needs at least two observations per field")
    change_from = case.get("change_from", 0)
    if "change_from" in case and (not changes or type(change_from) is not int or not 0 <= change_from < ticks):
        raise ValueError("change_from needs at least two ticks for require_change")
    containers = case.get("saved_containers", [])
    if not isinstance(containers, list) or any(
            not isinstance(field, str) or not isinstance(case["observe"].get(field), str)
            or not BLOCK_QUERY.fullmatch(case["observe"][field]) for field in containers):
        raise ValueError("saved_containers needs names of full block queries at fixed positions")
    if containers and case.get("finish") != [{"save": True}]:
        raise ValueError("saved_containers requires a save immediately after the final observations")
    if any(not k.isdecimal() or str(int(k)) != k or int(k) > ticks for k in at):
        raise ValueError(f"invalid tick in {name}")
    steps = []

    def emit(tick, field, action):
        if isinstance(action, dict) and set(action) == {"structure"}:
            for command in structure(action["structure"]):
                emit(tick, field, command)
            return
        step = {"rcon": action} if isinstance(action, str) else action
        if (not isinstance(step, dict) or len(step.keys() - {"settle"}) != 1
                or {"expect", "note", "phase"} & step.keys()):
            raise ValueError(action)
        if "join" in step and not re.fullmatch("[a-zA-Z0-9_]{1,16}", step["join"]):
            raise ValueError("invalid player name")
        steps.append(dict(step, note=[tick, field]))

    emit(0, "freeze", "tick freeze")
    if ticks == 0:
        emit(0, "clock", "time query gametime")
    emit(0, "arena", {"rcon": "forceload add -16 -16 15 15", "settle": 1})
    for action in case.get("setup", []):
        emit(0, "setup", action)
    for tick in range(ticks + 1):
        for action in at.get(str(tick), []):
            emit(tick, "action", action)
        if tick:
            emit(tick, "advance", {"rcon": "tick step 1", "settle": 0.15})
        emit(tick, "clock", "time query gametime")
        for field, action in case["observe"].items():
            emit(tick, field, action)
    if ticks == 0:
        emit(0, "clock", "time query gametime")
    for action in case.get("finish", []):
        emit(ticks, "finish", action)
    profile = case.get("profile", "flat")
    if not re.fullmatch("[a-z0-9-]+", profile):
        raise ValueError("invalid lab profile")
    compiled = {"name": f"{area}--{name}", "profile": profile, "steps": steps}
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
