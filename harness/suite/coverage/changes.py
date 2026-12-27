"""Compare the missed lines in two JaCoCo runs, by package and class."""

import argparse
import json
from pathlib import Path


def changes(before, after, prefix):
    if before["version"] != after["version"] or before["classes"].keys() != after["classes"].keys():
        raise ValueError("The reports use different server classes")
    matched = False
    for key, metrics in after["classes"].items():
        if not key.startswith(prefix):
            continue
        matched = True
        count = metrics["line"]["covered"]
        old = before["classes"][key]["line"]["covered"]
        if count != old:
            yield count - old, key
    if not matched:
        raise ValueError(f"No classes match prefix {prefix!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("--prefix", default="net.minecraft.world.")
    args = parser.parse_args()
    reports = [json.loads((d / "summary.json").read_text()) for d in (args.baseline, args.run)]
    try:
        rows = sorted(changes(*reports, args.prefix), reverse=True)
    except ValueError as error:
        parser.error(str(error))
    for delta, key in rows:
        print(f"{delta:+6d}  {key}")
    print(f"{sum(d for d, _ in rows):+6d}  {args.prefix}*")


if __name__ == "__main__":
    main()
