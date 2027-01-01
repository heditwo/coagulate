"""Check pack lists, feature flags and function precedence in flat worlds."""

import json
import os
from pathlib import Path
import struct
import zlib

from harness.diff import anvil, plan
from harness.diff.parity_map import PACK_VARIANTS
from harness.joinkit.wire import DecodeError, Tag
from harness.suite.parity_map import probes as manifest_probes
from harness.suite.records import read_json, same_input

BUILT_INS = {"vanilla": "flat", "minecart_improvements": "flat-minecart",
             "redstone_experiments": "flat-redstone", "trade_rebalance": "flat-trade"}
# The list-only packs stay disabled, so vanilla's default initial-enabled-packs fits them.
PROFILES = BUILT_INS | {"file/alpha": "flat-alpha", "file/beta": "flat-beta", "file/registries": "flat-registries",
                        "file/current": "flat", "file/future": "flat", "file/broken": "flat"}
FORCELOAD = "Marked chunk [0, 0] in minecraft:overworld to be force loaded"
SAVED = "Saving the game (this may take a moment!)Saved the game"
WOLF = "@e[type=minecraft:wolf,tag=probe,limit=1]"
DIRT = (8, -59, 12)


def mount_packs(services, out, probe) -> bool:
    if probe["entry"] in BUILT_INS:
        return False
    for server in ("java-ref", "coagulate"):
        root = out / "packs" / server
        for name, body in probe["details"]["files"].items():
            relative = Path(name)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("invalid pack file path")
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x") as handle:
                handle.write(body)
        # A nested mount alone lets Docker create a root-owned world directory.
        world = out / "worlds" / server
        (world / "datapacks").mkdir(parents=True)
        services.setdefault(server, {}).setdefault("volumes", []).extend(
            [f"{world}:/data/world", f"{root}:/data/world/datapacks:ro"])
    services["java-ref"].setdefault("environment", {}).update(UID=str(os.getuid()), GID=str(os.getgid()))
    return True


def source_steps(details, *, persisted):
    remove, run, read = details["commands"]
    value = f'Storage suite:probe has the following contents: "{details["source"]}"'
    reset = ("Modified storage suite:probe" if persisted
             else "Nothing changed. The specified properties already have these values")
    check = {"rcon": read, "expect": value}
    steps = [check.copy()] if persisted else []
    return steps + [{"rcon": remove, "expect": reset}, {"rcon": run, "expect": "Running function suite:source"}, check]


def registry_steps(details, *, restarted):
    """Steps that use the world-start registry entries of the pack; the keys name the observed replies."""
    variant = details["registries"]["wolf_variant"]
    reply = f'Wolf has the following entity data: "{variant}"'
    read = f"data get entity {WOLF} variant"
    if restarted:
        return [{"rcon": "forceload add 8 8", "expect": FORCELOAD}, {"wait_until": [read, reply, 10]}], [None, "variant"]
    x, y, z = DIRT
    block = f"{x} {y} {z}"
    placed = f"Changed the block at {x}, {y}, {z}"
    steps = [{"join": "Probe"},
             {"rcon": f'summon minecraft:wolf 8 -59 8 {{NoAI:1b,variant:"{variant}",Tags:["probe"]}}',
              "expect": "Summoned new Wolf"},
             {"rcon": read, "expect": reply},
             {"rcon": "give Probe minecraft:diamond_sword"},
             {"rcon": "enchant Probe " + details["registries"]["enchantment"]},
             {"rcon": "data get entity Probe SelectedItem"},
             {"rcon": f"setblock {block} minecraft:dirt", "expect": placed},
             {"rcon": f"setblock {block} minecraft:air destroy", "expect": placed},
             {"rcon": "data get entity @e[type=minecraft:item,limit=1] Item"},
             # A dropped item has a random motion in vanilla; the saved world must not depend on it.
             {"rcon": "kill @e[type=minecraft:item]"},
             {"leave": "Probe", "expect": "left"}]
    return steps, [None, "summon", "variant", "give", "enchant", "selected", "place", "break", "drop", "kill", None]


