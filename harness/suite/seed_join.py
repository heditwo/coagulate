"""Record one join. This is a diagnostic capture, outside the parity tiers."""

import argparse
import datetime
import json
import re
import subprocess
import sys

from .client_profile import online
from .lab import lab, run_folder
from .records import read_json
from .trace import complete_trace

HEADER = "index\tunix_ms\tthread\tfactory\tsequence\tseed_hex\tcaller1\tcaller2\tcaller3\n"


def export_trace(source, dest, end):
    if next(source, None) != HEADER:
        raise ValueError("Missing seed trace header")
    dest.write(HEADER)
    count = unique = gameplay = 0
    state = 8682522807148012
    mask = (1 << 64) - 1
    for line in source:
        fields = line.rstrip("\n").split("\t")
        if len(fields) != 9 or not line.endswith("\n"):
            raise ValueError(f"Incomplete seed record {count + 1}")
        if int(fields[1]) > end * 1000:
            break
        count += 1
        if int(fields[0]) != count or not fields[2] or not fields[6]:
            raise ValueError(f"Incomplete seed record {count}")
        factory, sequence = fields[3], int(fields[4])
        sensitive = any(frame.startswith("net.minecraft.util.crypto.") for frame in fields[6:])
        if sensitive != (fields[5] == "redacted") or not sensitive and not re.fullmatch("[0-9a-f]{16}", fields[5]):
            raise ValueError(f"Invalid seed field at {count}")
        value = None if fields[5] == "redacted" else int(fields[5], 16)
        if factory == "generateUniqueSeed":
            unique += 1
            state = state * 1181783497276652981 & mask
            if (sequence, value) != (unique, state):
                raise ValueError(f"Wrong unique seed at {count}")
        elif factory == "createThreadLocalInstance.gameplay":
            gameplay += 1
            if (sequence, value) != (gameplay, gameplay * 0x9e3779b97f4a7c15 & mask):
                raise ValueError(f"Wrong gameplay seed at {count}")
        elif factory not in ("createThreadLocalInstance.shared", "createThreadLocalInstance.explicit") or sequence != 0:
            raise ValueError(f"Unexpected seed source at {count}")
        dest.write(line)
    if not unique or not gameplay:
        raise ValueError("Missing seed sequence")
    return count


def join_plan(profile):
    return {"name": "seed-join", "profile": profile, "capture_only": True,
            "prelude": [], "steps": [{"join": "Probe"}]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("default", "flat", "flat-online"), default="default")
    profile = parser.parse_args().profile
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("seed-join-%Y%m%dT%H%M%S.%fZ")
    with run_folder(stamp) as out:
        with lab(out, False, True) as env:
            evidence = out / "evidence"
            evidence.mkdir()
            env["COAGULATE_SUITE_EVIDENCE"] = str(evidence)
            env["COAGULATE_JAVA_EXTRA_OPTS"] += " -Xbootclasspath/a:/suite/agent.jar -Dcoagulate.traceSeeds=true"
            scenario = out / "cases/seed-join.json"
            scenario.write_text(json.dumps(join_plan(profile)))
            subprocess.run([sys.executable, "-m", "harness.diff.orchestrate", scenario,
                            "--servers", "java-ref", "--out", out / "capture"], env=env, check=True)
            lane = out / "capture/seed-join/java-ref"
            result = read_json((lane / "result.json").read_text())
            join, = result["steps"]
            if (result.get("error") or result["bots"]["Probe"]["errors"] or join.get("error")
                    or not join["output"]["spawned"]
                    or not complete_trace(lane / "traces/Probe.jsonl", authenticated=online(profile))):
                raise RuntimeError("Player did not join")
            trace, = evidence.glob("seeds-*.tsv")
            with trace.open() as source, (out / "seed-join.tsv").open("w") as dest:
                count = export_trace(source, dest, join["end"])
            print(count, "seed calls through join", flush=True)


if __name__ == "__main__":
    main()
