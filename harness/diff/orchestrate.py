#!/usr/bin/env python3
"""Runs differential scenarios in the lab: for each scenario and each server, a fresh world, the
scenario runner (through a recording proxy), the traces and the saved world. Then compare_runs.py.
Set COAGULATE_PARALLEL_LANES=1 to run a single reference and candidate pair concurrently.
Runs on the host; uses docker compose in harness/. Standard library only.
"""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime
import fcntl
import glob
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tarfile
import io
from threading import Lock
import time

from harness import compose_log
from harness.config import render
from harness.diff import plan
from harness.project_lock import lock_folder, lock_project
from harness.suite.records import read_json, same_input

HERE = os.path.dirname(os.path.abspath(__file__))
# The proxy writes a trace's end line when both sides have closed; on a loaded machine that can take long.
TRACE_WAIT = 180
COPY_ATTEMPTS = 30
COPY_WAIT = 1.0
HARNESS = os.path.dirname(HERE)
SERVERS = ("java-ref", "coagulate")
WORLD_DIR = {"java-ref": "/data/world", "coagulate": os.environ.get("COAGULATE_WORLD_DIR", "/data/world")}


def ensure_rcon_password():
    folder = os.path.join(HARNESS, ".secrets")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    path = os.path.join(folder, "rcon_password")
    if os.path.isfile(path) and os.path.getsize(path):
        return
    # Separate Compose projects can start in the same clean export.
    with open(path, "a", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW, 0o600)) as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        if not os.fstat(handle.fileno()).st_size:
            os.chmod(folder, 0o700)
            os.fchmod(handle.fileno(), 0o644)
            handle.write(secrets.token_urlsafe(32))


def remaining_time(env, *, cleanup=False, limit=None):
    deadline = (env if env is not None else os.environ).get("COAGULATE_CYCLE_DEADLINE")
    if deadline is None:
        return limit
    if cleanup:
        return 120
    remaining = float(deadline) - time.time()
    if remaining <= 0:
        raise TimeoutError("sampling deadline reached")
    return remaining if limit is None else min(remaining, limit)


def compose(*args, check=True, capture=False, env=None, stdin=None, log_file=None):
    ensure_rcon_password()
    command = ["docker", "compose", *args]
    # Failure diagnostics must still find stopped containers after the sampling deadline.
    diagnostic = len(args) == 4 and args[:3] == ("ps", "--all", "-q") and args[3] in SERVERS
    diagnostic |= len(args) == 3 and args[:2] == ("logs", "--no-color") and args[2] in SERVERS
    timeout = 15 if diagnostic else remaining_time(env, cleanup="down" in args)
    result = subprocess.run(command, cwd=HARNESS, env=env, check=False, text=not capture,
                            stdout=subprocess.PIPE if capture else log_file or subprocess.DEVNULL,
                            stderr=subprocess.STDOUT if log_file is not None else subprocess.PIPE,
                            input=stdin, timeout=timeout)
    if check and result.returncode != 0:
        error = result.stderr or f"exit {result.returncode}"
        if isinstance(error, bytes):
            error = error.decode(errors="replace")
        raise RuntimeError(f"docker compose {' '.join(args)} failed: {error.strip()[-800:]}")
    return result


def project_name(env) -> str:
    out = compose("config", "--format", "json", capture=True, env=env).stdout
    return json.loads(out)["name"]


class ServerResetError(RuntimeError):
    pass


def reset_server(server: str, env) -> None:
    compose("rm", "-sfv", server, env=env)
    if server == "java-ref":
        volume = f"{project_name(env)}_java-data"
        removed = subprocess.run(["docker", "volume", "rm", "-f", volume], env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=remaining_time(env))
        if removed.returncode:
            detail = removed.stderr.decode(errors="replace").strip()[-800:]
            raise RuntimeError(f"Cannot reset {volume} (exit {removed.returncode}): {detail}")


def fresh_server(server: str, env) -> None:
    try:
        reset_server(server, env)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        raise ServerResetError(f"server reset failed: {error}") from error
    compose("up", "-d", "--wait", server, env=env)


def output_folder_problem(out: str) -> str | None:
    """A run writes into a new or empty folder only, so that no result of an earlier run can stay."""
    # x570-run can replace open trace files with old copies during a cache sync.
    cache = (Path.home() / ".cache/coagulate").resolve()
    target = Path(out).resolve()
    if target.is_relative_to(cache) and not target.is_relative_to(cache / "scratch"):
        return f"cache sync can overwrite live traces in {out}; use a new folder under {cache / 'scratch'}"
    if os.path.exists(out) and (not os.path.isdir(out) or os.listdir(out)):
        return f"the output folder {out} is not empty; use a new folder"
    return None


