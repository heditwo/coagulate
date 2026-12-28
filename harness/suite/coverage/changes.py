"""Compare the missed lines in two JaCoCo runs, by package and class."""

import argparse
from pathlib import Path

if __name__ == "__main__" and not __package__:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from harness.suite.records import read_json


def line_delta(before, after, key):
    for counts in (before, after):
        if any(type(counts[k]) is not int or counts[k] < 0 for k in ("covered", "missed")):
            raise ValueError(f"Invalid line counters for {key}")
    if before["covered"] + before["missed"] != after["covered"] + after["missed"]:
        raise ValueError(f"Different line totals for {key}")
    return after["covered"] - before["covered"]


def changes(before, after, prefix):
    if before["version"] != after["version"] or before["classes"].keys() != after["classes"].keys():
        raise ValueError("The reports use different server classes")
    matched = False
    for key, metrics in after["classes"].items():
        if not key.startswith(prefix):
            continue
        matched = True
        delta = line_delta(before["classes"][key]["line"], metrics["line"], key)
        if delta:
            yield delta, key
    if not matched:
        raise ValueError(f"No classes match prefix {prefix!r}")


def package_delta(before, after, prefix):
    if before["packages"].keys() != after["packages"].keys():
        raise ValueError("The reports use different packages")
    packages = {name.rpartition(".")[0] for name in after["classes"] if name.startswith(prefix)}
    if not packages or not packages.issubset(after["packages"]):
        raise ValueError(f"Missing package counters for {prefix!r}")
    if any(not name.startswith(prefix) and name.rpartition(".")[0] in packages for name in after["classes"]):
        return None
    return sum(line_delta(before["packages"][name]["line"], after["packages"][name]["line"], name)
               for name in packages)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("--prefix", default="net.minecraft.world.")
    args = parser.parse_args()
    try:
        reports = [read_json((d / "summary.json").read_text()) for d in (args.baseline, args.run)]
        rows = sorted(changes(*reports, args.prefix), reverse=True)
        total = package_delta(*reports, args.prefix)
    except ValueError as error:
        parser.error(str(error))
    for delta, key in rows:
        print(f"{delta:+6d}  {key}")
    if total is None:
        print("No source line total: the prefix selects only part of a package.")
    else:
        print(f"{total:+6d}  {args.prefix}* (package line counts)")


if __name__ == "__main__":
    main()
