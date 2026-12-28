#!/usr/bin/env python3
"""Reports which Minecraft packet types have frames captured from the vanilla server.

Usage: packet_coverage.py [--cache DIR] [--packets FILE] [--json] [--require-all]

The tool reads the packet table from FILE (default pkg/vanilla/packet_data.blood in the
repository) and finds vanilla trace files in DIR (default: COAGULATE_CACHE, or
~/.cache/coagulate). It prints how many packet types have at least one frame and lists the
missing packet names for each state and direction.

Exit status:
  0  all trace records are valid
  1  a trace record is malformed, or --require-all is given and a packet is missing
  2  the packet table is missing or no trace files exist
"""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PACKETS = ROOT / "pkg/vanilla/packet_data.blood"

SECTION_PATTERN = re.compile(r"^namespace\s+vanilla\.packet\.([a-z0-9_]+)\.([a-z0-9_]+)\s*$")
CONSTANT_PATTERN = re.compile(r"^pub const\s+([A-Z0-9_]+):\s*u32\s*=\s*(\d+)\s*$")
VANILLA_TRACE_FOLDERS = ("java-ref", "java-ref-online", "codegen")
MALFORMED = object()


def parse_packet_table(text):
    sections = {}
    current = None
    for line in text.splitlines():
        match = SECTION_PATTERN.match(line)
        if match:
            current = f"{match.group(1)}.{match.group(2)}"
            sections.setdefault(current, {})
            continue
        match = CONSTANT_PATTERN.match(line)
        if match and current is not None:
            sections[current][match.group(1).lower()] = int(match.group(2))
    if not sections or not any(sections.values()):
        raise ValueError("no packet constants found")
    return sections


def load_packets(path):
    return parse_packet_table(Path(path).read_text(encoding="utf-8"))


def _entries(path):
    try:
        return sorted(path.iterdir())
    except OSError:
        return []


def _jsonl_files(path):
    return [entry for entry in _entries(path) if entry.name.endswith(".jsonl")]


def diff_trace_files(cache):
    files = []
    for run in _entries(cache / "diff"):
        if run.name == "latest":
            continue
        for scenario in _entries(run):
            files.extend(_jsonl_files(scenario / "java-ref" / "traces"))
    return files