def lane_failed(folder: str, label: str, server: str, error: str) -> None:
    """Write the result of a lane that could not run."""
    lane = os.path.join(folder, label)
    os.makedirs(lane, exist_ok=True)
    with open(os.path.join(lane, "result.json"), "w") as handle:
        json.dump({"scenario": os.path.basename(folder), "server": server, "error": error[-2000:], "steps": [],
                   "bots": {}}, handle, indent=1)


def save_server_log(lane, server, env):
    try:
        lane.mkdir(exist_ok=True)
        with (lane / "server.log").open("xb") as handle:
            compose("logs", "--no-color", server, env=env, log_file=handle)
            if handle.tell() == 0:
                raise RuntimeError(f"empty server log for {server}")
        if not compose_log.has_output(lane / "server.log", server):
            raise RuntimeError(f"no output from {server} in Compose log")
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(f"  server log incomplete for {lane}: {error}", file=sys.stderr)
        try:
            (lane / "server-log-error.txt").write_text(f"{error}\n")
        except OSError as failure:
            print(f"  cannot write log diagnostic: {failure}", file=sys.stderr)


def stable_world_archive(server: str, env, attempts: int = COPY_ATTEMPTS, wait: float = COPY_WAIT):
    """A tar of the world folder that two reads in a row give byte for byte, or (None, error). The server
    can still write after the save step (for example a player's data and unloaded chunks after a
    disconnect), so a single tar can fail ('file changed as we read it') or catch a half-written state."""
    source = WORLD_DIR[server]
    command = ("exec", "-T", server, "tar", "-C", os.path.dirname(source), "-cf", "-",
               os.path.basename(source))
    previous, error = None, "no copy"
    for _ in range(attempts):
        result = compose(*command, check=False, capture=True, env=env)
        if result.returncode != 0:
            previous, error = None, result.stderr.decode(errors="replace").strip()[-300:]
        elif previous is not None and result.stdout == previous:
            return result.stdout, None
        else:
            previous, error = result.stdout, "the world folder kept changing"
        time.sleep(wait)
    return None, f"no stable copy after {attempts} reads: {error}"


