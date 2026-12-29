#!/usr/bin/env python3
"""Runs block behaviour scenarios on a private vanilla 26.4.1 server and saves what it saw.

Standard library only. The server runs in its own compose project (default coagulate-blocks), from
harness/compose.yaml (service java-ref, the lab flat world). The game is frozen with /tick freeze;
each scenario runs its commands and steps the game tick by tick. An observation saves the world
(save-all flush) and copies the region files of the scenario's chunks to
~/.cache/coagulate/blocks-traces/<UTC time of the run>/<scenario>/<index>/ (Mojang-derived output:
never in Git). Each run has its own folder: other jobs that sync ~/.cache/coagulate to the x570 at
the same time can then not replace new traces with old copies.

Scenario file format (tools/oracles/blocks/scenarios/*.txt), one item per line:
  # comment
  /command            an RCON command (positions relative to nothing: write absolute coordinates)
  tick N              run N game ticks with /tick step
  observe             save and copy the region files
The scenarios run in name order (also when files are given); <run>/plan.txt lists their names.
  restart             stop the server (it saves), start it again, wait for the scenario area, and
                      freeze the game again; the chunks then load from the saved files
The pkg/blocks golden tests replay the same file and compare every observation.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
HARNESS = os.path.join(REPO, "harness")
CACHE = os.environ.get("COAGULATE_CACHE", os.path.expanduser("~/.cache/coagulate"))

sys.path.insert(0, REPO)
from harness.project_lock import lock_project as shared_lock_project  # noqa: E402


def sh(args, check=True, env=None):
    return subprocess.run(args, check=check, capture_output=True, text=True, env=env)


class Lab:
    def __init__(self, project):
        self.project = project
        self.container = f"{project}-java-ref-1"
        # The default lab config, except that the server never pauses: the scenarios run with no
        # player for longer than pause-when-empty-seconds, and a paused server ignores /tick step.
        default = subprocess.run([sys.executable, "-m", "harness.config.render", "default"], cwd=REPO,
                                 capture_output=True, text=True, check=True).stdout.strip()
        config = os.path.join(REPO, "harness", ".lab", "blocks")
        os.makedirs(config, exist_ok=True)
        with open(os.path.join(default, "server.properties")) as f:
            props = [l for l in f.read().splitlines() if not l.startswith("pause-when-empty-seconds=")]
        with open(os.path.join(config, "server.properties"), "w") as f:
            f.write("\n".join(props + ["pause-when-empty-seconds=0"]) + "\n")
        self.env = dict(os.environ, COAGULATE_JAR_DIR=os.path.join(CACHE, "jars", "26.4.1"), COAGULATE_LAB_CONFIG=config)

    def compose(self, *args):
        return sh(["docker", "compose", "-p", self.project, *args], env=self.env)

    def up(self):
        os.chdir(HARNESS)
        self.compose("up", "-d", "--wait", "java-ref")

    def down(self):
        os.chdir(HARNESS)
        self.compose("down", "-v")

    def rcon(self, command):
        # The server's RCON password is the lab secret; pass it to rcon-cli explicitly.
        script = 'rcon-cli --password "$(cat /run/secrets/rcon_password)" "$0"'
        out = sh(["docker", "exec", self.container, "sh", "-c", script, command]).stdout.strip()
        return out

    def wait_for_area(self):
        # Keep the scenario area loaded, and wait until it is, before freezing the game.
        self.rcon("forceload add -16 -16 47 47")
        deadline = time.time() + 120
        while not all("passed" in self.rcon(f"execute if loaded {x} 200 {z}") for x in (-16, 0, 16, 32, 47) for z in (-16, 0, 16, 32, 47)):
            if time.time() > deadline:
                raise SystemExit("scenario area did not load")
            time.sleep(0.5)
        self.rcon("tick freeze")

    def restart(self):
        os.chdir(HARNESS)
        self.compose("stop", "-t", "300", "java-ref")
        self.compose("up", "-d", "--wait", "java-ref")
        deadline = time.time() + 300
        while True:
            try:
                self.rcon("time query gametime")
                break
            except subprocess.CalledProcessError:
                if time.time() > deadline:
                    raise SystemExit("the server did not answer after the restart")
                time.sleep(1)
        self.wait_for_area()

    def game_time(self):
        out = self.rcon("time query gametime")
        return int("".join(c for c in out if c.isdigit()) or "0")

    def copy_region(self, dest, folder="region"):
        os.makedirs(dest, exist_ok=True)
        src = f"{self.container}:/data/world/dimensions/minecraft/overworld/{folder}/."
        tmp = dest + ".tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        sh(["docker", "cp", src, tmp])
        for name in os.listdir(tmp):
            shutil.move(os.path.join(tmp, name), os.path.join(dest, name))
        shutil.rmtree(tmp, ignore_errors=True)


# Projects that belong to other jobs: a run must never start, reuse or remove them.
RESERVED_PROJECTS = {"coagulate-lab"}


def lock_project(project, lock_dir=None):
    """The machine-local Compose project lock that every lab runner shares (harness.project_lock),
    for the whole run (from the check to the cleanup). A second run with the same project, from this
    runner or another one, stops here instead of sharing the server."""
    handle = shared_lock_project(project, lock_dir)
    if handle is None:
        raise SystemExit(f"another lab run uses the compose project {project}; wait for it or choose another --project")
    return handle


def check_project(project):
    """Refuses a reserved project and a project that has containers or volumes already (a server
    left by --keep, or another job): the run removes its volumes at the end and its scenarios
    remove entities, so it must own a fresh project."""
    if project in RESERVED_PROJECTS:
        raise SystemExit(f"the compose project {project} is reserved for another job; choose another --project")
    containers = sh(["docker", "ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={project}"]).stdout.strip()
    volumes = sh(["docker", "volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={project}"]).stdout.strip()
    if containers or volumes:
        raise SystemExit(f"the compose project {project} is in use (containers or volumes exist); "
                         f"stop it with: docker compose -p {project} down -v, or choose another --project")


def run_scenario(lab, path, out_root):
    name = os.path.splitext(os.path.basename(path))[0]
    out = os.path.join(out_root, name)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    log = []
    index = 0
    with open(path) as f:
        lines = [line.strip() for line in f]
    for line in lines:
        if not line or line.startswith("#"):
            continue
        if line.startswith("/"):
            log.append(f"{line} => {lab.rcon(line[1:])}")
        elif line.startswith("tick "):
            for _ in range(int(line.split()[1])):
                before = lab.game_time()
                answer = lab.rcon("tick step 1")
                # /tick step only asks for a tick; wait until the server has run it. A request
                # can get lost under load, so ask again after a pause.
                deadline = time.time() + 60
                retry = time.time() + 5
                while lab.game_time() <= before:
                    if time.time() > deadline:
                        logs = sh(["docker", "logs", "--tail", "30", lab.container], check=False)
                        raise SystemExit(f"tick step did not run (game time {lab.game_time()}, before {before}, answer {answer!r}): {logs.stdout}{logs.stderr}")
                    if time.time() > retry:
                        answer = lab.rcon("tick step 1")
                        retry = time.time() + 5
                    time.sleep(0.02)
                if lab.game_time() != before + 1:
                    raise SystemExit(f"tick step ran more than one tick (from {before} to {lab.game_time()})")
            log.append(line)
        elif line == "restart":
            lab.restart()
            log.append(line)
        elif line == "observe":
            log.append(f"save => {lab.rcon('save-all flush')}")
            lab.copy_region(os.path.join(out, str(index)))
            index += 1
        else:
            raise SystemExit(f"{path}: bad line: {line}")
    with open(os.path.join(out, "log.txt"), "w") as f:
        f.write("\n".join(log) + "\n")
    print(f"{name}: {index} observations")


def plan(files):
    """The scenario files in run order and their names.

    The scenarios share one world, and the golden replay runs them in name order, so a run always
    uses name order; plan.txt records the names so that the replay can check them.
    """
    pairs = sorted((os.path.splitext(os.path.basename(f))[0], os.path.abspath(f)) for f in files)
    names = [name for name, _ in pairs]
    if len(set(names)) != len(names):
        raise SystemExit(f"scenario names must be unique: {names}")
    return [path for _, path in pairs], names


def start_run(out, names):
    """A new run folder named by the UTC time, with plan.txt. An existing folder is refused: a
    second run in the same second must not mix its logs into another run under one plan."""
    run_dir = os.path.join(out, time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    os.makedirs(out, exist_ok=True)
    try:
        os.mkdir(run_dir)
    except FileExistsError:
        raise SystemExit(f"run folder {run_dir} exists already: start the run again")
    with open(os.path.join(run_dir, "plan.txt"), "w") as f:
        f.write("\n".join(names) + "\n")
    return run_dir


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("scenarios", nargs="*", help="scenario files (default: all)")
    p.add_argument("--project", default="coagulate-blocks")
    p.add_argument("--out", default=os.path.join(CACHE, "blocks-traces"))
    p.add_argument("--keep", action="store_true", help="leave the server running")
    args = p.parse_args()
    files = args.scenarios or sorted(
        os.path.join(os.path.dirname(__file__), "scenarios", n)
        for n in os.listdir(os.path.join(os.path.dirname(__file__), "scenarios"))
        if n.endswith(".txt")
    )
    files, names = plan(files)
    project_lock = lock_project(args.project)
    # The lock is closed explicitly, also when a step or the cleanup raises: a kept traceback holds
    # the file object, so the kernel would not release it before the process ends.
    try:
        check_project(args.project)
        run_dir = start_run(args.out, names)
        lab = Lab(args.project)
        try:
            lab.up()
            lab.wait_for_area()
            # Random ticks use the level random, which no replay can follow.
            lab.rcon("gamerule random_tick_speed 0")
            for f in files:
                run_scenario(lab, os.path.abspath(f), run_dir)
        finally:
            if not args.keep:
                lab.down()
    finally:
        project_lock.close()


if __name__ == "__main__":
    sys.exit(main())
