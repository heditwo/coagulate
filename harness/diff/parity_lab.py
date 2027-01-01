"""Run one parity batch on both lab servers and collect the evidence."""

from contextlib import nullcontext
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from types import SimpleNamespace

from harness.diff import anvil, orchestrate, parity_advancements, parity_client_entities, parity_updates, plan, worlddiff
from harness.diff import parity_block_entities as block_entities
from harness.suite.records import read_json

PROJECT = "coagulate-parity"
CYCLE_PROJECT = "coagulate-harness-cycle"
LAB_ERRORS = (OSError, RuntimeError, ValueError, KeyError, IndexError, anvil.AnvilError, subprocess.CalledProcessError)
STATE = re.compile(r"minecraft:[a-z0-9_]+(?:\[[a-z0-9_]+=[a-z0-9_]+(?:,[a-z0-9_]+=[a-z0-9_]+)*\])?")


DEBUG_FREEZE = {"rcon": "tick freeze", "expect": "The game is frozen"}


def placement(probes):
    variant = probes[0]["variant"] if probes else "placement"
    if variant not in ("debug", "placement"):
        raise ValueError(f"unsupported block variant: {variant}")
    debug = variant == "debug"
    scenario = {"name": variant, "profile": "debug-online" if debug else "flat-online", "steps": []}
    steps = scenario["steps"]
    owners = {}
    chunks = set()
    if not probes or len({tuple(p["pos"]) for p in probes}) != len(probes):
        raise ValueError("placement requires distinct positions and at least one probe")
    for probe in probes:
        details = probe["details"]
        state = details.get("state", "")
        if (probe["registry"] != "block" or probe["variant"] != variant
                or details["ticks"] != [0] or details.get("seed") != 123456789
                or details.get("client") is not False or details.get("restart")
                or not STATE.fullmatch(state) or state.split("[")[0] != probe["entry"]
                or probe["id"] != f"block/{details.get('state_id')}/{variant}"):
            raise ValueError(f"invalid {variant} probe: {probe['id']}")
        x, _, z = probe["pos"]
        if (x >> 4, z >> 4) not in chunks:
            chunks.add((x >> 4, z >> 4))
            steps.append({"rcon": f"forceload add {x} {z}"})
    # A debug world never advances its game time in vanilla, so it cannot step to FREEZE_TIME.
    steps.extend([DEBUG_FREEZE] if debug else plan.freeze_steps())
    steps.append({"rcon": "time query gametime"})
    prelude_size = len(plan.steps(scenario)) - len(steps)
    commands = ("execute if block",) if debug else ("setblock", "execute if block")
    for command in commands:
        for probe in probes:
            pos = " ".join(map(str, probe["pos"]))
            owners[prelude_size + len(steps)] = probe["id"]
            step = {"rcon": f"{command} {pos} {probe['details']['state']}"}
            if command == "execute if block" and debug:
                step["expect"] = "Test passed"
            steps.append(step)
    steps.append({"rcon": "time query gametime"})
    # Vanilla's light worker finishes the setblocks after the generation of the far force-loads; a save
    # before that keeps the neighbour chunks of their earlier save (light #6974).
    steps.append({"sleep": 3})
    steps.append({"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"})
    return scenario, owners


def observations(scenario, owners, result):
    if result.get("error") or result.get("errors") or plan.check(scenario, result["steps"]):
        raise ValueError("failed or incomplete placement lane")
    steps = result["steps"]
    start = steps[min(owners) - 1].get("output")
    end = steps[max(owners) + 1].get("output")
    plan.require_probe_setup(steps)
    origin = None if scenario["name"] == "debug" else plan.FREEZE_TIME
    if plan.game_time(start) is None or origin not in (None, plan.game_time(start)) or end != start:
        raise ValueError("placement clock was not frozen across the reads")
    reads = {}
    for index, step in enumerate(result["steps"]):
        if step.get("error") or step.get("errors"):
            raise ValueError(f"failed step {index}")
        if step["kind"] == "sleep" and ("output" not in step or step["output"] is not None):
            raise ValueError(f"invalid wait at step {index}")
        if index in owners and step["input"].startswith("execute if block "):
            # A placed state that the game does not keep is vanilla's result too; the save shows what stays.
            if step.get("output") == "Test passed" or (scenario["name"] == "placement" and step.get("output") == "Test failed"):
                reads[owners[index], "live", 0] = step["output"]
    return reads


