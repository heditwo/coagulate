#!/usr/bin/env python3
"""Extracts vanilla text component codec vectors from an orchestrate run. Standard library only.

Usage: extract_text_vectors.py RUN_FOLDER

RUN_FOLDER is an orchestrate run of harness/scenarios/protocol-text-vectors.json, vanilla only. It
writes ~/.cache/coagulate/text-codec/vanilla-text.jsonl for pkg/component's text tests. A run that
is not the complete planned capture (missing, extra, reordered or duplicate steps, or a reply
without the expected delimiter) is refused and the previous file is left as it is.
"""

import json
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from harness.diff import plan

SCENARIO = "protocol-text-vectors"
PLAN = ROOT / "harness/scenarios" / f"{SCENARIO}.json"
PREFIX = "tellraw @a "
DATA_PREFIX = "0, -60, 0 has the following block data: "
ERROR_PREFIX = "Invalid chat component '"
ITEM_PREFIX = "Malformed 'minecraft:custom_name' component: '"
REPLACED = "Replaced 1 slot(s) at 0, -60, 0 with ["
SETUP = [
    "Marked chunk [0, 0] in minecraft:overworld to be force loaded",
    "Changed the block at 0, -60, 0",
]


def extract(data):
    if (not isinstance(data, dict) or data.get("scenario") != SCENARIO or data.get("server") != "java-ref"
            or data.get("error", True) is not None or not data.get("finished")):
        raise ValueError("expected a completed java-ref run")
    steps = data.get("steps")
    if not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps):
        raise ValueError("invalid steps")
    scenario = json.loads(PLAN.read_text())
    problems = plan.check(scenario, steps)
    if problems:
        raise ValueError(problems[0])
    replies = []
    for step in steps:
        reply = step.get("output")
        if not isinstance(reply, str) or not reply.strip() or step.get("error"):
            raise ValueError(f"step {step['step']}: invalid reply")
        if step["phase"] == "prelude":
            command = step["input"]
            if command == "time query gametime":
                valid = re.fullmatch(r"The game time is \d+ tick\(s\)", reply)
            else:
                _, name, value = command.split()
                valid = reply == f"Game rule {name} is now set to {value}"
            if not valid:
                raise ValueError(f"step {step['step']}: prelude failed")
        else:
            replies.append(reply)
    if replies[:2] != SETUP or len(replies) != 2 + 4 * 171:
        raise ValueError("incomplete setup or vector plan")
    records = []
    seen = set()
    for offset in range(2, len(replies), 4):
        command = scenario["steps"][offset]["rcon"]
        case = command.removeprefix(PREFIX)
        if case == command or not case or case in seen:
            raise ValueError(f"invalid input at offset {offset}")
        seen.add(case)
        tell, replace, get, clear = replies[offset:offset + 4]
        if clear != REPLACED + "Air]":
            raise ValueError(f"{case}: clear failed")
        if tell == "No player was found":
            encoded = get.removeprefix(DATA_PREFIX)
            if (not replace.startswith(REPLACED) or not replace.endswith("]")
                    or encoded == get or len(encoded) < 2
                    or encoded[0] + encoded[-1] not in ('""', '{}')):
                raise ValueError(f"{case}: invalid success replies")
            records.append({"input": case, "encoded": encoded})
        else:
            suffix = f"'...{PREFIX[-10:]}{case}<--[HERE]"
            error = tell.removeprefix(ERROR_PREFIX).removesuffix(suffix)
            item_context = scenario["steps"][offset + 1]["rcon"][:-len(case) - 1][-10:]
            if (not error.strip() or tell != ERROR_PREFIX + error + suffix
                    or replace != f"{ITEM_PREFIX}{error}'...{item_context}{case}]<--[HERE]"
                    or get != "Found no elements matching Items[0]"):
                raise ValueError(f"{case}: inconsistent error replies")
            records.append({"input": case, "error": error})
    return records


def publish(data, target):
    records = extract(data)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        temporary = Path(folder) / target.name
        temporary.write_text("".join(json.dumps(row) + "\n" for row in records))
        temporary.replace(target)
    return records


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: extract_text_vectors.py RUN_FOLDER")
    result = Path(sys.argv[1]) / SCENARIO / "java-ref/result.json"
    target = Path.home() / ".cache/coagulate/text-codec/vanilla-text.jsonl"
    try:
        rows = publish(json.loads(result.read_text()), target)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
    print(len(rows), sum("error" in row for row in rows))
