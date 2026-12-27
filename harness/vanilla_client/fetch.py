#!/usr/bin/env python3
"""Download and verify the vanilla Minecraft client, its libraries for Linux x86_64 and its assets.

All files go to the cache (default ~/.cache/coagulate/client/<version>/), never into the repository.
Every file is checked against the SHA-1 from Mojang's metadata. The version JSON is checked
against the lock file in this folder, so every other hash is pinned through it.
"""

import argparse
import concurrent.futures
import hashlib
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = Path(os.environ.get("COAGULATE_CACHE", Path.home() / ".cache" / "coagulate"))
OS_NAME = "linux"
OS_ARCH = "x86_64"


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "coagulate-harness"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def sha1_bytes(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def sha1_file(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def ensure(path: Path, url: str, sha1: str, size: int | None = None) -> bool:
    """Return True if the file was downloaded, False if the cached copy was good."""
    if path.exists() and (size is None or path.stat().st_size == size) and sha1_file(path) == sha1:
        return False
    data = None
    last_error = "SHA-1 or size mismatch"
    for attempt in range(5):
        try:
            data = fetch(url)
        except OSError as error:
            # The asset CDN refuses some connections under parallel load; a later attempt works.
            last_error = str(error)
            time.sleep(1 + attempt * 2)
            continue
        if sha1_bytes(data) == sha1 and (size is None or len(data) == size):
            break
        data = None
    if data is None:
        raise RuntimeError(f"{last_error} after 5 attempts: {url}")
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_bytes(data)
    partial.replace(path)
    return True


def rules_allow(rules: list | None) -> bool:
    """Mojang rule semantics: no rules means allowed; the last matching rule wins."""
    if not rules:
        return True
    allowed = False
    for rule in rules:
        os_rule = rule.get("os", {})
        if "features" in rule:
            continue
        if os_rule.get("name", OS_NAME) != OS_NAME:
            continue
        if os_rule.get("arch", OS_ARCH) not in (OS_ARCH, "x86_64", "amd64"):
            continue
        allowed = rule["action"] == "allow"
    return allowed


def library_downloads(version: dict) -> list[dict]:
    items = []
    for library in version["libraries"]:
        if not rules_allow(library.get("rules")):
            continue
        downloads = library.get("downloads", {})
        artifact = downloads.get("artifact")
        if artifact:
            items.append(artifact)
        natives_key = library.get("natives", {}).get(OS_NAME)
        if natives_key:
            classifier = downloads.get("classifiers", {}).get(natives_key.replace("${arch}", "64"))
            if classifier:
                items.append(classifier)
    return items


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", nargs="?", default="26.4.1")
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()

    lock = json.loads((HERE / f"{args.version}.lock.json").read_text())
    root = CACHE / "client" / args.version
    version_path = root / "versions" / args.version / f"{args.version}.json"

    if not (version_path.exists() and sha1_file(version_path) == lock["version_json"]["sha1"]):
        manifest = json.loads(fetch(lock["manifest_url"]))
        entry = next((v for v in manifest["versions"] if v["id"] == args.version), None)
        if entry is None or entry["sha1"] != lock["version_json"]["sha1"]:
            sys.exit("version manifest does not match the lock file")
    ensure(version_path, lock["version_json"]["url"], lock["version_json"]["sha1"])
    version = json.loads(version_path.read_text())

    client = version["downloads"]["client"]
    if client["sha1"] != lock["client_jar"]["sha1"]:
        sys.exit("client jar SHA-1 in the version JSON does not match the lock file")
    if version["assetIndex"]["sha1"] != lock["asset_index"]["sha1"]:
        sys.exit("asset index SHA-1 in the version JSON does not match the lock file")
    if version["javaVersion"]["majorVersion"] != lock["java_major"]:
        sys.exit("Java version in the version JSON does not match the lock file")

    jobs = [(root / "versions" / args.version / f"{args.version}.jar", client["url"], client["sha1"], client["size"])]
    for artifact in library_downloads(version):
        jobs.append((root / "libraries" / artifact["path"], artifact["url"], artifact["sha1"], artifact["size"]))
    logging_file = version["logging"]["client"]["file"]
    jobs.append((root / "logging" / logging_file["id"], logging_file["url"], logging_file["sha1"], logging_file["size"]))

    index_meta = version["assetIndex"]
    index_path = root / "assets" / "indexes" / f"{index_meta['id']}.json"
    ensure(index_path, index_meta["url"], index_meta["sha1"], index_meta["size"])
    objects = json.loads(index_path.read_text())["objects"]
    for item in {o["hash"]: o for o in objects.values()}.values():
        digest = item["hash"]
        jobs.append((
            root / "assets" / "objects" / digest[:2] / digest,
            f"https://resources.download.minecraft.net/{digest[:2]}/{digest}",
            digest,
            item["size"],
        ))

    downloaded = 0
    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(ensure, *job): job for job in jobs}
        for future in concurrent.futures.as_completed(futures):
            try:
                downloaded += future.result()
            except Exception as error:  # noqa: BLE001 - report every failed file, then stop
                failures.append(f"{futures[future][1]}: {error}")
    if failures:
        sys.exit("download failed:\n" + "\n".join(failures))
    print(json.dumps({"root": str(root), "files": len(jobs), "downloaded": downloaded, "verified": len(jobs)}))


if __name__ == "__main__":
    main()