def saved_state(chunks, pos):
    x, y, z = pos
    coord = x >> 4, z >> 4
    chunk = chunks.get(coord)
    if (not chunk or chunk.get("status") != worlddiff.FULL
            or (chunk.get("xPos"), chunk.get("zPos")) != coord):
        return None
    sections = [s for s in chunk.get("sections", []) if s.get("Y") == y >> 4]
    if len(sections) != 1 or "block_states" not in sections[0]:
        return None
    states = anvil.unpack_palette(sections[0]["block_states"], 4096, 4)
    return worlddiff.full_state(states[(y & 15) * 256 + (z & 15) * 16 + (x & 15)], resolve_defaults=True)


ANY_STATE = object()


def verify_save(folder, probes, server, diffs, reads=None):
    chunks = anvil.read_chunks(folder / "world")
    saved = {}
    for probe in probes:
        key = probe["id"]
        tick = probe["details"]["ticks"][-1]
        expected = probe["details"]["state"] if reads is None else reads.get((key, "live", tick))
        targets = [(None, probe["pos"], expected)]
        if probe["registry"] == "item":
            x, y, z = probe["pos"]
            targets = [("target", probe["pos"], expected["target"]), ("above", [x, y + 1, z], expected["above"])]
            saved[key] = {}
        for field, pos, wanted in targets:
            state = saved_state(chunks, pos)
            if field is None:
                saved[key] = state
            else:
                saved[key][field] = state
            if wanted is ANY_STATE:
                continue
            if state is None or state != wanted:
                diffs.append({"kind": "world", "key": "saved block", "probe_id": key, "server": server,
                              "pos": pos, "tick": tick, "expected": wanted, "actual": state})
    (folder / "saved-blocks.json").write_text(json.dumps(saved, indent=1))


def candidate_image_id(env):
    container = orchestrate.compose("ps", "-q", "coagulate", capture=True, env=env).stdout.decode().strip()
    if not re.fullmatch(r"[0-9a-f]{12,64}", container):
        raise ValueError("expected one running candidate container")
    image = subprocess.check_output(["docker", "container", "inspect", "--format", "{{.Image}}", container],
                                    text=True, env=env, timeout=orchestrate.remaining_time(env, limit=15)).strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise ValueError("invalid candidate image ID")
    return image


def capture_service(folder, server, env):
    folder.mkdir(parents=True, exist_ok=True)
    container = orchestrate.compose("ps", "--all", "-q", server, capture=True, env=env).stdout.decode().strip()
    if not re.fullmatch(r"[0-9a-f]{12,64}", container):
        raise ValueError(f"expected one container for {server}")
    fields = ("Status", "Running", "ExitCode", "OOMKilled", "Error", "StartedAt", "FinishedAt")
    template = '{"container":{{json .Id}},"image":{{json .Image}},"state":{{json .State}}}'
    try:
        state = subprocess.run(["docker", "container", "inspect", "--format", template, container],
                               capture_output=True, env=env, timeout=15)
        if state.returncode == 0:
            info = json.loads(state.stdout)
            info["state"] = {key: info["state"].get(key) for key in fields}
            (folder / "service.json").write_text(json.dumps(info, indent=2) + "\n")
        else:
            (folder / "inspect-error.log").write_bytes(state.stderr)
    finally:
        with (folder / "service.stdout.log").open("wb") as stdout, (folder / "service.stderr.log").open("wb") as stderr:
            subprocess.run(["docker", "logs", "--tail", "2000", container], stdout=stdout, stderr=stderr,
                           env=env, timeout=15, check=True)


