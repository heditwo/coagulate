#!/usr/bin/env python3
"""Runs differential scenarios in the lab: for each scenario and each server, a fresh world, the
scenario runner (through a recording proxy), the traces and the saved world. Then compare_runs.py.
Runs on the host; uses docker compose in harness/. Standard library only.
"""

import argparse
import datetime
import glob
import json
import os
import shutil
import subprocess
import sys
import tarfile
import io
import time

from harness.config import render

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.dirname(HERE)
SERVERS = ("java-ref", "coagulate")
WORLD_DIR = {"java-ref": "/data/world", "coagulate": os.environ.get("COAGULATE_WORLD_DIR", "/data/world")}


def compose(*args, check=True, capture=False, env=None, stdin=None):
    command = ["docker", "compose", *args]
    result = subprocess.run(command, cwd=HARNESS, env=env, check=False, text=not capture,
                            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                            stderr=subprocess.PIPE, input=stdin)
    if check and result.returncode != 0:
        error = result.stderr if isinstance(result.stderr, str) else result.stderr.decode(errors="replace")
        raise RuntimeError(f"docker compose {' '.join(args)} failed: {error.strip()[-800:]}")
    return result


def project_name(env) -> str:
    out = compose("config", "--format", "json", capture=True, env=env).stdout
    return json.loads(out)["name"]


