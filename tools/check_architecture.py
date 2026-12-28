#!/usr/bin/env python3
"""Checks the layer and layout rules from docs/architecture.md. Exit status 1 when a rule fails."""

import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

LAYERS = {
    "core": (0, 0), "nbt": (0, 0), "crypto": (0, 0),
    "vanilla": (1, 0),
    "component": (2, 0), "protocol": (2, 1), "anvil": (2, 1),
    "world": (3, 0), "item": (3, 0),
    "chat": (4, 0), "light": (4, 1), "loot": (4, 2), "blocks": (4, 3), "worldgen": (4, 4), "combat": (4, 5), "progress": (4, 6), "gameplay": (4, 7), "entity": (4, 8), "portal": (4, 9), "commands": (4, 10), "datapack": (4, 11), "gametest": (4, 12),
    "coagulate": (5, 0),
}
FORMATS = {"protocol", "anvil"}
MAX_FILE_LINES = 1200
TOOLING_SUFFIXES = {".py", ".java", ".sh", ".class", ".jar", ".mca", ".jsonl"}


def package_manifests() -> dict[str, tuple[Path, list[str], list[str]]]:
    packages = {}
    for manifest in [REPO / "server" / "package.blood", *sorted((REPO / "pkg").glob("*/package.blood"))]:
        text = manifest.read_text()
        name = re.search(r'name:\s*"([^"]+)"', text).group(1)
        deps_block = re.search(r"\bdeps:\s*\[(.*?)\]", text, re.S)
        test_block = re.search(r"\btest_deps:\s*\[(.*?)\]", text, re.S)
        deps = re.findall(r'name:\s*"([^"]+)"', deps_block.group(1)) if deps_block else []
        test_deps = re.findall(r'name:\s*"([^"]+)"', test_block.group(1)) if test_block else []
        packages[name] = (manifest.parent, deps, test_deps)
    return packages


def allowed(src: str, dst: str) -> bool:
    (src_layer, src_order), (dst_layer, dst_order) = LAYERS[src], LAYERS[dst]
    if src == "chat":
        return dst in {"core", "crypto"}
    if src_layer in (3, 4) and dst in FORMATS:
        return False
    if dst_layer < src_layer:
        return True
    return dst_layer == src_layer and src_layer in (2, 4) and dst_order < src_order


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", action="store_true", help="print problems but exit 0")
    args = parser.parse_args()
    problems: list[str] = []
    packages = package_manifests()

    for name, (path, deps, _test_deps) in packages.items():
        rel = path.relative_to(REPO)
        if name not in LAYERS:
            problems.append(f"{rel}: package '{name}' has no layer in docs/architecture.md and tools/check_architecture.py")
            continue
        for dep in deps:
            if dep not in LAYERS:
                problems.append(f"{rel}: depends on unknown package '{dep}'")
            elif not allowed(name, dep):
                problems.append(f"{rel}: layer rule: '{name}' (L{LAYERS[name][0]}) must not depend on '{dep}' (L{LAYERS[dep][0]})")
        generated = name == "vanilla"
        if not generated and not (path / "README.md").exists():
            problems.append(f"{rel}: missing README.md")
        for file in path.rglob("*"):
            if "__pycache__" in file.parts:
                problems.append(f"{file.relative_to(REPO)}: Python cache inside a Blood package")
                break
            if file.is_file() and file.suffix in TOOLING_SUFFIXES:
                problems.append(f"{file.relative_to(REPO)}: tooling or data file inside a Blood package (move it to tools/ or harness/)")
            if file.suffix == ".blood" and file.is_file() and not generated:
                lines = sum(1 for _ in file.open(errors="replace"))
                if lines > MAX_FILE_LINES:
                    problems.append(f"{file.relative_to(REPO)}: {lines} lines (limit {MAX_FILE_LINES}); split it by concept")

    tracked = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True).stdout.split()
    for file in tracked:
        if file.startswith("pkg/vanilla/") or file.endswith((".jar", ".mca", ".mcc")):
            problems.append(f"{file}: vanilla-derived file is tracked by git")

    for problem in problems:
        print(problem)
    print(f"{len(problems)} architecture problem(s)", file=sys.stderr)
    return 0 if args.report or not problems else 1


if __name__ == "__main__":
    sys.exit(main())