def capture_failures(folder, image, diffs, env, current_services):
    for server in orchestrate.SERVERS:
        if server not in current_services:
            continue
        if image is not None and not any(d.get("kind") == "run" and d.get("server", server) == server for d in diffs):
            continue
        try:
            capture_service(folder / server, server, env)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
            print(f"Could not save {server} diagnostics: {error}", file=sys.stderr)


def validate_block_inputs(probes, variant):
    from harness.joinkit.decoders import blocks_report

    names = blocks_report().get("names", {})
    for probe in probes:
        details = probe["details"]
        state = details.get("state_id")
        if type(state) is not int or state not in names or names[state] != details["state"]:
            raise ValueError(f"state does not match the local blocks report: {probe['id']}")
        x, z = divmod(state, math.isqrt(len(names) - 1) + 1)
        if variant == "debug":
            if probe["pos"] != [2 * x + 1, 70, 2 * z + 1]:
                raise ValueError(f"wrong debug cell: {probe['id']}")
        elif probe["pos"] != [16 * x + 8, 65, 16 * z + 8]:
            raise ValueError(f"wrong block pad: {probe['id']}")


def prepare(probes):
    from harness.diff import parity_gametests, parity_items, parity_packs, parity_portals, parity_summon

    if probes and probes[0]["registry"] == "recipe":
        if probes[0]["variant"] in ("crafting_table", "stonecutter"):
            from harness.diff import parity_crafting
            scenario, owners = parity_crafting.scenario(probes)
            return scenario, owners, parity_crafting.observations
        from harness.diff import parity_brewing
        scenario, owners = parity_brewing.scenario(probes)
        return scenario, owners, parity_brewing.observations

    if probes and probes[0]["registry"] == "loot_table":
        if probes[0]["details"]["context"] == "minecraft:shearing":
            from harness.diff import parity_shearing
            scenario, owners = parity_shearing.scenario(probes)
            return scenario, owners, parity_shearing.observations
        from harness.diff import parity_loot
        scenario, owners = parity_loot.scenario(probes)
        return scenario, owners, parity_loot.observations

    if probes and probes[0]["registry"] == "dimension":
        from harness.diff import parity_dimensions
        scenario, owners = parity_dimensions.scenario(probes)
        return scenario, owners, parity_dimensions.observations

    if probes and probes[0]["registry"] == "command":
        from harness.diff import parity_commands
        scenario, owners = parity_commands.scenario(probes)
        return scenario, owners, parity_commands.observations

    if probes and probes[0]["registry"] == "data_pack":
        scenario, owners = parity_packs.scenario(probes)
        return scenario, owners, parity_packs.observations

    if probes and probes[0]["variant"] == parity_portals.PORTAL_VARIANT:
        scenario, owners = parity_portals.scenario(probes)
        return scenario, owners, parity_portals.observations

    if probes and probes[0]["registry"] == "trigger_type":
        scenario, owners = parity_advancements.scenario(probes)
        return scenario, owners, parity_advancements.observations

    if probes and probes[0]["registry"] == "test_instance":
        scenario, owners = parity_gametests.scenario(probes)
        return scenario, owners, parity_gametests.observations

    if probes and probes[0]["variant"] in parity_client_entities.VARIANTS:
        scenario, owners = parity_client_entities.scenario(probes)
        return scenario, owners, parity_client_entities.observations

    if probes and probes[0]["registry"] == "item":
        scenario, owners = parity_items.scenario(probes)
        return scenario, owners, parity_items.observations

    if probes and probes[0]["variant"] in block_entities.VARIANTS:
        scenario, owners = block_entities.scenario(probes)
        return scenario, owners, block_entities.observations

    if probes and probes[0]["variant"] == "summon":
        scenario, owners = parity_summon.summon(probes)
        return scenario, owners, parity_summon.observations

    if probes and probes[0]["variant"] in parity_updates.VARIANTS:
        scenario, owners = parity_updates.scenario(probes)
        observe = parity_updates.observations
    else:
        scenario, owners = placement(probes)
        observe = observations
    validate_block_inputs(probes, scenario["name"])
    return scenario, owners, observe


