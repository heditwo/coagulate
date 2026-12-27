#!/usr/bin/env python3
"""Runs /locate on a private vanilla server and writes what it answers.

Usage: locate_oracle.py SEED OUTPUT QUERY...

SEED is a signed 64-bit integer. Each QUERY is "biome|structure X Y Z TARGET", for example
"biome 0 64 0 minecraft:plains" or "structure 100 70 -200 #minecraft:village". The server is the
official jar from ~/.cache/coagulate/jars/26.4.1/server.jar with default server.properties, the
given seed and online-mode=false, in a new temporary folder under
~/.cache/coagulate/scratch/worldgen-locate/ that is removed afterwards. Run it on the x570 only
(one JVM with -Xmx1G). Output: one line per query, "KIND X Y Z TARGET found FOUND_ID FX FY FZ" or
"KIND X Y Z TARGET none". FY is "~" for structures, as the command prints it.
"""
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

SCRATCH = Path.home() / ".cache/coagulate/scratch/worldgen-locate"
JAR = Path.home() / ".cache/coagulate/jars/26.4.1/server.jar"
TARGET_RE = re.compile(r"#?[a-z0-9_.-]+:[a-z0-9_./-]+")
FOUND_RE = r"The nearest (\S+)(?: \((\S+)\))? is at \[(-?\d+), (-?\d+|~), (-?\d+)\]"
NONE_RE = r"Could not find a (?:biome|structure) of type"


class OracleError(Exception):
    pass


def parse_seed(text):
    """The seed as a signed 64-bit integer; anything else is refused before any file work."""
    if not re.fullmatch(r"-?[0-9]{1,20}", text):
        raise ValueError("seed must be a signed 64-bit integer: %r" % text)
    value = int(text)
    if value < -(1 << 63) or value >= (1 << 63):
        raise ValueError("seed out of the signed 64-bit range: %r" % text)
    return value


def parse_query(text):
    parts = text.split()
    if len(parts) != 5 or parts[0] not in ("biome", "structure"):
        raise ValueError("query must be 'biome|structure X Y Z TARGET': %r" % text)
    kind, x, y, z, target = parts
    for c in (x, y, z):
        if not re.fullmatch(r"-?[0-9]{1,9}", c):
            raise ValueError("coordinate must be an integer: %r" % text)
    if not TARGET_RE.fullmatch(target):
        raise ValueError("target must be an id or #tag: %r" % text)
    return kind, int(x), int(y), int(z), target


class Server:
    def __init__(self, proc):
        self.proc = proc
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            self.lines.put(line.rstrip("\n"))

    def send(self, command):
        self.proc.stdin.write(command + "\n")
        self.proc.stdin.flush()

    def wait_for(self, pattern, timeout, clock=time.monotonic):
        end = clock() + timeout
        while clock() < end:
            try:
                line = self.lines.get(timeout=min(1.0, max(0.0, end - clock())))
            except queue.Empty:
                if self.proc.poll() is not None:
                    raise OracleError("server exited")
                continue
            m = re.search(pattern, line)
            if m:
                return m
        raise OracleError("timeout waiting for " + pattern)



def stop_process(proc, timeout=120):
    """Stops the JVM and reaps it, killing it when it does not stop in time."""
    if proc.poll() is None:
        try:
            proc.stdin.write("stop\n")
            proc.stdin.flush()
            proc.wait(timeout=timeout)
        except Exception:
            proc.kill()
    proc.wait()


def run(seed_text, output, query_texts, popen=subprocess.Popen, tempdir=tempfile.TemporaryDirectory,
        startup_timeout=600, query_timeout=900):
    seed = parse_seed(seed_text)
    queries = [parse_query(q) for q in query_texts]
    SCRATCH.mkdir(parents=True, exist_ok=True)
    results = []
    with tempdir(dir=SCRATCH, prefix="seed-") as work:
        work = Path(work)
        (work / "eula.txt").write_text("eula=true\n")
        (work / "server.properties").write_text(
            "level-seed=%d\nonline-mode=false\nserver-port=%d\nmanagement-server-enabled=false\n"
            % (seed, 25800 + seed % 100))
        proc = popen(["java", "-Xmx1G", "-Xms512M", "-jar", str(JAR), "nogui"], cwd=str(work),
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        # Everything after Popen is guarded, including building Server, so the JVM is always reaped
        # before the folder goes away.
        try:
            server = Server(proc)
            server.wait_for(r"Done \(", startup_timeout)
            for kind, x, y, z, target in queries:
                server.send("execute in minecraft:overworld positioned %d %d %d run locate %s %s" % (x, y, z, kind, target))
                m = server.wait_for(FOUND_RE + "|" + NONE_RE, query_timeout)
                if m.group(0).startswith("Could not"):
                    results.append("%s %d %d %d %s none" % (kind, x, y, z, target))
                else:
                    found_id = m.group(2) or m.group(1)
                    results.append("%s %d %d %d %s found %s %s %s %s" % (kind, x, y, z, target, found_id, m.group(3), m.group(4), m.group(5)))
                print(results[-1], flush=True)
        finally:
            stop_process(proc)
    with open(output, "w") as f:
        f.write("meta locate %d\n" % seed)
        for line in results:
            f.write(line + "\n")
    return results


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        run(argv[1], argv[2], argv[3:])
    except (ValueError, OracleError) as e:
        print("locate_oracle: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))