def fresh_server(server: str, env) -> None:
    compose("rm", "-sfv", server, env=env)
    if server == "java-ref":
        subprocess.run(["docker", "volume", "rm", "-f", f"{project_name(env)}_java-data"], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    compose("up", "-d", "--wait", server, env=env)


def copy_world(server: str, target: str, env) -> str | None:
    """Copies the world folder out of the server container (works for volumes and tmpfs)."""
    source = WORLD_DIR[server]
    result = compose("exec", "-T", server, "tar", "-C", os.path.dirname(source), "-cf", "-",
                     os.path.basename(source), check=False, capture=True, env=env)
    if result.returncode != 0:
        return result.stderr.decode(errors="replace").strip()[-300:]
    os.makedirs(target, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        archive.extractall(target, filter="data")
    inner = os.path.join(target, os.path.basename(source))
    for name in os.listdir(inner):
        shutil.move(os.path.join(inner, name), os.path.join(target, name))
    os.rmdir(inner)
    return None


def collect_traces(out: str, server: str, result: dict, label: str) -> None:
    """Moves the proxy traces of this run to <server>/traces/<player>.jsonl, matched by client port."""
    folder = os.path.join(out, "proxy-traces", server)
    ports = {str(bot["local_port"]): name for name, bot in result.get("bots", {}).items() if bot.get("local_port")}
    target = os.path.join(out, result["scenario"], label, "traces")
    os.makedirs(target, exist_ok=True)
    # The proxy writes the end line when both sides have closed; on a loaded machine that can take a while.
    deadline = time.time() + 60
    while ports and time.time() < deadline:
        for path in glob.glob(os.path.join(folder, "*.jsonl")):
            with open(path) as handle:
                lines = handle.readlines()
            if not lines:
                continue
            header = json.loads(lines[0])
            port = header.get("peer", "").rsplit(":", 1)[-1]
            if port in ports and lines[-1].startswith('{"type":"end"'):
                shutil.move(path, os.path.join(target, f"{ports.pop(port)}.jsonl"))
        if ports:
            time.sleep(0.2)
    for name in ports.values():
        print(f"  warning: no trace for {name} on {server}", file=sys.stderr)


def run(args) -> int:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = os.path.abspath(args.out or os.path.join(os.path.expanduser("~/.cache/coagulate/diff"), stamp))
    os.makedirs(out, exist_ok=True)
    env = dict(os.environ, COAGULATE_DIFF_OUT=out, HOST_UID=str(os.getuid()), HOST_GID=str(os.getgid()))
    scenarios = []
    for item in args.scenarios or [os.path.join(HARNESS, "scenarios")]:
        scenarios += sorted(glob.glob(os.path.join(item, "*.json"))) if os.path.isdir(item) else [item]
    scenarios = [s for s in scenarios if not os.path.basename(s).startswith("_")]
    servers = args.servers.split(",")
    # --self runs vanilla twice (as java-ref and as coagulate), to show that the harness finds no
    # difference between two vanilla runs.
    lanes = [("java-ref", "java-ref"), ("coagulate", "java-ref")] if args.self else [(s, s) for s in servers]
    compose("--profile", "diff", "up", "-d", "--force-recreate", "--wait",
            *sorted({f"diff-proxy-{server}" for _, server in lanes}), env=env)
    profiles: dict = {}
    for path in scenarios:
        with open(path) as handle:
            definition = json.load(handle)
        name = definition.get("name") or os.path.splitext(os.path.basename(path))[0]
        # Each scenario names its lab profile (harness/config/<profile>.properties); both servers get the
        # same rendered server.properties.
        profile = args.lab_profile or definition.get("profile", "default")
        if profile not in profiles:
            profiles[profile] = render.render(profile)
        env["COAGULATE_LAB_CONFIG"] = profiles[profile]
        folder = os.path.join(out, name)
        os.makedirs(folder, exist_ok=True)
        shutil.copy(path, os.path.join(folder, "scenario.json"))
        scenario_lanes = list(lanes)
        if definition.get("reference_runs", 1) >= 2:
            # A second vanilla run gives the vanilla_unstable mask (canon.RULES).
            scenario_lanes.insert(1, ("java-ref-2", "java-ref"))
        for label, server in scenario_lanes:
            print(f"-- {name} on {server}" + (f" (as {label})" if label != server else ""), flush=True)
            fresh_server(server, env)
            relative = os.path.relpath(path, os.path.join(HARNESS, "scenarios"))
            completed = compose("--profile", "diff", "run", "--rm", "-T", "diff-runner",
                                "--scenario", f"/scenarios/{relative}", "--server", server,
                                "--via", f"diff-proxy-{server}", "--out", f"/out/{name}/{label}",
                                check=False, capture=True, env=env)
            result_path = os.path.join(folder, label, "result.json")
            if completed.returncode != 0 or not os.path.isfile(result_path):
                print(f"  runner failed: {completed.stderr.decode(errors='replace')[-600:]}", file=sys.stderr)
                continue
            with open(result_path) as handle:
                result = json.load(handle)
            collect_traces(out, server, result, label)
            if any("save" in step for step in definition["steps"]):
                error = copy_world(server, os.path.join(folder, label, "world"), env)
                if error:
                    print(f"  world copy failed on {server}: {error}", file=sys.stderr)
    shutil.rmtree(os.path.join(out, "proxy-traces"), ignore_errors=True)
    latest = os.path.join(os.path.dirname(out), "latest")
    if os.path.dirname(out) == os.path.expanduser("~/.cache/coagulate/diff") and not args.self:
        if os.path.islink(latest) or os.path.exists(latest):
            os.remove(latest)
        os.symlink(os.path.basename(out), latest)
    compare = [sys.executable, "-m", "harness.diff.compare_runs", out]
    if args.verbose:
        compare.append("--verbose")
    if args.self:
        compare += ["--known", os.devnull]
    return subprocess.run(compare, cwd=os.path.dirname(HARNESS)).returncode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scenarios", nargs="*", help="scenario files or folders (default: harness/scenarios)")
    parser.add_argument("--servers", default=",".join(SERVERS))
    parser.add_argument("--out", help="run folder (default: ~/.cache/coagulate/diff/<UTC time>)")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--lab-profile", help="use this lab profile for every scenario (default: the scenario's own)")
    parser.add_argument("--self", action="store_true", help="run vanilla in both lanes (harness self-check)")
    sys.exit(run(parser.parse_args()))


if __name__ == "__main__":
    main()
