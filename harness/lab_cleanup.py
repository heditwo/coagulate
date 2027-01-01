#!/usr/bin/env python3
"""Stop the lab containers of a Compose project that nobody used for an hour.

Runs on the x570 (a user timer calls it). A project is in use while a process holds its project lock,
while a one-off runner container of it runs, or when one of its containers started less than IDLE
seconds ago (every scenario starts fresh servers). The parity cycle and smoke projects are never
touched. Stopped containers keep their volumes, so a lead can start the lab again.
"""

import argparse
from datetime import datetime, timezone
import json
import subprocess

from harness.project_lock import lock_project

IDLE = 3600
KEEP_PREFIXES = ("coagulate-harness-cycle", "coagulate-harness-smoke")


def docker(*args):
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True, timeout=60).stdout


def started(text):
    # Docker prints nanoseconds; Python parses microseconds.
    head, _, rest = text.partition(".")
    fraction = "".join(c for c in rest if c.isdigit())[:6]
    return datetime.fromisoformat(f"{head}.{fraction or '0'}+00:00")


def idle_containers(project, now):
    ids = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={project}").split()
    if not ids:
        return []
    containers = json.loads(docker("inspect", *ids))
    if any(c["Config"]["Labels"].get("com.docker.compose.oneoff") == "True" for c in containers):
        return []
    newest = max(started(c["State"]["StartedAt"]) for c in containers)
    return ids if (now - newest).total_seconds() >= IDLE else []


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    for row in json.loads(docker("compose", "ls", "--format", "json")):
        project = row["Name"]
        if not project.startswith("coagulate") or project.startswith(KEEP_PREFIXES):
            continue
        # Holding the project lock through the check and the stop keeps a runner from starting meanwhile.
        lock = lock_project(project)
        if lock is None:
            continue
        with lock:
            ids = idle_containers(project, datetime.now(timezone.utc))
            if ids:
                print(f"{'would stop' if args.dry_run else 'stopping'} {project}: {len(ids)} containers", flush=True)
                if not args.dry_run:
                    docker("stop", "--time", "10", *ids)


if __name__ == "__main__":
    main()
