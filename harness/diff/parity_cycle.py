"""Measure a fresh stratified sample of the main parity map."""

import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
import traceback

from harness.diff import parity_lab, parity_map, parity_sample, parity_schedule
from harness.suite import batch_reads, block_pads, parity_report
from harness.suite.parity_map import TIMED_BLOCK_VARIANTS
from harness.suite.records import same_input

MIN_AVAILABLE_KIB = 2 * 1024**2


def available_memory_kib():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            _, value, unit = line.split()
            if unit == "kB" and value.isdecimal():
                return int(value)
            break
    raise ValueError("Cannot read MemAvailable in KiB")


def ready_for_batch(deadline):
    waiting = False
    while time.time() < deadline:
        try:
            available = available_memory_kib()
        except (OSError, ValueError) as error:
            reason = f"cannot measure available memory: {error}"
        else:
            if available >= MIN_AVAILABLE_KIB:
                if time.time() >= deadline:
                    return False
                if waiting:
                    print(f"Resuming with {available} KiB available", flush=True)
                return True
            reason = f"{available} KiB available, need {MIN_AVAILABLE_KIB} KiB"
        if not waiting:
            print(f"Waiting for memory: {reason}", flush=True)
            waiting = True
        time.sleep(max(0, min(15, deadline - time.time())))
    return False


