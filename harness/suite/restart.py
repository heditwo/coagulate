"""Restart each lane after the harness copies its saved world."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from harness.diff import orchestrate
from .records import read_json
from .saved import reload_plan


def started(server, env):
    container = orchestrate.compose("ps", "-q", server, env=env, capture=True).stdout.decode().strip()
    stamp = subprocess.check_output(["docker", "inspect", "--format", "{{.State.StartedAt}}", container],
                                    text=True).strip()
    return {"container": container, "started": stamp}


def restart_after(copy, path):
    scenario = read_json(path.read_text())
    probe = path.parent / "reload" / path.name
    probe.parent.mkdir(exist_ok=True)
    probe.write_text(json.dumps(reload_plan(scenario)))
    relative = os.path.relpath(probe, Path(orchestrate.HARNESS) / "scenarios")

    def run(server, target, env):
        error = copy(server, target, env)
        if error:
            return error
        lane = Path(target).parent
        before = started(server, env)
        orchestrate.compose("stop", server, env=env)
        orchestrate.compose("up", "-d", "--no-recreate", "--wait", server, env=env)
        after = started(server, env)
        (lane / "restart.json").write_text(json.dumps({"before": before, "after": after}))
        orchestrate.compose("--profile", "diff", "run", "--rm", "-T", "diff-runner",
                            "--scenario", f"/scenarios/{relative}", "--server", server,
                            "--via", f"diff-proxy-{server}", "--out",
                            f"/out/{scenario['name']}/{lane.name}/reload", env=env)
        return None

    return run


def persistent_data(directory):
    data = directory / "data"
    data.mkdir()
    override = directory / "restart.yaml"
    override.write_text(f"""services:
  coagulate:
    tmpfs: !reset []
    user: "{os.getuid()}:{os.getgid()}"
    volumes:
      - {json.dumps(str(data) + ":/data")}
""")
    return override


def with_cleanup(run):
    def clean(args, out, env):
        try:
            return run(args, out, env)
        finally:
            orchestrate.compose("rm", "-sfv", "coagulate", env=env)

    return clean


if __name__ == "__main__":
    path = Path(sys.argv[1])
    orchestrate.copy_world = restart_after(orchestrate.copy_world, path)
    if "--self" in sys.argv:
        orchestrate.main()
    else:
        with tempfile.TemporaryDirectory(dir=path.parent.parent) as work:
            os.environ["COMPOSE_FILE"] += ":" + str(persistent_data(Path(work)))
            orchestrate.run_locked = with_cleanup(orchestrate.run_locked)
            orchestrate.main()