def client_lane_passed(lane):
    try:
        report = json.loads((lane / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(report, dict) and report.get("ok") is True


def client_run_trace_files(cache):
    files = []
    for run in _entries(cache / "client-runs"):
        lane = run / "java-ref"
        if not client_lane_passed(lane):
            continue
        files.extend(_jsonl_files(lane / "traces"))
    return files


def vanilla_trace_files(cache):
    files = []
    for folder in VANILLA_TRACE_FOLDERS:
        for path in _jsonl_files(cache / "traces" / folder):
            if path.name != "latest.jsonl":
                files.append(path)
    return files


def discover_traces(cache):
    cache = Path(cache)
    files = []
    files.extend(diff_trace_files(cache))
    files.extend(client_run_trace_files(cache))
    files.extend(vanilla_trace_files(cache))
    return sorted(files)


def strict_hex(value):
    if not isinstance(value, str) or len(value) % 2 or any(c not in "0123456789abcdefABCDEF" for c in value):
        return None
    return bytes.fromhex(value)


def leading_varint(data):
    value = 0
    for index, byte in enumerate(data[:5]):
        value |= (byte & 0x7F) << (7 * index)
        if not byte & 0x80:
            return value, index + 1
    return None


def packet_id(record):
    value = record.get("id")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def proxy_bytes_match(record, wanted):
    data = strict_hex(record.get("hex"))
    length = record.get("len")
    if not data or packet_id(record) != wanted or length != len(data) or isinstance(length, bool):
        return False
    decoded = leading_varint(data)
    return decoded is not None and decoded[0] == wanted


def codegen_bytes_match(record, wanted):
    return packet_id(record) == wanted and strict_hex(record.get("body")) is not None


def parse_frame(line):
    text = line.strip()
    if not text:
        return None
    if not text.endswith("}"):
        return MALFORMED
    try:
        record = json.loads(text)
    except ValueError:
        return MALFORMED
    if not isinstance(record, dict):
        return MALFORMED
    kind = record.get("type")
    if kind in ("header", "end"):
        return None
    if kind is None and "state" not in record:
        return None
    if kind not in (None, "frame"):
        return MALFORMED
    state = record.get("state")
    name = record.get("name")
    direction = record.get("dir") if "dir" in record else record.get("direction")
    if not isinstance(state, str) or not state:
        return MALFORMED
    if not isinstance(name, str) or not name:
        return MALFORMED
    if direction in ("c2s", "serverbound"):
        direction_name = "serverbound"
    elif direction in ("s2c", "clientbound"):
        direction_name = "clientbound"
    else:
        return MALFORMED
    return state, name.removeprefix("minecraft:"), direction_name, record


def scan_trace_files(files, packets):

    counts = Counter()
    malformed = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            malformed.append(f"{path}: unreadable")
            continue
        for number, line in enumerate(text.splitlines(), 1):
            parsed = parse_frame(line)
            if parsed is MALFORMED:
                malformed.append(f"{path}:{number}")
            elif parsed is not None:
                state, name, direction, record = parsed
                section = f"{state}.{direction}"
                wanted = packets.get(section, {}).get(name)
                check = codegen_bytes_match if record.get("type") is None else proxy_bytes_match
                if wanted is None:
                    malformed.append(f"{path}:{number}: unknown packet {section} {name}")
                elif not check(record, wanted):
                    malformed.append(f"{path}:{number}: {section} {name}: id, length or bytes do not match")
                else:
                    counts[(section, name)] += 1
    return counts, malformed


def build_report(packets, files, counts, malformed):
    covered = {}
    missing = {}
    for section in sorted(packets):
        names = sorted(set(packets[section]))
        section_covered = {}
        section_missing = []
        for name in names:
            count = counts[(section, name)]
            if count:
                section_covered[name] = count
            else:
                section_missing.append(name)
        if section_covered:
            covered[section] = section_covered
        if section_missing:
            missing[section] = section_missing
    total = sum(len(names) for names in packets.values())
    return {
        "total": total,
        "covered": covered,
        "missing": missing,
        "files": len(files),
        "malformed": malformed,
    }


def format_report(report):
    covered_count = sum(len(names) for names in report["covered"].values())
    lines = [
        f"{report['total']} packets, {covered_count} with vanilla frames, "
        f"{report['total'] - covered_count} without"
    ]
    for section, names in report["missing"].items():
        lines.append(f"{section}:")
        for name in names:
            lines.append(f"  {name}")
    if report["malformed"]:
        lines.append(f"malformed trace records: {len(report['malformed'])}")
        for entry in report["malformed"]:
            lines.append(f"  {entry}")
    return "\n".join(lines)


def default_cache():
    configured = os.environ.get("COAGULATE_CACHE")
    if configured:
        return Path(configured)
    return Path.home() / ".cache/coagulate"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Report vanilla packet frame coverage.")
    parser.add_argument("--cache", type=Path, help="trace cache directory")
    parser.add_argument("--packets", type=Path, default=DEFAULT_PACKETS, help="packet table file")
    parser.add_argument("--json", action="store_true", help="print a JSON report")
    parser.add_argument("--require-all", action="store_true", help="fail if any packet is missing")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    cache = args.cache if args.cache is not None else default_cache()
    try:
        packets = load_packets(args.packets)
    except (OSError, ValueError) as exc:
        print(f"error: cannot read packet table {args.packets}: {exc}", file=sys.stderr)
        return 2
    files = discover_traces(cache)
    if not files:
        print(f"error: no vanilla trace files found in {cache}", file=sys.stderr)
        return 2
    counts, malformed = scan_trace_files(files, packets)
    report = build_report(packets, files, counts, malformed)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_report(report))
    if malformed or (args.require_all and report["missing"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