def write(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    temp.replace(path)


def reject_evidence(source, rejected, identity, error):
    try:
        source.replace(rejected)
    except OSError as failure:
        error.add_note(f"Cannot move {source} to rejected evidence: {failure}")
        # Keep a second name for the evidence before removing the public marker.
        try:
            if rejected.exists() and os.path.samestat(identity, rejected.lstat()):
                return
            if not os.path.samestat(identity, source.lstat()):
                return
            rejected.hardlink_to(source)
            if os.path.samestat(identity, rejected.lstat()) and os.path.samestat(identity, source.lstat()):
                source.unlink()
        except OSError as fallback:
            error.add_note(f"Cannot recover {source} by hard link: {fallback}")


def write_checked_batch(folder, report, probes, image):
    # A recursive scan of results must not find unverified parity.json files.
    with TemporaryDirectory(dir=folder.parent.parent, prefix=".pending-batch-") as directory:
        pending = Path(directory)
        batch = pending / "batch.json"
        parity = pending / "parity.json"
        write(batch, report)
        write(parity, report["parity"])
        staged = [(path, path.lstat()) for path in (batch, parity)]
        try:
            batch_reads.check_roster(pending, probes, image)
            for path, _ in staged:
                path.replace(folder / path.name)
        except Exception as error:
            # A rename can report an error after moving the file. Withdraw the completion marker first.
            for path, identity in reversed(staged):
                for source in (path, folder / path.name):
                    try:
                        if os.path.samestat(identity, source.lstat()):
                            reject_evidence(source, folder / f"rejected-{path.name}", identity, error)
                            break
                    except FileNotFoundError:
                        continue
                    except OSError as failure:
                        error.add_note(f"Cannot move {source} to rejected evidence: {failure}")
            raise


def verify_binary(image, digest):
    result = subprocess.check_output(["docker", "run", "--rm", "--network", "none", "--pull", "never",
                                      "--entrypoint", "sha256sum", image, "/usr/local/bin/coagulate"],
                                     text=True, timeout=parity_lab.orchestrate.remaining_time(None, limit=60))
    if result.split() != [digest, "/usr/local/bin/coagulate"]:
        raise ValueError("candidate binary differs from the main build")


def run_errors(differences):
    fields = ("server", "key", "phase", "probe_id", "detail", "error")
    return [{key: diff[key] for key in fields if isinstance(diff.get(key), str)}
            for diff in differences if isinstance(diff, dict) and diff.get("kind") == "run"]


def incomplete_evidence(report):
    details = {row["id"]: {"reason": "incomplete_evidence", "missing_reads_by_server": {}}
               for row in report["parity"] if row["status"] == "missing"}
    if not details:
        return details
    for server, reads in report["missing_reads_by_server"].items():
        for key, phase, tick in reads:
            details[key]["missing_reads_by_server"].setdefault(server, []).append([phase, tick])
    failures = []
    for index, diff in enumerate(report["differences"]):
        if diff["kind"] != "run":
            continue
        failures.append(index)
        detail = details.get(diff.get("probe_id"))
        if detail is not None:
            server = diff.get("server")
            if server not in parity_lab.orchestrate.SERVERS:
                server = "unknown"
            errors = detail.setdefault("probe_run_errors_by_server", {})
            errors.setdefault(server, []).append(index)
    if failures:
        for detail in details.values():
            detail["batch_run_error_indices"] = failures
    return details


def run(out, commit, deadline):
    problem = parity_lab.orchestrate.output_folder_problem(out)
    if problem:
        raise ValueError(problem)
    started = datetime.now(timezone.utc)
    out.mkdir()
    parity_lab.PROJECT = parity_lab.CYCLE_PROJECT
    os.environ["COAGULATE_MOCKSESSION_DIR"] = str(out / "mocksession")
    if math.isfinite(deadline):
        os.environ["COAGULATE_CYCLE_DEADLINE"] = str(deadline)
    (out / "mocksession").mkdir()
    binary = Path(parity_lab.orchestrate.HARNESS) / "coagulate/bin/coagulate"
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    write(out / "candidate.json", {"commit": commit, "sha256": digest})
    verified = set()
    seed = secrets.randbits(53)
    selected, populations = parity_sample.draw(parity_report.all_probes(), parity_sample.SAMPLE_SIZE, seed)
    write(out / "selection.json", {"seed": seed, "populations": populations, "probes": selected})
    unsupported = {}
    batches = parity_schedule.queues(deepcopy(selected), seed, unsupported=unsupported, compact=True)
    ordered = parity_schedule.checked_schedule(selected, batches, unsupported)
    write(out / "schedule.json", [{"queue": queue, "index": index, "probes": [row["id"] for row in rows]}
                                  for queue, index, rows in ordered])
    write(out / "unsupported.json", unsupported)
    write(out / "planned.json", {key: len(parts) for key, parts in batches.items()})
    statuses = {}
    missing = {key: {"reason": "unsupported"} for key in unsupported}
    for number, (_, _, probes) in enumerate(ordered):
        for probe in probes:
            missing[probe["id"]] = {"reason": "unstarted", "batch": number}
    stopped = "queues_exhausted"
    for number, (queue, index, probes) in enumerate(ordered):
        if not ready_for_batch(deadline):
            stopped = "deadline"
            break
        if shutil.disk_usage(out).free < 15 * 1024**3:
            stopped = "disk_space"
            break
        folder = out / f"{number:04d}"
        print(folder, queue, index, len(probes), flush=True)
        diffs = []
        try:
            compact = probes[0]["registry"] == "block" and probes[0]["variant"] in TIMED_BLOCK_VARIANTS
            if compact:
                parity_lab.validate_block_inputs(probes, probes[0]["variant"])
                probes = block_pads.compact_batch(probes)
                write(out / f"{number:04d}-layout.json", [{"id": p["id"], "pos": p["pos"]} for p in probes])
            execution = deepcopy(probes)
            options = {"compact": True} if compact else {}
            if time.time() >= deadline:
                stopped = "deadline"
                break
            lanes, diffs, image = parity_lab.run(execution, folder, **options)
            if not same_input(execution, probes):
                raise ValueError("Runner changed the probe roster")
            if image is None:
                raise ValueError("no running candidate image")
            if image not in verified:
                verify_binary(image, digest)
                verified.add(image)
            report = parity_map.batch_report(execution, lanes, diffs)
            report["candidate_image_id"] = image
            incomplete = incomplete_evidence(report)
            write_checked_batch(folder, report, probes, image)
            batch = {row["id"]: row["status"] for row in report["parity"]}
        except (*parity_lab.LAB_ERRORS, subprocess.TimeoutExpired, TypeError, AttributeError, StopIteration) as error:
            if isinstance(error, (parity_lab.BatchTimeout, parity_lab.ShutdownError)):
                diffs = error.differences
            cause = error.__cause__ if isinstance(error, parity_lab.BatchTimeout) else error
            for probe in probes:
                missing[probe["id"]]["reason"] = "batch_error"
            write(out / f"{number:04d}-error.json", {"queue": queue, "index": index,
                  "probes": [probe["id"] for probe in probes], "error": str(error),
                  "type": type(cause).__name__, "traceback": traceback.format_exc(),
                  "run_errors": run_errors(diffs)})
            continue
        if statuses.keys() & batch.keys():
            raise RuntimeError("repeated batch probe")
        statuses.update(batch)
        for key, status in batch.items():
            if status == "missing":
                missing[key].update(incomplete[key])
            else:
                del missing[key]
    counts = Counter(row["reason"] for row in missing.values())
    if not parity_sample.valid_stop(stopped, counts["unstarted"]):
        raise RuntimeError("Scheduled probe counts disagree with the sample")
    write(out / "missing.json", missing)
    if not any(status != "missing" for status in statuses.values()):
        raise RuntimeError("no candidate evidence; keep the previous report")
    latest, sample = parity_sample.report(commit, seed, populations, selected, statuses)
    if missing.keys() != {row["id"] for row in sample if row["status"] == "missing"}:
        raise RuntimeError("Missing probe IDs disagree with the sample")
    latest["missing_by_reason"] = {reason: counts[reason] for reason in
                                   ("unsupported", "batch_error", "unstarted", "incomplete_evidence")}
    latest.update(cycle_id=out.resolve().parent.name, candidate_sha256=digest,
                  started_at=started.isoformat(), stop_reason=stopped,
                  unsupported=len(unsupported), verified_rows=len(statuses))
    write(out / "sample.json", sample)
    write(out / "latest.json", latest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("commit")
    parser.add_argument("deadline", type=int)
    args = parser.parse_args()
    run(args.out, args.commit, args.deadline)
