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
from harness.suite.coverage.publish import area_counts, publish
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
    result = {metric.lower(): {"covered": 0, "missed": 0} for metric in METRICS}
    seen = set()
    for counter in node.findall("counter"):
        metric = counter.attrib["type"]
        if metric in seen:
            raise ValueError(f"Duplicate JaCoCo counter: {metric}")
        seen.add(metric)
        values = {key: int(counter.attrib[key]) for key in ("covered", "missed")}
        if min(values.values()) < 0:
            raise ValueError(f"Negative JaCoCo counter: {metric}")
        if metric in METRICS:
            result[metric.lower()] = values
    return result


def check_parts(name, totals, parts, metrics):
    for metric in metrics:
        for key, total in totals[metric].items():
            if sum(part[metric][key] for part in parts) != total:
                raise ValueError(f"Inconsistent JaCoCo counts for {name}: {metric}.{key}")
    # A shared line is covered if any method or nested class covers it.
    lines = totals["line"]
    children = [part["line"] for part in parts]
    if (any(child["covered"] > lines["covered"] or sum(child.values()) > sum(lines.values())
            for child in children)
            or any(total > sum(child[key] for child in children) for key, total in lines.items())):
        raise ValueError(f"Inconsistent JaCoCo counts for {name}: line")


def check_execution(name, metrics, kind):
    instructions = metrics["instruction"]
    covered = instructions["covered"] > 0
    missed = not covered and instructions["missed"] > 0
    if metrics[kind] != {"covered": int(covered), "missed": int(missed)}:
        raise ValueError(f"JaCoCo {kind} count differs from executed instructions: {name}")


def read_counters(stream, sessions=None):
    gaps = []
    packages = {}
    classes = {}
    totals = None
    for _, node in ET.iterparse(stream):
        if node.tag == "sessioninfo" and sessions is not None:
            sessions.append((node.attrib["id"].encode(), (int(node.attrib["start"]), int(node.attrib["dump"]))))
        elif node.tag == "package":
            package = node.attrib["name"].replace("/", ".")
            if package in packages or not (package == "net.minecraft" or package.startswith("net.minecraft.")):
                raise ValueError(f"Invalid or duplicate JaCoCo package: {package}")
            packages[package] = counts(node)
            members = []
            for cls in node.findall("class"):
                name = cls.attrib["name"].replace("/", ".")
                if name in classes or name.rpartition(".")[0] != package:
                    raise ValueError(f"Invalid or duplicate JaCoCo class: {name}")
                classes[name] = counts(cls)
                check_execution(name, classes[name], "class")
                members.append(classes[name])
                methods = {}
                for method in cls.findall("method"):
                    signature = method.attrib["name"], method.attrib["desc"]
                    if signature in methods:
                        raise ValueError(f"Duplicate JaCoCo method in {name}: {signature}")
                    metrics = counts(method)
                    check_execution(name, metrics, "method")
                    methods[signature] = metrics
                    missed = metrics["instruction"]["missed"]
                    if missed:
                        gaps.append((metrics["line"]["missed"], missed,
                                     name,
                                     method.attrib["name"], method.attrib["desc"],
                                     method.get("line", ""), metrics["line"]["covered"],
                                     metrics["instruction"]["covered"]))
                check_parts(name, classes[name], methods.values(), ("instruction", "branch", "method"))
            check_parts(package, packages[package], members, ("instruction", "branch", "method", "class"))
            node.clear()
        elif node.tag == "report":
            totals = counts(node)
    if totals is None or node.tag != "report":
        raise ValueError("Expected a JaCoCo report")
    return totals, packages, classes, gaps


def report_data(directory, expected_sessions=None):
    sessions = []
    try:
        with (directory / "coverage.xml").open("rb") as stream:
            totals, packages, classes, gaps = read_counters(stream, sessions)
    except (ET.ParseError, KeyError, TypeError) as error:
        raise ValueError("Invalid JaCoCo XML report") from error
    if expected_sessions is not None and (len(sessions) != len(expected_sessions) or dict(sessions) != expected_sessions):
        raise ValueError("JaCoCo report sessions differ from the recordings")
    if not totals["class"]["covered"] or not classes:
        raise ValueError("No net.minecraft classes covered. Check the agent and execution files.")
    area_counts(packages, totals)
    summary = {"version": VERSION, "totals": totals, "packages": packages, "classes": classes}
    return summary, gaps


def gap_rows(gaps):
    yield ["missed_lines", "missed_instructions", "class", "method",
           "descriptor", "first_line", "covered_lines", "covered_instructions"]
    for row in sorted(gaps, reverse=True):
        yield list(map(str, row))


def check_gaps(directory, gaps):
    with (directory / "gaps.csv").open(newline="", encoding="utf-8") as stream:
        rows = csv.reader(stream)
        for expected in gap_rows(gaps):
            if next(rows, None) != expected:
                raise ValueError("Coverage gaps differ from the JaCoCo XML report")
        if next(rows, None) is not None:
            raise ValueError("Unexpected coverage gaps after the last method")


def summarize(directory, expected_sessions=None):
    summary, gaps = report_data(directory, expected_sessions)
    (directory / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    with (directory / "gaps.csv").open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows(gap_rows(gaps))
    return summary["totals"]


def report(directory):
    files = sorted(directory.glob("*.exec"))
    if not files:
        raise ValueError(f"No .exec files in {directory}")
    for path in files:
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"Missing or empty recording: {path}")
    sessions = check_sessions(files)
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
        totals = summarize(work, sessions)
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
