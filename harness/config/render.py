#!/usr/bin/env python3
"""Writes the server.properties that both lab servers use, for one lab profile.

It starts from vanilla's own default server.properties (vanilla-defaults.sh) and changes only the
keys in harness/config/<profile>.properties. Both servers get the same file, so their
configuration is identical. Output: harness/.lab/<profile>/server.properties (inside this tree, so that two
trees or two labs with different RCON passwords never overwrite each other's file).
"""

import argparse
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.dirname(HERE)


def read_overrides(profile: str) -> dict:
    path = os.path.join(HERE, f"{profile}.properties")
    if not os.path.isfile(path):
        raise SystemExit(f"no lab profile {profile} ({path})")
    flat_profiles = ("flat-minecart", "flat-trade", "flat-redstone", "flat-alpha", "flat-beta",
                     "flat-registries")
    out = read_overrides("flat") if profile in flat_profiles else {}
    with open(path) as handle:
        for line in handle:
            line = line.strip()
            if line and not line.startswith("#"):
                key, _, value = line.partition("=")
                out[key.strip()] = value.strip()
    return out


def render(profile: str, version: str = "26.4.1") -> str:
    """Writes harness/.lab/<profile>/server.properties and returns its folder."""
    defaults = subprocess.run([os.path.join(HERE, "vanilla-defaults.sh"), version], check=True,
                              capture_output=True, text=True).stdout.strip().splitlines()[-1]
    overrides = read_overrides(profile)
    secret = os.path.join(HARNESS, ".secrets", "rcon_password")
    if overrides.get("rcon.password") == "@RCON_PASSWORD@":
        with open(secret) as handle:
            overrides["rcon.password"] = handle.read().strip()
    lines, seen = [], set()
    with open(defaults) as handle:
        for line in handle:
            key, sep, _ = line.rstrip("\n").partition("=")
            if sep and not line.startswith("#") and key in overrides:
                line = f"{key}={overrides[key]}\n"
                seen.add(key)
            lines.append(line)
    unknown = set(overrides) - seen
    if unknown:
        raise SystemExit(f"profile {profile} changes keys that vanilla does not have: {sorted(unknown)}")
    folder = os.path.join(HARNESS, ".lab", profile)
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, "server.properties")
    with open(out, "w") as handle:
        handle.writelines(lines)
    os.chmod(out, 0o644)
    return folder


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("profile")
    parser.add_argument("--version", default="26.4.1")
    args = parser.parse_args()
    print(render(args.profile, args.version))


if __name__ == "__main__":
    main()
