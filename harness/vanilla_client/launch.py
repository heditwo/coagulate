#!/usr/bin/env python3
"""Build the java command line for an unmodified vanilla client from its version JSON, then run it.

The client files come from fetch.py (a read-only folder with versions/, libraries/, assets/ and
logging/). The launcher never downloads anything.
"""

import argparse
import hashlib
import json
import os
import re
import shlex
import sys
import uuid
from pathlib import Path

OS_NAME = "linux"
OS_ARCH = "x86_64"


def offline_uuid(name: str) -> str:
    # Same derivation as the server in offline mode, so both sides agree on the player UUID.
    digest = bytearray(hashlib.md5(f"OfflinePlayer:{name}".encode()).digest())
    digest[6] = (digest[6] & 0x0F) | 0x30
    digest[8] = (digest[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(digest)))


def rule_matches(rule: dict, features: dict) -> bool:
    os_rule = rule.get("os", {})
    if "name" in os_rule and os_rule["name"] != OS_NAME:
        return False
    if "arch" in os_rule and os_rule["arch"] not in (OS_ARCH, "x86_64", "amd64"):
        return False
    for key, wanted in rule.get("features", {}).items():
        if features.get(key, False) != wanted:
            return False
    return True


def rules_allow(rules: list | None, features: dict) -> bool:
    if not rules:
        return True
    allowed = False
    for rule in rules:
        if rule_matches(rule, features):
            allowed = rule["action"] == "allow"
    return allowed


def expand(entries: list, features: dict, values: dict) -> list[str]:
    result = []
    for entry in entries:
        if isinstance(entry, str):
            items = [entry]
        elif rules_allow(entry.get("rules"), features):
            value = entry["value"]
            items = value if isinstance(value, list) else [value]
        else:
            items = []
        for item in items:
            result.append(re.sub(r"\$\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), item))
    return result


def classpath(root: Path, version: dict, version_id: str) -> list[str]:
    paths = []
    for library in version["libraries"]:
        if not rules_allow(library.get("rules"), {}):
            continue
        artifact = library.get("downloads", {}).get("artifact")
        if artifact:
            path = root / "libraries" / artifact["path"]
            if not path.exists():
                sys.exit(f"missing library (run fetch.py): {path}")
            paths.append(str(path))
    paths.append(str(root / "versions" / version_id / f"{version_id}.jar"))
    return paths


def writable_assets(root: Path, game_dir: Path) -> Path:
    """The client caches skins in <assetsDir>/skins, so a read-only assets folder needs a shim."""
    assets = root / "assets"
    if os.access(assets, os.W_OK):
        return assets
    shim = game_dir / "assets"
    (shim / "skins").mkdir(parents=True, exist_ok=True)
    for name in ("indexes", "objects"):
        link = shim / name
        if not link.is_symlink():
            link.symlink_to(assets / name)
    return shim


def build(args: argparse.Namespace) -> list[str]:
    root = Path(args.client_dir)
    version = json.loads((root / "versions" / args.version / f"{args.version}.json").read_text())
    game_dir = Path(args.game_dir)
    natives = Path(args.natives_dir)
    for sub in ("java", "jna", "lwjgl", "netty"):
        (natives / sub).mkdir(parents=True, exist_ok=True)
    game_dir.mkdir(parents=True, exist_ok=True)

    features = {
        "has_custom_resolution": True,
        "is_quick_play_multiplayer": bool(args.server),
    }
    values = {
        "auth_player_name": args.username,
        "version_name": args.version,
        "game_directory": str(game_dir),
        "assets_root": str(writable_assets(root, game_dir)),
        "assets_index_name": version["assetIndex"]["id"],
        "auth_uuid": args.uuid or offline_uuid(args.username),
        "auth_access_token": args.access_token,
        "clientid": "0",
        "auth_xuid": "0",
        "version_type": version.get("type", "release"),
        "resolution_width": str(args.width),
        "resolution_height": str(args.height),
        "quickPlayMultiplayer": args.server or "",
        "natives_directory": str(natives),
        "launcher_name": "coagulate-harness",
        "launcher_version": "1",
        "classpath": os.pathsep.join(classpath(root, version, args.version)),
    }


    # The default-user-jvm block holds the launcher defaults (heap limits, ZGC, AlwaysPreTouch).
    # The harness replaces it: AlwaysPreTouch and a 4G heap do not fit the shared machine.
    jvm = [f"-Xmx{args.heap}", f"-Xms{args.heap_min}", "-XX:+UseSerialGC" if args.serial_gc else "-XX:+UseG1GC"]
    jvm += [f"-XX:ActiveProcessorCount={args.cpus}"]
    if args.discovery_url:
        jvm.append(f"-Dminecraft.api.discovery.host={args.discovery_url}")
    jvm += args.jvm_arg
    jvm += shlex.split(os.environ.get("CLIENT_JVM_ARGS", ""))
    jvm += expand(version["arguments"]["jvm"], features, values)
    if args.launcher_logging:
        # Mojang's launcher config writes XML events to stdout only, and no logs/latest.log.
        # Without it, the client uses the config in its jar, which writes logs/latest.log.
        logging_entry = version["logging"]["client"]
        jvm.append(logging_entry["argument"].replace(
            "${path}", str(root / "logging" / logging_entry["file"]["id"])))

    game = expand(version["arguments"]["game"], features, values)
    game += args.game_arg
    return [args.java, *jvm, version["mainClass"], *game]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-dir", default=os.environ.get("CLIENT_DIR", "/mc"))
    parser.add_argument("--version", default="26.4.1")
    parser.add_argument("--game-dir", required=True)
    parser.add_argument("--natives-dir", default="/tmp/natives")
    parser.add_argument("--username", default="Smoke")
    parser.add_argument("--uuid", default="")
    parser.add_argument("--access-token", default="0",
                        help="offline servers accept any value; the lab mock services accept the player name")
    parser.add_argument("--server", default="", help="host:port for --quickPlayMultiplayer")
    parser.add_argument("--width", type=int, default=854)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--heap", default="1G")
    parser.add_argument("--heap-min", default="256M")
    parser.add_argument("--cpus", type=int, default=4)
    parser.add_argument("--serial-gc", action="store_true")
    parser.add_argument("--java", default="java")
    parser.add_argument("--discovery-url", default="",
                        help="online mode: URL of the services discovery document. authlib 13 takes every "
                             "service URL from it and ignores the old minecraft.api.*.host properties. "
                             "Lab mock: http://mocksession:8080/minecraft/client. Do not add "
                             "--offlineDeveloperMode: it turns off the services.")
    parser.add_argument("--jvm-arg", action="append", default=[], help="extra JVM argument")
    parser.add_argument("--game-arg", action="append", default=[])
    parser.add_argument("--launcher-logging", action="store_true",
                        help="use the log4j config of the official launcher (XML on stdout)")
    parser.add_argument("--print", action="store_true", help="print the command line and exit")
    args = parser.parse_args()

    command = build(args)
    if args.print:
        print(shlex.join(command))
        return
    # The client writes logs/ and crash-reports/ relative to the working folder, not to --gameDir.
    os.chdir(args.game_dir)
    os.execvp(command[0], command)


if __name__ == "__main__":
    main()