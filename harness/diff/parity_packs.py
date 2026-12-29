"""Check pack lists, feature flags and function precedence in flat worlds."""

import json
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
PROFILES = BUILT_INS | {"file/alpha": "flat-alpha", "file/beta": "flat-beta"}


def mount_packs(services, out, probe):
    if probe["entry"] in BUILT_INS:
        return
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
        services.setdefault(server, {}).setdefault("volumes", []).append(f"{root}:/data/world/datapacks:ro")


def source_steps(details, *, persisted):
    remove, run, read = details["commands"]
    value = f'Storage suite:probe has the following contents: "{details["source"]}"'
    reset = ("Modified storage suite:probe" if persisted
             else "Nothing changed. The specified properties already have these values")
    check = {"rcon": read, "expect": value}
    steps = [check.copy()] if persisted else []
    return steps + [{"rcon": remove, "expect": reset}, {"rcon": run, "expect": "Running function suite:source"}, check]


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
    steps = []
    reloading = probe["variant"] == "reload"
    if reloading:
        if directory:
            steps.extend(source_steps(probe["details"], persisted=False))
        steps.append({"rcon": "reload", "expect": "Reloading!"})
    steps.extend([{"rcon": "datapack list enabled",
                   "expect": f"There are {len(enabled)} data pack(s) enabled: {', '.join(enabled)}"},
                  {"rcon": "datapack list available", "expect": "There are no more data packs available"}])
    if directory:
        steps.extend(source_steps(probe["details"], persisted=restarted or reloading))
    steps.append({"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"})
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
    if directory:
        for i, step in enumerate(plan.steps(case)):
            if step.get("rcon") == probe["details"]["commands"][-1]:
                owners[i] = (probe, 0, f"source:{i}")
    return case, owners


def observations(case, owners, result):
    records = result["steps"]
    if (result.get("error") or result.get("errors") or result.get("bots") != {}
            or result.get("scenario") != case["name"] or plan.check(case, records)):
        raise ValueError("incomplete pack lane")
    restarted = case["name"].endswith("--reload")
    plan.require_flat_prelude(case, records, reload=restarted)
    reads = {}
    for index, record in enumerate(records):
        if (record.get("error") or record.get("errors")
                or "expect" in record and record.get("output") != record["expect"]):
            raise ValueError(f"wrong pack reply at step {index}")
        if index in owners:
            probe, tick, key = owners[index]
            reads.setdefault((probe["id"], "reload" if restarted else "live", tick), {})[key] = record["output"]
    return reads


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
