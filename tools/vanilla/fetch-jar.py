#!/usr/bin/env python3
"""Download and verify the official Minecraft server jar into a cache outside the repository."""

import argparse
import hashlib
import json
import os
import sys
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
CACHE = Path(os.environ.get("COAGULATE_CACHE", Path.home() / ".cache" / "coagulate"))


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def sha1(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def verify_inner_jar(jar_path: Path, version: str) -> str:
    with zipfile.ZipFile(jar_path) as jar:
        listing = jar.read("META-INF/versions.list").decode()
        for line in listing.splitlines():
            expected, version_id, relative = line.split("\t")
            if version_id != version:
                continue
            inner = jar.read(f"META-INF/versions/{relative}")
            actual = hashlib.sha256(inner).hexdigest()
            if actual != expected:
                sys.exit(f"inner jar SHA-256 mismatch: got {actual}, expected {expected}")
            return actual
    sys.exit(f"inner jar for {version} not found in versions.list")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", nargs="?", default="26.4.1")
    args = parser.parse_args()

    lock = json.loads((REPO / "versions" / f"{args.version}.json").read_text())
    target_dir = CACHE / "jars" / args.version
    jar_path = target_dir / "server.jar"
    expected = lock["server_jar"]

    if jar_path.exists() and sha1(jar_path.read_bytes()) == expected["sha1"]:
        print(f"cached: {jar_path}")
    else:
        manifest = json.loads(fetch(lock["manifest_url"]))
        entry = next((v for v in manifest["versions"] if v["id"] == args.version), None)
        if entry is None or entry["sha1"] != lock["version_json"]["sha1"]:
            sys.exit("version manifest does not match the lock file")

        version_json_bytes = fetch(lock["version_json"]["url"])
        if sha1(version_json_bytes) != lock["version_json"]["sha1"]:
            sys.exit("version JSON SHA-1 mismatch")
        version_json = json.loads(version_json_bytes)
        server = version_json["downloads"]["server"]
        if server["sha1"] != expected["sha1"] or server["url"] != expected["url"]:
            sys.exit("version JSON server entry does not match the lock file")
        if version_json["javaVersion"]["majorVersion"] != lock["java_major"]:
            sys.exit("Java version in version JSON does not match the lock file")

        data = fetch(expected["url"])
        if len(data) != expected["size"] or sha1(data) != expected["sha1"]:
            sys.exit("server jar size or SHA-1 mismatch")
        target_dir.mkdir(parents=True, exist_ok=True)
        partial = jar_path.with_suffix(".partial")
        partial.write_bytes(data)
        partial.replace(jar_path)
        print(f"downloaded: {jar_path}")

    inner = verify_inner_jar(jar_path, args.version)
    print(f"verified: sha1={expected['sha1']} inner-sha256={inner}")


if __name__ == "__main__":
    main()