def scenario(probes, *, restarted=False):
    if (len(probes) != 1 or probes[0]["entry"] not in PROFILES or probes[0]["variant"] not in PACK_VARIANTS
            or not any(same_input(probes[0], row) for row in manifest_probes("packs", probes[0]["variant"]))):
        raise ValueError("expected one supported pack probe")
    probe, = probes
    name = probe["entry"]
    enabled = ["[vanilla (built-in)]"]
    directory = name not in BUILT_INS
    if directory:
        enabled.extend(f"[{pack} (world)]" for pack in probe["details"]["enabled"][1:])
    elif name != "vanilla":
        enabled.append(f"[{name} (feature)]")
    steps = [] if restarted else plan.freeze_steps()
    reloading = probe["variant"] == "reload"
    registered = directory and "registries" in probe["details"]
    if reloading:
        if directory and not registered and "commands" in probe["details"]:
            steps.extend(source_steps(probe["details"], persisted=False))
        steps.append({"rcon": "reload", "expect": "Reloading!"})
    available = {"rcon": "datapack list available"}
    if not directory or set(probe["details"]["discovered"]) <= set(probe["details"]["enabled"]):
        available["expect"] = "There are no more data packs available"
    steps.extend([{"rcon": "datapack list enabled",
                   "expect": f"There are {len(enabled)} data pack(s) enabled: {', '.join(enabled)}"}, available])
    added, registry_keys = [], []
    if registered:
        added, registry_keys = registry_steps(probe["details"], restarted=restarted)
        steps.extend(added)
    elif directory and "commands" in probe["details"]:
        steps.extend(source_steps(probe["details"], persisted=restarted or reloading))
    steps.append({"save": True, "expect": SAVED})
    case = {"name": f"pack-{name.replace('/', '-')}-{probe['variant']}", "profile": PROFILES[name], "steps": steps}
    if restarted:
        if probe["variant"] != "restart":
            raise ValueError("unexpected pack restart")
        case["name"] += "--reload"
        case["prelude"] = []
        steps[:0] = [{"rcon": "gamerule " + rule, "expect": f"Game rule {rule} is currently set to {value}"}
                     for rule, value in rules()]
    owners = {i: (probe, 0, step["rcon"].split()[-1]) for i, step in enumerate(plan.steps(case))
              if step.get("rcon", "").startswith("datapack list ")}
    if registered:
        planned = plan.steps(case)
        for step, key in zip(added, registry_keys):
            if key is not None:
                owners[next(i for i, other in enumerate(planned) if other is step)] = (probe, 0, key)
    elif directory and "commands" in probe["details"]:
        for i, step in enumerate(plan.steps(case)):
            if step.get("rcon") == probe["details"]["commands"][-1]:
                owners[i] = (probe, 0, f"source:{i}")
    return case, owners


def observations(case, owners, result):
    records = result["steps"]
    players = {step["join"] for step in case["steps"] if "join" in step}
    bots = result.get("bots")
    if (result.get("error") or result.get("errors") or not isinstance(bots, dict) or set(bots) != players
            or any(bot["errors"] != [] or bot["disconnect_reason"] is not None for bot in bots.values())
            or result.get("scenario") != case["name"] or plan.check(case, records)):
        raise ValueError("incomplete pack lane")
    restarted = case["name"].endswith("--reload")
    plan.require_flat_prelude(case, records, reload=restarted)
    plan.require_probe_setup(records)
    reads = {}
    for index, record in enumerate(records):
        if (record.get("error") or record.get("errors")
                or "expect" in record and record.get("output") != record["expect"]):
            raise ValueError(f"wrong pack reply at step {index}")
        if index in owners:
            probe, tick, key = owners[index]
            needle = registry_replies(probe["details"]).get(key)
            if needle is not None and (not isinstance(record["output"], str) or needle not in record["output"]):
                raise ValueError(f"wrong pack reply at step {index}")
            reads.setdefault((probe["id"], "reload" if restarted else "live", tick), {})[key] = record["output"]
    return reads


