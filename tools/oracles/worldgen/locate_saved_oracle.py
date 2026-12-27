#!/usr/bin/env python3
"""Runs /locate structure on a private vanilla server after doctoring one saved chunk.

Usage: locate_saved_oracle.py SEED CX CZ OUTPUT EVIDENCE QUERY...

The server (as in locate_oracle.py: official jar, -Xmx1G, default server.properties with the seed
and online-mode=false, in a new temporary folder under ~/.cache/coagulate/scratch/worldgen-locate/)
starts once to generate chunk CX CZ to FULL (forceload, then forceload remove, save-all flush and
stop). The chunk's saved NBT is then edited in its region file: "structures"."starts" becomes an
empty compound; "References" and the status stay. The server starts again and answers each QUERY
("structure X Y Z TARGET"). Run it on the x570 only.

OUTPUT: "meta locate-saved SEED CX CZ STATUS", then one line per query in the locate capture form
("structure X Y Z TARGET found FOUND_ID FX ~ FZ" or "structure X Y Z TARGET none").
EVIDENCE: the chunk's status and "structures" compound as read back from the region file after the
edit, the start ids that were removed, and the raw /locate reply lines of the server.
"""
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import locate_oracle as lo
import region_nbt as nbt


def parse_chunk(text):
    if not re.fullmatch(r"-?[0-9]{1,7}", text):
        raise ValueError("chunk coordinate must be an integer: %r" % text)
    value = int(text)
    if abs(value) > 1875000:
        raise ValueError("chunk coordinate out of range: %r" % text)
    return value


def start_server(work, seed, popen):
    return popen(["java", "-Xmx1G", "-Xms512M", "-jar", str(lo.JAR), "nogui"], cwd=str(work),
                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)


def generate_chunk(server, cx, cz, timeout=300):
    """Loads the chunk to FULL with a forced ticket, then drops the ticket and saves the world."""
    bx, bz = cx * 16, cz * 16
    server.send("forceload add %d %d" % (bx, bz))
    end = time.monotonic() + timeout
    while True:
        server.send("execute if loaded %d 64 %d run say loaded-%d-%d" % (bx, bz, cx, cz))
        try:
            server.wait_for(r"loaded-%d-%d" % (cx, cz), 5)
            break
        except lo.OracleError:
            if time.monotonic() > end:
                raise lo.OracleError("chunk %d %d did not load" % (cx, cz))
    server.send("forceload remove %d %d" % (bx, bz))
    server.wait_for(r"Unmarked chunk|no longer force loaded|Removed", 60)
    server.send("save-all flush")
    server.wait_for(r"Saved the game", 300)


def empty_starts(region_dir, cx, cz):
    """Empties "structures"."starts" of the saved chunk; answers (status, removed ids, structures SNBT)
    as read back from the file after the write."""
    path = Path(region_dir) / nbt.region_file_name(cx, cz)
    chunk = nbt.read_chunk(path, cx, cz)
    if chunk is None:
        raise lo.OracleError("chunk %d %d is not in %s" % (cx, cz, path))
    name, root = chunk
    structures = nbt.get(root, "structures")
    if structures is None or structures.type != nbt.COMPOUND:
        raise lo.OracleError("chunk %d %d has no structures compound" % (cx, cz))
    starts = nbt.get(structures, "starts")
    removed = [k for k, _ in starts.value] if starts is not None and starts.type == nbt.COMPOUND else []
    nbt.put(structures, "starts", nbt.Tag(nbt.COMPOUND, []))
    nbt.write_chunk(path, cx, cz, name, root)
    _, back = nbt.read_chunk(path, cx, cz)
    status = nbt.get(back, "status")
    if status is None or status.type != nbt.STRING:
        raise lo.OracleError("chunk %d %d has no status" % (cx, cz))
    back_structures = nbt.get(back, "structures")
    back_starts = nbt.get(back_structures, "starts")
    if back_starts is None or back_starts.value != []:
        raise lo.OracleError("the edit did not leave empty starts")
    return status.value, removed, nbt.to_snbt(back_structures)


def run(seed_text, cx_text, cz_text, output, evidence, query_texts, popen=subprocess.Popen, tempdir=tempfile.TemporaryDirectory,
        startup_timeout=600, query_timeout=900):
    seed = lo.parse_seed(seed_text)
    cx, cz = parse_chunk(cx_text), parse_chunk(cz_text)
    queries = [lo.parse_query(q) for q in query_texts]
    for q in queries:
        if q[0] != "structure":
            raise ValueError("only structure queries: %r" % (q,))
    lo.SCRATCH.mkdir(parents=True, exist_ok=True)
    results, replies = [], []
    with tempdir(dir=lo.SCRATCH, prefix="saved-") as work:
        work = Path(work)
        (work / "eula.txt").write_text("eula=true\n")
        (work / "server.properties").write_text(
            "level-seed=%d\nonline-mode=false\nserver-port=%d\nmanagement-server-enabled=false\n" % (seed, 25800 + seed % 100))
        proc = start_server(work, seed, popen)
        try:
            server = lo.Server(proc)
            server.wait_for(r"Done \(", startup_timeout)
            generate_chunk(server, cx, cz)
        finally:
            lo.stop_process(proc)
        status, removed, structures = empty_starts(work / "world" / "dimensions" / "minecraft" / "overworld" / "region", cx, cz)
        proc = start_server(work, seed, popen)
        try:
            server = lo.Server(proc)
            server.wait_for(r"Done \(", startup_timeout)
            for kind, x, y, z, target in queries:
                server.send("execute in minecraft:overworld positioned %d %d %d run locate %s %s" % (x, y, z, kind, target))
                m = server.wait_for(lo.FOUND_RE + "|" + lo.NONE_RE, query_timeout)
                replies.append(m.string)
                if m.group(0).startswith("Could not"):
                    results.append("%s %d %d %d %s none" % (kind, x, y, z, target))
                else:
                    found_id = m.group(2) or m.group(1)
                    results.append("%s %d %d %d %s found %s %s %s %s" % (kind, x, y, z, target, found_id, m.group(3), m.group(4), m.group(5)))
                print(results[-1], flush=True)
        finally:
            lo.stop_process(proc)
    with open(output, "w") as f:
        f.write("meta locate-saved %d %d %d %s\n" % (seed, cx, cz, status))
        for line in results:
            f.write(line + "\n")
    with open(evidence, "w") as f:
        f.write("chunk %d %d status %s (read back from %s after the edit)\n" % (cx, cz, status, nbt.region_file_name(cx, cz)))
        f.write("removed starts: %s\n" % (" ".join(removed) if removed else "(none)"))
        f.write("structures %s\n" % structures)
        for line in replies:
            f.write("reply %s\n" % line)
    return results


def main(argv):
    if len(argv) < 7:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        run(argv[1], argv[2], argv[3], argv[4], argv[5], argv[6:])
    except (ValueError, lo.OracleError, nbt.NbtError) as e:
        print("locate_saved_oracle: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))