def verify_block_lane(folder, probes, result, server, diffs, reads, *, compact=False):
    from harness.suite.placement_reads import check_lane
    from harness.suite.update_reads import check_update_lane

    variant = probes[0]["variant"]
    if variant in parity_updates.VARIANTS:
        verify_save(folder, probes, server, diffs, reads)
        check_update_lane(probes, server, result, folder / "traces/Probe.jsonl", compact=compact)
    else:
        kept = {(row["id"], "live", 0): ANY_STATE if reads.get((row["id"], "live", 0)) == "Test failed"
                else row["details"]["state"] for row in probes}
        verify_save(folder, probes, server, diffs, kept)
        failed = set()
        check_lane(probes, server, result, variant, failed=failed)
        missing = {row["id"] for row in probes if (row["id"], "live", 0) not in reads}
        negative = {row["id"] for row in probes if reads.get((row["id"], "live", 0)) == "Test failed"}
        if (missing, negative) != ((set(), failed) if variant == "placement" else (failed, set())):
            raise ValueError(f"{server}: placement replies disagree with recorded reads")


def verify_item_lane(folder, probes, result, server, diffs, reads):
    from harness.diff import parity_item_save, parity_items

    probe = probes[0]
    checks = (("item packets", parity_items.verify_packets, (folder, result, reads[probe["id"], "live", 0])),
              ("saved inventory", parity_item_save.verify_inventory, (folder, probe, reads)),
              ("saved blocks", verify_save, (folder, probes, server, diffs, reads)))
    if probe["variant"] == "entity":
        checks += (("saved target", parity_item_save.verify_target, (folder, probe, server, reads, diffs)),)
    for label, check, args in checks:
        try:
            check(*args)
        except LAB_ERRORS as error:
            diffs.append({"kind": "run", "server": server, "probe_id": probe["id"],
                          "error": f"{label}: {error}"})


def comparison_differences(path, name, code):
    from harness.suite.results import comparison

    report = read_json(path.read_text())
    if (not isinstance(report, dict) or type(code) is not int or code not in (0, 1)
            or report.get("self_test") is not False
            or report.get("ok") is not (code == 0) or report.get("stale_known") != []
            or not isinstance(report.get("scenarios"), list) or len(report["scenarios"]) != 1):
        raise ValueError("invalid batch comparison report")
    entry, = report["scenarios"]
    if (not isinstance(entry, dict) or entry.get("ok") is not report["ok"]
            or any(row.get("error") or row.get("errors") for row in (report, entry))):
        raise ValueError("inconsistent batch comparison result")
    diffs, passed = comparison(report, name)
    if passed != report["ok"] or any(not isinstance(d, dict) or d.get("scenario") != name
                                     or not isinstance(d.get("key"), str) or not isinstance(d.get("kind"), str)
                                     or "probe_id" in d for d in diffs):
        raise ValueError("invalid batch differences")
    return diffs


class BatchTimeout(subprocess.TimeoutExpired):
    def __init__(self, error, differences):
        super().__init__(error.cmd, error.timeout, output=error.output, stderr=error.stderr)
        self.differences = differences


class ShutdownError(RuntimeError):
    def __init__(self, error, differences):
        super().__init__(str(error))
        self.differences = differences


def shutdown(out, env, differences, *, cycle=False):
    # Only final disposal can use a short grace period. Restart checks need a normal save.
    options = ("--timeout", "5") if cycle else ()
    start = time.monotonic()
    try:
        orchestrate.compose("--profile", "diff", "down", "-v", *options, env=env)
    except (*LAB_ERRORS, subprocess.TimeoutExpired) as error:
        raise ShutdownError(error, differences) from error
    if cycle:
        print(f"{out.name} final shutdown: {time.monotonic() - start:.3f}s", flush=True)


def finish_project(out, project):
    # A failed batch shutdown can leave services behind. Retry before releasing the project lock.
    env = dict(os.environ, COMPOSE_PROJECT_NAME=project, COMPOSE_FILE=str(Path(orchestrate.HARNESS) / "compose.yaml"))
    shutdown(out, env, [], cycle=True)


