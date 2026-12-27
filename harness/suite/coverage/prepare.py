#!/usr/bin/env python3
"""Install the JaCoCo runtime agent and standalone CLI from Maven Central."""

import hashlib
import os
from pathlib import Path
import tempfile
import urllib.request

CACHE = Path(os.environ.get("COAGULATE_CACHE", Path.home() / ".cache/coagulate"))
SUITE = CACHE / "suite"
VERSION = "0.8.14"
AGENT = SUITE / "jacoco.jar"
CLI = SUITE / "jacococli.jar"
ARTIFACTS = (
    (AGENT, "agent", "runtime", "3fb76eea65f81bd9415202bab34b6571728841dff1ab8e6bbe81adc2e299face"),
    (CLI, "cli", "nodeps", "811c7f8c6b358c5d68a8973cfa867f6892be7a671b697a4b13c4b447e6daf75c"),
)


def install(path, component, classifier, digest):
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
        return
    artifact = f"org.jacoco.{component}"
    url = (f"https://repo.maven.apache.org/maven2/org/jacoco/{artifact}/{VERSION}/"
           f"{artifact}-{VERSION}-{classifier}.jar")
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch for {url}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        temp = Path(directory) / path.name
        temp.write_bytes(data)
        temp.chmod(0o644)
        temp.replace(path)


if __name__ == "__main__":
    try:
        for artifact in ARTIFACTS:
            install(*artifact)
            print(artifact[0])
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
