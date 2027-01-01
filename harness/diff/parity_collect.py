"""Retry archive and report transfers without restarting the lab."""

import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import time


def upload(run, remote, deadline):
    sources = [str(run / "source.tar")]
    # The lab host has no ledger. Send only the columns needed by resolve_classes.
    ledger = Path.home() / ".local/share/coagulate/ledger.sqlite"
    if ledger.is_file() and (run / "source.tar").is_file():
        snapshot = run / "classes.sqlite"
        with (closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as source,
              closing(sqlite3.connect(snapshot)) as target):
            target.execute("DROP TABLE IF EXISTS classes")
            target.execute("CREATE TABLE classes (name TEXT, owner TEXT, status TEXT)")
            target.executemany("INSERT INTO classes VALUES (?, ?, ?)", source.execute("SELECT name, owner, status FROM classes"))
            target.commit()
        sources.append(str(snapshot))
    command = ["rsync", "--mkpath", "--timeout=60", "-a", "--checksum",
               *sources, f"hedi@x570:{remote}/"]
    return transfer(command, min(deadline, time.time() + 300), "Archive")


def collect(run, remote, status, deadline):
    if status not in (0, 255):
        return status
    sources = [f"hedi@x570:{remote}/results/{name}.json" for name in ("latest", "sample")]
    command = ["rsync", "--timeout=60", "-a", "--checksum", *sources, str(run) + "/"]
    # The remote process can outlive SSH and finish writing the reports later.
    until = deadline + 2700
    if status == 0:
        until = min(until, time.time() + 300)
    return transfer(command, until, "Report", wait_for_reports=status == 255)


def transfer(command, until, label, *, wait_for_reports=False):
    code = 30
    while True:
        remaining = until - time.time()
        if remaining <= 0:
            return code
        try:
            code = subprocess.run(command, timeout=min(90, remaining)).returncode
        except subprocess.TimeoutExpired:
            code = 30
        if code not in (10, 12, 30, 35, 255) and not (wait_for_reports and code == 23):
            return code
        if time.time() + 60 >= until:
            return code
        print(f"{label} transfer failed ({code}); retry in 60 seconds", file=sys.stderr, flush=True)
        time.sleep(60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("remote")
    parser.add_argument("status", help="upload or the remote lab exit code")
    parser.add_argument("deadline", type=int)
    args = parser.parse_args()
    if args.status == "upload":
        sys.exit(upload(args.run, args.remote, args.deadline))
    sys.exit(collect(args.run, args.remote, int(args.status), args.deadline))