def registry_replies(details):
    """What the reply of each registry step must contain, beyond the comparison of the two servers."""
    if "registries" not in details:
        return {}
    return {"variant": details["registries"]["wolf_variant"], "selected": details["registries"]["enchantment"],
            "drop": "minecraft:diamond"}


def strings(names):
    return Tag("list", [Tag("string", name) for name in names], "string")


def verify_save(folder, probe, reads=None, *, phase="live"):
    try:
        root = anvil.read_nbt_file(folder / "world/level.dat", typed=True)
    except (EOFError, DecodeError, zlib.error, struct.error) as error:
        raise ValueError("invalid saved level") from error
    data = root.value.get("Data") if root.type == "compound" else None
    if data is None or data.type != "compound" or data.value.get("DataVersion") != Tag("int", 5141):
        raise ValueError("wrong saved level version")
    enabled = probe["details"]["enabled"]
    disabled = sorted(BUILT_INS.keys() - set(enabled))
    if data.value.get("DataPacks") != Tag("compound", {"Enabled": strings(enabled), "Disabled": strings(disabled)}):
        raise ValueError("wrong saved data packs")
    features = data.value.get("enabled_features")
    if probe["entry"] in BUILT_INS and len(enabled) > 1:
        expected = ["minecraft:" + name for name in enabled]
        if (features is None or features.type != "list" or features.element != "string"
                or any(item.type != "string" for item in features.value)
                or sorted(item.value for item in features.value) != sorted(expected)):
            raise ValueError("wrong saved world feature flags")
        # Feature order can differ from pack order. Compare the saved order between lanes.
        key = (probe["id"], phase, 0)
        if reads is not None and key in reads:
            reads[key]["enabled_features"] = [item.value for item in features.value]
    elif features is not None:
        raise ValueError("wrong saved world feature flags")
    if probe["entry"] not in BUILT_INS:
        verify_source(folder, probe["details"])
    if probe["variant"] != "restart":
        return

    try:
        root = anvil.read_nbt_file(folder / "world/data/minecraft/game_rules.dat", typed=True)
    except (EOFError, DecodeError, struct.error, zlib.error) as error:
        raise ValueError("invalid saved game rules") from error
    data = root.value.get("data") if root.type == "compound" else None
    if data is None or data.type != "compound" or root.value.get("DataVersion") != Tag("int", 5141):
        raise ValueError("wrong saved game rule version")
    for name, value in rules():
        expected = Tag("byte", int(value == "true")) if value in ("true", "false") else Tag("int", int(value))
        if data.value.get("minecraft:" + name) != expected:
            raise ValueError(f"wrong saved game rule: {name}")


def verify_source(folder, details):
    root = folder / "world/datapacks"
    files = {Path(name) for name in details["files"]}
    folders = {parent for name in files for parent in name.parents if parent != Path(".")}
    paths = {path.relative_to(root) for path in root.rglob("*")}
    if (root.is_symlink() or paths != files | folders or any((root / p).is_symlink() for p in paths)
            or any(not (root / p).is_file() for p in files)):
        raise ValueError("wrong saved pack files")
    for name, body in details["files"].items():
        if (root / name).read_bytes() != body.encode():
            raise ValueError("changed pack file")
    if "source" not in details:
        return
    try:
        storage = anvil.read_nbt_file(folder / "world/data/suite/command_storage.dat", typed=True)
    except (EOFError, DecodeError, struct.error, zlib.error) as error:
        raise ValueError("invalid saved pack storage") from error
    source = Tag("compound", {"source": Tag("string", details["source"])})
    data = Tag("compound", {"contents": Tag("compound", {"probe": source})})
    if storage != Tag("compound", {"DataVersion": Tag("int", 5141), "data": data}):
        raise ValueError("wrong saved pack storage")


def rules():
    for command in plan.PRELUDE:
        if command.startswith("gamerule "):
            _, rule, value = command.split()
            yield rule, value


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
