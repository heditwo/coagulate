"""Collect a finished sample even if SSH disconnected during the lab run."""

import argparse
from pathlib import Path
import subprocess
import sys
import time


def collect(run, remote, status, deadline):
    if status not in (0, 255):
        return status
    sources = [f"hedi@x570:{remote}/results/{name}.json" for name in ("latest", "sample")]
    command = ["rsync", "--timeout=60", "-a", *sources, str(run) + "/"]
    # The remote process can outlive SSH. Only the collector may retry.
    until = deadline + 2700
    if status == 0:
        until = min(until, time.time() + 300)
    code = 30
    while True:
        remaining = until - time.time()
        if remaining <= 0:
            return code
        try:
            code = subprocess.run(command, timeout=min(90, remaining)).returncode
        except subprocess.TimeoutExpired:
            code = 30
        if code not in (10, 12, 30, 35, 255) and not (status == 255 and code == 23):
            return code
        if time.time() + 60 >= until:
            return code
        print(f"Report transfer failed ({code}); retry in 60 seconds", file=sys.stderr, flush=True)
        time.sleep(60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("remote")
    parser.add_argument("status", type=int)
    parser.add_argument("deadline", type=int)
    args = parser.parse_args()
    sys.exit(collect(args.run, args.remote, args.status, args.deadline))
