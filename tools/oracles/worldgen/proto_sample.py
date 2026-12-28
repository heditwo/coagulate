#!/usr/bin/env python3
"""Saved proto chunks of a new vanilla world, for the proto chunk and spawn area tests.

Usage:
  proto_sample.py capture SEED OUT_DIR [--jfr]
  proto_sample.py text REGION_DIR SEED OUTPUT

capture starts a private vanilla server (as locate_oracle.py does: the official jar, -Xmx1G,
default server.properties with the seed and online-mode=false) in a new temporary folder, waits
for "Done", runs "save-all flush", stops it and copies the overworld region files to
OUT_DIR/region. With --jfr the server runs with --jfrProfile, and OUT_DIR/steps.txt gets one line
per minecraft.ChunkGeneration event in start order: "START_NS DURATION_NS CX CZ STATUS THREAD".
Run it on the x570 only.

text writes the generation keys of the saved proto chunks (status before minecraft:full): a
"status CX CZ STATUS" line for each saved chunk and, for each proto chunk with heightmaps or
PostProcessing, "chunk CX CZ STATUS SECTIONS", "heightmap TYPE LONGS..." in saved order and
"post SECTION OFFSETS..." for each section that has offsets.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import locate_oracle
import region_nbt as nbt


def sample_text(region_dir, seed):
    out = ["meta proto-sample %d -64 384" % seed]
    names = sorted(p.name for p in Path(region_dir).glob("r.*.*.mca"))
    for name in names:
        rx, rz = map(int, name.split(".")[1:3])
        for lz in range(32):
            for lx in range(32):
                cx, cz = rx * 32 + lx, rz * 32 + lz
                c = nbt.read_chunk(os.path.join(region_dir, name), cx, cz)
                if c is None:
                    continue
                root = c[1]
                status = nbt.get(root, "status").value
                out.append("status %d %d %s" % (cx, cz, status))
                if status == "minecraft:full":
                    continue
                maps = nbt.get(root, "Heightmaps")
                post = nbt.get(root, "PostProcessing")
                if not maps.value and all(not s.value.items for s in post.value.items):
                    continue
                out.append("chunk %d %d %s %d" % (cx, cz, status, len(post.value.items)))
                for key, value in maps.value:
                    out.append("heightmap %s %s" % (key, " ".join(str(v) for v in value.value)))
                for i, section in enumerate(post.value.items):
                    if section.value.items:
                        out.append("post %d %s" % (i, " ".join(str(t.value) for t in section.value.items)))
    return out


def _nanos(text):
    """Nanoseconds since the epoch of a JFR JSON time such as 2026-12-27T16:03:16.106745544-05:00."""
    m = re.fullmatch(r"(.*T\d\d:\d\d:\d\d)(?:\.(\d+))?(.*)", text)
    whole = datetime.fromisoformat(m.group(1) + m.group(3))
    fraction = (m.group(2) or "").ljust(9, "0")[:9]
    return int(whole.timestamp()) * 1000000000 + int(fraction)


def _duration_nanos(text):
    m = re.fullmatch(r"PT(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", text)
    seconds = float(m.group(2) or 0) + 60 * int(m.group(1) or 0)
    return round(seconds * 1e9)


def step_lines(events_json):
    rows = []
    for e in json.loads(events_json)["recording"]["events"]:
        v = e["values"]
        rows.append((_nanos(v["startTime"]), _duration_nanos(v["duration"]), v["chunkPosX"], v["chunkPosZ"],
                     v["status"], v["eventThread"]["javaName"].replace(" ", "_")))
    rows.sort()
    return ["%d %d %d %d %s %s" % r for r in rows]


def capture(seed, out_dir, jfr, popen=subprocess.Popen):
    out_dir = Path(out_dir)
    locate_oracle.SCRATCH.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=locate_oracle.SCRATCH, prefix="proto-") as work:
        work = Path(work)
        (work / "eula.txt").write_text("eula=true\n")
        (work / "server.properties").write_text(
            "level-seed=%d\nonline-mode=false\nserver-port=25877\nmanagement-server-enabled=false\n" % seed)
        args = ["java", "-Xmx1G", "-Xms512M", "-jar", str(locate_oracle.JAR)] + (["--jfrProfile"] if jfr else []) + ["nogui"]
        proc = popen(args, cwd=str(work), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                     text=True, bufsize=1)
        try:
            server = locate_oracle.Server(proc)
            server.wait_for(r"Done \(", 600)
            server.send("save-all flush")
            server.wait_for(r"Saved the game", 300)
        finally:
            locate_oracle.stop_process(proc)
        shutil.rmtree(out_dir, ignore_errors=True)
        out_dir.mkdir(parents=True)
        shutil.copytree(work / "world/dimensions/minecraft/overworld/region", out_dir / "region")
        if jfr:
            profiles = sorted(work.glob("**/*.jfr"))
            if not profiles:
                raise locate_oracle.OracleError("the server wrote no JFR profile")
            events = subprocess.run(["jfr", "print", "--json", "--events", "minecraft.ChunkGeneration", str(profiles[0])],
                                    capture_output=True, text=True, check=True).stdout
            (out_dir / "steps.txt").write_text("\n".join(step_lines(events)) + "\n")


def main(argv):
    if len(argv) >= 3 and argv[0] == "capture" and len(argv) <= 4:
        seed = locate_oracle.parse_seed(argv[1])
        if len(argv) == 4 and argv[3] != "--jfr":
            raise SystemExit(__doc__)
        capture(seed, argv[2], len(argv) == 4)
    elif len(argv) == 4 and argv[0] == "text":
        seed = locate_oracle.parse_seed(argv[2])
        Path(argv[3]).write_text("\n".join(sample_text(argv[1], seed)) + "\n")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])