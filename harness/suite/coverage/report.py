#!/usr/bin/env python3
"""Combine DIR/*.exec and report coverage for vanilla net.minecraft classes."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile, BadZipFile

from harness.suite.coverage.prepare import CACHE, CLI
from harness.suite.coverage.publish import publish
from harness.suite.coverage.recording import check_sessions

VERSION = "26.4.1"
INNER = f"versions/{VERSION}/server-{VERSION}.jar"
SHA256 = "806f583879ef42ce53b9f2bc27d4af5334168e1d1a6ce39112cfa5c9421aca5f"
METRICS = ("CLASS", "METHOD", "LINE", "BRANCH", "INSTRUCTION")


def server_bytes(cache):
    inner = cache / "datagen" / VERSION / INNER
    if inner.is_file():
        data = inner.read_bytes()
    else:
        outer = cache / "jars" / VERSION / "server.jar"
        if not outer.is_file():
            raise ValueError("Missing vanilla server. Run python3 tools/fetch-jar.py first.")
        with ZipFile(outer) as jar:
            data = jar.read("META-INF/" + INNER)
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError(f"Wrong inner server JAR for {VERSION} (SHA-256 mismatch)")
    return data


def filter_classes(data, target):
    with ZipFile(io.BytesIO(data)) as source, ZipFile(target, "w") as output:
        for name in source.namelist():
            if name.startswith("net/minecraft/") and name.endswith(".class"):
                output.writestr(name, source.read(name))


def counts(node):
    counters = {c.get("type"): c for c in node.findall("counter")}
    return {metric.lower(): {key: int(counters.get(metric, {}).get(key, 0))
                             for key in ("covered", "missed")}
            for metric in METRICS}


def read_counters(stream):
    gaps = []
    packages = {}
    classes = {}
    for _, node in ET.iterparse(stream):
        if node.tag == "package":
            packages[node.attrib["name"].replace("/", ".")] = counts(node)
            for cls in node.findall("class"):
                classes[cls.attrib["name"].replace("/", ".")] = counts(cls)
                for method in cls.findall("method"):
                    metrics = counts(method)
                    missed = metrics["instruction"]["missed"]
                    if missed:
                        gaps.append((metrics["line"]["missed"], missed,
                                     cls.attrib["name"].replace("/", "."),
                                     method.attrib["name"], method.attrib["desc"],
                                     method.get("line", ""), metrics["line"]["covered"],
                                     metrics["instruction"]["covered"]))
            node.clear()
        elif node.tag == "report":
            return counts(node), packages, classes, gaps


def summarize(directory):
    with (directory / "coverage.xml").open("rb") as stream:
        totals, packages, classes, gaps = read_counters(stream)
    if not totals["class"]["covered"] or not classes:
        raise ValueError("No net.minecraft classes covered. Check the agent and execution files.")
    summary = {"version": VERSION, "totals": totals, "packages": packages, "classes": classes}
    (directory / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    with (directory / "gaps.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("missed_lines", "missed_instructions", "class", "method",
                         "descriptor", "first_line", "covered_lines", "covered_instructions"))
        writer.writerows(sorted(gaps, reverse=True))
    return totals


def report(directory):
    files = sorted(directory.glob("*.exec"))
    if not files:
        raise ValueError(f"No .exec files in {directory}")
    for path in files:
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"Missing or empty recording: {path}")
    check_sessions(files)
    if not CLI.is_file():
        raise ValueError("Missing JaCoCo CLI. Run prepare.py first.")
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        work = Path(temp)
        classes = work / "minecraft.jar"
        filter_classes(server_bytes(CACHE), classes)
        result = subprocess.run(
            ["java", "-Xmx1g", "-jar", CLI, "report", *files, "--classfiles", classes,
             "--xml", work / "coverage.xml"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if result.returncode or "does not match" in result.stdout:
            raise ValueError(f"JaCoCo report failed: {result.stdout.strip()}")
        totals = summarize(work)
        publish(work)
        for name in ("coverage.xml", "summary.json", "gaps.csv", "index.html"):
            (work / name).replace(directory / name)
    for metric, counter in totals.items():
        covered = counter["covered"]
        total = covered + counter["missed"]
        print(f"{metric}: {covered}/{total} ({covered / total:.2%})" if total else f"{metric}: n/a")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    try:
        report(parser.parse_args().directory.resolve())
    except (OSError, ValueError, KeyError, BadZipFile, ET.ParseError) as error:
        parser.error(str(error))