def copy_world(server: str, target: str, env) -> str | None:
    """Copies the world folder out of the server container (works for volumes and tmpfs), once it no
    longer changes. Any failure is returned and fails the lane's world comparison."""
    source = WORLD_DIR[server]
    data, error = stable_world_archive(server, env)
    if error:
        return error
    os.makedirs(target, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(target, filter="data")
    inner = os.path.join(target, os.path.basename(source))
    for name in os.listdir(inner):
        shutil.move(os.path.join(inner, name), os.path.join(target, name))
    os.rmdir(inner)
    return None


def trace_port(path, server, start, finish):
    with open(path, "rb") as stream:
        header = read_json(stream.readline())
    expected = {"type": "header", "server": server, "protocol": 779, "version": "26.4.1", "format": 1}
    if (not isinstance(header, dict) or not same_input({k: header.get(k) for k in expected}, expected)
            or not isinstance(header.get("peer"), str) or not isinstance(header.get("started"), str)):
        return None
    begun = datetime.datetime.fromisoformat(header["started"])
    if begun.tzinfo is None or not start <= begun.timestamp() <= finish:
        return None
    return header["peer"].rpartition(":")[2]


def collect_traces(out: str, server: str, result: dict, label: str, started: float) -> None:
    """Match one complete trace per bot in the runner's time window. Quarantine all other files."""
    from harness.suite.trace import complete_trace

    folder = os.path.join(out, "proxy-traces", server)
    ports = defaultdict(list)
    for name, bot in result.get("bots", {}).items():
        if bot.get("local_port"):
            ports[str(bot["local_port"])].append(name)
    target = Path(out) / result["scenario"] / label / "traces"
    target.mkdir(parents=True, exist_ok=True)
    start = max(started, result["started"]) if ports else started
    finish = result["finished"] if ports else started
    remaining = remaining_time(None)
    deadline = time.monotonic() + (TRACE_WAIT if remaining is None else min(remaining, TRACE_WAIT))
    while ports:
        matches = defaultdict(list)
        for path in glob.glob(os.path.join(folder, "*.jsonl")):
            try:
                port = trace_port(path, server, start, finish)
            except (FileNotFoundError, ValueError, OverflowError):
                continue
            if port in ports:
                matches[port].append(Path(path))
        for port, names in list(ports.items()):
            paths = matches[port]
            if len(names) > 1 or len(paths) > 1:
                print(f"  ambiguous trace for {names} on {server} port {port}", file=sys.stderr)
                del ports[port]
                continue
            if not paths:
                continue
            path, = paths
            try:
                # A proxy can still be writing the end record after the client disconnects.
                with path.open("rb") as stream:
                    stream.seek(max(0, path.stat().st_size - 4096))
                    tail = stream.readlines()
                if not tail or read_json(tail[-1]).get("type") != "end":
                    continue
                if complete_trace(path):
                    shutil.move(path, target / f"{names[0]}.jsonl")
                else:
                    print(f"  invalid trace for {names[0]} on {server}", file=sys.stderr)
                del ports[port]
            except (FileNotFoundError, ValueError, AttributeError):
                continue
        if not ports or time.monotonic() >= deadline:
            break
        time.sleep(0.2)
    for names in ports.values():
        print(f"  warning: no trace for {names[0]} on {server}", file=sys.stderr)
    unmatched = os.path.join(out, "proxy-traces", "unmatched")
    for path in glob.glob(os.path.join(folder, "*.jsonl")):
        os.makedirs(unmatched, exist_ok=True)
        try:
            shutil.move(path, os.path.join(unmatched, f"{label}-{os.path.basename(path)}"))
        except FileNotFoundError:
            pass


def run(args) -> int:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = os.path.abspath(args.out or os.path.join(plan.runs_folder(), stamp))
    problem = output_folder_problem(out)
    if problem:
        print(f"orchestrate: {problem}", file=sys.stderr)
        return 2
    env = dict(os.environ, COAGULATE_DIFF_OUT=out, HOST_UID=str(os.getuid()), HOST_GID=str(os.getgid()))
    lock = lock_project(project_name(env))
    if lock is None:
        return 3
    try:
        return run_locked(args, out, env)
    finally:
        lock.close()


def run_lane(folder, label, server, env, save, current_services, services_lock):
    print(f"-- {folder.name} on {server}" + (f" (as {label})" if label != server else ""), flush=True)
    with services_lock:
        current_services.discard(server)
    reset_failed = False
    try:
        try:
            fresh_server(server, env)
        except ServerResetError as error:
            # A failed reset can leave the previous container in place.
            reset_failed = True
            if not isinstance(error.__cause__, RuntimeError):
                raise error.__cause__
            lane_failed(folder, label, server, str(error))
            print(f"  {server} reset failed", file=sys.stderr)
            return
        except RuntimeError as error:
            lane_failed(folder, label, server, f"server did not start: {error}")
            print(f"  {server} did not start", file=sys.stderr)
            return
        run_client(folder, label, server, env, save)
    finally:
        if not reset_failed:
            with services_lock:
                current_services.add(server)
            save_server_log(folder / label, server, env)


def run_client(folder, label, server, env, save):
    from harness.diff.compare_runs import read_result

    lane = folder / label
    lane_started = time.time()
    # Compose gives each one-off runner a unique suffix, including concurrent runs of the same service.
    completed = compose("--profile", "diff", "run", "--rm", "-T", "diff-runner",
                        "--scenario", f"/out/{folder.name}/scenario.json", "--server", server,
                        "--via", f"diff-proxy-{server}", "--out", f"/out/{folder.name}/{label}",
                        check=False, capture=True, env=env)
    result_path = lane / "result.json"
    if completed.returncode != 0 or not result_path.is_file():
        error = completed.stderr.decode(errors="replace")[-2000:]
        print(f"  runner failed: {error[-600:]}", file=sys.stderr)
        lane_failed(folder, label, server, f"runner failed (exit {completed.returncode}): {error}")
        return
    try:
        result = read_result(result_path, folder.name, server)
    except (OSError, ValueError, RecursionError) as error:
        print(f"  invalid result on {label}: {error}", file=sys.stderr)
    else:
        collect_traces(str(folder.parent), server, result, label, lane_started)
    if save:
        error = copy_world(server, str(lane / "world"), env)
        if error:
            # No world folder: compare_runs reports the saved world as missing (a run failure).
            shutil.rmtree(lane / "world", ignore_errors=True)
            (lane / "world-copy-error.txt").write_text(error + "\n")
            print(f"  world copy failed on {server}: {error}", file=sys.stderr)


_profile_lock = Lock()
_cycle_profiles = {}


def rendered_profile(profile, cycle_root):
    if cycle_root is None:
        return render.render(profile)
    # Another worker can have this file mounted. Never truncate it during a cycle.
    with _profile_lock:
        key = cycle_root, profile
        if key not in _cycle_profiles:
            _cycle_profiles[key] = render.render(profile)
        return _cycle_profiles[key]


def run_locked(args, out: str, env: dict) -> int:
    from harness.diff.compare_runs import validate_definition

    current_services = getattr(args, "current_services", set())
    services_lock = Lock()
    scenarios = []
    for item in args.scenarios or [os.path.join(HARNESS, "scenarios")]:
        scenarios += sorted(glob.glob(os.path.join(item, "*.json"))) if os.path.isdir(item) else [item]
    scenarios = [s for s in scenarios if not os.path.basename(s).startswith("_")]
    if not scenarios:
        print("orchestrate: no scenarios selected", file=sys.stderr)
        return 2
    servers = args.servers.split(",")
    if len(servers) != len(set(servers)) or not set(servers).issubset(SERVERS):
        print(f"orchestrate: invalid or repeated server in {args.servers!r}", file=sys.stderr)
        return 2
    definitions = {}
    for path in scenarios:
        try:
            raw = Path(path).read_bytes()
            definition = read_json(raw.decode("utf-8"))
            name = definition.get("name", Path(path).stem) if isinstance(definition, dict) else None
            if (not isinstance(name, str) or not name or name != os.path.basename(name)
                    or name in (".", "..", "proxy-traces", "unmatched-traces", "report.json")
                    or "\x00" in name or name in definitions):
                raise ValueError(f"invalid or repeated scenario name: {name!r}")
            definitions[name] = raw, validate_definition(definition, name)
        except (OSError, ValueError, RecursionError) as error:
            print(f"orchestrate: {path}: {error}", file=sys.stderr)
            return 2
    os.makedirs(out, exist_ok=True)
    for name, (raw, _) in definitions.items():
        folder = Path(out) / name
        folder.mkdir()
        (folder / "scenario.json").write_bytes(raw)
    # --self runs vanilla twice (as java-ref and as coagulate), to show that the harness finds no
    # difference between two vanilla runs.
    lanes = [("java-ref", "java-ref"), ("coagulate", "java-ref")] if args.self else [(s, s) for s in servers]
    parallel = not args.self and set(servers) == set(SERVERS) and env.get("COAGULATE_PARALLEL_LANES") == "1"
    services = {f"diff-proxy-{server}" for _, server in lanes}
    if parallel and any(case.get("reference_runs", 1) == 1 for _, case in definitions.values()):
        # Both server services depend on the same healthy session service.
        services.add("mocksession")
    compose("--profile", "diff", "up", "-d", "--force-recreate", "--wait", *sorted(services), env=env)
    profiles: dict = {}
    for name, (_, definition) in definitions.items():
        # Each scenario names its lab profile (harness/config/<profile>.properties); both servers get the
        # same rendered server.properties.
        profile = args.lab_profile or definition.get("profile", "default")
        if profile not in profiles:
            profiles[profile] = rendered_profile(profile, getattr(args, "cycle_root", None))
        env["COAGULATE_LAB_CONFIG"] = profiles[profile]
        folder = Path(out) / name
        scenario_lanes = list(lanes)
        # More vanilla runs give the vanilla_unstable mask (canon.RULES): java-ref-2, java-ref-3, ...
        for extra in range(2, definition.get("reference_runs", 1) + 1):
            scenario_lanes.insert(extra - 1, (f"java-ref-{extra}", "java-ref"))
        save = any("save" in step for step in definition["steps"])
        if parallel and len(scenario_lanes) == 2:
            # The executor joins both workers before cleanup, even if a lane raises.
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(run_lane, folder, label, server, env.copy(), save, current_services, services_lock)
                           for label, server in scenario_lanes]
                for future in as_completed(futures):
                    future.result()
        else:
            for label, server in scenario_lanes:
                run_lane(folder, label, server, env, save, current_services, services_lock)
    unmatched = os.path.join(out, "proxy-traces", "unmatched")
    if os.path.isdir(unmatched):
        shutil.move(unmatched, os.path.join(out, "unmatched-traces"))
    shutil.rmtree(os.path.join(out, "proxy-traces"), ignore_errors=True)
    latest = os.path.join(os.path.dirname(out), "latest")
    if os.path.dirname(out) == plan.runs_folder() and not args.self:
        if os.path.islink(latest) or os.path.exists(latest):
            os.remove(latest)
        os.symlink(os.path.basename(out), latest)
    compare = [sys.executable, "-m", "harness.diff.compare_runs", out]
    if args.verbose:
        compare.append("--verbose")
    if args.self:
        compare += ["--self", "--known", os.devnull]
    return subprocess.run(compare, cwd=os.path.dirname(HARNESS), timeout=remaining_time(env)).returncode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scenarios", nargs="*", help="scenario files or folders (default: harness/scenarios)")
    parser.add_argument("--servers", default=",".join(SERVERS))
    parser.add_argument("--out", help="run folder (default: harness.diff.plan.runs_folder()/<UTC time>)")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--lab-profile", help="use this lab profile for every scenario (default: the scenario's own)")
    parser.add_argument("--self", action="store_true", help="run vanilla in both lanes (harness self-check)")
    sys.exit(run(parser.parse_args()))


if __name__ == "__main__":
    main()