def run(probes, out, *, compact=False, project=None, build=True):
    """Cycle callers hold the named project's lock until all its batches finish."""
    cycle = project is not None
    project = project if cycle else PROJECT
    if compact:
        scenario, owners = parity_updates.scenario(probes, compact=True)
        observe = parity_updates.observations
    else:
        scenario, owners, observe = prepare(probes)
    name = scenario["name"]
    problem = orchestrate.output_folder_problem(out)
    if problem:
        raise ValueError(problem)
    out.mkdir(parents=True, exist_ok=True)
    lock = nullcontext() if cycle else orchestrate.lock_project(project)
    if lock is None:
        raise RuntimeError("parity project is busy")
    lanes, diffs, image = {}, [], None
    with lock:
        cases = out / "cases"
        cases.mkdir()
        path = cases / f"{name}.json"
        path.write_text(json.dumps(scenario))
        override = out / "mount.json"
        target = "/scenarios/" + os.path.relpath(cases, Path(orchestrate.HARNESS) / "scenarios")
        services = {
            "diff-runner": {"volumes": [f"{cases}:{os.path.normpath(target)}:ro"]},
            "coagulate": {"image": f"{project}/coagulate:local"},
        }
        mounted_packs = False
        if probes and probes[0]["registry"] == "data_pack":
            from harness.diff import parity_packs
            mounted_packs = parity_packs.mount_packs(services, out, probes[0])
        override.write_text(json.dumps({"services": services}))
        harness = Path(orchestrate.HARNESS)
        env = dict(os.environ, COMPOSE_PROJECT_NAME=project, COAGULATE_DIFF_OUT=str(out),
                   COMPOSE_FILE=f"{harness}/compose.yaml:{override}",
                   HOST_UID=str(os.getuid()), HOST_GID=str(os.getgid()))
        args = SimpleNamespace(scenarios=[str(path)], servers="java-ref,coagulate",
                               self=False, verbose=False, lab_profile=None, current_services=set())
        try:
            pack_restart = bool(probes) and probes[0]["registry"] == "data_pack" and probes[0]["variant"] == "restart"
            dimension_reload = bool(probes) and probes[0]["registry"] == "dimension" and probes[0]["variant"] == "reload"
            if name in block_entities.VARIANTS or pack_restart or dimension_reload or mounted_packs:
                from harness.suite.restart import persistent_data
                env["COMPOSE_FILE"] += ":" + str(persistent_data(out))
            if cycle:
                env["COAGULATE_MOCKSESSION_DIR"] = str(out.parent / "mocksession" / project)
                env["COAGULATE_PARALLEL_LANES"] = "1"
                args.cycle_root = out.parent
            if build:
                orchestrate.compose("build", "coagulate", env=env)
            code = orchestrate.run_locked(args, str(out), env)
            diffs = comparison_differences(out / "report.json", name, code)
            if code and not diffs:
                raise ValueError("comparison failed without differences")
            if name in block_entities.VARIANTS or name == "brewing":
                block_entities.assign_reads(diffs, owners, "live")
            elif (probes[0]["registry"] in ("item", "test_instance", "trigger_type", "data_pack", "command",
                                           "dimension", "loot_table", "recipe")
                  or name in parity_client_entities.VARIANTS or probes[0]["variant"] == "transfer"):
                for d in diffs:
                    match = re.match(r"step (\d+) ", d["key"])
                    if match and int(match[1]) in owners:
                        probe, tick, field = owners[int(match[1])]
                        d.update(probe_id=probe["id"], phase="live", tick=tick, observation=field)
            else:
                readings = {}
                if name == "summon" or name in parity_updates.VARIANTS:
                    ticks = {p["id"]: iter(p["details"]["ticks"]) for p in probes}
                    for index, step in enumerate(plan.steps(scenario)):
                        if step.get("rcon", "").startswith("data get entity ") or "client_block" in step:
                            readings[index] = next(ticks[owners[index]])
                for d in diffs:
                    match = re.match(r"step (\d+) ", d["key"])
                    if match and int(match[1]) in owners:
                        d["probe_id"] = owners[int(match[1])]
                        if int(match[1]) in readings:
                            d.update(phase="live", tick=readings[int(match[1])])
            for server in orchestrate.SERVERS:
                try:
                    folder = out / name / server
                    result = read_json((folder / "result.json").read_text())
                    if not isinstance(result, dict) or result.get("server") != server or result.get("scenario") != name:
                        raise ValueError(f"wrong lane for {server}")
                    if name in block_entities.VARIANTS or name == "brewing":
                        lanes[server] = observe(scenario, owners, result, diffs=diffs)
                        block_entities.verify_save(folder, probes, lanes[server], "live", diffs=diffs)
                        continue
                    if probes[0]["registry"] in ("test_instance", "data_pack"):
                        from harness.diff import parity_gametests, parity_packs
                        try:
                            lanes[server] = observe(scenario, owners, result)
                        except LAB_ERRORS as error:
                            diffs.append({"kind": "run", "server": server, "probe_id": probes[0]["id"],
                                          "error": str(error)})
                        if probes[0]["registry"] == "data_pack":
                            parity_packs.verify_save(folder, probes[0], lanes.get(server))
                        else:
                            parity_gametests.verify_save(folder, probes[0], lanes.get(server))
                        continue
                    reads = observe(scenario, owners, result)
                    if name == "crafting":
                        from harness.diff import parity_crafting
                        parity_crafting.verify_lane(folder, probes[0], result, reads)
                    if name == "mooshroom-loot":
                        from harness.diff import parity_shearing
                        parity_shearing.verify_lane(folder, probes[0], result)
                    elif probes[0]["registry"] == "loot_table":
                        from harness.diff import parity_loot
                        parity_loot.verify_save(folder, probes[0], reads)
                    if probes[0]["registry"] == "dimension":
                        from harness.diff import parity_dimensions
                        parity_dimensions.verify_save(folder, probes[0], reads)
                    if probes[0]["registry"] == "command":
                        from harness.diff import parity_commands
                        parity_commands.verify_lane(folder, result)
                    lanes[server] = reads
                    if probes[0]["registry"] == "trigger_type":
                        parity_advancements.verify_lane(folder, probes, result, lanes[server], diffs)
                    elif name in parity_client_entities.VARIANTS:
                        parity_client_entities.verify_lane(folder, result, probes[0], lanes[server])
                    elif probes[0]["registry"] == "item":
                        verify_item_lane(folder, probes, result, server, diffs, lanes[server])
                    elif probes[0]["registry"] == "block" and probes[0]["variant"] != "transfer":
                        verify_block_lane(folder, probes, result, server, diffs, lanes[server], compact=compact)
                    elif name == "summon":
                        from harness.diff import parity_summon_save
                        parity_summon_save.verify_save(folder, probes, server, lanes[server], diffs)
                except LAB_ERRORS as error:
                    diffs.append({"kind": "run", "server": server, "error": str(error)})
            if set(lanes) == set(orchestrate.SERVERS):
                if name in block_entities.VARIANTS:
                    block_entities.reload_batch(probes, out, env, lanes, diffs)
                elif pack_restart:
                    parity_packs.restart_batch(probes, out, env, lanes, diffs)
                elif dimension_reload:
                    from harness.diff import parity_dimensions
                    parity_dimensions.restart_batch(probes, out, env, lanes, diffs)
            if "coagulate" in args.current_services:
                image = candidate_image_id(env)
        except subprocess.TimeoutExpired as error:
            diffs.append({"kind": "run", "error": str(error)})
            raise BatchTimeout(error, diffs) from error
        except LAB_ERRORS as error:
            diffs.append({"kind": "run", "error": str(error)})
        finally:
            try:
                capture_failures(out / name, image, diffs, env, args.current_services)
            finally:
                shutdown(out, env, diffs, cycle=cycle)
    return lanes, diffs, image
